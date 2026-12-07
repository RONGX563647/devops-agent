from __future__ import annotations

import json
from collections.abc import Callable

from agentscope.agent import Agent

from devops_agent.config import load_memory
from devops_agent.memory import MemoryRuntime, stamp_snapshot


def _snapshot_version() -> int:
    return load_memory().context.snapshot_version


class SnapshotCodec:
    def __init__(
        self,
        memory: MemoryRuntime | None = None,
        version: Callable[[], int] | None = None,
    ) -> None:
        self._memory = memory
        self._version = version if version is not None else _snapshot_version

    def dump(self, agent: Agent) -> str:
        if self._memory is not None:
            self._memory.cap_snapshot(agent)
        stamp_snapshot(agent.state, self._version())
        return json.dumps(agent.state.model_dump(mode="json"), ensure_ascii=False, default=str)


__all__ = ["SnapshotCodec"]
