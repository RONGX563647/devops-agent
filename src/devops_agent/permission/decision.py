from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

ALLOW: Final = "allow"
ASK: Final = "ask"
DENY: Final = "deny"


LAYER_ENGINE: Final = "engine"
LAYER_GUARD: Final = "guard"
LAYER_PROFILE: Final = "profile"


@dataclass(frozen=True, slots=True)
class Decision:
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
