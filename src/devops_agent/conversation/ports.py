"""会话模块的运行时端口 —— application 与适配器之间的唯一契约。

分层不变量：`conversation/application/` 只依赖本模块与共享内核，**不依赖**
`conversation/runtime/`（AgentScope 适配）或 `conversation/http/`（FastAPI 适配）。
组合根负责把 runtime 实现注入 application。

本模块必须保持框架无关：不 import agentscope / fastapi，测试可在纯环境单测。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Protocol


class AgentRuntime(Protocol):
    """Agent 运行时协议（异步）。"""

    def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
        """流式执行，逐个吐出可观测事件 dict（普通数据，框架无关）。"""
        ...


class EchoRuntime:
    """框架无关的占位运行时，用于网关自检与集成测试。

    真实 Agent 运行时由 composition root 注入；此类不 import agentscope。
    """

    async def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
        """占位流式实现：吐出最小事件序列，供网关与前端自检。"""
        yield {"type": "REPLY_START", "session_id": session_id}
        yield {"type": "TEXT_BLOCK_DELTA", "delta": f"[{session_id}] {user_input}"}
        yield {"type": "REPLY_END", "finished_reason": "completed"}


__all__ = ["AgentRuntime", "EchoRuntime"]
