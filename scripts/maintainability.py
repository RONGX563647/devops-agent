from __future__ import annotations

import ast
import json
from pathlib import Path

from radon.metrics import mi_compute, mi_parameters

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "devops_agent"

Score = dict[str, float | int]


def structural(path: Path) -> Score:
    volume, complexity, sloc, _ = mi_parameters(path.read_text(encoding="utf-8"), True)
    return {
        "mi": round(mi_compute(volume, complexity, sloc, 0), 2),
        "volume": round(volume),
        "complexity": round(complexity),
        "sloc": round(sloc),
    }


def methods_per_class(path: Path) -> list[tuple[str, int]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            method_count = sum(
                1 for item in node.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
            )
            out.append((node.name, method_count))
    return out


def _relative(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def measure(src: Path = SRC) -> dict[str, Score]:
    return {_relative(path): structural(path) for path in sorted(src.rglob("*.py"))}


def over_method_limit(src: Path = SRC, limit: int = 20) -> list[tuple[str, str, int]]:
    found: list[tuple[str, str, int]] = []
    for path in sorted(src.rglob("*.py")):
        for name, method_count in methods_per_class(path):
            if method_count > limit:
                found.append((_relative(path), name, method_count))
    return found


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2, sort_keys=True))
