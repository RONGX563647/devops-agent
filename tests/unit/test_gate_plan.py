from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)

    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


gate_plan = _load("gate_plan")
local_gate = _load("local_gate")


def _plan() -> list:
    return gate_plan.load_plan()


def test_plan_loads_and_has_unique_ids() -> None:
    gates = _plan()
    assert gates, "config/gate-plan.yaml 读不出门禁"
    ids = [gate.id for gate in gates]
    assert len(ids) == len(set(ids))
    assert gate_plan.gates_by_id(gates)


def test_every_gate_declares_command_and_ci_flag() -> None:
    for gate in _plan():
        assert gate.argv, gate.id
        assert isinstance(gate.ci, bool), gate.id


def test_local_tiers_are_the_two_known_ones() -> None:
    for gate in _plan():
        assert gate.local in (None, "fast", "full"), gate.id


def test_staged_gates_declare_how_to_run() -> None:
    for gate in _plan():
        if not gate.staged:
            continue
        assert gate.staged_argv, gate.id
        assert gate.local == "fast", f"{gate.id}：暂存态门禁必须留在 fast 档"


def test_tier_filtering_selects_the_right_gates() -> None:
    gates = _plan()
    fast = gate_plan.local_gates(gates, "fast")
    full = gate_plan.local_gates(gates, "full")
    assert fast, "清单里没有 fast 档门禁"
    assert full, "清单里没有 full 档门禁"
    assert {gate.id for gate in fast}.isdisjoint({gate.id for gate in full})

    slow = {gate.id for gate in gates if gate.local is None}
    assert "quality gates (config/gates.yaml)" in slow
    assert "web build" in slow


def test_unknown_tier_is_rejected() -> None:
    with pytest.raises(ValueError, match="local"):
        gate_plan._gate({"id": "x", "argv": ["echo"], "local": "medium"})


def test_missing_command_is_rejected() -> None:
    with pytest.raises(ValueError, match="argv"):
        gate_plan._gate({"id": "x"})


def test_find_python_falls_back_to_ancestor_venv_in_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    venv_python = repo / ".venv" / "Scripts" / "python.exe"
    venv_python.parent.mkdir(parents=True)
    venv_python.write_text("", encoding="utf-8")
    worktree = repo / "workspace" / "worktrees" / "x"
    worktree.mkdir(parents=True)

    monkeypatch.setattr(local_gate, "ROOT", worktree)
    assert local_gate.find_python() == str(venv_python)


def test_find_python_prefers_repo_venv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_gate, "_main_repo_venv", lambda: None)
    monkeypatch.setattr(local_gate.shutil, "which", lambda name: "/usr/bin/python3")
    assert local_gate.find_python() == "/usr/bin/python3"

    monkeypatch.setattr(local_gate.shutil, "which", lambda name: None)
    assert local_gate.find_python() is None


def test_staged_files_filters_by_pattern(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        local_gate.subprocess,
        "run",
        lambda *args, **kwargs: type("R", (), {"returncode": 0, "stdout": "a.py\0b.ts\0c.py\0"})(),
    )
    files = local_gate.staged_files(tmp_path, "*.py")
    assert files == ["a.py", "c.py"]
