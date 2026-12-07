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


maintainability = _load("maintainability")
gate = _load("check_maintainability")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _many_methods(count: int) -> str:
    body = "\n".join(f"    def m{i}(self) -> None:\n        pass\n" for i in range(count))
    return f"class Big:\n{body}"


def test_inline_comments_do_not_change_structural_mi(tmp_path: Path) -> None:
    bare = _write(tmp_path / "bare.py", "def f(x: int) -> int:\n    return x + 1\n")
    annotated = _write(
        tmp_path / "annotated.py",
        "# leading rationale\ndef f(x: int) -> int:\n    # trailing rationale\n    return x + 1\n",
    )
    assert maintainability.structural(bare) == maintainability.structural(annotated)


def test_structural_mi_drops_when_volume_grows(tmp_path: Path) -> None:
    small = _write(tmp_path / "small.py", "def f(x: int) -> int:\n    return x\n")
    big = _write(
        tmp_path / "big.py",
        "\n".join(f"def f{i}(a: int, b: int) -> int:\n    return a * b + {i}" for i in range(200)),
    )
    assert maintainability.structural(big)["mi"] < maintainability.structural(small)["mi"]


def test_methods_per_class_counts_only_methods(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "mod.py",
        "VALUE = 1\n\n\nclass A:\n    x = 1\n\n"
        "    def one(self) -> None:\n        pass\n\n"
        "    def two(self) -> None:\n        pass\n",
    )
    assert maintainability.methods_per_class(path) == [("A", 2)]


def test_over_method_limit_reports_excess(tmp_path: Path) -> None:
    _write(tmp_path / "big.py", _many_methods(21))
    _write(tmp_path / "ok.py", _many_methods(20))
    found = maintainability.over_method_limit(src=tmp_path, limit=20)
    assert [name for _, name, _ in found] == ["Big"]
    assert found[0][2] == 21


def test_check_flags_new_low_file() -> None:
    measured = {"src/x.py": {"mi": 12.0, "volume": 100, "complexity": 10, "sloc": 100}}
    failures = gate._check(measured, {}, 20.0, [], set())
    assert failures and "新增低分文件" in failures[0]


def test_check_flags_regression_against_baseline() -> None:
    measured = {"src/x.py": {"mi": 14.0, "volume": 100, "complexity": 10, "sloc": 100}}
    baseline = {"src/x.py": {"mi": 15.0, "volume": 100, "complexity": 10, "sloc": 100}}
    failures = gate._check(measured, baseline, 20.0, [], set())
    assert any("可维护性下降" in item for item in failures)


def test_check_tolerates_float_drift_across_platforms() -> None:
    measured = {"src/x.py": {"mi": 17.09, "volume": 100, "complexity": 10, "sloc": 100}}
    baseline = {"src/x.py": {"mi": 17.12, "volume": 100, "complexity": 10, "sloc": 100}}
    assert gate._check(measured, baseline, 20.0, [], set()) == []


def test_check_ignores_rise_below_floor() -> None:
    measured = {"src/x.py": {"mi": 17.12, "volume": 100, "complexity": 10, "sloc": 100}}
    baseline = {"src/x.py": {"mi": 17.09, "volume": 100, "complexity": 10, "sloc": 100}}
    assert gate._check(measured, baseline, 20.0, [], set()) == []


def test_check_flags_debt_repaid() -> None:
    measured = {"src/x.py": {"mi": 25.0, "volume": 100, "complexity": 10, "sloc": 100}}
    baseline = {"src/x.py": {"mi": 15.0, "volume": 100, "complexity": 10, "sloc": 100}}
    failures = gate._check(measured, baseline, 20.0, [], set())
    assert any("请从基线删除该行" in item for item in failures)


def test_check_flags_stale_baseline_entry() -> None:
    failures = gate._check({}, {"src/gone.py": {"mi": 5.0}}, 20.0, [], set())
    assert any("文件已删除" in item for item in failures)


def test_check_respects_method_exemption() -> None:
    failures = gate._check({}, {}, 20.0, [("src/x.py", "Big", 45)], {("src/x.py", "Big")})
    assert failures == []


def test_check_blocks_unexempted_method_count() -> None:
    failures = gate._check({}, {}, 20.0, [("src/x.py", "Big", 45)], set())
    assert any("上限 20" in item for item in failures)


@pytest.mark.parametrize("field", ["mi", "volume", "complexity", "sloc"])
def test_score_fields_are_numeric(tmp_path: Path, field: str) -> None:
    path = _write(tmp_path / "m.py", "def f() -> int:\n    return 1\n")
    assert isinstance(maintainability.structural(path)[field], (int, float))
