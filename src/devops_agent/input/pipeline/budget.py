from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Final

from .denoise import _denoise, _truncate
from .model import Reference, Stage, _elapsed_ms, _stage

MAX_TOTAL_CHARS: Final = 24_000

MATERIAL_SHARE: Final = 0.65

MIN_MATERIAL_CHARS: Final = 200

Block = tuple[Reference, str]


@dataclass(frozen=True)
class BudgetPolicy:
    total_chars: int
    min_material_chars: int = MIN_MATERIAL_CHARS


def _trim_blocks(blocks: list[Block], budget: int) -> tuple[list[Block], int]:
    if not blocks:
        return [], 0
    per = max(MIN_MATERIAL_CHARS, budget // len(blocks))
    trimmed = 0
    out: list[Block] = []
    for ref, content in blocks:
        if len(content) > per:
            trimmed += 1
            content = _truncate(content, per)
        out.append((ref, content))
    return out, trimmed


def _denoise_blocks(blocks: list[Block]) -> tuple[list[Block], list[str]]:
    notes: list[str] = []
    out: list[Block] = []
    for ref, content in blocks:
        cleaned, block_notes = _denoise(content)
        notes.extend(f"{ref.value} {note}" for note in block_notes)
        out.append((ref, cleaned))
    return out, notes


def _shrink_materials(blocks: list[Block], limit: int) -> tuple[list[Block], list[str]]:
    available = sum(len(content) for _, content in blocks)
    shrunk, trimmed = _trim_blocks(blocks, min(available, int(limit * MATERIAL_SHARE)))
    return shrunk, ([f"材料裁剪 ×{trimmed}"] if trimmed else [])


def _measure(text: str, blocks: list[Block]) -> int:
    return len(text) + sum(len(content) for _, content in blocks)


def _shrink(
    text: str, blocks: list[Block], policy: BudgetPolicy
) -> tuple[str, list[Block], list[str]]:
    work, text_notes = _denoise(text)
    work_blocks, block_notes = _denoise_blocks(blocks)
    work_blocks, trim_notes = _shrink_materials(work_blocks, policy.total_chars)
    notes = [f"正文{note}" for note in text_notes] + block_notes + trim_notes
    reserved = _measure("", work_blocks)
    work = _truncate(work, max(policy.min_material_chars, policy.total_chars - reserved))
    return work, work_blocks, notes


def _budget_stage(
    *,
    start: float,
    status: str,
    summary: str,
    before: int,
    after: int,
    changed: bool,
    detail: str = "",
) -> Stage:
    return _stage(
        "budget",
        status=status,
        summary=summary,
        before=before,
        after=after,
        ms=_elapsed_ms(start),
        detail=detail,
        changed=changed,
    )


def _budget(text: str, blocks: list[Block], policy: BudgetPolicy) -> tuple[str, list[Block], Stage]:
    start = time.perf_counter()

    before = _measure(text, blocks)

    if before <= policy.total_chars:
        return (
            text,
            blocks,
            _budget_stage(
                start=start,
                status="skip",
                summary=f"{before} 字 · 未超预算（{policy.total_chars}）",
                before=before,
                after=before,
                changed=False,
            ),
        )

    work, work_blocks, notes = _shrink(text, blocks, policy)

    after = _measure(work, work_blocks)
    if after < before:
        notes.append(f"{before} → {after} 字")

    return (
        work,
        work_blocks,
        _budget_stage(
            start=start,
            status="ok",
            summary=" · ".join(notes),
            before=before,
            after=after,
            detail="\n".join(notes),
            changed=True,
        ),
    )
