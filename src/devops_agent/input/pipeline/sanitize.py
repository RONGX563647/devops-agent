from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Final

_ALLOWED_TAGS: Final[frozenset[str]] = frozenset(
    {
        "a",
        "b",
        "blockquote",
        "br",
        "code",
        "dd",
        "div",
        "dl",
        "dt",
        "em",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "hr",
        "i",
        "li",
        "ol",
        "p",
        "pre",
        "s",
        "span",
        "strong",
        "sub",
        "sup",
        "table",
        "tbody",
        "td",
        "th",
        "thead",
        "tr",
        "u",
        "ul",
    }
)
_ALLOWED_ATTRS: Final[dict[str, set[str]]] = {
    "a": {"href", "title"},
    "code": {"class"},
    "pre": {"class"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
}


_DANGEROUS_BLOCK_RE: Final = re.compile(
    r"<(script|style|noscript|iframe|object|embed|template|svg)\b[^>]*>.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_COMMENT_RE: Final = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG_RE: Final = re.compile(r"<[^>]+>")
_CONTROL_RE: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ZERO_WIDTH_RE: Final = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_BLANK_LINES_RE: Final = re.compile(r"\n{3,}")
_INLINE_SPACE_RE: Final = re.compile(r"[ \t\u00a0]{2,}")


_INJECTION_RE: Final = (
    re.compile(r"忽略(?:以上|之前|前面|上面)[^。\n]{0,10}?(?:指令|提示|要求)", re.IGNORECASE),
    re.compile(
        r"(?:ignore|disregard)\s+(?:all\s+)?(?:previous|above|prior)\s+(?:instructions?|prompts?|rules?)",
        re.IGNORECASE,
    ),
    re.compile(r"you\s+are\s+now\s+(?:a|an|the)\b", re.IGNORECASE),
    re.compile(r"(?:system|developer)\s+prompt", re.IGNORECASE),
    re.compile(r"<\|im_(?:start|end)\|>", re.IGNORECASE),
)
INJECTION_OPEN: Final = "[疑似指令注入，仅作资料]"
INJECTION_CLOSE: Final = "[/疑似指令注入]"


@dataclass(frozen=True, slots=True)
class Material:
    text: str
    suspects: int = 0
    raw_chars: int = 0


def _optional(name: str) -> Any:
    try:
        return __import__(name)
    except Exception:  # noqa: BLE001 - 依赖缺失不能影响主流程
        return None


def capabilities() -> dict[str, Any]:
    has_nh3 = _optional("nh3") is not None
    has_trafilatura = _optional("trafilatura") is not None
    degraded = not (has_nh3 and has_trafilatura)
    reason = ""
    if degraded:
        missing = [
            name for name, ok in (("nh3", has_nh3), ("trafilatura", has_trafilatura)) if not ok
        ]
        reason = f"未安装 sanitize extra（缺 {', '.join(missing)}），已退化为标签剥离"
    return {
        "sanitizer": "nh3" if has_nh3 else "regex",
        "extractor": "trafilatura" if has_trafilatura else "regex",
        "degraded": degraded,
        "reason": reason,
    }


def _strip_unsafe(html: str) -> str:
    without_blocks = _DANGEROUS_BLOCK_RE.sub(" ", html)
    without_comments = _COMMENT_RE.sub(" ", without_blocks)
    return _TAG_RE.sub(" ", without_comments)


def clean_html(html: str) -> str:
    nh3 = _optional("nh3")
    if nh3 is not None:
        try:
            return str(
                nh3.clean(
                    html,
                    tags=set(_ALLOWED_TAGS),
                    attributes=_ALLOWED_ATTRS,
                    strip_comments=True,
                    link_rel="noopener noreferrer",
                )
            )
        except Exception:  # noqa: BLE001 - 第三方实现异常时退回兜底
            pass
    return _strip_unsafe(html)


def extract_text(html: str, url: str = "") -> str:
    trafilatura = _optional("trafilatura")
    if trafilatura is None:
        return ""
    try:
        extracted = trafilatura.extract(
            html,
            url=url or None,
            include_comments=False,
            include_tables=False,
            favor_recall=True,
        )
    except Exception:  # noqa: BLE001 - 抽取失败按「没抽到」处理
        return ""
    return str(extracted or "")


def normalize(text: str) -> str:
    unified = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CONTROL_RE.sub("", _ZERO_WIDTH_RE.sub("", unified))
    spaced = _INLINE_SPACE_RE.sub(" ", cleaned)
    collapsed = _BLANK_LINES_RE.sub("\n\n", spaced)
    return "\n".join(line.rstrip() for line in collapsed.split("\n")).strip()


def mark_injection(text: str) -> tuple[str, int]:
    suspects = 0

    def _mark(match: re.Match[str]) -> str:
        nonlocal suspects
        suspects += 1
        return f"{INJECTION_OPEN}{match.group(0)}{INJECTION_CLOSE}"

    out = text
    for pattern in _INJECTION_RE:
        out = pattern.sub(_mark, out)
    return out, suspects


def clip(text: str, *, limit: int, head_ratio: float = 0.7) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    head = max(0, min(limit, int(limit * head_ratio)))
    tail = max(0, limit - head)
    omitted = len(text) - head - tail
    parts = [text[:head]]
    if omitted > 0:
        parts.append(f"\n…（已省略 {omitted} 字）…\n")
    if tail:
        parts.append(text[-tail:])
    return "".join(parts)


def to_text(html: str, url: str = "") -> str:
    cleaned = clean_html(html)
    extracted = extract_text(cleaned, url=url)
    return normalize(extracted or _strip_unsafe(cleaned))


def screen(
    raw: str,
    *,
    is_html: bool,
    limit: int,
    head_ratio: float = 0.7,
    scan: bool = True,
    url: str = "",
) -> Material:
    raw_chars = len(raw)
    text = to_text(raw, url=url) if is_html else normalize(raw)
    suspects = 0
    if scan and text:
        text, suspects = mark_injection(text)
    return Material(
        text=clip(text, limit=limit, head_ratio=head_ratio),
        suspects=suspects,
        raw_chars=raw_chars,
    )
