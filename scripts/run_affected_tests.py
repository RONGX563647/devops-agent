#!/usr/bin/env python3

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from select_tests import MODE_NONE, select

ROOT = Path(__file__).resolve().parents[1]


def run_tests(paths: list[str], python: str) -> int:
    env = {
        **dict(os.environ),
        "PYTHONPATH": str(ROOT / "src"),
    }
    result = subprocess.run(
        [python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", "auto", *paths],
        cwd=ROOT,
        env=env,
        check=False,
    )
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="跑受改动影响的测试子集")
    parser.add_argument("--base", default="origin/main", help="对比基准分支")
    parser.add_argument("--all", action="store_true", help="跑全量")
    args = parser.parse_args()

    if args.all:
        paths = ["tests"]
        reason = "全量测试"
    else:
        mode, paths, reason = select(args.base)
        if mode == MODE_NONE:
            print(f"  [skip] affected tests（{reason}）")
            return 0
    print(f"  affected tests: {reason} → {len(paths)} 个测试文件")
    return run_tests(paths, sys.executable)


if __name__ == "__main__":
    sys.exit(main())
