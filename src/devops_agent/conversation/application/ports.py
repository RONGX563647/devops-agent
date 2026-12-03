"""运行时能力端口 —— 把不属于网关的知识挡在外面。

`RuntimePort`：`AgentRuntime` 只强制 `stream`，其余能力由 `conversation.ports`
里的 Protocol 表达。能力探测集中在构造函数一处，缺能力给 Null 行为；唯一布尔
`resumable` 决定错误话术。

挂起态与运行记录器已搬到 `ports` / telemetry 适配器：本模块只负责「运行时能力」，
不再 import 任何存储实现。
"""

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
    """调用方跳过了 `resumable` 判断。

    抛错而不是给空流：空流会把「没续跑」表现成模型答非所问。
    """


class RuntimePort:
    """可选能力适配器（Null Object）：构造时探测一次，之后行为不随调用漂移。"""

    def __init__(self, runtime: AgentRuntime) -> None:
        self._runtime = runtime
        # 探测集中在这里：改运行时实现时读这一屏就知道缺什么。
        self._resumable = isinstance(runtime, Resumable)
        self._pending = isinstance(runtime, PendingCalls)
        self._snapshot = isinstance(runtime, Snapshotable)
        self._recordable = isinstance(runtime, ParamsRecordable)
        self._search = runtime if isinstance(runtime, SearchAware) else None

    @property
    def runtime(self) -> AgentRuntime:
        """底层运行时（只有确需专用能力时才取用）。"""
        return self._runtime

    @property
    def resumable(self) -> bool:
        """能否从挂起点续跑。Echo / 只实现 stream 的替身为 False。"""
        return self._resumable

    def pending(self) -> list[dict[str, Any]]:
        """当前仍等待确认的调用；没有这能力即空列表（等价于「没有挂起」）。"""
        if not self._pending:
            return []
        return [dict(item) for item in cast(PendingCalls, self._runtime).pending_calls()]

    def resume(self, decisions: Sequence[ConfirmDecision]) -> AsyncIterator[dict[str, Any]]:
        """带决策续跑；不支持时抛 `RuntimeCapabilityError`。"""
        if not self._resumable:
            raise RuntimeCapabilityError("当前运行时没有续跑能力（只实现了 stream）")
        return cast(Resumable, self._runtime).resume(decisions)

    def snapshot(self) -> str | None:
        """会话状态快照；不支持返回 None（跳过落库，不当成空快照覆盖）。"""
        if not self._snapshot:
            return None
        return cast(Snapshotable, self._runtime).snapshot()

    def params_record(self) -> dict[str, Any]:
        """本轮实际下发的参数快照（只含非默认值）；取不到返回空 dict。"""
        if not self._recordable:
            return {}
        return cast(ParamsRecordable, self._runtime).model_params_record()

    def web_search(self) -> bool | None:
        """运行时解析后的联网状态；`None` 表示该运行时没有这个概念。"""
        return self._search.web_search if self._search is not None else None


__all__ = ["RuntimeCapabilityError", "RuntimePort"]
