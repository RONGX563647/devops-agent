#!/usr/bin/env python3
"""全仓库 LF 行尾 —— 从 CI 的 shell 片段搬成 Python。

为什么搬：CI 里原本是一段 bash + awk，Windows 本地跑不了，于是「提交前跑
行尾检查」这件事只有 CI 有。搬成 Python 之后它能进本地门禁（`full` 档），
提交前就能发现 CRLF 混用。

判据与 CI 原版一致（`.gitattributes` 规定全仓库 LF）：
`git ls-files --eol` 给每个文件的索引态（`i/`）与工作区态（`w/`）标记，
两者都要是 `lf`；`none`（自动识别为二进制）与 `-text`（显式二进制）放行。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: 索引态与工作区态都允许的行尾标记。
OK_STATES = ("lf", "none", "-text")


def _eol_lines(root: Path) -> list[tuple[str, str, str]]:
    """`(索引态标记, 工作区态标记, 路径)`。"""
    result = subprocess.run(
        ["git", "ls-files", "--eol"],
        capture_output=True,
        text=True,
        cwd=root,
        check=False,
    )
    if result.returncode != 0:
        return []
    rows: list[tuple[str, str, str]] = []
    for line in result.stdout.splitlines():
        # 形如 "i/lf    w/lf    attr/                \tpath"
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        marks = parts[0].split()
        if len(marks) < 2:
            continue
        rows.append((marks[0].split("/", 1)[-1], marks[1].split("/", 1)[-1], parts[1].strip()))
    return rows


def bad_files(root: Path) -> list[str]:
    """行尾不是 LF 的文件。"""
    bad: list[str] = []
    for index, worktree, path in _eol_lines(root):
        if index in OK_STATES and worktree in OK_STATES:
            continue
        bad.append(f"{path}（索引 {index} / 工作区 {worktree}）")
    return bad


def main() -> int:
    parser = argparse.ArgumentParser(description="检查全仓库行尾是否为 LF")
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args()
    root = Path(args.root).resolve()
    bad = bad_files(root)
    if bad:
        print("\n".join(bad))
        print(f"\n行尾门禁：{len(bad)} 个文件不是 LF", file=sys.stderr)
        print(
            "修法：git add --renormalize .（.gitattributes 已规定全仓库 LF）",
            file=sys.stderr,
        )
        return 1
    print("行尾门禁：通过（全仓库 LF）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
