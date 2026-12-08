from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any, Final, Literal, Protocol

from devops_agent.conversation.application.workflow_launch import (
    RunJournal,
    RunOutcome,
    RunSeed,
    RunState,
)
from devops_agent.conversation.runtime.supervisor import PipelineSpec

logger = logging.getLogger(__name__)

_MISSING_ARTIFACT: Final[str] = "阶段产物缺失，不进入下游阶段"

_TEXT_EVENTS: Final[frozenset[str]] = frozenset({"TEXT_BLOCK_DELTA", "REPLY_END"})
_KINDS: Final[dict[str, Literal["single", "team", "goal"]]] = {
    "single": "single",
    "team": "team",
    "goal": "goal",
}


class PipelineRuntime(Protocol):
    def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]: ...


class GateKeeper(Protocol):
    def suspend(self, stage_id: str, text: str) -> bool: ...


class HealthLoop(Protocol):
    def verify(self, run_id: str) -> str: ...


RuntimeBuilder = Callable[[PipelineSpec, str], PipelineRuntime]


def default_pipeline_spec(pipeline: str) -> PipelineSpec:
    return PipelineSpec(kind=_KINDS.get(pipeline, "single"))


def _error_text(frames: list[dict[str, Any]]) -> str:
    return "; ".join(
        str(frame.get("error")) for frame in frames if frame.get("type") == "RUN_ERROR"
    )


def _reply_text(frames: list[dict[str, Any]]) -> str:
    return "".join(
        str(frame.get("delta") or frame.get("text") or "")
        for frame in frames
        if frame.get("type") in _TEXT_EVENTS
    )


def _is_parked(frames: list[dict[str, Any]]) -> bool:
    return any(frame.get("type") == "RUN_PARKED" for frame in frames)


def summarize_frames(frames: list[dict[str, Any]]) -> RunOutcome:
    text = _reply_text(frames)
    error = _error_text(frames)
    if error:
        return RunOutcome(status=RunState.FAILED, text=text, error=error)
    if _is_parked(frames):
        return RunOutcome(status=RunState.PARKED, text=text)
    return RunOutcome(status=RunState.SUCCEEDED, text=text)


class WorkflowExecutor:
    def __init__(
        self,
        journal: RunJournal,
        runtime_builder: RuntimeBuilder,
        *,
        gates: GateKeeper | None = None,
        health: HealthLoop | None = None,
        session_prefix: str = "workflow",
    ) -> None:
        self._journal = journal
        self._builder = runtime_builder
        self._gates = gates
        self._health = health
        self._session_prefix = session_prefix

    async def execute(self, run_id: str) -> RunOutcome:
        seed: RunSeed | None = None
        try:
            seed = self._journal.claim(run_id) or self._journal.resume(run_id)
            if seed is None:
                return RunOutcome(status=RunState.FAILED, error="workflow_run_not_queued")
            outcome = await self._run_stages(seed)
        except asyncio.CancelledError:
            self._settle(run_id, seed, RunOutcome(status=RunState.CANCELLED, error="Cancelled"))
            raise
        except Exception as exc:  # noqa: BLE001 - 离屏任务必须把异常落库，不能只留日志
            logger.exception("离屏运行 %s 出现未预期异常", run_id)
            outcome = RunOutcome(status=RunState.FAILED, error=f"{type(exc).__name__}: {exc}")
        return self._finish(run_id, seed, outcome)

    async def _run_stages(self, seed: RunSeed) -> RunOutcome:
        current: RunSeed | None = seed
        outcome = RunOutcome(status=RunState.SUCCEEDED)
        while current is not None:
            outcome = await self._execute(current)
            if outcome.status is RunState.SUCCEEDED and self._suspend(current, outcome.text):
                return RunOutcome(status=RunState.PARKED, text=outcome.text)
            recorded = self._journal.settle_stage(current, outcome)
            if outcome.status is not RunState.SUCCEEDED:
                return outcome
            if not recorded:
                return RunOutcome(
                    status=RunState.FAILED, text=outcome.text, error=_MISSING_ARTIFACT
                )
            current = self._journal.advance(seed.run_id, current)
        return outcome

    def _finish(self, run_id: str, seed: RunSeed | None, outcome: RunOutcome) -> RunOutcome:
        if outcome.status is RunState.SUCCEEDED:
            report = self._verify(run_id)
            if report:
                self._record_health_failure(run_id, report)
                outcome = RunOutcome(status=RunState.FAILED, text=outcome.text, error=report)
        self._settle(run_id, seed, outcome)
        return outcome

    def _record_health_failure(self, run_id: str, report: str) -> None:
        try:
            self._journal.record_health_failure(run_id, report)
        except Exception:  # noqa: BLE001 - 运维阶段落库失败不能盖掉探活结论
            logger.warning("运行 %s 运维诊断阶段落库失败", run_id, exc_info=True)

    async def _execute(self, seed: RunSeed) -> RunOutcome:
        runtime = self._builder(default_pipeline_spec(seed.pipeline), seed.agent_key)
        frames = [dict(frame) async for frame in runtime.stream(self._session(seed), seed.input)]
        return summarize_frames(frames)

    def _suspend(self, seed: RunSeed, text: str) -> bool:
        if self._gates is None:
            return False
        try:
            return self._gates.suspend(seed.stage_id, text)
        except Exception:  # noqa: BLE001 - 挂起失败按未挂起处理，运行照常收尾
            logger.warning("阶段 %s 挂起审批失败", seed.stage_id, exc_info=True)
            return False

    def _session(self, seed: RunSeed) -> str:
        return f"{self._session_prefix}:{seed.run_id}"

    def _verify(self, run_id: str) -> str:
        if self._health is None:
            return ""
        try:
            return self._health.verify(run_id)
        except Exception:  # noqa: BLE001 - 探活失败不得改变运行结论，但必须留痕
            logger.warning("运行 %s 探活失败", run_id, exc_info=True)
            return ""

    def _settle(self, run_id: str, seed: RunSeed | None, outcome: RunOutcome) -> None:
        try:
            self._journal.settle(run_id, seed, outcome)
        except Exception:  # noqa: BLE001 - 收尾失败只影响状态记录，不能吞掉原异常
            logger.warning("运行 %s 收尾失败", run_id, exc_info=True)


__all__ = [
    "PipelineRuntime",
    "RuntimeBuilder",
    "WorkflowExecutor",
    "default_pipeline_spec",
    "summarize_frames",
]
