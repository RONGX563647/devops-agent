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


gate = _load("check_css_theme")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_color_literal_outside_tokens_is_reported(tmp_path: Path) -> None:
    path = _write(tmp_path / "a.css", ".x {\n  color: #ff0000;\n}\n")
    problems = gate.check_color_literals(path)
    assert problems and "tokens.css" in problems[0]


def test_color_literal_is_found_in_any_file(tmp_path: Path) -> None:
    path = _write(tmp_path / "a.css", ":root {\n  --x: #ff0000;\n}\n")
    problems = gate.check_color_literals(path)
    assert problems and "tokens.css" in problems[0]


def test_skin_layer_rejects_layout_property(tmp_path: Path) -> None:
    path = _write(tmp_path / "skin.css", ".x {\n  padding: 4px;\n}\n")
    problems = gate.check_skin_properties(path)
    assert problems and "padding" in problems[0]


def test_skin_layer_allows_appearance_property(tmp_path: Path) -> None:
    path = _write(tmp_path / "skin.css", ".x {\n  color: var(--ink);\n}\n")
    assert gate.check_skin_properties(path) == []


def test_skin_layer_allows_custom_property(tmp_path: Path) -> None:
    path = _write(tmp_path / "skin.css", ".x {\n  --hue: var(--accent);\n}\n")
    assert gate.check_skin_properties(path) == []


def test_same_property_in_both_layers_is_reported(tmp_path: Path) -> None:
    layout = _write(tmp_path / "styles.css", ".x {\n  color: var(--ink);\n}\n")
    skin = _write(tmp_path / "skin.css", ".x {\n  color: var(--accent);\n}\n")
    problems = gate.check_duplicate_properties(layout, skin)
    assert problems and "color" in problems[0]


def test_different_properties_in_both_layers_are_allowed(tmp_path: Path) -> None:
    layout = _write(tmp_path / "styles.css", ".x {\n  color: var(--ink);\n}\n")
    skin = _write(tmp_path / "skin.css", ".x {\n  background: var(--accent);\n}\n")
    assert gate.check_duplicate_properties(layout, skin) == []


def test_duplicate_detection_respects_at_rule_context(tmp_path: Path) -> None:
    layout = _write(
        tmp_path / "styles.css",
        "@media (max-width: 600px) {\n  .x {\n    color: var(--ink);\n  }\n}\n",
    )
    skin = _write(tmp_path / "skin.css", ".x {\n  color: var(--accent);\n}\n")
    assert gate.check_duplicate_properties(layout, skin) == []


@pytest.mark.parametrize(
    "selector",
    [".x", ".x, .y"],
)
def test_grouped_selector_counts_each_member(selector: str) -> None:
    rules = gate.iter_rules(f"{selector} {{\n  color: red;\n}}\n")
    assert rules and rules[0][0] == tuple(sorted(s.strip() for s in selector.split(",")))


def test_iter_rules_finds_nested_at_rules() -> None:
    rules = gate.iter_rules("@media (max-width: 600px) {\n  .x {\n    color: red;\n  }\n}\n")
    assert rules and rules[0][0] == (".x",)
    assert rules[0][1] and "media" in rules[0][1][0]


def test_iter_rules_ignores_custom_properties_as_layout() -> None:
    rules = gate.iter_rules(".x {\n  --hue: var(--accent);\n}\n")
    assert rules and rules[0][2] == "--hue"


def test_repo_satisfies_its_own_gate() -> None:
    assert gate.main() == 0


def test_local_variable_with_fallback_is_not_reported() -> None:
    assert gate.check_undefined_tokens() == []
