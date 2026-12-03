"""会话模块的运行时端口 —— application 与适配器之间的唯一契约。

分层不变量：`conversation/application/` 只依赖本模块与共享内核，**不依赖**
`conversation/runtime/`（AgentScope 适配）或 `conversation/http/`（FastAPI 适配）。
组合根负责把 runtime 实现注入 application。

可选能力用 `Protocol` 表达，而不是到处 `getattr(runtime, "...")`：改名/漏实现会
在类型检查或 `isinstance` 处暴露，而不是静默降级。本模块保持框架无关，不 import
agentscope / fastapi。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:  # pragma: no cover - 仅类型标注；运行期保持零业务依赖
    from devops_agent.model import ModelParams
    from devops_agent.permission import ConfirmDecision, PermissionProfile


class AgentRuntime(Protocol):
    """Agent 运行时协议（异步）。"""

    def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
        """流式执行，逐个吐出可观测事件 dict（普通数据，框架无关）。"""
        ...


@runtime_checkable
class Resumable(Protocol):
    """能从确认挂起点续跑的运行时。"""

    def resume(self, decisions: Sequence[ConfirmDecision]) -> AsyncIterator[dict[str, Any]]: ...


@runtime_checkable
class PendingCalls(Protocol):
    """能给出当前挂起 tool_call 的运行时。"""

    def pending_calls(self) -> list[dict[str, Any]]: ...


@runtime_checkable
class Snapshotable(Protocol):
    """能把 AgentState 序列化成快照的运行时。"""

    def snapshot(self) -> str: ...


@runtime_checkable
class ModelTunable(Protocol):
    """支持会话内模型参数热替换的运行时。"""

    def apply_model_params(self, params: ModelParams) -> None: ...


@runtime_checkable
class ParamsRecordable(Protocol):
    """能报出本轮实际下发参数的运行时（只读，不等于支持热替换）。"""

    def model_params_record(self) -> dict[str, Any]: ...


@runtime_checkable
class ProfileSwitchable(Protocol):
    """支持会话内切档热替换的运行时。"""

    def apply_profile(
        self, profile: PermissionProfile, *, web_search: bool | None = None
    ) -> None: ...


@runtime_checkable
class SearchAware(Protocol):
    """知道本轮实际联网状态的运行时。"""

    @property
    def web_search(self) -> bool: ...


class EchoRuntime:
    """框架无关的占位运行时，用于网关自检与集成测试。

    真实 Agent 运行时由 composition root 注入；此类不 import agentscope。
    """

    async def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
        """占位流式实现：吐出最小事件序列，供网关与前端自检。"""
        yield {"type": "REPLY_START", "session_id": session_id}
        yield {"type": "TEXT_BLOCK_DELTA", "delta": f"[{session_id}] {user_input}"}
        yield {"type": "REPLY_END", "finished_reason": "completed"}


__all__ = [
    "AgentRuntime",
    "EchoRuntime",
    "ModelTunable",
    "ParamsRecordable",
    "PendingCalls",
    "ProfileSwitchable",
    "Resumable",
    "SearchAware",
    "Snapshotable",
]
