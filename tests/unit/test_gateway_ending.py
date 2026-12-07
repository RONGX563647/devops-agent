from __future__ import annotations

from datetime import UTC, datetime

import pytest

from devops_agent.config import GatewayStreamPolicy
from devops_agent.conversation.application.orchestrate import Ending, RunLimits, decide_ending

_PENDING = [{"tool_call_id": "c1", "name": "Bash", "input": "rm -rf dist", "risk": "danger"}]


@pytest.mark.parametrize(
    ("pending", "asks", "expected"),
    [
        ([], None, Ending.DONE),
        ([], 9, Ending.DONE),
        (_PENDING, 1, Ending.PARKED),
        (_PENDING, 3, Ending.PARKED),
        (_PENDING, 4, Ending.OVER_ASK_LIMIT),
    ],
)
def test_decide_ending_table(
    pending: list[dict[str, str]], asks: int | None, expected: Ending
) -> None:
    limits = RunLimits(ask_limit=3)
    assert decide_ending(pending=pending, asks=asks, limits=limits) is expected


@pytest.mark.parametrize(
    ("policy", "expected"),
    [
        ("reject", Ending.OVER_ASK_LIMIT),
        ("park", Ending.PARKED),
    ],
)
def test_counter_unavailable_is_explicit_policy(policy: str, expected: Ending) -> None:
    limits = RunLimits(on_counter_unavailable=policy)  # type: ignore[arg-type]
    assert decide_ending(pending=_PENDING, asks=None, limits=limits) is expected


def test_run_limits_follow_deployment_policy() -> None:
    policy = GatewayStreamPolicy(
        ask_limit=1,
        park_ttl_seconds=90,
        settle_rounds=0,
        heartbeat_seconds=2.5,
        on_counter_unavailable="park",
    )
    limits = RunLimits.from_policy(policy)
    assert limits == RunLimits(
        ask_limit=1,
        park_ttl_seconds=90,
        settle_rounds=0,
        heartbeat_seconds=2.5,
        on_counter_unavailable="park",
    )


def test_expires_at_uses_injected_clock() -> None:
    moment = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    assert RunLimits(park_ttl_seconds=60).expires_at(moment) == "2026-01-01T00:01:00+00:00"
