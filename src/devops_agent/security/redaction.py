from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

PROFILE_INPUT: Final = "input"
PROFILE_OUTPUT: Final = "output"
PROFILE_CODE: Final = "code"


CONFIDENCE_KNOWN: Final = "known_prefix"
CONFIDENCE_ASSIGNED: Final = "assigned"
CONFIDENCE_ENTROPY: Final = "entropy"
_RANK: Final = {CONFIDENCE_KNOWN: 0, CONFIDENCE_ASSIGNED: 1, CONFIDENCE_ENTROPY: 2}


PLACEHOLDER_PATTERN: Final = re.compile(r"\{\{secret:([A-Za-z0-9_]+)\}\}")


_SLOT_START: Final = "\ue000"
_SLOT_END: Final = "\ue001"
_SLOT_RE: Final = re.compile(_SLOT_START + r"(\d+)" + _SLOT_END)


_KNOWN_PREFIXES: Final = (
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{10,}")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}")),
    ("stripe_key", re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")),
    (
        "private_key",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    ),
)


_ASSIGNED_RE: Final = re.compile(
    r"(?i)\b((?:[a-z0-9]+[_-])*(?:api[_-]?key|access[_-]?key|secret|token|password|passwd))"
    r"([ \t]{0,4}[:=][ \t]{0,4}[\"']?)"
    r"([A-Za-z0-9_\-.+/=]{8,})"
)

_BEARER_RE: Final = re.compile(r"(?i)\b(Bearer)([ \t]+)([A-Za-z0-9._\-]{10,})")


_ENTROPY_CANDIDATE_RE: Final = re.compile(r"[A-Za-z0-9_\-+/=.]{20,}")


_HINT_POSITION_RE: Final = re.compile(
    r"(?i)(?<![A-Za-z0-9_])"
    r"(?:api[_-]?key|access[_-]?key|secret|token|password|passwd)"
    r"(?![A-Za-z0-9_])[ \t]{0,4}[:=]"
    r"|\bBearer[ \t]"
)

_ENTROPY_MIN: Final = 3.5

_ENTROPY_STRICT: Final = 3.8
_VALUE_MIN: Final = 8
_VALUE_MAX: Final = 2048


_IDENTIFIER_RE: Final = re.compile(r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*\Z")

_WORD_RE: Final = re.compile(r"[a-z][a-z0-9]*\Z")
_KEYWORDS: Final = frozenset(
    {
        "continue",
        "break",
        "return",
        "pass",
        "class",
        "import",
        "from",
        "else",
        "elif",
        "raise",
        "yield",
        "async",
        "await",
        "lambda",
        "global",
        "assert",
        "while",
        "with",
        "try",
        "finally",
        "except",
    }
)


@dataclass(frozen=True, slots=True)
class Candidate:
    base: str
    value: str
    start: int
    end: int
    confidence: str


@dataclass(slots=True)
class Applied:
    base: str
    name: str
    value: str
    confidence: str
    count: int = 0


NameFor = Callable[[str, str], str]
Sink = Callable[[str, str], None]


def shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for char in value:
        counts[char] = counts.get(char, 0) + 1
    total = len(value)
    return -sum((n / total) * math.log2(n / total) for n in counts.values())


def shape_ok(value: str, confidence: str) -> bool:
    if not _VALUE_MIN <= len(value) <= _VALUE_MAX:
        return False
    if confidence == CONFIDENCE_KNOWN:
        return True
    return _looks_random(value)


def _is_identifier(value: str) -> bool:
    if not _IDENTIFIER_RE.match(value):
        return False
    for segment in value.split("."):
        if "_" in segment:
            if not all(_WORD_RE.match(word) for word in segment.split("_")):
                return False
        elif any(char.isdigit() for char in segment):
            return False
    return True


def _looks_random(value: str) -> bool:
    if _is_identifier(value):
        return False
    has_digit = any(char.isdigit() for char in value)
    if value.lower() in _KEYWORDS or not any(char.isalpha() for char in value):
        return False

    if has_digit:
        return True

    return _mixed_case_entropy(value)


def _mixed_case_entropy(value: str) -> bool:
    if len(value) < 20:
        return False
    has_lower = any(char.islower() for char in value)
    has_upper = any(char.isupper() for char in value)
    return has_lower and has_upper and shannon_entropy(value) >= _ENTROPY_STRICT


def _bearer_shape_ok(value: str) -> bool:
    if not _VALUE_MIN <= len(value) <= _VALUE_MAX:
        return False
    if _looks_random(value):
        return True
    return any(sep in value for sep in "-_.") and any(char.isalpha() for char in value)


def _base_of(key: str) -> str:
    return key.lower().replace("-", "_")


def _protect_placeholders(text: str) -> tuple[str, list[str]]:
    slots: list[str] = []

    def _take(match: re.Match[str]) -> str:
        slots.append(match.group(0))
        return f"{_SLOT_START}{len(slots) - 1}{_SLOT_END}"

    return PLACEHOLDER_PATTERN.sub(_take, text), slots


def _restore_placeholders(text: str, slots: list[str]) -> str:
    if not slots:
        return text
    return _SLOT_RE.sub(lambda match: slots[int(match.group(1))], text)


def _entropy_candidates(text: str) -> list[Candidate]:
    found: list[Candidate] = []
    for match in _ENTROPY_CANDIDATE_RE.finditer(text):
        value = match.group(0)
        if not shape_ok(value, CONFIDENCE_ENTROPY):
            continue
        if shannon_entropy(value) < _ENTROPY_MIN:
            continue
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        line = text[line_start : line_end if line_end >= 0 else len(text)]
        if not _HINT_POSITION_RE.search(line):
            continue
        found.append(Candidate("entropy", value, match.start(), match.end(), CONFIDENCE_ENTROPY))
    return found


def _prune(candidates: list[Candidate]) -> list[Candidate]:
    kept: list[Candidate] = []
    for item in sorted(candidates, key=lambda cand: (_RANK[cand.confidence], cand.start)):
        if any(not (item.end <= other.start or item.start >= other.end) for other in kept):
            continue
        kept.append(item)
    return sorted(kept, key=lambda cand: cand.start)


def find_candidates(text: str, *, profile: str = PROFILE_OUTPUT) -> list[Candidate]:
    found: list[Candidate] = []
    for name, pattern in _KNOWN_PREFIXES:
        for match in pattern.finditer(text):
            found.append(
                Candidate(name, match.group(0), match.start(), match.end(), CONFIDENCE_KNOWN)
            )
    for match in _ASSIGNED_RE.finditer(text):
        value = match.group(3)
        if shape_ok(value, CONFIDENCE_ASSIGNED):
            found.append(
                Candidate(
                    _base_of(match.group(1)),
                    value,
                    match.start(3),
                    match.end(3),
                    CONFIDENCE_ASSIGNED,
                )
            )
    for match in _BEARER_RE.finditer(text):
        value = match.group(3)
        if _bearer_shape_ok(value):
            found.append(
                Candidate("bearer", value, match.start(3), match.end(3), CONFIDENCE_ASSIGNED)
            )
    if profile != PROFILE_CODE:
        found.extend(_entropy_candidates(text))
    return _prune(found)


def redact(
    text: str,
    *,
    profile: str = PROFILE_OUTPUT,
    name_for: NameFor,
    sink: Sink | None = None,
) -> tuple[str, list[Applied]]:
    protected, slots = _protect_placeholders(text)
    applied: dict[tuple[str, str], Applied] = {}
    out = protected
    candidates = sorted(
        find_candidates(protected, profile=profile), key=lambda c: c.start, reverse=True
    )
    for cand in candidates:
        key = (cand.base, cand.value)
        item = applied.get(key)
        if item is None:
            name = name_for(cand.base, cand.value)
            if sink is not None:
                sink(name, cand.value)
            item = Applied(cand.base, name, cand.value, cand.confidence)
            applied[key] = item
        out = f"{out[: cand.start]}{{{{secret:{item.name}}}}}{out[cand.end :]}"
        item.count += 1
    return _restore_placeholders(out, slots), list(applied.values())


def identifiers_free(text: str, *, profile: str = PROFILE_CODE) -> bool:
    return not find_candidates(text, profile=profile)


__all__ = [
    "Applied",
    "CONFIDENCE_ASSIGNED",
    "CONFIDENCE_ENTROPY",
    "CONFIDENCE_KNOWN",
    "Candidate",
    "PLACEHOLDER_PATTERN",
    "PROFILE_CODE",
    "PROFILE_INPUT",
    "PROFILE_OUTPUT",
    "find_candidates",
    "identifiers_free",
    "redact",
    "shape_ok",
    "shannon_entropy",
]
