from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
PLAN_PATH = ROOT / "config" / "gate-plan.yaml"

LOCAL_TIERS = ("fast", "full")


@dataclass(frozen=True, slots=True)
class Gate:
    id: str
    argv: tuple[str, ...]
    ci: bool
    local: str | None
    cwd: str = ""
    description: str = ""

    staged: bool = False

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
    target = path or PLAN_PATH
    if not target.exists():
        return []
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    rows = raw.get("gates") or []
    return [_gate(item) for item in rows if isinstance(item, dict)]


def gates_by_id(gates: list[Gate]) -> dict[str, Gate]:
    out: dict[str, Gate] = {}
    for gate in gates:
        if gate.id in out:
            raise ValueError(f"门禁 id 重复：{gate.id}")
        out[gate.id] = gate
    return out


def local_gates(gates: list[Gate], tier: str) -> list[Gate]:
    return [gate for gate in gates if gate.local == tier]
