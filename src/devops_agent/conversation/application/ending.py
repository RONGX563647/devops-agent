from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal

from devops_agent.config import GatewayStreamPolicy


class Ending(StrEnum):
    DONE = "done"

    PARKED = "parked"

    OVER_ASK_LIMIT = "over_ask_limit"


@dataclass(frozen=True, slots=True)
class RunLimits:
    ask_limit: int = 3
    park_ttl_seconds: int = 600
    settle_rounds: int = 2
    heartbeat_seconds: float = 15.0
    on_counter_unavailable: Literal["reject", "park"] = "reject"

    @classmethod
    def from_policy(cls, policy: GatewayStreamPolicy) -> RunLimits:
        return cls(
            ask_limit=policy.ask_limit,
            park_ttl_seconds=policy.park_ttl_seconds,
            settle_rounds=policy.settle_rounds,
            heartbeat_seconds=policy.heartbeat_seconds,
            on_counter_unavailable=policy.on_counter_unavailable,
        )

    def expires_at(self, now: datetime | None = None) -> str:
        moment = now or datetime.now(UTC)
        return (moment + timedelta(seconds=self.park_ttl_seconds)).isoformat()


def decide_ending(
    *,
    pending: Sequence[Mapping[str, Any]],
    asks: int | None,
    limits: RunLimits,
) -> Ending:
    if not pending:
        return Ending.DONE
    if asks is None:
        return Ending.OVER_ASK_LIMIT if limits.on_counter_unavailable == "reject" else Ending.PARKED
    return Ending.OVER_ASK_LIMIT if asks > limits.ask_limit else Ending.PARKED
