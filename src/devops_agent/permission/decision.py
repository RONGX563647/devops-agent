"""统一的权限决策值对象 —— 声明式引擎与命令式守卫共用一种结果。

为什么需要统一：权限有两条独立防线（`permission/compile` 的声明式规则与
`tooling/guard` 的路径守卫）。两层各自返回不同结构时，排障只能分别翻两份日志，
答不出「这次拦截是哪一层、命中哪条规则」。`Decision` 把二者收敛成同一形状，
`DecisionBuffer` 负责把非放行决策排进流式事件。

本模块是纯数据 + 纯函数：不 import agentscope、不做 IO，可在无框架环境单测。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

ALLOW: Final = "allow"
ASK: Final = "ask"
DENY: Final = "deny"

# 决策来源：声明式引擎、工具路径守卫、档位默认。
LAYER_ENGINE: Final = "engine"
LAYER_GUARD: Final = "guard"
LAYER_PROFILE: Final = "profile"


@dataclass(frozen=True, slots=True)
class Decision:
    """一次权限判定：行为 + 来源层 + 可读原因（+ 命中规则）。"""

    behavior: str
    layer: str
    tool: str = ""
    reason: str = ""
    rule: str | None = None

    @property
    def denied(self) -> bool:
        return self.behavior == DENY

    @property
    def needs_confirm(self) -> bool:
        return self.behavior == ASK

    def as_event(
        self,
        *,
        session_id: str = "",
        reply_id: str = "",
        created_at: str = "",
    ) -> dict[str, Any]:
        """转成符合 `contract.events` 基础字段的事件帧。"""
        return {
            "type": "PERMISSION_DECISION",
            "created_at": created_at,
            "session_id": session_id,
            "reply_id": reply_id,
            "behavior": self.behavior,
            "layer": self.layer,
            "tool": self.tool,
            "reason": self.reason,
            "rule": self.rule or "",
        }


class DecisionBuffer:
    """进程内决策队列：守卫写入，运行时在每个框架事件后 drain 进流。

    只缓存**非放行**决策：放行是常态，逐条发事件会把日志与前端都淹掉。
    """

    def __init__(self, session_id: str = "") -> None:
        self._session_id = session_id
        self._items: list[Decision] = []

    def record(self, decision: Decision) -> None:
        if decision.behavior != ALLOW:
            self._items.append(decision)

    def drain(self) -> list[dict[str, Any]]:
        if not self._items:
            return []
        created_at = datetime.now(UTC).isoformat()
        events = [
            decision.as_event(
                session_id=self._session_id,
                created_at=created_at,
            )
            for decision in self._items
        ]
        self._items.clear()
        return events


__all__ = [
    "ALLOW",
    "ASK",
    "DENY",
    "LAYER_ENGINE",
    "LAYER_GUARD",
    "LAYER_PROFILE",
    "Decision",
    "DecisionBuffer",
]
