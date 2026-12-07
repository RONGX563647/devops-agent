"""门禁清单与本地门禁执行器的单测：清单解析、档位筛选、暂存态命令。

这些用例盯的是「清单不会悄悄失真」：
- 清单里的门禁 id 重复会让 CI 与本地的对应关系变含糊；
- `local` 档位写错（不是 fast/full）会让钩子跑不到任何门禁；
- 暂存态的门禁必须真的只看已暂存文件 —— 否则一次提交会带上别人的半成品错误。
"""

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
    # dataclasses 在装饰时按 __module__ 回查 sys.modules；不注册会直接 AttributeError。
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
    """暂存态门禁必须说清是「追加文件列表」还是「工具自己看暂存区」。"""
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
    # 覆盖率与前端构建太慢，只能在 CI 跑
    slow = {gate.id for gate in gates if gate.local is None}
    assert "quality gates (config/gates.yaml)" in slow
    assert "web build" in slow


def test_unknown_tier_is_rejected() -> None:
    with pytest.raises(ValueError, match="local"):
        gate_plan._gate({"id": "x", "argv": ["echo"], "local": "medium"})


def test_missing_command_is_rejected() -> None:
    with pytest.raises(ValueError, match="argv"):
        gate_plan._gate({"id": "x"})


def test_find_python_prefers_repo_venv(monkeypatch: pytest.MonkeyPatch) -> None:
    """worktree 里没有自己的 .venv：解释器要从主仓库找，找不到再看 PATH。"""
    monkeypatch.setattr(local_gate, "_main_repo_venv", lambda: None)
    monkeypatch.setattr(local_gate.shutil, "which", lambda name: "/usr/bin/python3")
    assert local_gate.find_python() == "/usr/bin/python3"

    monkeypatch.setattr(local_gate.shutil, "which", lambda name: None)
    assert local_gate.find_python() is None


def test_staged_files_filters_by_pattern(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """只有已暂存且命中模式的文件才进暂存态门禁。"""
    monkeypatch.setattr(
        local_gate.subprocess,
        "run",
        lambda *args, **kwargs: type("R", (), {"returncode": 0, "stdout": "a.py\0b.ts\0c.py\0"})(),
    )
    files = local_gate.staged_files(tmp_path, "*.py")
    assert files == ["a.py", "c.py"]
