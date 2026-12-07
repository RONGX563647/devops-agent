from __future__ import annotations

from typing import Any

from devops_agent.conversation.runtime.compression import (
    CompressionSink,
    context_budget,
)
from devops_agent.memory import MemoryRuntime
from devops_agent.permission import DecisionBuffer


class FrameDrain:
    def __init__(
        self,
        *,
        compression_sink: CompressionSink | None = None,
        memory: MemoryRuntime | None = None,
        decisions: DecisionBuffer | None = None,
    ) -> None:
        self._compression = compression_sink
        self._memory = memory
        self._decisions = decisions if decisions is not None else DecisionBuffer()

    @property
    def compression_sink(self) -> CompressionSink | None:
        return self._compression

    @property
    def memory(self) -> MemoryRuntime | None:
        return self._memory

    def budget(self, agent: Any) -> dict[str, Any] | None:
        return context_budget(agent) if self._compression is not None else None

    def drain(self) -> list[dict[str, Any]]:
        frames: list[dict[str, Any]] = []
        if self._compression is not None:
            frames.extend(self._compression.drain())
        if self._memory is not None:
            frames.extend(self._memory.sink.drain())
        frames.extend(self._decisions.drain())
        return frames


__all__ = ["FrameDrain"]
