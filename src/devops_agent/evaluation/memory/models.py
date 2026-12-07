from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

TRACKS: tuple[str, ...] = ("MT", "MS", "CP", "RT", "NB", "PR")
TIERS: tuple[str, ...] = ("must_pass", "regression", "exploratory")
DEFAULT_TIER = "must_pass"


@dataclass(frozen=True, slots=True)
class Turn:
    text: str
    remember: bool = True
    junk: bool = False
    assistant: str = ""


@dataclass(frozen=True, slots=True)
class Session:
    id: str
    turns: tuple[Turn, ...]


@dataclass(frozen=True, slots=True)
class Probe:
    after: str
    question: str
    kind: str = "recall"
    expected_contains: tuple[str, ...] = ()
    expected_absent: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Compression:
    after: str
    summary: str
    before_tokens: int
    after_tokens: int
    threshold: int
    artifacts: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MemoryCase:
    id: str
    track: str
    tier: str
    memory_required: bool
    tags: tuple[str, ...]
    sessions: tuple[Session, ...]
    probes: tuple[Probe, ...]
    privacy: tuple[str, ...] = ()
    compression: Compression | None = None

    gold: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class VariantSpec:
    name: str
    overrides: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MemoryPlan:
    name: str
    suite_dir: Path
    baseline: str
    primary: str
    variants: dict[str, VariantSpec]
    trials: int
    min_n: int
    thresholds: dict[str, float]
    require_ci: bool
    alpha: float
    cost_enforced: bool
    red_lines: tuple[str, ...]
    max_tokens: int
    max_minutes: int
