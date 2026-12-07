#!/usr/bin/env python3
"""门禁清单与 CI workflow 一致性 —— 防止「文档说一套、CI 跑另一套」。

为什么要有这个检查：门禁清单曾经只写在 AGENTS.md 与 ci.yml 两处手写文档里，
两边会漂移。实测漂移过一次：CI 加了三个 `scripts/check_*.py` 门禁，AGENTS.md
没跟上，于是「严格按 AGENTS.md 执行的 Agent」本地全绿、推到 CI 才红。

现在清单在 `config/gate-plan.yaml`（唯一事实来源），本脚本校验它与
`.github/workflows/ci.yml` 两边一致：

- CI 里的每个门禁 step 都必须在清单里（漏了 = 清单与实现分家）；
- 清单里标 `ci: true` 的每个门禁都必须在 CI 里（漏了 = 声称有门禁却没有）；
- AGENTS.md §2.2 必须提到清单里的每个门禁 id（漏了 = 人和 Agent 都看不到）。

清单里的命令本身不在这里比对 —— 命令由各门禁脚本自己负责，CI 里的命令
写法（`ruff check .` vs `python -m ruff check .`）本来就允许不同。
比对的是**门禁身份**，不是命令字符串。
"""

from __future__ import annotations

import sys

import yaml
from gate_plan import ROOT, gates_by_id, load_plan

WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
AGENTS = ROOT / "AGENTS.md"

#: CI 里出现但不是门禁的 step：环境准备与产物收集。
#: 它们跑的是「装依赖 / 装 action」，不是「检查代码」，不该进清单。
_NON_GATE_MARKERS = (
    "pip install",
    "npm ci",
    "actions/checkout",
    "actions/setup-python",
    "actions/setup-node",
    "actions/upload-artifact",
    # 汇总 job 的 step 不是门禁：它只把子 job 的结论合并，没有独立检查。
    "汇总子门禁",
)


def _is_gate_step(name: str, run: str) -> bool:
    """一个 step 是不是「门禁」：有名字、有命令，且不是环境准备。"""
    if not name or not run.strip():
        return False
    return not any(marker in run for marker in _NON_GATE_MARKERS)


def _workflow_steps() -> list[tuple[str, str]]:
    """CI workflow 里所有门禁 step 的 `(step 名, 命令)`。"""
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
    """AGENTS.md 里出现过的门禁 id。"""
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

    # 1) CI 里的门禁必须在清单里
    for name, run in steps:
        if name not in plan:
            failures.append(f"CI step {name!r} 不在 config/gate-plan.yaml 里：{run[:60]}")

    # 2) 清单里标 ci 的必须在 CI 里
    for gate_id, gate in plan.items():
        if gate.ci and gate_id not in step_names:
            failures.append(f"门禁 {gate_id!r} 标了 ci: true，但 CI workflow 里没有这个 step")

    # 3) AGENTS.md 必须提到每个门禁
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
