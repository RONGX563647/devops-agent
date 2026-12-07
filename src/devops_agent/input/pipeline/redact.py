from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from typing import Final

from devops_agent.security import redaction as rules

from .model import Reference, Stage, _elapsed_ms, _stage

_PLACEHOLDER_RE: Final = rules.PLACEHOLDER_PATTERN


SecretSink = Callable[[str, str], None]


class _SecretNamer:
    def __init__(self) -> None:
        self._named: dict[tuple[str, str], str] = {}
        self._taken: set[str] = set()

    def name_for(self, base: str, value: str) -> str:
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
        existing = self._named.get((base, digest))
        if existing is not None:
            return existing
        name = base
        index = 2
        while name in self._taken:
            name = f"{base}_{index}"
            index += 1
        self._named[(base, digest)] = name
        self._taken.add(name)
        return name


_HINT_KEEP_CHARS = 4
_HINT_MIN_LEN = 12


def _fingerprint(secret: str) -> str:
    if len(secret) <= _HINT_MIN_LEN:
        return f"（{len(secret)} 位）"
    return f"{secret[:_HINT_KEEP_CHARS]}…（{len(secret)} 位）"


def _redact_text(text: str, namer: _SecretNamer, sink: SecretSink | None) -> tuple[str, list[str]]:

    def _name_for(base: str, value: str) -> str:
        name = namer.name_for(base, value)
        if sink is not None:
            sink(name, value)
        return name

    clean, applied = rules.redact(text, profile=rules.PROFILE_INPUT, name_for=_name_for)
    notes = [
        f"{item.name} · {_fingerprint(item.value)} → {{{{secret:{item.name}}}}}" for item in applied
    ]
    return clean, notes


def redact_preview(text: str) -> str:
    clean, _ = _redact_text(text, _SecretNamer(), None)
    return clean


def _redact(
    text: str,
    blocks: list[tuple[Reference, str]],
    namer: _SecretNamer,
    sink: SecretSink | None,
) -> tuple[str, list[tuple[Reference, str]], Stage]:
    start = time.perf_counter()
    before = len(text)
    clean, notes = _redact_text(text, namer, sink)
    clean_blocks: list[tuple[Reference, str]] = []
    for ref, content in blocks:
        clean_content, block_notes = _redact_text(content, namer, sink)
        notes.extend(f"{ref.value}: {note}" for note in block_notes)
        clean_blocks.append((ref, clean_content))
    changed = bool(notes)
    return (
        clean,
        clean_blocks,
        _stage(
            "redact",
            status="ok" if changed else "skip",
            summary=f"{len(notes)} 处凭据已加密入库并替换为占位符" if notes else "未发现凭据",
            before=before,
            after=len(clean),
            items=len(notes),
            ms=_elapsed_ms(start),
            detail="\n".join(notes),
            changed=changed,
        ),
    )
