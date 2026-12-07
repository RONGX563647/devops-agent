from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest


def _repo_root() -> Path:
    for candidate in Path(__file__).resolve().parents:
        if (candidate / "scripts" / "check_gates.py").is_file() and (candidate / "src").is_dir():
            return candidate
    raise RuntimeError("找不到仓库根（既没有 scripts/check_gates.py 也没有 src/）")


ROOT = _repo_root()


def _load_script() -> ModuleType:
    path = ROOT / "scripts" / "check_gates.py"
    spec = importlib.util.spec_from_file_location("check_gates", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_gates"] = module
    spec.loader.exec_module(module)
    return module


check_gates = _load_script()


def test_load_gates_reads_yaml() -> None:
    gates = check_gates.load_gates()
    assert gates["coverage_fail_under"] == 80
    assert gates["mutation_score"] == 70
    assert gates["dead_code_min_confidence"] == 80


def test_parse_mutation_score() -> None:
    output = "Killed mutants (3/10)\nSurvived mutants (3/10):\n"
    assert check_gates.parse_mutation_score(output) == 70
    assert check_gates.parse_mutation_score("nothing here") is None
    assert check_gates.parse_mutation_score("Survived mutants (0/0)") is None


def test_mutation_score_rounds_down() -> None:
    assert check_gates.parse_mutation_score("Survived mutants (61/200)") == 69


def test_threshold_wording_flips_on_failure() -> None:
    assert check_gates._at_least("62.3%", 80, False) == "62.3% < 80"
    assert check_gates._at_least("85.0%", 80, True) == "85.0% >= 80"
    assert check_gates._at_most("12", 10, False) == "12 > 10"
    assert check_gates._at_most("8", 10, True) == "8 <= 10"


def test_pct_truncates_instead_of_rounding() -> None:
    assert check_gates._pct(79.96) == "79.9%"
    assert check_gates._pct(80.0) == "80.0%"


def test_run_times_out_with_gate_label() -> None:
    with pytest.raises(check_gates._GateTimeout) as excinfo:
        check_gates.run(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            label="slow",
            timeout=1,
        )
    assert excinfo.value.label == "slow"


def test_main_reports_timeout_as_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:

    def boom(_: int) -> bool:
        raise check_gates._GateTimeout("complexity", 120)

    monkeypatch.setattr(check_gates, "check_complexity", boom)
    monkeypatch.setattr(sys, "argv", ["check_gates.py", "--only", "complexity"])
    assert check_gates.main() == 1
    assert "超过 120s 未返回" in capsys.readouterr().out


def test_dead_code_echoes_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    proc = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="boom: 配置错误")
    monkeypatch.setattr(check_gates, "run", lambda *_args, **_kwargs: proc)

    assert check_gates.check_dead_code(80) is False
    assert "boom: 配置错误" in capsys.readouterr().out


def test_report_returns_outcome() -> None:
    assert check_gates._report("x", True, "detail") is True
    assert check_gates._report("x", False, "detail") is False
