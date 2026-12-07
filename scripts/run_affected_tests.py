#!/usr/bin/env python3
"""跑「受本次改动影响」的测试子集，而不是全量。

为什么需要：全量 pytest 要两分半（本地 Windows 更久）。放进 pre-push 的话
每次推送都付两分半 —— 那等于没有门禁（人会开始 `--no-verify`）。

怎么挑：`scripts/select_tests.py` 按导入图算出受影响的测试文件；挑不出
（改了脚本 / 配置 / pyproject）就跑全量。

用法：

    python scripts/run_affected_tests.py                    # 对比 origin/main
    python scripts/run_affected_tests.py --base HEAD        # 只看未提交改动
"""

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
        # worktree 里 `pip install -e` 的 .pth 指向主仓库的 src/：不加 PYTHONPATH
        # 跑的是主仓库源码，不是这次改动的（AGENTS.md 注 2）。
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
