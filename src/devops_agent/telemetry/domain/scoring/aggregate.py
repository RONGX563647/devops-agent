from __future__ import annotations

from collections.abc import Sequence
from math import ceil

from devops_agent.config import HealthPolicy
from devops_agent.records import RunRecord
from devops_agent.telemetry.domain.scoring.model import (
    DIMENSION_LABELS,
    DIMENSIONS,
    HealthReport,
    _round,
)


def aggregate(sub_scores: list[float]) -> float | None:
    if not sub_scores:
        return None
    return _round(sum(sub_scores) / len(sub_scores))


def percentile(values: Sequence[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = ceil(len(ordered) * pct)
    index = max(0, min(len(ordered) - 1, rank - 1))
    return ordered[index]


def distribution(values: list[float], buckets: int = 10) -> list[dict[str, object]]:
    counts = [0] * buckets
    width = 100.0 / buckets
    for value in values:
        index = min(buckets - 1, max(0, int(value // width)))
        counts[index] += 1
    return [
        {
            "bucket": f"{int(i * width)}-{int((i + 1) * width) if i < buckets - 1 else 100}",
            "from": int(i * width),
            "count": counts[i],
        }
        for i in range(buckets)
    ]


def dimension_averages(reports: list[HealthReport]) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    for key in DIMENSIONS:
        values: list[float] = []
        for report in reports:
            value = report.dimensions[key].value
            if value is not None:
                values.append(value)
        result[key] = {
            "label": DIMENSION_LABELS[key],
            "avg": aggregate(values),
            "samples": len(values),
        }
    return result


def deficits(
    averages: dict[str, dict[str, object]], policy: HealthPolicy
) -> list[dict[str, object]]:
    weights = policy.weights.model_dump()
    rows: list[tuple[float, dict[str, object]]] = []
    for key in DIMENSIONS:
        raw = averages.get(key, {}).get("avg")
        if not isinstance(raw, (int, float)):
            continue
        avg = float(raw)
        loss = float(weights[key]) * (100.0 - avg)
        rows.append(
            (
                loss,
                {
                    "key": key,
                    "label": DIMENSION_LABELS[key],
                    "avg": _round(avg),
                    "loss": _round(loss),
                },
            )
        )
    return [row for _, row in sorted(rows, key=lambda item: item[0], reverse=True)]


def grade_counts(reports: list[HealthReport]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for report in reports:
        counts[report.grade] = counts.get(report.grade, 0) + 1
    return dict(sorted(counts.items()))


def _count_status(runs: list[RunRecord], status: str) -> int:
    return sum(1 for r in runs if r.status == status)


def _rounded_ratio(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def summarize(runs: list[RunRecord]) -> dict[str, object]:
    total = len(runs)
    succeeded = _count_status(runs, "success")
    failed = _count_status(runs, "failed")
    durations = [r.duration_ms for r in runs if r.duration_ms is not None]
    health_values = [r.health_score for r in runs if r.health_score is not None]
    input_tokens = sum(r.input_tokens for r in runs)
    output_tokens = sum(r.output_tokens for r in runs)
    return {
        "total_runs": total,
        "success_count": succeeded,
        "failed_count": failed,
        "success_rate": _rounded_ratio(succeeded, total),
        "avg_health_score": aggregate(health_values),
        "p95_duration_ms": percentile(durations, 0.95),
        "total_input_tokens": input_tokens,
        "total_output_tokens": output_tokens,
        "token_proxy": input_tokens + output_tokens,
    }
