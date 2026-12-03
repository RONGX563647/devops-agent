"""架构棘轮：模块图、跨模块深导入、HTTP 归属与公共面覆盖率。

阈值来源有两份，职责不同：

- `config/architecture.yaml` 的 `limits` 是**最终目标**，在迁移阶段可能尚未达到；
- `config/arch-baseline.json` 是**当前基线**，只允许向目标方向变化（棘轮）。

因此本脚本在 Phase 0 及之后的每个迁移 PR 中都能通过，但任何让指标变差的改动都会
失败。`--write-baseline` 用于迁移完成后把基线手动下调（只能下降）。

失败信息直接给 `指标 当前 > 基线`，并在 `--verbose` 时附上 SCC 成员与超限文件。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import arch_metrics

ROOT = Path(__file__).resolve().parents[1]
ARCHITECTURE = ROOT / "config" / "architecture.yaml"
BASELINE = ROOT / "config" / "arch-baseline.json"

# 越低越好的指标：当前值大于基线即失败。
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
    # 框架表面：文件数 / import 点 / 私有路径，只能向 0 收敛。
    "framework_files",
    "framework_import_sites",
    "framework_private_refs",
    # Store 收口：单模块直接 import repository 的文件数。
    "max_repository_files",
)
# 越高越好的指标：当前值小于基线即失败（公共面只能扩大）。
_HIGHER_IS_BETTER = ("packages_with_all",)


def _load_config() -> dict:
    import yaml

    return yaml.safe_load(ARCHITECTURE.read_text(encoding="utf-8")) or {}


def _load_baseline() -> dict:
    if not BASELINE.exists():
        return {}
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def _module_rule_failures(config: dict) -> list[str]:
    """校验 `architecture.yaml` 的模块依赖方向；迁移期由开关控制。"""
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
    """跨模块 import 必须命中目标 `__all__`；迁移期由开关控制。"""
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
        # 组合根需要 import 各模块的内部适配器来装配，D3 只约束业务模块之间。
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
    """基线记录的 commit：手写 SHA 会过期，从 git 取当次真实值。"""
    import subprocess

    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _write_baseline(metrics: dict) -> None:
    payload = {"measured_at": f"main@{_head_sha()}", "architecture": metrics}
    BASELINE.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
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
    # 子包扇出是可配置键集，不能写死在 _LOWER_IS_BETTER 里。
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
