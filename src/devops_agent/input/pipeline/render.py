from __future__ import annotations

import time
from collections.abc import Sequence

from devops_agent.config import load_input

from .model import Reference, Stage, _elapsed_ms, _stage, estimate_tokens

UNTRUSTED_OPEN = '<<untrusted-web source="{source}" bytes="{size}">>'
UNTRUSTED_CLOSE = "<<untrusted-web-end>>"


def _wrap_untrusted(source: str, content: str) -> str:
    if not load_input().wrap_untrusted:
        return content
    return (
        UNTRUSTED_OPEN.format(source=source, size=len(content))
        + "\n"
        + content
        + "\n"
        + UNTRUSTED_CLOSE
    )


def _render_materials(blocks: Sequence[tuple[Reference, str]], thin: Sequence[str] = ()) -> str:
    thin_set = set(thin)
    return "\n\n".join(
        f"### 引用材料 {index} · {ref.value}"
        + ("（内容不足）" if ref.value in thin_set else "")
        + "\n\n```\n"
        + _wrap_untrusted(ref.value, content)
        + "\n```"
        for index, (ref, content) in enumerate(blocks, start=1)
    )


def _render_misses(misses: Sequence[str]) -> str:
    body = "\n".join(f"- {miss}" for miss in misses)
    lines = [
        "### 本轮未能取到的材料",
        "",
        _wrap_untrusted("misses", body),
        "",
        "以上内容本轮确实拿不到，不要用工具重复抓取同一地址或重读同一文件："
        "同一目标失败两次就停止尝试。",
        "标为「内容不足」的引用可能有别的页面包含同样信息，可以换来源，但不要重复抓同一地址。",
        "请基于已拿到的材料与已知信息回答，并明确说明还缺哪些内容。",
    ]
    return "\n".join(lines)


def _compose(
    text: str,
    blocks: list[tuple[Reference, str]],
    misses: Sequence[str] = (),
    thin: Sequence[str] = (),
) -> tuple[str, Stage]:
    start = time.perf_counter()
    before = len(text)
    if not blocks and not misses:
        return text, _stage(
            "compose",
            status="skip",
            summary="原样透传",
            before=before,
            after=before,
            ms=_elapsed_ms(start),
            changed=False,
        )
    sections = [text]
    if blocks:
        sections.append(_render_materials(blocks, thin))
    if misses:
        sections.append(_render_misses(misses))
    merged = "\n\n---\n\n".join(sections)
    tokens = estimate_tokens(merged)
    counts = [f"{len(blocks)} 份材料"] if blocks else []
    if thin:
        counts.append(f"{len(thin)} 份内容不足")
    if misses:
        counts.append(f"未取到 {len(misses)} 份")
    return merged, _stage(
        "compose",
        status="ok",
        summary=f"{' · '.join(counts)} · 最终 {len(merged)} 字 ≈ {tokens} token",
        before=before,
        after=len(merged),
        items=len(blocks) + len(misses),
        ms=_elapsed_ms(start),
        changed=True,
    )
