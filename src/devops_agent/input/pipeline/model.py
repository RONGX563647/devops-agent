from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Final

CHARS_PER_TOKEN: Final = 4

STAGE_LABELS: Final[dict[str, str]] = {
    "normalize": "归一化",
    "detect": "引用探测",
    "expand": "引用展开",
    "attach": "附件读取",
    "redact": "密钥脱敏",
    "budget": "预算裁剪",
    "compose": "组装",
}

KIND_LABELS: Final[dict[str, str]] = {
    "url": "URL",
    "path": "本地路径",
    "git": "git 引用",
    "file": "附件",
}


@dataclass(frozen=True, slots=True)
class Stage:
    stage: str
    label: str
    status: str
    summary: str
    before: int
    after: int
    items: int
    ms: int
    detail: str
    changed: bool
    failed: int = 0


@dataclass(frozen=True, slots=True)
class Reference:
    kind: str
    value: str


@dataclass(frozen=True, slots=True)
class PreparedInput:
    original: str
    text: str
    stages: tuple[Stage, ...]
    references: tuple[Reference, ...]
    redactions: int

    fallback: str = ""

    @property
    def degraded(self) -> int:
        return sum(1 for stage in self.stages if stage.status == "error" or stage.failed)

    @property
    def effective(self) -> tuple[Stage, ...]:
        return tuple(stage for stage in self.stages if stage.changed or stage.status == "error")


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)


def _elapsed_ms(start: float) -> int:
    return max(0, int((time.perf_counter() - start) * 1000))


def _stage(
    name: str,
    *,
    status: str,
    summary: str,
    before: int,
    after: int,
    changed: bool,
    items: int = 0,
    ms: int = 0,
    detail: str = "",
    failed: int = 0,
) -> Stage:
    return Stage(
        stage=name,
        label=STAGE_LABELS[name],
        status=status,
        summary=summary,
        before=before,
        after=after,
        items=items,
        ms=ms,
        detail=detail,
        changed=changed,
        failed=failed,
    )
