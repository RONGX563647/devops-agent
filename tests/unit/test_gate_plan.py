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
gate_plan_check = _load("check_gate_plan")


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


def test_install_steps_are_not_gate_steps() -> None:
    for name, run in (
        ("setup", "uv sync --frozen --extra dev"),
        ("setup", "uv venv .audit-venv"),
        ("setup", "uv pip install --python .audit-venv/bin/python pip-audit"),
        ("lockfile freshness", "uv lock --check"),
        ("install frontend deps", "npm ci"),
    ):
        assert not gate_plan_check._is_gate_step(name, run), run


def test_gate_children_get_no_git_location_vars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "main.git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "index"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "keep-me")
    env = local_gate._child_env(tmp_path)
    assert "GIT_DIR" not in env
    assert "GIT_WORK_TREE" not in env
    assert "GIT_INDEX_FILE" not in env
    assert env["GIT_AUTHOR_NAME"] == "keep-me"
    assert env["PYTHONPATH"].startswith(str(tmp_path / "src"))
    assert env["PYTHONUTF8"] == "1"


def test_aggregation_requires_quality_job() -> None:
    problems = gate_plan_check._aggregation_problems({"jobs": {"lint": {"steps": []}}})
    assert any("quality" in item for item in problems)


def test_aggregation_flags_unaggregated_job() -> None:
    raw = {
        "jobs": {
            "lint": {"steps": []},
            "frontend": {"steps": []},
            "quality": {"needs": ["lint"], "steps": []},
        }
    }
    problems = gate_plan_check._aggregation_problems(raw)
    assert problems == ["CI job 'frontend' 没有被 quality 汇总，它的失败不会拦住合并"]


def test_aggregation_treats_every_job_as_required() -> None:
    raw = {
        "jobs": {
            "lint": {"steps": []},
            "dependencies": {"steps": []},
            "quality": {"needs": ["lint"], "steps": []},
        }
    }
    problems = gate_plan_check._aggregation_problems(raw)
    assert problems == ["CI job 'dependencies' 没有被 quality 汇总，它的失败不会拦住合并"]


def test_aggregation_rejects_unknown_needs() -> None:
    raw = {
        "jobs": {
            "lint": {"steps": []},
            "quality": {"needs": ["lint", "ghost"], "steps": []},
        }
    }
    problems = gate_plan_check._aggregation_problems(raw)
    assert problems == ["quality.needs 里的 'ghost' 不是 CI job"]


def test_workflow_aggregates_every_required_job() -> None:
    import yaml

    raw = yaml.safe_load(gate_plan_check.WORKFLOW.read_text(encoding="utf-8")) or {}
    assert gate_plan_check._aggregation_problems(raw) == []


def test_gating_flags_requires_true_conditions() -> None:
    raw = {
        "jobs": {
            "lint": {
                "if": (
                    "!cancelled() && (needs.changes.result != 'success' "
                    "|| needs.changes.outputs.code == 'true')"
                )
            }
        }
    }
    problems = gate_plan_check._gating_problems(raw)
    assert len(problems) == 1
    assert "'lint'" in problems[0]


def test_gating_flags_missing_cancelled_guard() -> None:
    raw = {
        "jobs": {
            "lint": {
                "if": "needs.changes.result != 'success' || needs.changes.outputs.code != 'false'"
            }
        }
    }
    problems = gate_plan_check._gating_problems(raw)
    assert len(problems) == 1
    assert "!cancelled()" in problems[0]


def test_gating_accepts_fail_open_conditions() -> None:
    raw = {
        "jobs": {
            "lint": {
                "if": (
                    "!cancelled() && (needs.changes.result != 'success' "
                    "|| needs.changes.outputs.code != 'false')"
                )
            },
            "policy": {"steps": []},
        }
    }
    assert gate_plan_check._gating_problems(raw) == []


def test_workflow_gating_is_fail_open() -> None:
    import yaml

    raw = yaml.safe_load(gate_plan_check.WORKFLOW.read_text(encoding="utf-8")) or {}
    assert gate_plan_check._gating_problems(raw) == []


def _workflow_with_changes(outputs: dict, filters: str, condition: str) -> dict:
    return {
        "jobs": {
            "changes": {
                "outputs": outputs,
                "steps": [
                    {
                        "uses": "dorny/paths-filter@v3",
                        "with": {"filters": filters},
                    }
                ],
            },
            "lint": {"if": condition},
        }
    }


def test_outputs_must_match_filter_keys() -> None:
    raw = _workflow_with_changes(
        {"code": "${{ steps.filter.outputs.code }}"}, "code:\n  - 'src/**'\n", ""
    )
    assert gate_plan_check._output_problems(raw) == []

    raw = _workflow_with_changes(
        {"code": "${{ steps.filter.outputs.code }}"}, "docs:\n  - 'docs/**'\n", ""
    )
    assert gate_plan_check._output_problems(raw) == [
        "changes.outputs 里的 'code' 没有对应的 paths-filter 分类",
        "paths-filter 的 'docs' 分类没有从 changes.outputs 暴露",
    ]


def test_outputs_must_expose_every_filter() -> None:
    raw = _workflow_with_changes(
        {"code": "${{ steps.filter.outputs.code }}"},
        "code:\n  - 'src/**'\nfrontend:\n  - 'web/**'\n",
        "",
    )
    assert gate_plan_check._output_problems(raw) == [
        "paths-filter 的 'frontend' 分类没有从 changes.outputs 暴露"
    ]


def test_gating_must_only_reference_declared_outputs() -> None:
    raw = _workflow_with_changes(
        {"code": "${{ steps.filter.outputs.code }}"},
        "code:\n  - 'src/**'\n",
        "!cancelled() && (needs.changes.result != 'success' "
        "|| needs.changes.outputs.backend != 'false')",
    )
    problems = gate_plan_check._output_problems(raw)
    assert len(problems) == 1
    assert "'backend'" in problems[0]


def test_workflow_outputs_are_wired() -> None:
    import yaml

    raw = yaml.safe_load(gate_plan_check.WORKFLOW.read_text(encoding="utf-8")) or {}
    assert gate_plan_check._output_problems(raw) == []
