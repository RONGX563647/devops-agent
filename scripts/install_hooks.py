#!/usr/bin/env python3

from __future__ import annotations

import argparse
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOKS_DIR = ROOT / ".githooks"
HOOK_NAMES = ("pre-commit", "pre-push")


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=ROOT, check=False)


def current_hooks_path() -> str:
    result = _git("config", "--get", "core.hooksPath")
    return result.stdout.strip() if result.returncode == 0 else ""


def _is_executable(path: Path) -> bool:
    if os.name == "nt":
        return True
    return bool(path.stat().st_mode & stat.S_IXUSR)


def check() -> list[str]:
    problems: list[str] = []
    if not HOOKS_DIR.is_dir():
        return [f"缺少钩子目录 {HOOKS_DIR.relative_to(ROOT)}"]
    for name in HOOK_NAMES:
        path = HOOKS_DIR / name
        if not path.exists():
            problems.append(f"缺少钩子 {path.relative_to(ROOT)}")
        elif not _is_executable(path):
            problems.append(f"钩子 {path.relative_to(ROOT)} 不可执行")
    configured = current_hooks_path()
    if configured != ".githooks":
        problems.append(f"core.hooksPath 是 {configured or '（未设置）'}，应为 .githooks")
    return problems


def install() -> int:
    if not HOOKS_DIR.is_dir():
        print(f"缺少钩子目录 {HOOKS_DIR}", file=sys.stderr)
        return 1
    _git("config", "core.hooksPath", ".githooks")
    if os.name != "nt":
        for name in HOOK_NAMES:
            path = HOOKS_DIR / name
            if path.exists():
                path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    problems = check()
    if problems:
        print("\n".join(problems))
        print("\n钩子安装不完整", file=sys.stderr)
        return 1
    print("钩子已安装：core.hooksPath = .githooks")
    print("  pre-commit  跑 fast 层（秒级：ruff + 凭据形状）")
    print("  pre-push    跑 full 层（本地门禁清单）")
    print("跳过本层：SKIP_HOOKS=1")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="安装本地 git 钩子")
    parser.add_argument("--check", action="store_true", help="只检查状态，不修改")
    args = parser.parse_args()
    if args.check:
        problems = check()
        if problems:
            print("\n".join(problems))
            print("\n钩子未就绪：运行 python scripts/install_hooks.py 安装", file=sys.stderr)
            return 1
        print("钩子已就绪")
        return 0
    return install()


if __name__ == "__main__":
    raise SystemExit(main())
