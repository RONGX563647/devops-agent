"""测试挑选器（scripts/select_tests.py）：导入图、相对 import、失败回退。

这些用例盯的是「挑错会漏跑测试」：漏跑一个用例等于门禁给了假绿灯，
比跑慢危险得多。所以每条规则都要有反例钉住。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> object:
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


select_tests = _load("select_tests")


def _select(monkeypatch: pytest.MonkeyPatch, changed: list[str]) -> tuple[str, list[str], str]:
    monkeypatch.setattr(select_tests, "changed_files", lambda base: changed)
    return select_tests.select("origin/main")


def test_source_change_selects_importing_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    mode, picked, reason = _select(monkeypatch, ["src/devops_agent/evaluation/grade.py"])
    assert mode == select_tests.MODE_SUBSET
    assert "tests/unit/test_openjudge_verdict.py" in picked
    assert reason


def test_relative_imports_are_resolved(monkeypatch: pytest.MonkeyPatch) -> None:
    """`from .detect import X` 也要进图：漏了它，改 detect.py 一个测试都命中不了。"""
    mode, picked, _reason = _select(monkeypatch, ["src/devops_agent/input/pipeline/detect.py"])
    assert mode == select_tests.MODE_SUBSET
    assert "tests/unit/test_input_pipeline.py" in picked


def test_repo_scanning_tests_always_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """扫全仓源码树的用例断言的是整体性质，导入图看不见它们。"""
    _mode, picked, _reason = _select(monkeypatch, ["src/devops_agent/memory/runtime.py"])
    for name in select_tests.ALWAYS_RUN:
        assert name in picked


def test_changed_test_file_is_selected(monkeypatch: pytest.MonkeyPatch) -> None:
    mode, picked, _reason = _select(monkeypatch, ["tests/unit/test_input_pipeline.py"])
    assert mode == select_tests.MODE_SUBSET
    assert "tests/unit/test_input_pipeline.py" in picked


def test_changed_script_selects_its_own_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """门禁脚本的测试用 importlib 按路径加载，导入图看不见这层关系。"""
    mode, picked, _reason = _select(monkeypatch, ["scripts/check_secrets.py"])
    assert mode == select_tests.MODE_SUBSET
    assert "tests/unit/test_check_secrets.py" in picked


def test_config_change_forces_full_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """运行时配置的影响面推不出来 → 全量，不能当成「不用跑」。"""
    mode, picked, reason = _select(monkeypatch, ["config/policy.yaml"])
    assert mode == select_tests.MODE_ALL
    assert picked == ["tests"]
    assert "全量" in reason


def test_gate_baseline_change_does_not_force_full_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """门禁基线（阈值表）不参与运行时行为，改它不必全量。"""
    mode, _picked, _reason = _select(monkeypatch, ["config/complexity-baseline.json"])
    assert mode == select_tests.MODE_NONE


def test_unknown_base_forces_full_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """基准分支不存在时必须全量：挑不出范围不等于不用跑。"""
    monkeypatch.setattr(
        select_tests,
        "changed_files",
        lambda base: (_ for _ in ()).throw(select_tests.UnknownBase("基准不存在")),
    )
    mode, picked, reason = select_tests.select("origin/main")
    assert mode == select_tests.MODE_ALL
    assert picked == ["tests"]
    assert "全量" in reason


def test_frontend_only_change_needs_no_python_test(monkeypatch: pytest.MonkeyPatch) -> None:
    mode, picked, _reason = _select(monkeypatch, ["web/src/styles.css"])
    assert mode == select_tests.MODE_NONE
    assert picked == []


def test_no_change_needs_no_test(monkeypatch: pytest.MonkeyPatch) -> None:
    mode, picked, _reason = _select(monkeypatch, [])
    assert mode == select_tests.MODE_NONE
    assert picked == []
