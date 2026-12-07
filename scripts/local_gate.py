#!/usr/bin/env python3
"""本地门禁执行器 —— pre-commit 与 pre-push 共用。

为什么是脚本而不是把命令直接写进 hook：门禁清单在 `config/gate-plan.yaml`
（唯一事实来源），hook 只是「按档位跑清单」的薄壳。清单改了，hook 不用改。

三条硬约束：

1. **解释器解析**：worktree 里没有 `.venv`（见 AGENTS.md 注 1），所以按
   「主仓库 `.venv` → PATH 上的 python」顺序找。**找不到就明确报错并跳过**，
   绝不静默放行 —— 静默放行的门禁等于没有门禁。
2. **暂存态只看已暂存文件**：pre-commit 跑 `ruff check <已暂存的 .py>`，
   不是全仓。全仓扫描要么慢，要么把未完成改动的错误算到这次提交头上。
3. **失败信息可执行**：报「哪个门禁失败了、怎么手动跑」，而不是甩一段栈。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gate_plan import ROOT, Gate, load_plan, local_gates

#: 解释器找不到时的退出码：与「门禁不通过」区分开，便于 hook 决定是跳过还是拦。
EXIT_NO_INTERPRETER = 3


def _main_repo_venv() -> Path | None:
    """主仓库的 `.venv`（worktree 里没有自己的）。"""
    for candidate in (ROOT.parent / ".venv", ROOT / ".venv"):
        if candidate.is_dir():
            return candidate
    return None


def find_python() -> str | None:
    """按「主仓库 .venv → PATH」的顺序找 Python 解释器。"""
    venv = _main_repo_venv()
    if venv is not None:
        for relative in (Path("Scripts/python.exe"), Path("bin/python")):
            path = venv / relative
            if path.exists():
                return str(path)
    return shutil.which("python3") or shutil.which("python")


def find_tool(name: str, python: str) -> str | None:
    """找一个工具：先主仓库 `.venv/Scripts`（Windows）或 `.venv/bin`（POSIX），再 PATH。

    Windows 上 `npm` / `npx` 是 `.CMD` 后缀，`shutil.which` 能按 PATHEXT 找到
    `npm.CMD`，但按字面名 `npm` 去找文件会落空 —— 所以 `.exe` / `.cmd` 都试。
    """
    venv = _main_repo_venv()
    if venv is not None:
        for relative in (
            Path("Scripts") / f"{name}.exe",
            Path("Scripts") / f"{name}.cmd",
            Path("bin") / name,
        ):
            path = venv / relative
            if path.exists():
                return str(path)
    return shutil.which(name)


def resolve_argv(argv: tuple[str, ...], python: str) -> list[str] | None:
    """把清单里的 argv 解析成可执行命令；解释器/工具找不到时返回 None。

    `npm` / `node` 也要 `which`：Windows 上它们是 `npm.CMD`，`subprocess`
    不带 `shell=True` 时按字面名 `npm` 找不到（WinError 2）。
    """
    resolved: list[str] = []
    for index, item in enumerate(argv):
        if item == "python":
            resolved.append(python)
        elif index == 0 and item not in {"python"}:
            tool = find_tool(item, python)
            if tool is None:
                return None
            resolved.append(tool)
        else:
            resolved.append(item)
    return resolved


def staged_files(root: Path, pattern: str) -> list[str]:
    """已暂存（新增或修改）且命中模式的文件；相对仓库根。"""
    result = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=root,
        check=False,
    )
    if result.returncode != 0:
        return []
    from fnmatch import fnmatch

    names = [name for name in result.stdout.split("\0") if name]
    return sorted(name for name in names if fnmatch(name, pattern))


def _run(gate: Gate, argv: list[str], root: Path) -> tuple[bool, str]:
    cwd = root / gate.cwd if gate.cwd else root
    env = dict(os.environ)
    # worktree 里 `pip install -e` 的 .pth 指向主仓库的 src/：不加 PYTHONPATH
    # 的话，跑的是主仓库的源码而不是这次改动的（AGENTS.md 注 2）。
    src = str(root / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        result = subprocess.run(
            argv,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        return False, f"{type(exc).__name__}: {exc}"
    output = (result.stdout or "") + (result.stderr or "")
    return result.returncode == 0, output.strip()


def _report(gate: Gate, ok: bool, output: str) -> None:
    if ok:
        print(f"  [ok] {gate.id}")
        return
    print(f"  [FAIL] {gate.id}", file=sys.stderr)
    if output:
        print(output, file=sys.stderr)
    print(
        f"  手动复现：cd {ROOT} && {' '.join(gate.argv)}",
        file=sys.stderr,
    )


def run_tier(tier: str, root: Path) -> int:
    """跑某个本地档位的全部门禁；返回进程退出码。

    门禁之间没有依赖，所以**并发**跑：墙钟由最慢的那一项决定，而不是它们的总和。
    串行时 full 档约 40 秒（最慢的是 memory eval 的 13 秒）；并发后接近 15 秒。
    """
    gates = local_gates(load_plan(), tier)
    if not gates:
        print(f"门禁清单里没有 local: {tier} 的门禁", file=sys.stderr)
        return 1
    python = find_python()
    if python is None:
        print(
            "找不到 Python 解释器：装好主仓库 .venv 或把 python 放进 PATH。\n"
            f"本次跳过 {tier} 层门禁（{len(gates)} 项）——注意这不等于通过。",
            file=sys.stderr,
        )
        return EXIT_NO_INTERPRETER

    failures = 0
    skipped = 0
    with ThreadPoolExecutor(max_workers=min(len(gates), 8)) as pool:
        futures = []
        for gate in gates:
            argv = gate.argv
            if gate.staged:
                if gate.staged_files:
                    # 工具接受文件列表（ruff）：只查命中的已暂存文件。
                    files = staged_files(root, gate.staged_files)
                    if not files:
                        print(f"  [skip] {gate.id}（没有匹配的已暂存文件）")
                        continue
                    argv = gate.staged_argv + tuple(files)
                else:
                    # 工具自己看暂存区（check_secrets.py --staged）：不追加文件。
                    argv = gate.staged_argv
            resolved = resolve_argv(argv, python)
            if resolved is None:
                print(f"  [skip] {gate.id}（找不到 {argv[0]}）", file=sys.stderr)
                skipped += 1
                continue
            futures.append((gate, pool.submit(_run, gate, resolved, root)))
        # 报告顺序按清单顺序，读日志时不用在并发输出里找
        for gate, future in futures:
            ok, output = future.result()
            _report(gate, ok, output)
            if not ok:
                failures += 1
    if failures:
        print(f"\n{tier} 层门禁：{failures} 项未通过", file=sys.stderr)
        return 1
    if skipped:
        print(f"\n{tier} 层门禁：{skipped} 项因缺工具被跳过（不算通过）", file=sys.stderr)
        return EXIT_NO_INTERPRETER
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="按 config/gate-plan.yaml 跑本地门禁")
    parser.add_argument(
        "tier", choices=["fast", "full"], help="fast 进 pre-commit，full 进 pre-push"
    )
    parser.add_argument("--root", default=str(ROOT), help="仓库根（默认脚本所在仓库）")
    args = parser.parse_args()
    return run_tier(args.tier, Path(args.root).resolve())


if __name__ == "__main__":
    raise SystemExit(main())
