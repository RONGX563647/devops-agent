from __future__ import annotations

import logging
import re
from collections.abc import AsyncGenerator, Callable, Mapping
from typing import Any

from agentscope.message import TextBlock
from agentscope.tool import ToolChunk, ToolMiddlewareBase

from devops_agent.security import redaction as rules
from devops_agent.security.capture import Captured, capture_output
from devops_agent.security.vault import inject, mask, resolver

Resolver = Callable[[str], str | None]

Capture = Callable[[Captured], str]


CODE_PROFILE_TOOLS = frozenset({"Read", "Grep", "Glob"})


_READONLY_PROGRAMS = frozenset(
    {
        "cat",
        "head",
        "tail",
        "sed",
        "nl",
        "less",
        "more",
        "grep",
        "rg",
        "awk",
        "wc",
        "ls",
        "tree",
        "file",
        "stat",
        "diff",
        "find",
        "cut",
        "sort",
        "uniq",
    }
)

_WRITE_MARKS = ("sed -i", "sed --in-place", "tee ")
_SHELL_SPLIT = re.compile(r"[;&|\n]")


logger = logging.getLogger(__name__)


def _tracking(resolve: Resolver, resolved: dict[str, str]) -> Resolver:

    def _resolve(name: str) -> str | None:
        secret = resolve(name)
        if secret is not None:
            resolved[name] = secret
        return secret

    return _resolve


def _inject_value(value: Any, resolve: Resolver) -> Any:
    if isinstance(value, str):
        return inject(value, resolve)[0]
    if isinstance(value, dict):
        return {key: _inject_value(item, resolve) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_inject_value(item, resolve) for item in value]
    return value


def _make_capture(capture: Capture | None) -> Capture:
    if capture is not None:
        return capture

    def _register(item: Captured) -> str:
        try:
            from devops_agent.security.vault import get_vault

            vault = get_vault()
            existing = vault.name_for_value(item.value)
            if existing:
                return existing
            vault.put(item.name, item.value, source="output")
        except Exception:
            logger.warning("输出捕获登记失败：凭据 %s 未入库", item.name)
        return item.name

    return _register


def _base_program(token: str) -> str:
    return token.rsplit("/", 1)[-1]


def _readonly_segments(command: str) -> list[list[str]]:
    return [part.strip().split() for part in _SHELL_SPLIT.split(command) if part.strip()]


def _all_readonly(segments: list[list[str]]) -> bool:
    return all(seg and _base_program(seg[0]) in _READONLY_PROGRAMS for seg in segments)


def _is_source_read(command: str) -> bool:
    if not command.strip() or ">" in command:
        return False
    if any(mark in command.lower() for mark in _WRITE_MARKS):
        return False
    segments = _readonly_segments(command)
    return bool(segments) and _all_readonly(segments)


def _profile_for(tool: Any, input_kwargs: Mapping[str, Any] | None = None) -> str:
    name = str(getattr(tool, "name", ""))
    if name in CODE_PROFILE_TOOLS:
        return rules.PROFILE_CODE
    if name == "Bash" and input_kwargs is not None:
        command = input_kwargs.get("command")
        if isinstance(command, str) and _is_source_read(command):
            return rules.PROFILE_CODE
    return rules.PROFILE_OUTPUT


def _mask_text_block(
    block: TextBlock, resolved: Mapping[str, str], capture: Capture, profile: str
) -> tuple[Any, bool]:
    text = mask(block.text, dict(resolved))
    text, captured = capture_output(text, register=capture, profile=profile)
    if captured:
        logger.debug("输出捕获 %d 条凭据：%s", len(captured), [c.name for c in captured])
    return block.model_copy(update={"text": text}), text != block.text


def _mask_other_block(
    block: Any, resolved: Mapping[str, str], capture: Capture, profile: str
) -> tuple[Any, bool]:
    raw = getattr(block, "text", None)
    if not isinstance(raw, str):
        return block, False
    text = mask(raw, dict(resolved))
    text, _ = capture_output(text, register=capture, profile=profile)
    if text != raw:
        return block.model_copy(update={"text": text}), True
    return block, False


def _mask_chunk(
    chunk: ToolChunk, resolved: Mapping[str, str], capture: Capture, profile: str
) -> ToolChunk:
    content: list[Any] = []
    changed = False
    for block in chunk.content:
        if isinstance(block, TextBlock):
            block, item_changed = _mask_text_block(block, resolved, capture, profile)
        else:
            block, item_changed = _mask_other_block(block, resolved, capture, profile)
        changed = changed or item_changed
        content.append(block)
    if not changed:
        return chunk
    return chunk.model_copy(update={"content": content})


class SecretInjectionMiddleware(ToolMiddlewareBase):
    def __init__(self, resolve: Resolver | None = None, capture: Capture | None = None) -> None:
        self._resolve = resolve if resolve is not None else resolver()
        self._capture = _make_capture(capture)

    async def on_tool_call(  # type: ignore[override]
        self,
        tool: Any,
        input_kwargs: dict[str, Any],
        next_handler: Callable[..., AsyncGenerator[ToolChunk, None]],
    ) -> AsyncGenerator[ToolChunk, None]:
        resolved: dict[str, str] = {}
        replaced = _inject_value(input_kwargs, _tracking(self._resolve, resolved))
        if not isinstance(replaced, dict):
            replaced = input_kwargs
        if resolved:
            logger.debug("向工具 %s 注入 %d 个密钥", getattr(tool, "name", "?"), len(resolved))
        profile = _profile_for(tool, replaced)
        async for chunk in next_handler(**replaced):
            yield _mask_chunk(chunk, resolved, self._capture, profile)


def build_secret_middleware(
    resolve: Resolver | None = None, capture: Capture | None = None
) -> SecretInjectionMiddleware:
    return SecretInjectionMiddleware(resolve, capture)
