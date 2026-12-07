from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any, cast

from devops_agent.conversation.ports import (
    AgentRuntime,
    ParamsRecordable,
    PendingCalls,
    Resumable,
    SearchAware,
    Snapshotable,
)
from devops_agent.permission import ConfirmDecision


class RuntimeCapabilityError(RuntimeError):
    pass


class RuntimePort:
    def __init__(self, runtime: AgentRuntime) -> None:
        self._runtime = runtime

        self._resumable = isinstance(runtime, Resumable)
        self._pending = isinstance(runtime, PendingCalls)
        self._snapshot = isinstance(runtime, Snapshotable)
        self._recordable = isinstance(runtime, ParamsRecordable)
        self._search = runtime if isinstance(runtime, SearchAware) else None

    @property
    def runtime(self) -> AgentRuntime:
        return self._runtime

    @property
    def resumable(self) -> bool:
        return self._resumable

    def pending(self) -> list[dict[str, Any]]:
        if not self._pending:
            return []
        return [dict(item) for item in cast(PendingCalls, self._runtime).pending_calls()]

    def resume(self, decisions: Sequence[ConfirmDecision]) -> AsyncIterator[dict[str, Any]]:
        if not self._resumable:
            raise RuntimeCapabilityError("当前运行时没有续跑能力（只实现了 stream）")
        return cast(Resumable, self._runtime).resume(decisions)

    def snapshot(self) -> str | None:
        if not self._snapshot:
            return None
        return cast(Snapshotable, self._runtime).snapshot()

    def params_record(self) -> dict[str, Any]:
        if not self._recordable:
            return {}
        return cast(ParamsRecordable, self._runtime).model_params_record()

    def web_search(self) -> bool | None:
        return self._search.web_search if self._search is not None else None


__all__ = ["RuntimeCapabilityError", "RuntimePort"]
