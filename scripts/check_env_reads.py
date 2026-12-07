"""禁止业务模块直读环境变量 —— 只允许 `config/environment.py` 一个入口。

为什么做成 AST 门禁而不是 Code Review 约定：`os.environ.get` 写起来太顺手，
一次“先读一下”就会绕过声明、类型解析、非法值统计与脱敏。这个脚本把规则变成
CI 可执行的事实：除 `devops_agent/config/` 外，出现 `os.environ` / `os.getenv`
即失败。

例外只有一类：`config/` 自身（Broker 必须读 `os.environ`）。动态名（provider
的 `env:NAME`）也走 Broker 的 `env_dynamic`，不构成例外。
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
ALLOWED = (SRC / "devops_agent" / "config",)


def _allowed(path: Path) -> bool:
    return any(path.is_relative_to(base) for base in ALLOWED)


def _env_reads(tree: ast.Module) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in {"environ", "getenv"}:
            value = node.value
            if isinstance(value, ast.Name) and value.id == "os":
                lines.append(node.lineno)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            func = node.func
            if func.attr in {"get", "getenv"}:
                owner = func.value
                if isinstance(owner, ast.Attribute) and owner.attr == "environ":
                    lines.append(node.lineno)
    return lines


def main() -> int:
    failures: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        if "__pycache__" in path.parts or _allowed(path):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:  # pragma: no cover - 语法错误由 ruff 先发现
            failures.append(f"{path.relative_to(ROOT)}: 无法解析（{exc}）")
            continue
        for line in _env_reads(tree):
            failures.append(
                f"{path.relative_to(ROOT)}:{line}: 禁止直读环境变量，"
                "请改用 devops_agent.config.environment 的 env_str/env_bool/..."
            )
    if failures:
        print("\n".join(failures))
        print(f"\n环境变量直读门禁：{len(failures)} 处违规")
        return 1
    print("env read gate: ok（业务模块无 os.environ 直读）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
