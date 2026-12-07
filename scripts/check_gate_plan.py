#!/usr/bin/env python3

from __future__ import annotations

import sys

import yaml
from gate_plan import ROOT, gates_by_id, load_plan

WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
AGENTS = ROOT / "AGENTS.md"

_NON_GATE_MARKERS = (
    "pip install",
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
    return not any(marker in run for marker in _NON_GATE_MARKERS)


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


def _agents_ids() -> set[str]:
    text = AGENTS.read_text(encoding="utf-8")
    return {gate_id for gate_id in _plan_ids() if gate_id in text}


def _plan_ids() -> set[str]:
    return set(gates_by_id(load_plan()))


def main() -> int:
    plan = gates_by_id(load_plan())
    if not plan:
        print("门禁清单为空或缺失：config/gate-plan.yaml", file=sys.stderr)
        return 1

    failures: list[str] = []
    steps = _workflow_steps()
    step_names = {name for name, _ in steps}

    for name, run in steps:
        if name not in plan:
            failures.append(f"CI step {name!r} 不在 config/gate-plan.yaml 里：{run[:60]}")

    for gate_id, gate in plan.items():
        if gate.ci and gate_id not in step_names:
            failures.append(f"门禁 {gate_id!r} 标了 ci: true，但 CI workflow 里没有这个 step")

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
