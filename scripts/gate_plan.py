"""质量门禁清单 —— CI 与本地拦截层共用的**唯一事实来源**。

为什么要有这个文件：门禁清单此前只写在两处手写文档里（AGENTS.md 与
`.github/workflows/ci.yml`），两者会漂移。实测漂移过一次：CI 加了三个
`scripts/check_*.py` 门禁，AGENTS.md 没跟上，于是「严格按 AGENTS.md 执行的
Agent」本地全绿、推到 CI 才红 —— 浪费一整轮 CI。

现在清单在 `config/gate-plan.yaml`，`scripts/check_gate_plan.py` 校验它与
CI workflow 一致；`scripts/local_gate.py` 按它跑本地门禁。两处引用同一个
来源，漂移变成 CI 可执行的事实。

两条硬约束：

1. **每个门禁必须标 `ci`**：只有标了才允许出现在 CI workflow 里。没标的
   门禁在 CI 缺席，说明清单与实现分家了 —— 要么补 CI，要么从清单删掉。
2. **`local` 字段是给本地拦截层看的**：`fast` 的门禁进 pre-commit（必须
   秒级），`full` 进 pre-push。`local` 缺省表示这个门禁 CI 跑、本地不跑
   （例如覆盖率门槛要两分半，本地跑会毁掉提交体验）。

阈值不在这里 —— 阈值的唯一来源是 `config/gates.yaml`。这里只回答「跑哪些
检查」，不回答「跑到什么程度」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
PLAN_PATH = ROOT / "config" / "gate-plan.yaml"

#: 本地拦截层的两档：`fast` 进 pre-commit，`full` 进 pre-push。
LOCAL_TIERS = ("fast", "full")


@dataclass(frozen=True, slots=True)
class Gate:
    """一个门禁检查。

    `id` 是稳定标识（必须与 CI step 名逐字一致）；`argv` 是不含解释器路径的
    命令（本地钩子负责解析 python / ruff 的位置）；`ci` 表示它是否在 CI 里跑；
    `local` 是本地拦截层的档位（`None` = 本地不跑）。
    """

    id: str
    argv: tuple[str, ...]
    ci: bool
    local: str | None
    cwd: str = ""
    description: str = ""
    #: 本地只查「已暂存的文件」而不是全仓。
    staged: bool = False
    #: 暂存态的命令；`staged_files` 非空时，命中的已暂存文件会作为位置参数追加。
    staged_argv: tuple[str, ...] = ()
    staged_files: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def runs_locally(self) -> bool:
        return self.local is not None


def _argv(raw: Any, label: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"{label} 缺 argv")
    return tuple(str(item) for item in raw)


def _gate(raw: dict[str, Any]) -> Gate:
    gate_id = str(raw.get("id", "")).strip()
    if not gate_id:
        raise ValueError(f"门禁缺 id：{raw!r}")
    argv = _argv(raw.get("argv"), gate_id)
    local = raw.get("local")
    local = str(local) if local else None
    if local is not None and local not in LOCAL_TIERS:
        raise ValueError(f"{gate_id}: local 只能是 {LOCAL_TIERS} 或空")
    staged = bool(raw.get("staged", False))
    staged_argv = _argv(raw["staged_argv"], f"{gate_id}.staged_argv") if staged else ()
    return Gate(
        id=gate_id,
        argv=argv,
        ci=bool(raw.get("ci", False)),
        local=local,
        cwd=str(raw.get("cwd", "") or ""),
        description=str(raw.get("description", "") or ""),
        staged=staged,
        staged_argv=staged_argv,
        staged_files=str(raw.get("staged_files", "") or ""),
    )


def load_plan(path: Path | None = None) -> list[Gate]:
    """读门禁清单；缺文件返回空列表（不抛，避免老 checkout 卡住一切）。"""
    target = path or PLAN_PATH
    if not target.exists():
        return []
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    rows = raw.get("gates") or []
    return [_gate(item) for item in rows if isinstance(item, dict)]


def gates_by_id(gates: list[Gate]) -> dict[str, Gate]:
    """id → 门禁；重复 id 直接报错（重复会让 CI 与本地的对应关系变含糊）。"""
    out: dict[str, Gate] = {}
    for gate in gates:
        if gate.id in out:
            raise ValueError(f"门禁 id 重复：{gate.id}")
        out[gate.id] = gate
    return out


def local_gates(gates: list[Gate], tier: str) -> list[Gate]:
    """取某个本地档位的门禁，按清单顺序返回。"""
    return [gate for gate in gates if gate.local == tier]
