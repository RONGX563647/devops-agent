from __future__ import annotations

from collections.abc import Sequence

from devops_agent.config import HealthPolicy
from devops_agent.records import EvalScoreRecord, RunRecord, SpanRecord
from devops_agent.telemetry.domain.scoring.components import (
    _latency_component,
    efficiency_detail,
    execution_detail,
)
from devops_agent.telemetry.domain.scoring.model import (
    DIMENSIONS,
    SCORING_VERSION,
    DimensionScore,
    HealthReport,
    _clamp,
    _round,
)
from devops_agent.telemetry.domain.scoring.quality import quality_detail, safety_detail


def grade_for(score: float, policy: HealthPolicy) -> str:
    for grade, floor in sorted(policy.grades.items(), key=lambda item: -item[1]):
        if score >= floor:
            return grade
    return "F"


def _score_dimensions(
    run: RunRecord,
    spans: list[SpanRecord],
    scores: list[EvalScoreRecord],
    policy: HealthPolicy,
    machine_samples: Sequence[tuple[float, float]] | None = None,
) -> dict[str, DimensionScore]:
    weights = policy.weights.model_dump()
    return {
        "execution": execution_detail(run, spans, weights["execution"]),
        "efficiency": efficiency_detail(run, spans, policy, weights["efficiency"]),
        "quality": quality_detail(
            scores, policy, weights["quality"], machine_samples=machine_samples
        ),
        "safety": safety_detail(spans, weights["safety"]),
    }


def _usable(dimensions: dict[str, DimensionScore]) -> list[DimensionScore]:
    return [dim for dim in dimensions.values() if dim.value is not None and dim.weight > 0]


def _configured_weight(policy: HealthPolicy) -> float:
    weights = policy.weights.model_dump()
    return sum(float(weights[key]) for key in DIMENSIONS if weights[key] > 0)


def _value_of(dim: DimensionScore) -> float:
    return float(dim.value or 0.0)


def _combine(
    dimensions: dict[str, DimensionScore], policy: HealthPolicy
) -> tuple[float, float, float]:
    usable = _usable(dimensions)
    total_weight = sum(dim.weight for dim in usable)
    if not usable or total_weight <= 0:
        return 0.0, 0.0, 0.0
    all_weight = _configured_weight(policy)
    score = sum(dim.weight * _value_of(dim) for dim in usable) / total_weight
    confidence = sum(dim.weight * dim.confidence for dim in usable) / total_weight
    coverage = total_weight / all_weight if all_weight else 0.0
    return _round(_clamp(score)), _round(coverage, 3), _round(confidence, 3)


def report_run(
    run: RunRecord,
    spans: list[SpanRecord],
    scores: list[EvalScoreRecord],
    policy: HealthPolicy,
    machine_samples: Sequence[tuple[float, float]] | None = None,
) -> HealthReport:
    dimensions = _score_dimensions(run, spans, scores, policy, machine_samples)
    score, coverage, confidence = _combine(dimensions, policy)
    return HealthReport(
        score=score,
        grade=grade_for(score, policy),
        coverage=coverage,
        confidence=confidence,
        version=SCORING_VERSION,
        dimensions=dimensions,
    )


def execution_score(run: RunRecord, spans: list[SpanRecord]) -> float:
    return execution_detail(run, spans).value or 0.0


def efficiency_score(run: RunRecord, baseline_ms: int) -> float:
    policy = HealthPolicy(latency_baseline_ms=baseline_ms, per_step_baseline_ms=0)
    value, _, _, _ = _latency_component(run, 1, policy)
    return 0.0 if value is None else value


def quality_score(scores: list[EvalScoreRecord]) -> float | None:
    return quality_detail(scores, HealthPolicy()).value


def safety_score(spans: list[SpanRecord]) -> float:
    return safety_detail(spans).value or 0.0


def score_run(
    run: RunRecord,
    spans: list[SpanRecord],
    scores: list[EvalScoreRecord],
    policy: HealthPolicy,
    machine_samples: Sequence[tuple[float, float]] | None = None,
) -> float:
    return report_run(run, spans, scores, policy, machine_samples).score
