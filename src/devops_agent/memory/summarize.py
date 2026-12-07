from __future__ import annotations

import re
from typing import Final

from devops_agent.memory.candidate import _SIGNAL, CONCLUSION_WORDS, CONVENTION

_SENTENCE = re.compile(r"[^。！？\n!?]+[。！？?]?")

_CONVENTION: Final = CONVENTION
_CONCLUSION: Final = CONCLUSION_WORDS

_LEAD_PRONOUN = re.compile(r"^(那么?|这个?|那个?|它|上述|该|其实|另外)[，,、\s]*")
_STEP = re.compile(r"(^|\n)\s*(\d+[.、)]|[一二三四五六七八九十]+[、.])")


_CMD = re.compile(
    r"(?:^|\s)(?:--?[A-Za-z][\w-]*"
    r"|[A-Za-z][\w.-]*(?:/[A-Za-z0-9_.-]+)+"
    r"|\./[\w./-]+"
    r"|(?:git|pytest|npm|pnpm|yarn|curl|docker|kubectl|python|ruff|mypy|make)\b)",
)
_PUNCT = re.compile(r"[\s，,。.！!？?；;：:、\"'“”‘’（）()\[\]【】<>《》…—\-]+")


def split_sentences(text: str) -> list[str]:
    return [chunk.strip() for chunk in _SENTENCE.findall(text) if chunk.strip()]


def _clean(sentence: str) -> str:
    return _LEAD_PRONOUN.sub("", sentence).strip()


def _priority(sentence: str) -> int:
    if _SIGNAL.search(sentence):
        return 0
    if any(word in sentence for word in _CONVENTION):
        return 1
    if any(word in sentence for word in _CONCLUSION):
        return 2
    return 3


def _pick(sentences: list[str], max_chars: int) -> list[int]:
    ranked = sorted(enumerate(sentences), key=lambda pair: (_priority(pair[1]), pair[0]))
    picked: list[int] = []
    used = 0
    for index, sentence in ranked:
        cost = len(sentence) + 1
        if used + cost > max_chars and picked:
            continue
        picked.append(index)
        used += cost
        if used >= max_chars:
            break
    return sorted(picked)


def summarize(text: str, *, max_chars: int = 240) -> tuple[str, bool]:
    sentences = [_clean(item) for item in split_sentences(text)]
    sentences = [item for item in sentences if item]
    if not sentences:
        fallback = text.strip()[:max_chars]
        return fallback, bool(fallback)

    body = "\n".join(sentences[index] for index in _pick(sentences, max_chars))
    if not body.strip():
        return text.strip()[:max_chars], True
    return body[:max_chars], len(body) > max_chars


KINDS: Final = ("fact", "procedure", "decision")


def kind_of(text: str) -> str:
    if any(word in text for word in ("默认", "以后", "一律", "不许", "不要")):
        return "decision"
    commands = {item.lower() for item in _CMD.findall(text)}
    if len(commands) >= 2 or _STEP.search(text):
        return "procedure"
    return "fact"


def normalize(text: str) -> str:
    return _PUNCT.sub("", text.lower())


def ngrams(text: str, size: int = 3) -> set[str]:
    body = normalize(text)
    if len(body) <= size:
        return {body} if body else set()
    return {body[index : index + size] for index in range(len(body) - size + 1)}


def similar(left: str, right: str, *, threshold: float = 0.8) -> bool:
    lhs, rhs = ngrams(left), ngrams(right)
    if not lhs or not rhs:
        return False
    return len(lhs & rhs) / len(lhs | rhs) >= threshold
