#!/usr/bin/env python3

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gate_plan import ROOT, Gate, load_plan, local_gates

EXIT_NO_INTERPRETER = 3

_GIT_LOCATION_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
)


def _child_env(root: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in _GIT_LOCATION_VARS}
    src = str(root / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _main_repo_venv() -> Path | None:
    for candidate in (ROOT.parent / ".venv", ROOT / ".venv"):
        if candidate.is_dir():
            return candidate
    for ancestor in ROOT.parents:
        venv = ancestor / ".venv"
        if venv.is_dir() and (ancestor / ".git").exists():
            return venv
    return None


def find_python() -> str | None:
    venv = _main_repo_venv()
    if venv is not None:
        for relative in (Path("Scripts/python.exe"), Path("bin/python")):
            path = venv / relative
            if path.exists():
                return str(path)
    return shutil.which("python3") or shutil.which("python")


def find_tool(name: str, python: str) -> str | None:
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
    result = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=root,
        env=_child_env(root),
        check=False,
    )
    if result.returncode != 0:
        return []
    from fnmatch import fnmatch

    names = [name for name in result.stdout.split("\0") if name]
    return sorted(name for name in names if fnmatch(name, pattern))


def _run(gate: Gate, argv: list[str], root: Path) -> tuple[bool, str]:
    cwd = root / gate.cwd if gate.cwd else root
    env = _child_env(root)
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
                    files = staged_files(root, gate.staged_files)
                    if not files:
                        print(f"  [skip] {gate.id}（没有匹配的已暂存文件）")
                        continue
                    argv = gate.staged_argv + tuple(files)
                else:
                    argv = gate.staged_argv
            resolved = resolve_argv(argv, python)
            if resolved is None:
                print(f"  [skip] {gate.id}（找不到 {argv[0]}）", file=sys.stderr)
                skipped += 1
                continue
            futures.append((gate, pool.submit(_run, gate, resolved, root)))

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
