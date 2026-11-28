"""单文件内聚棘轮：公开符号、导入边、碎片文件与泛化命名。

与 `check_architecture.py` 共用 `arch_metrics` 的算法，读同一份基线
（`config/arch-baseline.json` 的 `cohesion` 段）。迁移期只允许指标下降：

- 单文件公开顶层符号数与导入边数不得超过基线；
- <60 行的非 `__init__` 碎片文件、`api.py` 类泛化命名不得增加；
- 超过软线 / 硬线的文件数不得增加（软线同时作为「建议关注」输出）。

`--show-suggestions` 额外打印建议合并的纯转发文件清单。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import arch_metrics

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "config" / "arch-baseline.json"
ARCHITECTURE = ROOT / "config" / "architecture.yaml"

_LOWER_IS_BETTER = (
    "max_public_symbols_per_file",
    "max_import_edges_per_file",
    "files_over_hard",
    "fragment_non_init",
    "generic_names",
)


def _load_limits() -> dict:
    import yaml

    data = yaml.safe_load(ARCHITECTURE.read_text(encoding="utf-8")) or {}
    return data.get("limits", {})


def _load_baseline() -> dict:
    if not BASELINE.exists():
        return {}
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def _write_baseline(cohesion: dict) -> None:
    payload = _load_baseline()
    payload["measured_at"] = "main@f53b9ce"
    payload["cohesion"] = {key: value for key, value in cohesion.items() if key != "files"}
    BASELINE.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {BASELINE.relative_to(ROOT)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="单文件内聚棘轮（公开符号 / 导入边 / 碎片）")
    parser.add_argument("--write-baseline", action="store_true", help="用当前测量值覆盖内聚基线")
    parser.add_argument("--show-suggestions", action="store_true", help="打印建议合并的转发文件")
    parser.add_argument("--top", type=int, default=10, help="明细输出的条数")
    args = parser.parse_args()

    limits = _load_limits()
    cohesion = arch_metrics.measure_cohesion(
        soft=int(limits.get("soft_lines", 800)),
        hard=int(limits.get("hard_lines", 1200)),
    )
    summary = {key: value for key, value in cohesion.items() if key != "files"}
    if args.write_baseline:
        _write_baseline(cohesion)
        return 0

    baseline = _load_baseline().get("cohesion", {})
    failures: list[str] = []
    for key in _LOWER_IS_BETTER:
        allowed = baseline.get(key)
        if allowed is None:
            continue
        value = int(summary[key])
        if value > allowed:
            failures.append(f"{key}: {value} > 基线 {allowed}")

    print("cohesion metrics:")
    for key, value in summary.items():
        target = limits.get(key)
        suffix = f" (目标 {target})" if target is not None else ""
        print(f"  {key}: {value}{suffix}")

    ranked = sorted(
        (item for item in cohesion["files"] if not item["path"].endswith("__init__.py")),
        key=lambda item: item["lines"],
    )
    print(f"\n最小的 {args.top} 个文件（<60 行建议合并或说明独立契约）：")
    for item in ranked[: args.top]:
        tag = " [仅转发]" if item["forwarder"] else ""
        print(f"  {item['lines']:>3} 行  {item['path']}{tag}")
    if args.show_suggestions:
        forwarders = [
            item["path"]
            for item in cohesion["files"]
            if item["forwarder"] and not item["path"].endswith("__init__.py")
        ]
        print(f"\n纯转发文件 {len(forwarders)} 个：")
        for path in forwarders:
            print(f"  {path}")

    if failures:
        print("\n内聚指标回退：", file=sys.stderr)
        for item in failures:
            print(f"  error: {item}", file=sys.stderr)
        print("不得新增碎片/泛化命名；拆分时用 --write-baseline 下调基线。", file=sys.stderr)
        return 1
    print(f"cohesion ratchet: ok (baseline keys={len(baseline)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
