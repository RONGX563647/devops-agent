from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cache
from typing import Any, Final

from devops_agent.config import load_policy

RISK_LABELS: Final[dict[str, str]] = {
    "read": "只读",
    "exec": "执行",
    "write": "写入",
    "danger": "高危",
}


WRITE_TOOL_NAMES: Final = ("Write", "Edit")

SHELL_TOOL_NAMES: Final = ("Bash", "PowerShell")


_COMMAND_KEYS: Final = ("command", "file_path", "path", "pattern")


@cache
def _alternation(patterns: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{pattern})" for pattern in patterns))


def _matches(patterns: list[str], text: str) -> bool:
    if not patterns or not text:
        return False
    return bool(_alternation(tuple(patterns)).search(text))


def _parse(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw) if raw else {}
    except (ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def command_of(name: str, raw_input: str) -> str:
    data = _parse(raw_input)
    for key in _COMMAND_KEYS:
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def classify(name: str, raw_input: str) -> str:
    if name in WRITE_TOOL_NAMES:
        return "write"
    if name not in SHELL_TOOL_NAMES:
        return "read"
    command = command_of(name, raw_input)
    risk = load_policy().confirm.risk
    if _matches(risk.danger_patterns, command):
        return "danger"
    if _matches(risk.write_patterns, command):
        return "write"
    return "exec"


def display_limit() -> int:
    return load_policy().confirm.display_limit


def display_input(name: str, raw_input: str) -> str:
    command = command_of(name, raw_input)
    text = command or raw_input
    limit = display_limit()
    return text if len(text) <= limit else text[:limit] + "…"


@dataclass(frozen=True, slots=True)
class PendingCall:
    tool_call_id: str
    name: str
    input: str
    risk: str


def pending_call(block: dict[str, Any]) -> PendingCall:
    name = str(block.get("name", ""))
    raw = str(block.get("input", "") or "")
    return PendingCall(
        tool_call_id=str(block.get("id", "")),
        name=name,
        input=display_input(name, raw),
        risk=classify(name, raw),
    )
