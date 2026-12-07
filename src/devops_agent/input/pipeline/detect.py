from __future__ import annotations

import re
import time
from collections import Counter
from pathlib import Path
from typing import Final

from devops_agent.config import load_input

from .model import KIND_LABELS, Reference, Stage, _elapsed_ms, _stage

MAX_REFERENCES: Final = 5
#: 裸文件名（无目录分隔符）的长度上限；封顶是为了把 `_PATH_RE` 的匹配代价压成线性。
#: 完整分析与事故复盘见 ADR-0011。
_MAX_BARE_NAME: Final = 64


_GIT_RE: Final = re.compile(
    r"(?:git@[\w.\-]+:[\w.\-/]+(?:\.git)?"
    r"|git\+(?:https?|ssh)://[^\s<>\"']+"
    r"|https?://[^\s<>\"']+\.git)"
)
_URL_RE: Final = re.compile(r"https?://[^\s<>\"'）)\]]+")

_PATH_RE: Final = re.compile(
    r"(?<![A-Za-z0-9_:/.])"
    r"(?:(?:\.{1,2}/|~/|/|[A-Za-z]:[\\/])[\w\-.@/\\]+"
    rf"|[\w\-]{{1,{_MAX_BARE_NAME}}}(?:\.[A-Za-z0-9]{{1,8}}){{1,2}})"
)
_BARE_NAME_RE: Final = re.compile(r"^[\w\-]+(?:\.[A-Za-z0-9]{1,8}){1,2}$")


def _looks_like_explicit_path(token: str) -> bool:
    return token.startswith(("./", "../", "/", "~/")) or bool(re.match(r"^[A-Za-z]:[\\/]", token))


def _url_candidates(text: str) -> list[str]:
    urls: list[str] = []
    for match in _URL_RE.finditer(text):
        url = match.group(0).rstrip(".,;:，。；：")
        if url.endswith(".git") or url in urls:
            continue
        urls.append(url)
    return urls


def _path_candidates(text: str, root: Path | None) -> list[str]:
    found: list[str] = []
    for match in _PATH_RE.finditer(text):
        token = match.group(0)
        if "://" in token:
            continue
        exists = root is not None and _BARE_NAME_RE.match(token) and (root / token).is_file()
        if _looks_like_explicit_path(token) or exists:
            found.append(token)
    return found


def _candidates(text: str, root: Path | None) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for match in _GIT_RE.finditer(text):
        items.append(("git", match.group(0)))
    for url in _url_candidates(text):
        items.append(("url", url))
    for token in _path_candidates(text, root):
        items.append(("path", token))
    return items


def _ref_summary(refs: list[Reference]) -> tuple[str, str]:
    kinds = Counter(ref.kind for ref in refs)
    summary = " · ".join(f"{KIND_LABELS[kind]} ×{count}" for kind, count in kinds.items())
    detail = "\n".join(f"{KIND_LABELS[ref.kind]} · {ref.value}" for ref in refs)
    return summary, detail


def _detect(text: str, root: Path | None) -> tuple[list[Reference], Stage]:
    start = time.perf_counter()
    limit = load_input().max_references
    refs: list[Reference] = []
    seen: set[str] = set()
    dropped = 0
    for kind, value in _candidates(text, root):
        if value in seen:
            continue
        seen.add(value)
        if len(refs) >= limit:
            dropped += 1
            continue
        refs.append(Reference(kind=kind, value=value))

    summary, detail = _ref_summary(refs)
    if dropped:
        note = f"另有 {dropped} 条超出上限未登记（max_references={limit}，见「输入管线」设置）"
        detail = f"{detail}\n{note}".strip()
    return refs, _stage(
        "detect",
        status="ok" if refs else "skip",
        summary=summary or "未发现可解析引用",
        before=len(text),
        after=len(text),
        items=len(refs),
        ms=_elapsed_ms(start),
        detail=detail,
        changed=bool(refs),
    )
