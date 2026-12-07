#!/usr/bin/env python3

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

OK_STATES = ("lf", "none", "-text")


def _eol_lines(root: Path) -> list[tuple[str, str, str]]:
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
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        marks = parts[0].split()
        if len(marks) < 2:
            continue
        rows.append((marks[0].split("/", 1)[-1], marks[1].split("/", 1)[-1], parts[1].strip()))
    return rows


def bad_files(root: Path) -> list[str]:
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
