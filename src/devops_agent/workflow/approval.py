from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from devops_agent.workflow.states import ApprovalGate


@dataclass(frozen=True, slots=True)
class StageGate:
    stage: str
    gate: ApprovalGate
    ttl_seconds: int = 3600


STAGE_GATES: Final[dict[str, StageGate]] = {
    "review": StageGate(stage="review", gate=ApprovalGate.PR),
    "deploy": StageGate(stage="deploy", gate=ApprovalGate.PROD),
}


def stage_gate(stage: str) -> StageGate | None:
    return STAGE_GATES.get(stage.strip().lower())


def gate_for_stage(stage: str) -> ApprovalGate | None:
    found = stage_gate(stage)
    return found.gate if found is not None else None


def approval_deadline(requested_at: str, ttl_seconds: int) -> str:
    return (datetime.fromisoformat(requested_at) + timedelta(seconds=ttl_seconds)).isoformat()


def is_expired(expires_at: str | None, now: str) -> bool:
    return expires_at is not None and expires_at <= now


__all__ = [
    "STAGE_GATES",
    "StageGate",
    "approval_deadline",
    "gate_for_stage",
    "is_expired",
    "stage_gate",
]
