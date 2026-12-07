from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

PER_MESSAGE_OVERHEAD = 4


FAMILIES: dict[str, tuple[float, float, float]] = {
    "cl100k": (0.76, 5.90, 2.36),
    "o200k": (1.22, 5.72, 2.38),
    "qwen": (0.72, 5.57, 2.23),
    "generic": (0.72, 5.57, 2.23),
}


def _classes(text: str) -> tuple[int, int, int]:
    cjk = 0
    letters = 0
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            cjk += 1
        elif ch.isascii() and ch.isalpha():
            letters += 1
    return cjk, letters, len(text) - cjk - letters


@dataclass(frozen=True, slots=True)
class Tokenizer:
    family: str = "generic"
    cjk_per_token: float = FAMILIES["generic"][0]
    letter_per_token: float = FAMILIES["generic"][1]
    symbol_per_token: float = FAMILIES["generic"][2]
    per_message_overhead: int = PER_MESSAGE_OVERHEAD

    encoder: Any = field(default=None, repr=False, compare=False)

    @property
    def precise(self) -> bool:
        return self.encoder is not None

    def count(self, text: str) -> int:
        if not text:
            return 0
        if self.encoder is not None:
            return len(self.encoder.encode(text))
        cjk, letters, symbols = _classes(text)
        return int(
            math.ceil(
                cjk / self.cjk_per_token
                + letters / self.letter_per_token
                + symbols / self.symbol_per_token
            )
        )

    def count_messages(self, messages: list[Any]) -> int:
        return sum(self.count(message_text(msg)) for msg in messages) + (
            self.per_message_overhead * len(messages)
        )


def message_text(msg: Any) -> str:
    content = getattr(msg, "content", "")
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for block in content if isinstance(content, list) else []:
        if isinstance(block, str):
            parts.append(block)
            continue
        for attr in ("text", "output", "input"):
            value = getattr(block, attr, None)
            if isinstance(value, str):
                parts.append(value)
                break
            if isinstance(value, (dict, list)):
                parts.append(json.dumps(value, ensure_ascii=False, default=str))
                break
    return "\n".join(parts)


def message_prose(msg: Any) -> str:
    content = getattr(msg, "content", "")
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for block in content if isinstance(content, list) else []:
        if isinstance(block, str):
            parts.append(block)
            continue
        value = getattr(block, "text", None)
        if isinstance(value, str):
            parts.append(value)
    return "\n".join(parts)


def build(
    *,
    family: str = "generic",
    cjk_per_token: float | None = None,
    letter_per_token: float | None = None,
    symbol_per_token: float | None = None,
    per_message_overhead: int | None = None,
    encoder: Any = None,
) -> Tokenizer:
    default_cjk, default_letter, default_symbol = FAMILIES.get(family, FAMILIES["generic"])
    return Tokenizer(
        family=family,
        cjk_per_token=float(cjk_per_token or default_cjk),
        letter_per_token=float(letter_per_token or default_letter),
        symbol_per_token=float(symbol_per_token or default_symbol),
        per_message_overhead=(
            PER_MESSAGE_OVERHEAD if per_message_overhead is None else int(per_message_overhead)
        ),
        encoder=encoder,
    )


def _load_encoder(family: str) -> Any:
    try:
        import tiktoken
    except ImportError:
        return None
    name = {"cl100k": "cl100k_base", "o200k": "o200k_base"}.get(family)
    if name is None:
        return None
    try:
        return tiktoken.get_encoding(name)
    except Exception:  # noqa: BLE001 - 编码器缺失只降级，不抛给主流程
        return None


@lru_cache(maxsize=1)
def default() -> Tokenizer:
    from devops_agent.config import load_model

    settings = getattr(load_model(), "tokenizer", None)
    family = str(getattr(settings, "family", "generic") or "generic")
    encoder = None
    if str(getattr(settings, "precision", "estimate")) == "exact":
        encoder = _load_encoder(family)
    return build(
        family=family,
        cjk_per_token=getattr(settings, "cjk_per_token", None),
        letter_per_token=getattr(settings, "letter_per_token", None),
        symbol_per_token=getattr(settings, "symbol_per_token", None),
        per_message_overhead=getattr(settings, "per_message_overhead", None),
        encoder=encoder,
    )


def estimate_tokens(text: str) -> int:
    return default().count(text)


def count_messages(messages: list[Any], *, apply_drift: bool = True) -> int:
    from devops_agent.memory.calibration import alpha

    raw = default().count_messages(messages)
    return int(math.ceil(raw * alpha())) if apply_drift else raw


def count_prefix(system_text: str, tools: list[dict[str, Any]], *, apply_drift: bool = True) -> int:
    from devops_agent.memory.calibration import alpha

    raw = default().count(system_text) + default().count(json.dumps(tools, ensure_ascii=False))
    return int(math.ceil(raw * alpha())) if apply_drift else raw


def block_text(block: Any) -> str:
    for attr in ("text", "output", "input"):
        value = getattr(block, attr, None)
        if isinstance(value, str):
            return value
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, default=str)
    return ""


def content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(part for part in (block_text(block) for block in content) if part)


def estimate_messages(messages: list[Any]) -> int:
    return default().count_messages(messages)
