from __future__ import annotations

import json
import re
from typing import Final

CONVENTION: Final = ("默认", "以后", "记住", "约定", "必须", "不要", "一律", "不许")

CONCLUSION_WORDS: Final = ("因此", "所以", "结论", "根因", "修复方案", "原因是", "改成")


_COURTESY = frozenset(
    """
    你好 您好 hi hello 嗨 嘿 在吗 在不在 早上好 上午好 下午好 晚上好 晚安
    谢谢 多谢 感谢 好的 好吧 好 行 可以 ok okay 收到 明白 明白了 懂了
    嗯 嗯嗯 哦 继续 继续吧 没问题 辛苦了 拜拜 再见
    """.split()
)

_PUNCT = frozenset(" \t\r\n，,。.！!？?~～、；;：:…—－-\"'“”‘’（）()【】[]<>《》")


_SIGNAL = re.compile(
    r"[\\/]|[A-Za-z]:\\"
    r"|\b(git|pytest|npm|pnpm|yarn|curl|docker|kubectl|python|ruff|mypy|make)\b"
    r"|\.(py|ts|tsx|js|json|yaml|yml|toml|md|sh|sql)\b",
    re.IGNORECASE,
)

_MIN_CHARS = 12
_MIN_CHARS_WITH_SIGNAL = 6


_QUESTION = re.compile(r"[?？]\s*$")

_QUESTION_HINT = re.compile(r"(吗|什么|哪|怎么|为什么|是否|多少|谁|如何|干嘛|几)")


_PROGRESS_LINE = re.compile(
    r"^[\s\-*>#|]*(?:好的?[，,、]?\s*)?"
    r"(?:我|我们|让我|现在|接下来|首先|先)"
    r"[^\n]{0,40}"
    r"(?:看一下?|看看|确认|理解|检查|分析|梳理|读|翻|找|开始|需要|打算|准备|"
    r"继续|定位|通读|逐层|剩下|再读|试|检查)"
)


_RESULT_LINE = re.compile(
    r"(确认了|检查了|找到了|发现了|完成了|修复了|通过了|改成了|"
    r"结论是|结果是|根因是|端口是|地址是|版本是|默认是|就是)"
)

_PROGRESS_LEAD = re.compile(
    r"(继续|接着|再读|再看|再找|先看|先读|先确认|让我|接下来|现在|准备|打算|开始)"
)


_JSON_KEY = re.compile(r'^\s*"[^"]+"\s*:')
_JSON_EDGE = frozenset({"{", "}", "[", "]", "{},", "[]", "},", "],", "}]", "[{"})


def _bare(text: str) -> str:
    cleaned = "".join(ch for ch in text.lower() if ch not in _PUNCT)
    residual = cleaned
    for token in sorted(_COURTESY, key=len, reverse=True):
        residual = residual.replace(token, "")
    return residual.strip()


def _json_wrapped(body: str) -> bool:
    if body[0] not in "{[":
        return False
    if body[-1] in "}]":
        return True
    try:
        parsed = json.loads(body)
    except (ValueError, TypeError):
        return False
    return isinstance(parsed, (dict, list))


def _drop_line(line: str) -> bool:
    body = line.strip()
    if not body:
        return False
    if body.startswith("<system-info>") or body.startswith('["type='):
        return True
    if body in _JSON_EDGE or _JSON_KEY.match(body):
        return True
    return _json_wrapped(body)


def clean_assistant(text: str) -> str:
    kept = [line.rstrip() for line in text.splitlines() if not _drop_line(line)]
    return "\n".join(kept).strip()


def _line_is_meta(line: str) -> bool:
    if any(word in line for word in CONCLUSION_WORDS):
        return False

    if _PROGRESS_LEAD.search(line) and _PROGRESS_LINE.match(line):
        return True
    if _RESULT_LINE.search(line):
        return False
    return bool(_PROGRESS_LINE.match(line))


def is_meta_only(text: str) -> bool:
    cleaned = clean_assistant(text)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    return all(_line_is_meta(line) for line in lines) if lines else True


def cleanup_text(text: str) -> str:
    cleaned = clean_assistant(text)
    kept = [
        line.strip()
        for line in cleaned.splitlines()
        if line.strip() and not _line_is_meta(line.strip())
    ]
    return "\n".join(kept).strip()


def final_prose(text: str) -> str:
    cleaned = clean_assistant(text)
    if not cleaned:
        return ""
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", cleaned) if part.strip()]
    useful = [part for part in paragraphs if not is_meta_only(part)]
    return "\n\n".join(useful[-2:]).strip()


def _question_only(user_text: str, cleaned: str) -> bool:
    if cleaned:
        return False
    text = user_text.strip()
    return bool(_QUESTION.search(text) or _QUESTION_HINT.search(text))


def _meta_noise(assistant_text: str, cleaned: str, has_convention: bool) -> bool:
    return bool(cleaned) and not has_convention and is_meta_only(assistant_text)


def _min_chars(raw: str, has_convention: bool) -> int:
    if has_convention or _SIGNAL.search(raw):
        return _MIN_CHARS_WITH_SIGNAL
    return _MIN_CHARS


def is_candidate(user_text: str, assistant_text: str) -> tuple[bool, str]:
    cleaned = clean_assistant(assistant_text)
    raw = f"{user_text.strip()}\n{cleaned}".strip()
    if not raw:
        return False, "empty"
    if _question_only(user_text, cleaned):
        return False, "question_only"

    if len(_bare(user_text)) <= 2:
        return False, "courtesy"

    has_convention = any(word in user_text for word in CONVENTION)
    if _meta_noise(assistant_text, cleaned, has_convention):
        return False, "meta_preamble"
    if len(raw) < _min_chars(raw, has_convention):
        return False, "too_short"
    return True, ""
