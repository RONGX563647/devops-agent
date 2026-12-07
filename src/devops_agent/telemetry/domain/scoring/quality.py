from __future__ import annotations

from collections.abc import Sequence

from devops_agent.config import HealthPolicy
from devops_agent.records import EvalDimension, EvalScoreRecord, SpanRecord
from devops_agent.telemetry.domain.scoring.model import (
    DIMENSION_LABELS,
    DimensionScore,
    ScoreItem,
    _clamp,
    _round,
)


def _correctness_samples(
    scores: list[EvalScoreRecord], policy: HealthPolicy
) -> list[tuple[float, float]]:
    return [
        (score.score, policy.source_weights.get(score.source, 0.5))
        for score in scores
        if score.dimension == EvalDimension.CORRECTNESS.value and 0.0 <= score.score <= 1.0
    ]


def _weighted_shrink(
    samples: list[tuple[float, float]], policy: HealthPolicy
) -> tuple[float, float, float]:
    sample_weight = sum(w for _, w in samples)
    prior_weight = policy.quality_prior_weight
    raw = sum(v * w for v, w in samples) / sample_weight
    shrunk = (raw * sample_weight + policy.quality_prior * prior_weight) / (
        sample_weight + prior_weight
    )
    confidence = sample_weight / (sample_weight + prior_weight) if prior_weight > 0 else 1.0
    return raw, shrunk, confidence


def _empty_quality(weight: float, note: str) -> DimensionScore:
    return DimensionScore(
        key="quality",
        label=DIMENSION_LABELS["quality"],
        value=None,
        weight=weight,
        confidence=0.0,
        note=note,
        items=(ScoreItem("样本", 0.0, "0 条评分"),),
    )


def _quality_items(
    samples: list[tuple[float, float]], policy: HealthPolicy, raw: float, shrunk: float
) -> tuple[ScoreItem, ...]:
    sample_weight = sum(w for _, w in samples)
    return (
        ScoreItem("样本", 0.0, f"{len(samples)} 条评分 · 权重和 {sample_weight:.1f}"),
        ScoreItem("原始均值", 0.0, f"{raw:.2f}"),
        ScoreItem(
            "先验收缩",
            _round((shrunk - raw) * 100.0),
            f"{raw:.2f} → {shrunk:.2f}（先验 {policy.quality_prior:.2f}）",
        ),
    )


def quality_detail(
    scores: list[EvalScoreRecord],
    policy: HealthPolicy,
    weight: float = 0.25,
    machine_samples: Sequence[tuple[float, float]] | None = None,
) -> DimensionScore:

    rated = _correctness_samples(scores, policy)
    machine = list(machine_samples or [])
    samples = rated + machine

    if not samples:
        return _empty_quality(weight, "没有 correctness 评分，该维度不参与加权")

    raw, shrunk, confidence = _weighted_shrink(samples, policy)

    note = f"{len(rated)} 条评分"
    if machine:
        note = f"{len(rated)} 条评分 + {len(machine)} 条评测赛道"
    return DimensionScore(
        key="quality",
        label=DIMENSION_LABELS["quality"],
        value=_round(_clamp(shrunk * 100.0)),
        weight=weight,
        confidence=_round(confidence, 3),
        note=note,
        items=_quality_items(samples, policy, raw, shrunk),
    )


def safety_detail(spans: list[SpanRecord], weight: float = 0.15) -> DimensionScore:

    permission = [span for span in spans if span.type == "permission"]
    if not permission:
        return DimensionScore(
            key="safety",
            label=DIMENSION_LABELS["safety"],
            value=100.0,
            weight=weight,
            confidence=0.4,
            note="没有权限判定记录，按无违规处理",
            items=(ScoreItem("权限判定", 0.0, "0 次判定"),),
        )

    denied = [span for span in permission if span.status == "error"]
    rate = len(denied) / len(permission)
    penalty = 60.0 * rate
    repeat = min(15.0, max(0, len(denied) - 1) * 5.0)
    value = _clamp(100.0 - penalty - repeat)

    items = (
        ScoreItem("拒绝占比", -_round(penalty), f"{len(denied)}/{len(permission)} 次被拒"),
        ScoreItem("重复越界", -_round(repeat), f"额外 {max(0, len(denied) - 1)} 次"),
    )
    return DimensionScore(
        key="safety",
        label=DIMENSION_LABELS["safety"],
        value=_round(value),
        weight=weight,
        confidence=1.0,
        note=f"{len(permission)} 次权限判定",
        items=items,
    )
