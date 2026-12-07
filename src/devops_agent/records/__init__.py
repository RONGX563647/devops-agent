from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class EvalDimension(StrEnum):
    CORRECTNESS = "correctness"
    PERFORMANCE = "performance"
    SAFETY = "safety"

    @classmethod
    def is_valid(cls, value: str) -> bool:
        return value in cls._value2member_map_

    @classmethod
    def values(cls) -> tuple[str, ...]:
        return tuple(member.value for member in cls)


@dataclass(frozen=True, slots=True)
class RunRecord:
    id: int | None
    session_id: str
    domain: str
    status: str
    input: str
    output: str
    started_at: str
    ended_at: str | None
    duration_ms: int | None
    model: str
    total_tokens: int
    health_score: float | None

    input_tokens: int = 0
    output_tokens: int = 0

    cache_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    request_id: str = ""

    permission: str = ""

    work_ms: int = 0
    wall_ms: int = 0

    error: str = ""

    model_params: str = ""

    web_access: str = ""

    workspace_id: str = ""


@dataclass(frozen=True, slots=True)
class SpanRecord:
    id: int | None
    run_id: int
    type: str
    name: str
    start_offset_ms: int
    duration_ms: int | None
    input: str
    output: str
    tokens: int
    status: str
    error: str | None

    input_tokens: int = 0
    output_tokens: int = 0

    cache_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    seq: int = 0

    parent_id: int | None = None

    ttft_ms: int = 0


@dataclass(frozen=True, slots=True)
class InputStageRecord:
    id: int | None
    run_id: int
    seq: int
    stage: str
    label: str
    status: str
    changed: bool
    summary: str
    before: int
    after: int
    items: int
    duration_ms: int
    detail: str
    failed: int = 0


@dataclass(frozen=True, slots=True)
class EvalScoreRecord:
    id: int | None
    run_id: int
    dimension: str
    score: float
    source: str
    rater: str
    created_at: str
    comment: str


__all__ = [
    "EvalDimension",
    "EvalScoreRecord",
    "InputStageRecord",
    "RunRecord",
    "SpanRecord",
]
