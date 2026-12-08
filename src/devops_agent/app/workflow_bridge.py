from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from devops_agent.app.container import AppState
from devops_agent.config import env_str
from devops_agent.conversation.application.workflow_launch import (
    RunOutcome,
    RunSeed,
    RunState,
    WorkflowLauncher,
)
from devops_agent.conversation.runtime.assembly import build_agentscope_runtime
from devops_agent.conversation.runtime.supervisor import PipelineSpec
from devops_agent.conversation.runtime.workflow_runner import WorkflowExecutor
from devops_agent.workflow import WorkflowError, WorkflowService, gate_for_stage
from devops_agent.workflow.evidence import EvidenceWriter, stage_payload
from devops_agent.workflow.health import HealthService
from devops_agent.workflow.models import RunRecord, StageRecord
from devops_agent.workflow.sequence import (
    StageSpec,
    carry_input,
    index_of_next_runnable,
    stage_plan,
)
from devops_agent.workflow.states import (
    DeployStatus,
    HealthState,
    RunStatus,
    StageStatus,
    stage_transition_allowed,
)

logger = logging.getLogger(__name__)

DEPLOY_BASE_URL_ENV = "DEVOPS_AGENT_DEPLOY_BASE_URL"
_VERIFIABLE = frozenset({DeployStatus.DEPLOYING, DeployStatus.APPROVED})

_TERMINAL_RUNS = frozenset(
    {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.INTERRUPTED}
)
_STAGE_BY_OUTCOME = {
    "succeeded": StageStatus.SUCCEEDED,
    "parked": StageStatus.PARKED,
}
_FALLBACK_AGENT_KEYS = {"single": "dev", "team": "orchestrator", "goal": "dev"}
_STAGE_NAME = "run"
_MISSING_ARTIFACT = "阶段产物缺失，不进入下游阶段"


def reaper_notice(workers: int) -> str:
    return (
        f"检测到 {workers} 个 worker：工作流离屏执行器只在单 worker 下安全，"
        "已拒绝启动离屏执行器。请设置 WEB_CONCURRENCY=1 / UVICORN_WORKERS=1。"
    )


class WorkflowJournal:
    def __init__(self, service: WorkflowService) -> None:
        self._service = service
        self._evidence = EvidenceWriter(service)

    def claim(self, run_id: str) -> RunSeed | None:
        try:
            run = self._service.get_run(run_id)
        except WorkflowError:
            return None
        if run.status is not RunStatus.QUEUED:
            return None
        plan = self._plan(run)
        stages = [
            self._service.append_stage(run.id, spec.name, agent_key=spec.agent_key, input=run.input)
            for spec in plan
        ]
        self._service.transition_run(run.id, RunStatus.RUNNING.value)
        self._service.transition_stage(stages[0].id, StageStatus.RUNNING.value)
        return self._seed(run, stages[0], run.input)

    def resume(self, run_id: str) -> RunSeed | None:
        try:
            run = self._service.get_run(run_id)
            stages = self._service.list_stages(run_id)
        except WorkflowError:
            return None
        if run.status not in (RunStatus.PARKED, RunStatus.RUNNING):
            return None
        return self._start_next(run, stages)

    def settle(self, run_id: str, seed: RunSeed | None, outcome: RunOutcome) -> None:
        try:
            run = self._service.get_run(run_id)
        except WorkflowError:
            return
        if run.status in _TERMINAL_RUNS:
            return
        self._service.transition_run(
            run_id, outcome.status.value, output=outcome.text, error=outcome.error
        )

    def settle_stage(self, seed: RunSeed, outcome: RunOutcome) -> bool:
        try:
            stage = self._service.get_stage(seed.stage_id)
        except WorkflowError:
            return True
        if stage.status is not StageStatus.RUNNING:
            return True
        target = _STAGE_BY_OUTCOME.get(outcome.status.value, StageStatus.FAILED)
        if not stage_transition_allowed(stage.status, target):
            return True
        recorded = self._write_evidence(stage, target, outcome)
        final = target if recorded else StageStatus.FAILED
        error = outcome.error if recorded else _MISSING_ARTIFACT
        try:
            self._service.transition_stage(
                seed.stage_id, final.value, output=outcome.text, error=error
            )
        except WorkflowError:
            logger.warning("阶段 %s 收尾失败", seed.stage_id, exc_info=True)
            return True
        return recorded

    def advance(self, run_id: str, seed: RunSeed) -> RunSeed | None:
        try:
            run = self._service.get_run(run_id)
            stages = self._service.list_stages(run_id)
        except WorkflowError:
            return None
        return self._start_next(run, stages)

    def _start_next(self, run: RunRecord, stages: list[StageRecord]) -> RunSeed | None:
        index = index_of_next_runnable([stage.status for stage in stages])
        if index is None:
            return None
        if run.status is RunStatus.PARKED:
            self._service.transition_run(run.id, RunStatus.RUNNING.value)
        stage = stages[index]
        payload = carry_input(run.input, stage.seq, stages)
        started = self._service.transition_stage(stage.id, StageStatus.RUNNING.value, input=payload)
        return self._seed(run, started, payload)

    def suspend(self, stage_id: str, text: str) -> bool:
        try:
            stage = self._service.get_stage(stage_id)
        except WorkflowError:
            return False
        if gate_for_stage(stage.name) is None:
            return False
        self._service.approvals().open_stage(stage_id, output=text)
        return True

    def record_health_failure(self, run_id: str, report: str) -> None:
        try:
            run = self._service.get_run(run_id)
        except WorkflowError:
            return
        if run.status is not RunStatus.RUNNING:
            return
        stage = self._service.append_stage(run_id, "ops", agent_key="ops")
        self._service.transition_stage(stage.id, StageStatus.RUNNING.value)
        settled = self._service.transition_stage(stage.id, StageStatus.FAILED.value, error=report)
        self._write_evidence(
            settled,
            StageStatus.FAILED,
            RunOutcome(status=RunState.FAILED, error=report),
        )

    def _write_evidence(self, stage: StageRecord, target: StageStatus, outcome: RunOutcome) -> bool:
        try:
            recorded = self._evidence.record_stage(
                stage.run_id,
                stage.id,
                kind="report",
                payload=stage_payload(
                    run_id=stage.run_id,
                    stage_id=stage.id,
                    name=stage.name,
                    status=target.value,
                    agent_key=stage.agent_key,
                    output=outcome.text,
                    error=outcome.error,
                    ended_at=stage.ended_at,
                ),
                summary=f"{stage.name} · {target.value}",
            )
        except Exception:  # noqa: BLE001 - 证据写入失败要落成阶段失败，不能只留日志
            logger.warning("阶段 %s 证据写入失败", stage.id, exc_info=True)
            return False
        return recorded is not None

    def _plan(self, run: RunRecord) -> tuple[StageSpec, ...]:
        return stage_plan(
            run.pipeline,
            fallback_name=self._stage_name(run.task_id),
            fallback_agent=run.agent_key or _FALLBACK_AGENT_KEYS.get(run.pipeline, "dev"),
        )

    def _seed(self, run: RunRecord, stage: StageRecord, payload: str) -> RunSeed:
        return RunSeed(
            run_id=run.id,
            pipeline=run.pipeline,
            agent_key=stage.agent_key or _FALLBACK_AGENT_KEYS.get(run.pipeline, "dev"),
            input=payload,
            stage_id=stage.id,
            stage_name=stage.name,
        )

    def _stage_name(self, task_id: str) -> str:
        if not task_id:
            return _STAGE_NAME
        try:
            return self._service.get_task(task_id).title or _STAGE_NAME
        except WorkflowError:
            return _STAGE_NAME


def _runtime_builder(state: AppState) -> Callable[[PipelineSpec, str], Any]:
    def build(spec: PipelineSpec, agent_key: str) -> Any:
        try:
            return build_agentscope_runtime(
                pipeline=spec, agent_key=agent_key, execution=state.execution
            )
        except Exception:  # noqa: BLE001 - 缺凭据时退回回显，避免离屏任务直接失败
            logger.warning("工作流装配模型运行时失败，退回回显运行时", exc_info=True)
            return state.runtime

    return build


class WorkflowHealthLoop:
    def __init__(
        self,
        service: WorkflowService,
        *,
        base_url: str = "",
        transport: Any = None,
    ) -> None:
        self._service = service
        self._base_url = base_url
        self._transport = transport

    def verify(self, run_id: str) -> str:
        base_url = self._base_url or env_str(DEPLOY_BASE_URL_ENV)
        if not base_url:
            logger.info("未配置 %s，跳过运行 %s 的部署探活", DEPLOY_BASE_URL_ENV, run_id)
            return ""
        service = HealthService(self._service, transport=self._transport)
        failures: list[str] = []
        for deploy in self._service.deploys().list(run_id):
            if deploy.status not in _VERIFIABLE:
                continue
            check = service.check(deploy.id, base_url=base_url)
            logger.info(
                "运行 %s 部署 %s 探活 %s：%s",
                run_id,
                deploy.id,
                check.state.value,
                check.suggestion or "通过",
            )
            failures.extend(self._failure_lines(check))
        return "\n".join(failures)

    def _failure_lines(self, check: Any) -> list[str]:
        if check.state is not HealthState.FAILING:
            return []
        return [
            f"部署 {check.deploy.id} 探活失败：{check.probe.detail}",
            check.suggestion,
        ]


def build_workflow_launcher(service: WorkflowService, state: AppState) -> WorkflowLauncher:
    journal = WorkflowJournal(service)
    executor = WorkflowExecutor(
        journal,
        _runtime_builder(state),
        gates=journal,
        health=WorkflowHealthLoop(service),
    )
    return WorkflowLauncher(executor)


__all__ = [
    "DEPLOY_BASE_URL_ENV",
    "WorkflowHealthLoop",
    "WorkflowJournal",
    "build_workflow_launcher",
    "reaper_notice",
]
