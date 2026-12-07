from __future__ import annotations

from dataclasses import dataclass, field

SCORING_VERSION = "v2"


DIMENSIONS = ("execution", "efficiency", "quality", "safety")


DIMENSION_LABELS: dict[str, str] = {
    "execution": "执行健康",
    "efficiency": "效率成本",
    "quality": "效果质量",
    "safety": "安全合规",
}


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, value))


def _round(value: float, digits: int = 1) -> float:
    return round(value, digits)


@dataclass(frozen=True, slots=True)
class ScoreItem:
    label: str
    delta: float
    detail: str = ""


@dataclass(frozen=True, slots=True)
class DimensionScore:
    key: str
    label: str
    value: float | None
    weight: float
    confidence: float
    note: str
    items: tuple[ScoreItem, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class HealthReport:
    score: float
    grade: str
    coverage: float
    confidence: float
    version: str
    dimensions: dict[str, DimensionScore]

    def as_dict(self) -> dict[str, object]:
        return {
            "score": self.score,
            "grade": self.grade,
            "coverage": self.coverage,
            "confidence": self.confidence,
            "version": self.version,
            "dimensions": {
                key: {
                    "key": dim.key,
                    "label": dim.label,
                    "value": dim.value,
                    "weight": dim.weight,
                    "confidence": dim.confidence,
                    "note": dim.note,
                    "items": [
                        {"label": item.label, "delta": item.delta, "detail": item.detail}
                        for item in dim.items
                    ],
                }
                for key, dim in self.dimensions.items()
            },
        }
