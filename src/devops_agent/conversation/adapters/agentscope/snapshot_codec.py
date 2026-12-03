"""会话快照编解码 —— AgentState ↔ JSON，含记忆体积保护与版本戳。

单独成模块的原因：快照的「先 cap 再序列化、并写入 memory 快照版本」是两个
独立不变量，和流式/装配无关；放在运行时里，改序列化格式要读整段编排代码。
"""

from __future__ import annotations

import json
from collections.abc import Callable

from agentscope.agent import Agent

from devops_agent.config import load_memory
from devops_agent.memory import MemoryRuntime, stamp_snapshot


def _snapshot_version() -> int:
    return load_memory().context.snapshot_version


class SnapshotCodec:
    """把 AgentState 序列化成可跨进程恢复的 JSON。

    `memory` 非空时先做体积保护：历史无上限增长会让 `state_json` 无限膨胀，
    且注入内容从不写回 state，快照里只有运行时状态。
    """

    def __init__(
        self,
        memory: MemoryRuntime | None = None,
        version: Callable[[], int] | None = None,
    ) -> None:
        self._memory = memory
        self._version = version if version is not None else _snapshot_version

    def dump(self, agent: Agent) -> str:
        """序列化快照；版本号必须写进 state，`/api/context` 读的就是它。"""
        if self._memory is not None:
            self._memory.cap_snapshot(agent)
        stamp_snapshot(agent.state, self._version())
        return json.dumps(agent.state.model_dump(mode="json"), ensure_ascii=False, default=str)


__all__ = ["SnapshotCodec"]
