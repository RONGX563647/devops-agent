from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "config" / "size-baseline.json"
GATES = ROOT / "config" / "gates.yaml"
BACKEND_PATTERNS = ("src/**/*.py",)
FRONTEND_PATTERNS = ("web/src/**/*.ts", "web/src/**/*.tsx")


def _gates() -> tuple[int, int, int]:
    data = yaml.safe_load(GATES.read_text(encoding="utf-8")) or {}
    quality = data.get("quality_gates", {})
    frontend = data.get("frontend_gates", {})
    return (
        int(quality.get("soft_lines", 800)),
        int(quality.get("hard_lines", 1200)),
        int(frontend.get("max_lines", 500)),
    )


def _is_test(path: Path) -> bool:
    return path.name.endswith((".test.ts", ".test.tsx")) or "tests" in path.parts


def _count(path: Path) -> int:
    with path.open(encoding="utf-8", errors="ignore") as handle:
        return sum(1 for _ in handle)


def _check(
    files: list[Path], default_limit: int, baseline: dict[str, int]
) -> tuple[list[str], list[str]]:
    violations: list[str] = []
    notices: list[str] = []
    for path in files:
        if _is_test(path):
            continue
        rel = path.relative_to(ROOT).as_posix()
        lines = _count(path)
        allowed = baseline.get(rel, default_limit)
        if lines > allowed:
            kind = "存量基线，只能下降" if rel in baseline else "新文件上限"
            violations.append(f"{rel}: {lines} 行，超过允许的 {allowed} 行（{kind}）")
        elif rel in baseline and lines < baseline[rel]:
            notices.append(f"{rel}: {lines} 行，基线 {baseline[rel]}，请同步下调")
    return violations, notices


def main() -> int:
    soft, hard, frontend_limit = _gates()
    baseline: dict[str, int] = json.loads(BASELINE.read_text(encoding="utf-8"))
    seen: set[str] = set()

    backend_files = [path for pattern in BACKEND_PATTERNS for path in ROOT.glob(pattern)]
    frontend_files = [path for pattern in FRONTEND_PATTERNS for path in ROOT.glob(pattern)]
    for path in backend_files + frontend_files:
        seen.add(path.relative_to(ROOT).as_posix())

    violations, notices = _check(backend_files, hard, baseline)
    frontend_violations, frontend_notices = _check(frontend_files, frontend_limit, baseline)
    violations.extend(frontend_violations)
    notices.extend(frontend_notices)

    for path in backend_files:
        rel = path.relative_to(ROOT).as_posix()
        lines = _count(path)
        if soft < lines <= baseline.get(rel, hard):
            notices.append(f"{rel}: {lines} 行，超过软线 {soft}（允许，但需保持内聚）")

    for rel in baseline:
        if rel not in seen:
            notices.append(f"{rel}: 基线条目已失效，请删除")

    for notice in notices:
        print(f"note: {notice}")
    if violations:
        print("\n".join(f"error: {item}" for item in violations), file=sys.stderr)
        print(
            f"\n共 {len(violations)} 个文件超限。请拆分职责，或登记到 config/size-baseline.json。",
            file=sys.stderr,
        )
        return 1
    print(
        "file size ratchet: ok "
        f"(backend={soft}/{hard}, frontend={frontend_limit}, baseline={len(baseline)})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
