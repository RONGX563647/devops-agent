"""流式帧 drain —— 把没有框架事件通道的钩子产物排进同一轮事件流。

三类帧走同一条路：压缩帧、记忆帧、权限决策帧。它们都由钩子写入进程内队列，
运行时在每个框架事件之后取走并转发；顺序固定为「压缩 → 记忆 → 决策」，
与既有事件序列逐字节一致。

单独成模块的原因：`AgentScopeRuntime` 之前同时承担流式、装配、快照、确认，
drain 是其中唯一只依赖「队列 + 预算」的一件事，拆走后运行时的变更原因更单一。
"""

from __future__ import annotations

from typing import Any

from devops_agent.conversation.adapters.agentscope.compression import (
    CompressionSink,
    context_budget,
)
from devops_agent.memory import MemoryRuntime
from devops_agent.permission import DecisionBuffer


class FrameDrain:
    """持有三个队列，按固定顺序 drain；缺省队列为空时保持事件序列不变。"""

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
        """装配期挂上的压缩 sink；未装配时为 None（事件序列保持原样）。"""
        return self._compression

    @property
    def memory(self) -> MemoryRuntime | None:
        """装配期挂上的记忆运行时；无 session_id 时为 None。"""
        return self._memory

    def budget(self, agent: Any) -> dict[str, Any] | None:
        """上下文预算帧：只有挂了压缩钩子的真实运行时才发。

        阈值由框架配置算出（trigger_ratio × context_size），前端拿它画占用率；
        Echo/测试替身没有模型窗口概念，发出去只会是假的 128000。
        """
        return context_budget(agent) if self._compression is not None else None

    def drain(self) -> list[dict[str, Any]]:
        """取走当前所有待发帧；顺序是压缩 → 记忆 → 决策。"""
        frames: list[dict[str, Any]] = []
        if self._compression is not None:
            frames.extend(self._compression.drain())
        if self._memory is not None:
            frames.extend(self._memory.sink.drain())
        frames.extend(self._decisions.drain())
        return frames


__all__ = ["FrameDrain"]
