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
