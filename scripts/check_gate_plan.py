#!/usr/bin/env python3

from __future__ import annotations

import re
import sys
from typing import Any

import yaml
from gate_plan import ROOT, gates_by_id, load_plan

WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
AGENTS = ROOT / "AGENTS.md"

_NON_GATE_MARKERS = (
    "pip install",
    "uv sync",
    "uv venv",
    "uv pip install",
    "uv lock --check",
    "npm ci",
    "actions/checkout",
    "actions/setup-python",
    "actions/setup-node",
    "actions/upload-artifact",
    "汇总子门禁",
)


def _is_gate_step(name: str, run: str) -> bool:
    if not name or not run.strip():
        return False
    return not any(marker in f"{name}\n{run}" for marker in _NON_GATE_MARKERS)


def _workflow_steps() -> list[tuple[str, str]]:
    raw = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8")) or {}
    steps: list[tuple[str, str]] = []
    for job in (raw.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            name = str(step.get("name") or "")
            run = str(step.get("run") or "")
            if _is_gate_step(name, run):
                steps.append((name, run.strip()))
    return steps


def _aggregation_problems(raw: dict[str, Any]) -> list[str]:
    jobs = raw.get("jobs") or {}
    quality = jobs.get("quality")
    if not isinstance(quality, dict):
        return ["CI workflow 里没有 quality 汇总 job：分支保护的必需检查无处上报"]
    aggregated = {str(name) for name in quality.get("needs") or []}
    pending = set(jobs) - {"quality"}
    problems = [
        f"CI job {name!r} 没有被 quality 汇总，它的失败不会拦住合并"
        for name in sorted(pending - aggregated)
    ]
    problems += [
        f"quality.needs 里的 {name!r} 不是 CI job" for name in sorted(aggregated - set(jobs))
    ]
    return problems


def _agents_ids() -> set[str]:
    text = AGENTS.read_text(encoding="utf-8")
    return {gate_id for gate_id in _plan_ids() if gate_id in text}


def _plan_ids() -> set[str]:
    return set(gates_by_id(load_plan()))


def _gating_problems(raw: dict[str, Any]) -> list[str]:
    jobs = raw.get("jobs") or {}
    problems: list[str] = []
    for name in sorted(jobs):
        job = jobs[name]
        condition = str(job.get("if") or "")
        if "needs.changes.result" not in condition:
            continue
        if "!cancelled()" not in condition:
            problems.append(
                f"CI job {name!r} 的 if 缺 !cancelled()：GitHub 对带 needs 的 job 隐式追加"
                " success()，分类失败时下游仍会被跳过，fail-open 不成立"
            )
        if "!= 'false'" not in condition:
            problems.append(
                f"CI job {name!r} 的改动分类条件不是 fail-open："
                "写 == 'true' 会让分类输出为空时整条门禁静默跳过，"
                "应写成 outputs.<key> != 'false'"
            )
    return problems


def _filter_keys(raw: dict[str, Any]) -> set[str]:
    for job in (raw.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            if "paths-filter" not in str(step.get("uses") or ""):
                continue
            filters = (step.get("with") or {}).get("filters")
            if isinstance(filters, str):
                parsed = yaml.safe_load(filters) or {}
                return {str(key) for key in parsed}
    return set()


def _output_problems(raw: dict[str, Any]) -> list[str]:
    jobs = raw.get("jobs") or {}
    declared = {str(key) for key in (jobs.get("changes") or {}).get("outputs") or {}}
    filters = _filter_keys(raw)
    problems = [
        f"changes.outputs 里的 {key!r} 没有对应的 paths-filter 分类"
        for key in sorted(declared - filters)
    ]
    problems += [
        f"paths-filter 的 {key!r} 分类没有从 changes.outputs 暴露"
        for key in sorted(filters - declared)
    ]
    for name in sorted(jobs):
        condition = str(jobs[name].get("if") or "")
        referenced = set(re.findall(r"needs\.changes\.outputs\.([A-Za-z0-9_-]+)", condition))
        for key in sorted(referenced - declared):
            problems.append(
                f"CI job {name!r} 引用了未声明的改动分类 {key!r}："
                "未声明的输出恒为空，条件会退化成「永远跑」"
            )
    return problems


def main() -> int:
    plan = gates_by_id(load_plan())
    if not plan:
        print("门禁清单为空或缺失：config/gate-plan.yaml", file=sys.stderr)
        return 1

    failures: list[str] = []
    steps = _workflow_steps()
    step_names = {name for name, _ in steps}
    raw = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8")) or {}

    for name, run in steps:
        if name not in plan:
            failures.append(f"CI step {name!r} 不在 config/gate-plan.yaml 里：{run[:60]}")

    for gate_id, gate in plan.items():
        if gate.ci and gate_id not in step_names:
            failures.append(f"门禁 {gate_id!r} 标了 ci: true，但 CI workflow 里没有这个 step")

    failures.extend(_aggregation_problems(raw))
    failures.extend(_gating_problems(raw))
    failures.extend(_output_problems(raw))

    agents_text = AGENTS.read_text(encoding="utf-8")
    for gate_id, gate in plan.items():
        if gate_id not in agents_text:
            failures.append(f"AGENTS.md 没提到门禁 {gate_id!r}（{gate.description}）")

    if failures:
        print("\n".join(failures))
        print(f"\n门禁清单一致性：{len(failures)} 处不一致", file=sys.stderr)
        print("清单在 config/gate-plan.yaml；改门禁后同步改它与 AGENTS.md §2.2。")
        return 1
    print(f"门禁清单一致性：{len(plan)} 个门禁与 CI workflow、AGENTS.md 一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
