from __future__ import annotations

import re
import time
from collections.abc import Sequence
from pathlib import Path

from devops_agent.config import env_str
from devops_agent.input.attachments import Attachment

from .budget import BudgetPolicy, _budget
from .detect import _detect
from .fetch import _attach, _expand, _remote_fetch_enabled
from .model import PreparedInput, Stage, _elapsed_ms, _stage
from .redact import SecretSink, _redact, _redact_text, _SecretNamer
from .render import _compose


def _strip_bom(text: str) -> tuple[str, str]:
    return (text[1:], "去除 BOM") if text.startswith("\ufeff") else (text, "")


def _normalize_newlines(text: str) -> tuple[str, str]:
    if "\r" not in text:
        return text, ""
    return text.replace("\r\n", "\n").replace("\r", "\n"), "CRLF → LF"


def _normalize_spaces(text: str) -> tuple[str, str]:
    if "\u3000" not in text:
        return text, ""
    return text.replace("\u3000", " "), "全角空格归一"


def _strip_trailing(text: str) -> tuple[str, str]:
    stripped = "\n".join(line.rstrip() for line in text.split("\n"))
    return (stripped, "行尾空白") if stripped != text else (text, "")


def _squeeze_blank_lines(text: str) -> tuple[str, str]:
    squeezed = re.sub(r"\n{3,}", "\n\n", text)
    return (squeezed, "连续空行压缩") if squeezed != text else (text, "")


def _normalize(text: str) -> tuple[str, Stage]:
    start = time.perf_counter()
    out = text
    notes: list[str] = []
    for transform in (
        _strip_bom,
        _normalize_newlines,
        _normalize_spaces,
        _strip_trailing,
        _squeeze_blank_lines,
    ):
        out, note = transform(out)
        if note:
            notes.append(note)
    out = out.strip()
    changed = out != text
    return out, _stage(
        "normalize",
        status="ok" if changed else "skip",
        summary=" · ".join(notes) if notes else "无需归一化",
        before=len(text),
        after=len(out),
        ms=_elapsed_ms(start),
        changed=changed,
    )


def _build_policy() -> BudgetPolicy:
    from devops_agent.input import pipeline as _pipeline

    return BudgetPolicy(total_chars=_pipeline.MAX_TOTAL_CHARS)


def default_workspace_root() -> Path | None:
    override = env_str("DEVOPS_AGENT_WORKSPACE", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.cwd()


def prepare(
    user_input: str,
    *,
    workspace_root: Path | None = None,
    remote_fetch: bool | None = None,
    attachments: Sequence[Attachment] = (),
    on_secret: SecretSink | None = None,
) -> PreparedInput:
    root = workspace_root if workspace_root is not None else default_workspace_root()
    namer = _SecretNamer()

    text, normalize_stage = _normalize(user_input)
    refs, detect_stage = _detect(text, root)
    blocks, ref_misses, thin_refs, expand_stage = _expand(
        refs, root, _remote_fetch_enabled(remote_fetch)
    )
    attached, attach_misses, attach_stage = _attach(attachments)
    text, all_blocks, redact_stage = _redact(text, blocks + attached, namer, on_secret)

    misses = [_redact_text(miss, namer, None)[0] for miss in (*ref_misses, *attach_misses)]
    thin = tuple(_redact_text(value, namer, None)[0] for value in thin_refs)
    text, all_blocks, budget_stage = _budget(text, all_blocks, _build_policy())
    text, compose_stage = _compose(text, all_blocks, misses, thin)
    fallback = _fallback_summary(thin, ref_misses, attach_misses)

    return PreparedInput(
        original=user_input,
        text=text,
        stages=(
            normalize_stage,
            detect_stage,
            expand_stage,
            attach_stage,
            redact_stage,
            budget_stage,
            compose_stage,
        ),
        references=tuple(refs),
        redactions=redact_stage.items,
        fallback=fallback,
    )


def _fallback_summary(
    thin: Sequence[str], ref_misses: Sequence[str], attach_misses: Sequence[str]
) -> str:
    parts: list[str] = []
    if thin:
        parts.append(f"{len(thin)} 条引用内容不足")

    not_found = max(0, len(ref_misses) - len(thin))
    if not_found:
        parts.append(f"{not_found} 条引用未取到")
    if attach_misses:
        parts.append(f"{len(attach_misses)} 份附件未取到")
    return "，".join(parts)
