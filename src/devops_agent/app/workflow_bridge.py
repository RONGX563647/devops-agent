from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from devops_agent.app.container import AppState
from devops_agent.config import env_str
from devops_agent.conversation.application.workflow_launch import (
    RunOutcome,
    RunSeed,
    WorkflowLauncher,
)
from devops_agent.conversation.runtime.assembly import build_agentscope_runtime
from devops_agent.conversation.runtime.supervisor import PipelineSpec
from devops_agent.conversation.runtime.workflow_runner import WorkflowExecutor
from devops_agent.workflow import WorkflowError, WorkflowService, gate_for_stage
from devops_agent.workflow.evidence import EvidenceWriter, stage_payload
from devops_agent.workflow.health import HealthService
from devops_agent.workflow.states import (
    TERMINAL_STAGE_STATUSES,
    DeployStatus,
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
_RUNNING_STAGES = frozenset(
    {StageStatus.QUEUED, StageStatus.RUNNING, StageStatus.PARKED, StageStatus.AWAITING_APPROVAL}
)
_STAGE_BY_OUTCOME = {
    "succeeded": StageStatus.SUCCEEDED,
    "parked": StageStatus.PARKED,
}
_FALLBACK_AGENT_KEYS = {"single": "dev", "team": "orchestrator", "goal": "dev"}
_STAGE_NAME = "run"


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
        stage = self._service.append_stage(
            run.id, self._stage_name(run.task_id), agent_key=run.agent_key, input=run.input
        )
        self._service.transition_run(run.id, RunStatus.RUNNING.value)
        self._service.transition_stage(stage.id, StageStatus.RUNNING.value)
        return RunSeed(
            run_id=run.id,
            pipeline=run.pipeline,
            agent_key=run.agent_key or _FALLBACK_AGENT_KEYS.get(run.pipeline, "dev"),
            input=run.input,
            stage_id=stage.id,
        )

    def settle(self, run_id: str, seed: RunSeed | None, outcome: RunOutcome) -> None:
        if seed is not None:
            self._settle_stage(seed.stage_id, outcome)
        try:
            run = self._service.get_run(run_id)
        except WorkflowError:
            return
        if run.status in _TERMINAL_RUNS:
            return
        self._service.transition_run(
            run_id, outcome.status.value, output=outcome.text, error=outcome.error
        )

    def suspend(self, stage_id: str, text: str) -> bool:
        try:
            stage = self._service.get_stage(stage_id)
        except WorkflowError:
            return False
        if gate_for_stage(stage.name) is None:
            return False
        self._service.approvals().open_stage(stage_id, output=text)
        return True

    def _settle_stage(self, stage_id: str, outcome: RunOutcome) -> None:
        try:
            stage = self._service.get_stage(stage_id)
        except WorkflowError:
            return
        if stage.status in TERMINAL_STAGE_STATUSES or stage.status not in _RUNNING_STAGES:
            return
        target = _STAGE_BY_OUTCOME.get(outcome.status.value, StageStatus.FAILED)
        if not stage_transition_allowed(stage.status, target):
            return
        try:
            settled = self._service.transition_stage(
                stage_id, target.value, output=outcome.text, error=outcome.error
            )
        except WorkflowError:
            logger.warning("阶段 %s 收尾失败", stage_id, exc_info=True)
            return
        self._write_evidence(stage, settled, outcome)

    def _write_evidence(self, stage: Any, settled: Any, outcome: RunOutcome) -> None:
        try:
            self._evidence.record_stage(
                settled.run_id,
                settled.id,
                kind="report",
                payload=stage_payload(
                    run_id=settled.run_id,
                    stage_id=settled.id,
                    name=settled.name,
                    status=settled.status.value,
                    agent_key=settled.agent_key,
                    output=outcome.text,
                    error=outcome.error,
                    ended_at=settled.ended_at,
                ),
                summary=f"{settled.name} · {settled.status.value}",
            )
        except Exception:  # noqa: BLE001 - 证据写入失败不能改变运行结论，但必须留痕
            logger.warning("阶段 %s 证据写入失败", settled.id, exc_info=True)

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

    def verify(self, run_id: str) -> None:
        base_url = self._base_url or env_str(DEPLOY_BASE_URL_ENV)
        if not base_url:
            logger.info("未配置 %s，跳过运行 %s 的部署探活", DEPLOY_BASE_URL_ENV, run_id)
            return
        service = HealthService(self._service, transport=self._transport)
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
