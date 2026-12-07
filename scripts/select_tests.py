#!/usr/bin/env python3
"""按改动挑测试：只跑受影响的那部分，而不是全量。

为什么需要：全量 pytest 要两分半（本地 Windows 上更久），放进 pre-push 会让
每次推送都付两分半 —— 那等于没有门禁（人会开始 `--no-verify`）。挑子集能把
常态压到几秒，只有「改了什么会影响全局」时才回退全量。

判据是**文件级导入图**而不是模块名：一个测试如果（直接或间接）import 了被改的
文件，它就可能失效。文件级比模块级精确得多 —— 改 `input/pipeline/detect.py`
只会命中真正 import 它的测试，而不是整个 `input` 包的下游。

三档回退，宁可多跑不可漏跑：

1. 改动落在 `src/devops_agent/**` → 跑导入图命中的测试；
2. 改动落在 `tests/**` → 跑被改的测试文件本身；
3. 其它（脚本 / 配置 / 文档 / 前端）→ 若可能影响 Python 行为就全量，否则跳过。

「可能影响」的口径写死在 `AFFECTS_PYTHON` 里：改到 `pyproject.toml`、CI 配置或
门禁脚本都要全量 —— 这些改动的影响面无法从导入图推出来。
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
TESTS = ROOT / "tests"
PACKAGE = "devops_agent"

#: 改了这些文件时必须全量跑：它们的影响面不在导入图里。
AFFECTS_PYTHON = (
    "pyproject.toml",
    "setup.cfg",
    "conftest.py",
    ".github/workflows/",
    "config/",
)

#: `config/` 里这些是**门禁基线**（阈值与豁免表），产品代码不读它们：
#: 改了只影响门禁自身的判定，不影响任何 Python 行为 → 不必全量。
CONFIG_BASELINES = (
    "config/arch-baseline.json",
    "config/complexity-baseline.json",
    "config/dependency-baseline.json",
    "config/gate-plan.yaml",
    "config/size-baseline.json",
)

#: 改了这些就不用跑 Python 测试。
PYTHON_IRRELEVANT = (
    "web/",
    "docs/",
    "skills/",
    "eval/",
    ".vscode/",
    ".githooks/",
)

#: 总是要跑的用例：它们扫全仓源码树，断言的是「仓库整体性质」，
#: 不依赖任何单个模块 —— 导入图看不见它们，改任何文件都得过。
ALWAYS_RUN = (
    "tests/unit/test_memory_policy_contract.py",
    "tests/unit/test_turn_boundary_single_source.py",
    "tests/unit/test_redaction_repo_scan.py",
)


def _script_tests(name: str) -> list[str]:
    """`scripts/check_secrets.py` → `tests/unit/test_check_secrets.py`。

    门禁脚本的测试用 `importlib` 按路径加载脚本，导入图看不见这层关系，
    但命名是对应的：脚本名加 `test_` 前缀就是它的测试。
    """
    stem = Path(name).stem
    candidate = f"tests/unit/test_{stem}.py"
    return [candidate] if (ROOT / candidate).is_file() else []


class UnknownBase(RuntimeError):
    """基准分支不存在：没法判断改动范围 → 必须全量。"""


def changed_files(base: str) -> list[str]:
    """相对 base 分支改动的文件（已提交 + 未提交 + 未跟踪）。"""
    check = subprocess.run(
        ["git", "rev-parse", "--verify", f"{base}^{{commit}}"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    if check.returncode != 0:
        raise UnknownBase(f"基准 {base} 不存在")
    files: set[str] = set()
    for args in (
        ["git", "diff", "--name-only", base],
        ["git", "diff", "--name-only", "HEAD"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    ):
        result = subprocess.run(args, capture_output=True, text=True, cwd=ROOT, check=False)
        files.update(name for name in result.stdout.split("\n") if name)
    return sorted(files)


def _module_path(name: str) -> str | None:
    """`devops_agent.input.pipeline.detect` → 源码文件相对路径。"""
    if not name.startswith(f"{PACKAGE}."):
        return None
    parts = name.split(".")
    candidate = SRC.joinpath(*parts)
    if candidate.with_suffix(".py").is_file():
        return candidate.with_suffix(".py").relative_to(ROOT).as_posix()
    if (candidate / "__init__.py").is_file():
        return (candidate / "__init__.py").relative_to(ROOT).as_posix()
    return None


def _package_of(path: Path) -> str:
    """文件所属的包（点分路径），用于解析相对 import。"""
    rel = path.relative_to(SRC).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _resolve_relative(path: Path, level: int, module: str | None) -> str | None:
    """`from . import x` / `from ..y import z` → 绝对模块名。

    相对 import 在本仓库大量使用（`input/pipeline/__init__.py` 逐个 re-export
    子模块）。不解析它们，导入图就断了：改 `detect.py` 会一个测试都命中不了。
    """
    parts = _package_of(path).split(".")
    if level > 1:
        parts = parts[: len(parts) - (level - 1)]
    if module:
        parts.append(module)
    return ".".join(parts)


def _imported_files(path: Path) -> set[str]:
    """文件 import 的源码文件（含 `from 包 import 名字` 指向的子模块）。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError):
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = _module_path(alias.name)
                if target:
                    found.add(target)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                absolute = _resolve_relative(path, node.level, node.module)
                target = _module_path(absolute) if absolute else None
                if target:
                    found.add(target)
                for alias in node.names:
                    sub = _module_path(f"{absolute}.{alias.name}") if absolute else None
                    if sub:
                        found.add(sub)
                continue
            if not node.module:
                continue
            target = _module_path(node.module)
            if target:
                found.add(target)
            for alias in node.names:
                sub = _module_path(f"{node.module}.{alias.name}")
                if sub:
                    found.add(sub)
    return found


def _source_files() -> list[Path]:
    return sorted(path for path in SRC.rglob("*.py") if "__pycache__" not in path.parts)


def _dependency_map() -> dict[str, set[str]]:
    """源码文件 → 它直接 import 的源码文件。"""
    return {path.relative_to(ROOT).as_posix(): _imported_files(path) for path in _source_files()}


def _closure(graph: dict[str, set[str]], start: str) -> set[str]:
    """从 start 出发能到达的所有文件（含自身）。"""
    seen: set[str] = set()
    stack = [start]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(graph.get(current, set()) - seen)
    return seen


def _test_dependencies(graph: dict[str, set[str]]) -> dict[str, set[str]]:
    """测试文件 → 它（传递地）依赖的全部源码文件。"""
    deps: dict[str, set[str]] = {}
    for path in sorted(TESTS.rglob("test_*.py")):
        direct = _imported_files(path)
        collected: set[str] = set(direct)
        for module in direct:
            collected |= _closure(graph, module)
        deps[path.relative_to(ROOT).as_posix()] = collected
    return deps


#: 挑选结果的三种模式。
MODE_NONE = "none"
MODE_SUBSET = "subset"
MODE_ALL = "all"


def select(base: str) -> tuple[str, list[str], str]:
    """返回 `(模式, 测试文件, 理由)`。

    模式是 `none`（不用跑）/ `subset`（跑列出的文件）/ `all`（全量）。
    「挑不出」必须显式表达成 `all` —— 把它当成「不用跑」会让门禁静默放行。
    """
    try:
        files = changed_files(base)
    except UnknownBase as exc:
        return MODE_ALL, ["tests"], f"{exc} → 全量"
    if not files:
        return MODE_NONE, [], "没有改动"

    src_changed = {name for name in files if name.startswith("src/devops_agent/")}
    test_changed = {name for name in files if name.startswith("tests/")}
    script_changed = [name for name in files if name.startswith("scripts/")]
    other = [
        name
        for name in files
        if name not in src_changed and name not in test_changed and name not in script_changed
    ]

    forced = [
        name for name in other if name.startswith(AFFECTS_PYTHON) and name not in CONFIG_BASELINES
    ]
    if forced:
        return MODE_ALL, ["tests"], f"改到 {forced[0]}，影响面无法从导入图推出 → 全量"

    script_tests: set[str] = set()
    for name in script_changed:
        script_tests.update(_script_tests(name))

    if not src_changed and not test_changed and not script_changed:
        harmless = [
            name for name in other if name.startswith(PYTHON_IRRELEVANT) or name in CONFIG_BASELINES
        ]
        if harmless and len(harmless) == len(other):
            return MODE_NONE, [], f"只改了 {harmless[0]} 之类的文件 → 不影响 Python 测试"
        return MODE_ALL, ["tests"], f"改动不涉及 Python：{', '.join(other[:3])} → 全量"

    if src_changed:
        graph = _dependency_map()
        deps = _test_dependencies(graph)
        hit = {test for test, files_dep in deps.items() if files_dep & src_changed}
        picked = sorted(hit | test_changed | script_tests | set(ALWAYS_RUN))
        return (
            MODE_SUBSET,
            picked,
            f"改到 {len(src_changed)} 个文件，命中 {len(picked)} 个测试文件",
        )

    picked = sorted(set(test_changed) | script_tests | set(ALWAYS_RUN))
    return MODE_SUBSET, picked, f"只改了 {len(test_changed) + len(script_changed)} 个测试/脚本文件"


def main() -> int:
    parser = argparse.ArgumentParser(description="按改动挑要跑的测试")
    parser.add_argument("--base", default="origin/main", help="对比基准分支")
    parser.add_argument("--all", action="store_true", help="忽略改动，跑全部测试")
    args = parser.parse_args()
    if args.all:
        print("全量测试")
        return 0
    mode, picked, reason = select(args.base)
    print(f"{reason}")
    if picked:
        print(" ".join(picked))
    return 0


if __name__ == "__main__":
    sys.exit(main())
