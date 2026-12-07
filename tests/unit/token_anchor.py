"""Token 基线的平台归属 —— 线上锚点只在记录它的平台上可比。

背景：校准 fixture 的 `expected_tokens` 来自一次**线上**调用（Linux 部署），
`system_chars` 也是同一平台量出来的。系统提示词会随平台变（Windows 说
「cmd.exe」，Linux 说别的），所以：

- **线上 token 锚点**（`expected_tokens`）只在锚点平台可比 —— 别的平台上
  没有第二个真值可比，硬算就是「用估算校验估算」；
- **提示词字符数**是「提示词别悄悄变大」的哨兵，与平台无关地成立，但基线要
  **按平台记录**。

新平台必须显式登记基线（缺了就失败），而不是静默跳过。
"""

from __future__ import annotations

import sys
from typing import Any


def platform_key() -> str:
    """fixture 里用的平台键：`windows` / `linux` / 其它按 sys.platform 原样。"""
    if sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform


def anchor_platform(sample: dict[str, Any]) -> str:
    """线上锚点是在哪个平台测出来的。"""
    return str(sample.get("anchor_platform", "linux"))


def baseline_chars(sample: dict[str, Any]) -> int:
    """当前平台的提示词字符基线；没登记就报错（强制登记，不静默跳过）。"""
    table = sample.get("system_chars_by_platform") or {}
    key = platform_key()
    if key not in table:
        raise AssertionError(
            f"fixture 没登记平台 {key!r} 的提示词字符基线："
            f"已登记 {sorted(table)}；请补上后重跑（这是哨兵，不是可跳过的检查）"
        )
    return int(table[key])
