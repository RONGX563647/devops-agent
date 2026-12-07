#!/usr/bin/env python3
"""已提交内容里的凭据形状扫描 —— 复用仓库自己的脱敏规则。

为什么不引第三方密钥扫描器：本仓库已经有 `devops_agent.security.redaction`
（输入侧脱敏用的同一套规则：已知前缀、赋值式、Bearer、私钥、JWT）。用它扫描
提交内容的好处是**规则只有一份** —— 运行时认为「这是凭据」的东西，提交时也会
被拦下；第三方扫描器用另一套规则，会出现「CI 说没事、运行时却脱敏了」的
分家。

三个刻意的取舍：

1. **只扫已跟踪文件**：未跟踪的本地文件（`workspace/`、`.env`）不在版本
   控制里，不该由这条门禁管。
2. **熵兜底不算凭据**：`PROFILE_INPUT` 的熵启发式会把 `vault.PLACEHOLDER`
   这类标识符当凭据（全仓扫出 78 处噪声）。凭据的形状特征才是硬证据。
3. **测试夹具与题库放行**：`tests/`、`eval/` 里本来就有 CANARY / EXAMPLE
   形态的假凭据 —— 它们是脱敏规则的测试用例，不是泄漏。

用法：

    python scripts/check_secrets.py             # 扫已跟踪文件（CI 用）
    python scripts/check_secrets.py --staged    # 只扫已暂存的新增行（pre-commit 用）
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from devops_agent.security import redaction as rules  # noqa: E402

#: 这些目录里的假凭据是测试用例本身（脱敏规则的输入）。
ALLOWED_DIRS = ("tests/", "eval/", "docs/", "skills/", ".github/")

#: 明显的占位符形态：出现在文档与夹具里，不该被当成真凭据。
PLACEHOLDER_MARKERS = (
    "CANARY",
    "EXAMPLE",
    "example",
    "PLACEHOLDER",
    "placeholder",
    "REDACTED",
    "redacted",
    "xxxx",
    "XXXX",
    "dummy",
    "DUMMY",
    "fake",
    "FAKE",
    "not-in-response",
    "not-a-real",
)

#: 只扫这些后缀；二进制与构建产物跳过。
SCANNED_SUFFIXES = (
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".json",
    ".yaml",
    ".yml",
    ".md",
    ".txt",
    ".cfg",
    ".ini",
    ".toml",
    ".env",
    ".sh",
    ".ps1",
    ".bat",
    ".sql",
    ".html",
    ".css",
)


def _tracked_files(root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        capture_output=True,
        text=True,
        cwd=root,
        check=False,
    )
    if result.returncode != 0:
        return []
    return sorted(name for name in result.stdout.split("\0") if name)


def _staged_lines(root: Path) -> list[tuple[str, int, str]]:
    """已暂存的新增行：`(文件, 行号, 内容)`。

    只看新增行（`--unified=0` 的 `+` 行）：存量行在它进入版本控制时已经被
    上一次提交检查过，重复报只会让门禁变成噪音。
    """
    result = subprocess.run(
        ["git", "diff", "--cached", "--unified=0", "--no-color", "-z"],
        capture_output=True,
        text=True,
        cwd=root,
        check=False,
    )
    if result.returncode != 0:
        return []
    out: list[tuple[str, int, str]] = []
    current = ""
    line_no = 0
    for chunk in result.stdout.split("\0"):
        if not chunk:
            continue
        if chunk.startswith("+++ "):
            current = chunk[4:].strip()
            if current.startswith("b/"):
                current = current[2:]
            continue
        if chunk.startswith("@@"):
            # @@ -a,b +c,d @@：新侧的起始行号
            new_part = chunk.split("+", 1)[1].split("@@")[0].strip()
            line_no = int(new_part.split(",")[0] or 0)
            continue
        if chunk.startswith("+"):
            out.append((current, line_no, chunk[1:]))
            line_no += 1
    return out


def _is_allowed(path: str) -> bool:
    return path.startswith(ALLOWED_DIRS)


def _is_placeholder(value: str) -> bool:
    return any(marker in value for marker in PLACEHOLDER_MARKERS)


def _hits_in_text(text: str) -> list[tuple[str, int, str]]:
    """文本里的凭据形状：`(规则, 行号, 命中的值片段)`。"""
    hits: list[tuple[str, int, str]] = []
    for candidate in rules.find_candidates(text, profile=rules.PROFILE_INPUT):
        # 熵兜底不是硬证据（标识符也会命中），只认形状明确的规则。
        if candidate.confidence == rules.CONFIDENCE_ENTROPY:
            continue
        if _is_placeholder(candidate.value):
            continue
        line = text.count("\n", 0, candidate.start) + 1
        hits.append((candidate.base, line, candidate.value[:12]))
    return hits


def scan_tree(root: Path) -> list[str]:
    """扫全部已跟踪文件，返回可读的问题列表。"""
    problems: list[str] = []
    for name in _tracked_files(root):
        if _is_allowed(name):
            continue
        path = root / name
        if path.suffix not in SCANNED_SUFFIXES and path.name != ".env":
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for rule, line, _value in _hits_in_text(text):
            problems.append(f"{name}:{line}: 疑似凭据（{rule}）")
    return problems


def scan_staged(root: Path) -> list[str]:
    """只扫已暂存的新增行。"""
    problems: list[str] = []
    for name, line, text in _staged_lines(root):
        if _is_allowed(name):
            continue
        for rule, offset, _value in _hits_in_text(text):
            problems.append(f"{name}:{line + offset}: 疑似凭据（{rule}）")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="扫描已提交内容里的凭据形状")
    parser.add_argument("--staged", action="store_true", help="只扫已暂存的新增行")
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args()
    root = Path(args.root).resolve()
    problems = scan_staged(root) if args.staged else scan_tree(root)
    if problems:
        print("\n".join(problems))
        print(f"\n凭据形状门禁：{len(problems)} 处疑似泄漏", file=sys.stderr)
        print(
            "确认是误报时把它改成占位形态（含 CANARY / EXAMPLE / placeholder），不要加豁免清单。",
            file=sys.stderr,
        )
        return 1
    print("凭据形状门禁：通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
