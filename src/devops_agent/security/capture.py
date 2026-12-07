from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass

from devops_agent.security import redaction as rules

_FP_LEN = 8


@dataclass(frozen=True, slots=True)
class Captured:
    name: str
    value: str
    base: str
    confidence: str = rules.CONFIDENCE_ASSIGNED


def shannon_entropy(value: str) -> float:
    return rules.shannon_entropy(value)


def _name_for(base: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:_FP_LEN]
    return f"out_{base}_{digest}"


def find_secrets(
    text: str,
    *,
    existing: Callable[[str], str | None] | None = None,
    profile: str = rules.PROFILE_OUTPUT,
) -> list[Captured]:
    found: list[Captured] = []
    seen: set[str] = set()
    for candidate in rules.find_candidates(text, profile=profile):
        if candidate.value in seen:
            continue
        seen.add(candidate.value)
        known = existing(candidate.value) if existing is not None else None
        found.append(
            Captured(
                name=known or _name_for(candidate.base, candidate.value),
                value=candidate.value,
                base=candidate.base,
                confidence=candidate.confidence,
            )
        )
    return found


def capture_output(
    text: str,
    *,
    register: Callable[[Captured], str],
    profile: str = rules.PROFILE_OUTPUT,
) -> tuple[str, list[Captured]]:
    names: dict[str, str] = {}

    def _register_once(base: str, value: str) -> str:
        if value not in names:
            names[value] = register(Captured(_name_for(base, value), value, base))
        return names[value]

    out, applied = rules.redact(text, profile=profile, name_for=_register_once)
    captured = [
        Captured(name=item.name, value=item.value, base=item.base, confidence=item.confidence)
        for item in applied
    ]
    return out, captured
