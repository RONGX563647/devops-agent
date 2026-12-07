from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import maintainability
import yaml

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "config" / "maintainability-baseline.json"
GATES = ROOT / "config" / "gates.yaml"


def _limits() -> tuple[float, int]:
    data = yaml.safe_load(GATES.read_text(encoding="utf-8")) or {}
    quality = data.get("quality_gates", {})
    return (
        float(quality.get("maintainability_min", 20)),
        int(quality.get("max_methods_per_class", 20)),
    )


def _load() -> dict[str, dict[str, float | int]]:
    if not BASELINE.exists():
        return {}
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    return {str(path): dict(score) for path, score in (data.get("files") or {}).items()}


def _write(measured: dict[str, dict[str, float | int]], floor: float, limit: int) -> None:
    failures = maintainability.over_method_limit(limit=limit)
    files = {path: score for path, score in sorted(measured.items()) if score["mi"] < floor}
    payload = {
        "description": (
            "结构可维护性指数基线（注释不参与评分）：MI 只允许上升；"
            "达到下限的文件从基线删除，防止基线腐烂。"
        ),
        "min": floor,
        "max_methods_per_class": limit,
        "files": files,
        "method_limit_exempt": [
            {"file": path, "class": name, "methods": count} for path, name, count in failures
        ],
    }
    BASELINE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {BASELINE.relative_to(ROOT)} ({len(files)} files below {floor})")


def _check(
    measured: dict[str, dict[str, float | int]],
    baseline: dict[str, dict[str, float | int]],
    floor: float,
    method_failures: list[tuple[str, str, int]],
    method_exempt: set[tuple[str, str]],
) -> list[str]:
    failures: list[str] = []
    for path, score in sorted(measured.items()):
        allowed = baseline.get(path)
        value = float(score["mi"])
        if value < floor:
            if allowed is None:
                failures.append(f"{path}: MI {value} < {floor}（新增低分文件）")
            elif value < float(allowed["mi"]):
                failures.append(f"{path}: MI {value} < 基线 {allowed['mi']}（可维护性下降）")
            elif value > float(allowed["mi"]):
                failures.append(
                    f"{path}: MI {value} > 基线 {allowed['mi']}，请更新基线（欠债已还）"
                )
    for path in sorted(baseline):
        current = measured.get(path)
        if current is None:
            failures.append(f"{path}: 文件已删除，请从基线删除该行")
        elif float(current["mi"]) >= floor:
            failures.append(f"{path}: MI 已升到 {current['mi']}（下限 {floor}），请从基线删除该行")
    for path, name, count in method_failures:
        if (path, name) not in method_exempt:
            failures.append(f"{path}: {name} 有 {count} 个方法（上限 20）")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="结构可维护性指数棘轮")
    parser.add_argument("--write-baseline", action="store_true", help="用当前实测值覆盖基线")
    args = parser.parse_args()

    floor, method_limit = _limits()
    measured = maintainability.measure()
    method_failures = maintainability.over_method_limit(limit=method_limit)
    if args.write_baseline:
        _write(measured, floor, method_limit)
        return 0

    baseline = _load()
    raw = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    exempt = {
        (str(item["file"]), str(item["class"])) for item in (raw.get("method_limit_exempt") or [])
    }
    failures = _check(measured, baseline, floor, method_failures, exempt)

    lowest = min((float(score["mi"]) for score in measured.values()), default=0.0)
    for exempt_file in sorted(raw.get("method_limit_exempt") or [], key=lambda x: -x["methods"]):
        print(
            f"note: {exempt_file['file']}: {exempt_file['class']} "
            f"{exempt_file['methods']} methods（存量豁免，只能下降）"
        )
    if failures:
        print("\n".join(f"error: {item}" for item in failures), file=sys.stderr)
        print(f"\n共 {len(failures)} 处不达标；拆分后运行 --write-baseline。", file=sys.stderr)
        return 1
    print(
        f"maintainability: ok (floor={floor}, lowest={lowest}, "
        f"baseline={len(baseline)}, method_exempt={len(exempt)})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
