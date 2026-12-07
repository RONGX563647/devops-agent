from __future__ import annotations

import time
import urllib.error
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

from devops_agent.config import InputPolicy, env_str, load_input
from devops_agent.input.attachments import Attachment

from .egress import fetch_text as _fetch_text
from .egress import reason_of

__all__ = ["_fetch_text", "_html_to_text"]
from .model import Reference, Stage, _elapsed_ms, _stage
from .sanitize import Material, capabilities, screen, to_text

MAX_FILE_BYTES: Final = 256 * 1024
FETCH_TIMEOUT_SECONDS: Final = 5.0
FETCH_MAX_BYTES: Final = 512 * 1024


REMOTE_FETCH_OFF: Final = "远程抓取未开启"

REASON_LIMIT: Final = 120

_TEXTUAL_PREFIXES: Final = ("text/", "application/json", "application/xml", "application/xhtml+xml")
_TEXTUAL_HINTS: Final = ("javascript", "x-www-form-urlencoded")


class Outcome(StrEnum):
    OK = "ok"
    THIN = "thin"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Resolution:
    outcome: Outcome
    content: str = ""
    problem: str = ""

    chars: int = 0
    suspects: int = 0


def _remote_fetch_enabled(flag: bool | None) -> bool:
    if flag is not None:
        return flag
    return env_str("DEVOPS_AGENT_ALLOW_REMOTE_FETCH", "").strip() in {"1", "true", "yes"}


def _clip(text: str, limit: int = REASON_LIMIT) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _html_to_text(html: str) -> str:
    return to_text(html)


def _read_local_file(token: str, root: Path | None) -> tuple[str, str]:
    if root is None:
        return "", "未配置工作区根目录，跳过本地文件"
    base = root.resolve()
    candidate = (base / token).resolve() if not Path(token).is_absolute() else Path(token).resolve()
    if not candidate.is_relative_to(base):
        return "", "路径越界，已拒绝读取"
    if not candidate.is_file():
        return "", "文件不存在"
    data = candidate.read_bytes()[: load_input().max_file_bytes]
    if b"\x00" in data[:1024]:
        return "", "二进制文件，跳过"
    return data.decode("utf-8", errors="replace"), ""


def _material_of(raw: str, *, is_html: bool, url: str = "") -> Material:
    policy = load_input()
    return screen(
        raw,
        is_html=is_html,
        limit=policy.per_url_chars,
        head_ratio=policy.head_ratio,
        scan=policy.injection_scan,
        url=url,
    )


def _resolve_ref(ref: Reference, root: Path | None, remote_fetch: bool) -> Resolution:
    policy = load_input()
    if ref.kind == "path":
        content, problem = _read_local_file(ref.value, root)
        if problem:
            return Resolution(Outcome.FAILED, problem=problem)
        material = _material_of(content, is_html=False)

        return Resolution(Outcome.OK, content=material.text, chars=len(material.text))
    if ref.kind != "url":
        content = f"（git 引用，未克隆）{ref.value}"
        return Resolution(Outcome.OK, content=content, chars=len(content))
    if not remote_fetch:
        return Resolution(Outcome.SKIPPED, problem=REMOTE_FETCH_OFF)
    raw, problem = _fetch_quietly(ref.value)
    if problem:
        return Resolution(Outcome.FAILED, problem=problem)
    return _judge(_material_of(raw, is_html=True, url=ref.value), policy)


def _judge(material: Material, policy: InputPolicy) -> Resolution:
    if len(material.text) < policy.min_chars:
        return Resolution(
            Outcome.THIN,
            content=material.text,
            problem=f"内容不足：{len(material.text)} 字（低于 {policy.min_chars}）",
            chars=len(material.text),
            suspects=material.suspects,
        )
    return Resolution(
        Outcome.OK,
        content=material.text,
        chars=len(material.text),
        suspects=material.suspects,
    )


def _fetch_quietly(url: str) -> tuple[str, str]:

    from devops_agent.input import pipeline as _pipeline

    policy = load_input()
    start = time.perf_counter()
    try:
        content = _pipeline._fetch_text(url)
    except urllib.error.HTTPError as exc:
        return "", _clip(f"抓取失败：HTTP {exc.code} {exc.reason}")
    except urllib.error.URLError as exc:
        return "", _clip(f"抓取失败：URLError（{reason_of(exc.reason)}）")
    except TimeoutError:
        return "", f"抓取失败：TimeoutError（超过 {policy.fetch_timeout_seconds}s）"
    except ValueError as exc:
        return "", _clip(f"抓取失败：{exc}")
    except Exception as exc:
        return "", _clip(f"抓取失败：{type(exc).__name__}: {exc}")
    took_ms = _elapsed_ms(start)
    if not content.strip():
        return "", f"抓取成功但正文为空（{took_ms}ms）"
    return content, ""


def _join_counts(ok: int, thin: int, failed: int, skipped: int) -> str:
    pairs = ((ok, "条成功"), (thin, "条内容不足"), (failed, "条降级"), (skipped, "条跳过"))
    return " · ".join(f"{count} {label}" for count, label in pairs if count)


def _thin_summary(thin: int, failed: int, skipped: int, min_chars: int) -> str:
    parts = [f"{thin} 条引用内容不足（低于 {min_chars} 字）"] if thin else []
    if failed:
        parts.append(f"{failed} 条降级")
    if skipped:
        parts.append(f"{skipped} 条跳过")
    return " · ".join(parts) or "无可展开的引用"


def _expand_summary(
    total: int,
    ok: int,
    thin: int,
    failed: int,
    skipped: int,
    *,
    min_chars: int,
    skip_reason: str = "",
) -> tuple[str, str]:
    if total == 0:
        return "skip", "无引用可展开"
    if failed == total:
        return "error", f"{failed} 条引用全部未取到"
    if skipped == total:
        reason = "未开启远程抓取" if skip_reason in ("", REMOTE_FETCH_OFF) else skip_reason
        return "skip", f"{reason}，跳过 {skipped} 条 URL"
    if ok == 0:
        return "skip", _thin_summary(thin, failed, skipped, min_chars)
    return "ok", _join_counts(ok, thin, failed, skipped)


def _attach_summary(total: int, ok: int, failed: int) -> tuple[str, str]:
    if total == 0:
        return "skip", "未附加文件"
    if failed == total:
        return "error", f"{failed} 份附件全部未取到"
    if failed:
        return "ok", f"{ok} 份附件已读取 · {failed} 份降级"
    return "ok", f"{ok} 份附件已读取"


@dataclass
class _Tally:
    ok: int = 0
    thin: int = 0
    failed: int = 0
    skipped: int = 0
    chars: int = 0
    suspects: int = 0
    skip_reason: str = ""


def _budget_skip(policy: InputPolicy, used_ms: int, total_chars: int, ok: int) -> str:
    if used_ms >= policy.total_ms:
        return "预算用尽（时间）"
    if total_chars >= policy.total_chars:
        return "预算用尽（字符）"
    if total_chars >= policy.min_total_chars and ok:
        return "已够用"
    return ""


def _absorb(
    ref: Reference,
    resolution: Resolution,
    tally: _Tally,
    blocks: list[tuple[Reference, str]],
    notes: list[str],
    misses: list[str],
    thin_refs: list[str],
) -> None:
    tally.suspects += resolution.suspects
    if resolution.outcome is Outcome.SKIPPED:
        tally.skipped += 1
        tally.skip_reason = tally.skip_reason or str(resolution.problem)
        notes.append(f"{ref.value} → {resolution.problem}")
        return
    if resolution.outcome is Outcome.FAILED:
        tally.failed += 1
        notes.append(f"{ref.value} → {resolution.problem}")
        misses.append(f"{ref.value} → {resolution.problem}")
        return
    blocks.append((ref, resolution.content))
    tally.chars += resolution.chars
    suspect_note = f"，注入标记 {resolution.suspects}" if resolution.suspects else ""
    if resolution.outcome is Outcome.THIN:
        tally.thin += 1
        thin_refs.append(ref.value)
        notes.append(f"{ref.value} → {resolution.chars} 字{suspect_note}（内容不足）")
        misses.append(f"{ref.value} → {resolution.problem}")
        return
    tally.ok += 1
    notes.append(f"{ref.value} → {resolution.chars} 字{suspect_note}")


def _expand_one(
    ref: Reference,
    root: Path | None,
    remote_fetch: bool,
    policy: Any,
    start: float,
    tally: Any,
    blocks: list[tuple[Reference, str]],
    notes: list[str],
    misses: list[str],
    thin_refs: list[str],
) -> None:
    skip = _budget_skip(policy, _elapsed_ms(start), tally.chars, tally.ok)
    if skip:
        tally.skipped += 1
        tally.skip_reason = tally.skip_reason or skip
        suffix = f"（累计 {tally.chars} 字）" if skip == "已够用" else ""
        notes.append(f"{ref.value} → {skip}{suffix}")
        return
    _absorb(ref, _resolve_ref(ref, root, remote_fetch), tally, blocks, notes, misses, thin_refs)


def _expand(
    refs: list[Reference], root: Path | None, remote_fetch: bool
) -> tuple[list[tuple[Reference, str]], list[str], list[str], Stage]:
    start = time.perf_counter()
    policy = load_input()
    blocks: list[tuple[Reference, str]] = []
    notes: list[str] = []
    misses: list[str] = []
    thin_refs: list[str] = []
    tally = _Tally()

    for ref in refs:
        _expand_one(ref, root, remote_fetch, policy, start, tally, blocks, notes, misses, thin_refs)

    status, summary = _expand_summary(
        len(refs),
        tally.ok,
        tally.thin,
        tally.failed,
        tally.skipped,
        min_chars=policy.min_chars,
        skip_reason=tally.skip_reason,
    )
    if tally.suspects:
        notes.append(f"疑似指令注入 {tally.suspects} 处，已标记为不可信资料")
    caps = capabilities()
    if caps["degraded"]:
        notes.append(str(caps["reason"]))
    added = sum(len(content) for _, content in blocks)
    return (
        blocks,
        misses,
        thin_refs,
        _stage(
            "expand",
            status=status,
            summary=summary,
            before=sum(len(ref.value) for ref in refs),
            after=added,
            items=len(refs),
            ms=_elapsed_ms(start),
            detail="\n".join(notes),
            changed=bool(blocks),
            failed=tally.failed,
        ),
    )


def _attach(
    attachments: Sequence[Attachment],
) -> tuple[list[tuple[Reference, str]], list[str], Stage]:
    start = time.perf_counter()
    blocks: list[tuple[Reference, str]] = []
    notes: list[str] = []
    misses: list[str] = []
    failures = 0

    for attachment in attachments:
        if not attachment.ok:
            failures += 1
            notes.append(f"{attachment.name} → {attachment.problem}")
            misses.append(f"{attachment.name} → {attachment.problem}")
            continue
        blocks.append((Reference(kind="file", value=attachment.name), attachment.text))
        suffix = "（已截断）" if attachment.truncated else ""
        notes.append(f"{attachment.name} → {attachment.chars} 字{suffix}")

    status, summary = _attach_summary(len(attachments), len(blocks), failures)
    added = sum(len(content) for _, content in blocks)
    return (
        blocks,
        misses,
        _stage(
            "attach",
            status=status,
            summary=summary,
            before=0,
            after=added,
            items=len(attachments),
            ms=_elapsed_ms(start),
            detail="\n".join(notes),
            changed=bool(blocks),
            failed=failures,
        ),
    )
