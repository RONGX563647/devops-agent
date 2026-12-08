from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import arch_metrics

ROOT = Path(__file__).resolve().parents[1]
ARCHITECTURE = ROOT / "config" / "architecture.yaml"
BASELINE = ROOT / "config" / "arch-baseline.json"

_LOWER_IS_BETTER = (
    "root_modules",
    "module_scc_count_gt1",
    "module_scc_max_size",
    "deep_imports",
    "deep_import_pairs",
    "apirouters_outside_adapters",
    "max_module_deps",
    "fragment_files",
    "fragment_non_init",
    "generic_names",
    "files_over_hard",
    "framework_files",
    "framework_import_sites",
    "framework_private_refs",
    "max_repository_files",
)

_HIGHER_IS_BETTER = ("packages_with_all",)


def _load_config() -> dict:
    import yaml

    return yaml.safe_load(ARCHITECTURE.read_text(encoding="utf-8")) or {}


def _load_baseline() -> dict:
    if not BASELINE.exists():
        return {}
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def _module_rule_failures(config: dict) -> list[str]:
    if not config.get("migration", {}).get("enforce_module_rules"):
        return []
    modules: dict[str, dict] = config.get("modules", {})
    rings = {name: int(spec.get("ring", 99)) for name, spec in modules.items()}
    deps = {name: set(spec.get("deps", [])) for name, spec in modules.items()}
    failures: set[str] = set()
    for source, ref in arch_metrics.collect_imports():
        parts = ref.parts
        if len(parts) < 2:
            continue
        target = parts[1]
        if target == source or source not in modules or target not in modules:
            continue
        if "*" not in deps[source] and target not in deps[source]:
            failures.add(f"{source} -> {target} 未在 architecture.yaml 声明（规则 D1）")
        elif rings[target] > rings[source]:
            failures.add(
                f"{source}(ring {rings[source]}) -> {target}(ring {rings[target]})"
                " 依赖方向反了（规则 D1）"
            )
    return sorted(failures)


def _public_api_failures(config: dict) -> list[str]:
    if not config.get("migration", {}).get("enforce_public_api"):
        return []
    modules: set[str] = set(config.get("modules", {}))
    cache: dict[str, set[str] | None] = {}
    failures: set[str] = set()
    for source, ref in arch_metrics.collect_imports():
        parts = ref.parts
        if len(parts) < 2:
            continue
        target = parts[1]
        if target == source or source not in modules or target not in modules:
            continue

        if source in arch_metrics.COMPOSITION_ROOTS:
            continue
        if target not in cache:
            cache[target] = arch_metrics.public_api(arch_metrics.SRC / target)
        api = cache[target]
        if api is None:
            failures.add(f"devops_agent.{target}: 缺少 __all__（规则 D3）")
            continue
        for name in ref.names:
            if name != "*" and name not in api:
                failures.add(f"{source} import {target}.{name} 不在 __all__（规则 D3）")
    return sorted(failures)


def _head_sha() -> str:
    import subprocess

    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _write_baseline(metrics: dict) -> None:
    payload = {"measured_at": f"main@{_head_sha()}", "architecture": metrics}
    BASELINE.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"wrote {BASELINE.relative_to(ROOT)}")


def _compare(current: dict, baseline: dict) -> list[str]:
    failures: list[str] = []
    for key in _LOWER_IS_BETTER:
        allowed = baseline.get(key)
        if allowed is None:
            continue
        value = int(current[key])
        if value > allowed:
            failures.append(f"{key}: {value} > 基线 {allowed}")
    for key in _HIGHER_IS_BETTER:
        required = baseline.get(key)
        if required is None:
            continue
        value = int(current[key])
        if value < required:
            failures.append(f"{key}: {value} < 基线 {required}")

    for key, value in current.items():
        if not key.startswith("fanout_"):
            continue
        allowed = baseline.get(key)
        if allowed is not None and int(value) > int(allowed):
            failures.append(f"{key}: {value} > 基线 {allowed}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="架构棘轮校验（模块图 / 深导入 / HTTP 归属）")
    parser.add_argument("--write-baseline", action="store_true", help="用当前测量值覆盖基线")
    parser.add_argument("--verbose", action="store_true", help="输出 SCC 成员与明细")
    args = parser.parse_args()

    config = _load_config()
    metrics = arch_metrics.measure_architecture(config=config)
    if args.write_baseline:
        _write_baseline(metrics)
        return 0

    limits = config.get("limits", {})
    fanout_targets = {
        "fanout_" + rel.replace("/", "_").replace("-", "_"): target
        for rel, target in config.get("subpackage_fanout", {}).items()
    }
    baseline = _load_baseline().get("architecture", {})
    failures = _compare(metrics, baseline)
    failures.extend(_module_rule_failures(config))
    failures.extend(_public_api_failures(config))
    failures.extend(arch_metrics.table_write_violations(config))

    print("architecture metrics:")
    for key, value in metrics.items():
        if key == "module_scc_members":
            continue
        target = limits.get(key, fanout_targets.get(key))
        suffix = f" (目标 {target})" if target is not None else ""
        print(f"  {key}: {value}{suffix}")
    stale = arch_metrics.stale_table_exceptions(config)
    if stale:
        print("\n表归属例外已失效：", file=sys.stderr)
        for item in stale:
            print(f"  warning: {item}", file=sys.stderr)
    if args.verbose and metrics["module_scc_members"]:
        print(f"  scc members: {', '.join(metrics['module_scc_members'])}")

    if failures:
        print("\n架构指标回退：", file=sys.stderr)
        for item in failures:
            print(f"  error: {item}", file=sys.stderr)
        print("只能向目标方向调整；迁移完成后用 --write-baseline 下调基线。", file=sys.stderr)
        return 1
    print(f"architecture ratchet: ok (baseline keys={len(baseline)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
