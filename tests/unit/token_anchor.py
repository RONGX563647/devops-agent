from __future__ import annotations

import sys
from typing import Any


def platform_key() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform


def anchor_platform(sample: dict[str, Any]) -> str:
    return str(sample.get("anchor_platform", "linux"))


def baseline_chars(sample: dict[str, Any]) -> int:
    table = sample.get("system_chars_by_platform") or {}
    key = platform_key()
    if key not in table:
        raise AssertionError(
            f"fixture 没登记平台 {key!r} 的提示词字符基线："
            f"已登记 {sorted(table)}；请补上后重跑（这是哨兵，不是可跳过的检查）"
        )
    return int(table[key])
