from __future__ import annotations

import importlib.util
import json
import shutil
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


comments = _load("check_comments")

WEB_PROBE_READY = (
    shutil.which("node") is not None
    and (ROOT / "web" / "node_modules" / "typescript" / "package.json").exists()
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def test_machine_directive_is_not_a_hit(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "ok.py",
        "import os\n\n\ndef f() -> None:\n    os.environ.get('A')  # noqa: BLE001\n",
    )
    assert comments.python_hits(source) == []


def test_explanatory_comment_is_a_hit(tmp_path: Path) -> None:
    source = _write(tmp_path / "bad.py", "def f() -> int:\n    return 1  # 解释\n")
    hits = comments.python_hits(source)
    assert [line for line, _ in hits] == [2]


def test_route_docstring_is_exempt(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "routes.py",
        (
            "from fastapi import APIRouter\n\n"
            "router = APIRouter()\n\n\n"
            '@router.get("/runs")\n'
            "async def list_runs() -> list[str]:\n"
            '    """列出运行记录。"""\n'
            "    return []\n"
        ),
    )
    assert comments.python_hits(source) == []


def test_non_route_docstring_is_a_hit(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "plain.py",
        'def helper() -> int:\n    """返回 1。"""\n    return 1\n',
    )
    hits = comments.python_hits(source)
    assert hits == [(2, "docstring: 返回 1。")]


def test_comment_marker_inside_string_is_ignored(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "literal.py",
        'SQL = "SELECT 1 -- 注释"\nYAML = "# head"\n',
    )
    assert comments.python_hits(source) == []


def test_ratchet_fails_new_file(tmp_path: Path) -> None:
    failures = comments._ratchet("python", {"new.py": 1}, {}, vanished=False)
    assert len(failures) == 1
    assert "新文件必须零注释" in failures[0]


def test_ratchet_fails_growth_and_accepts_drop(tmp_path: Path) -> None:
    grown = comments._ratchet("python", {"a.py": 3}, {"a.py": 2}, vanished=False)
    assert len(grown) == 1
    assert "超过基线 2" in grown[0]
    assert comments._ratchet("python", {"a.py": 1}, {"a.py": 2}, vanished=False) == []


def test_ratchet_treats_vanished_entry_as_notice_not_failure(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert comments._ratchet("python", {}, {"a.py": 2}) == []
    assert "请从基线删除该行" in capsys.readouterr().err
    assert comments._ratchet("python", {}, {"a.py": 2}, vanished=False) == []
    assert "请从基线删除该行" not in capsys.readouterr().err


def test_write_baseline_uses_lf_and_sorts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "comment-baseline.json"
    monkeypatch.setattr(comments, "BASELINE", target)
    comments._write({"b.py": 2, "a.py": 1}, {})
    raw = target.read_bytes()
    assert b"\r\n" not in raw
    payload = json.loads(raw.decode("utf-8"))
    assert list(payload["python"]) == ["a.py", "b.py"]
    assert payload["web"] == {}


@pytest.mark.skipif(not WEB_PROBE_READY, reason="需要 node 与 web/node_modules/typescript")
def test_web_export_jsdoc_is_contract_and_inner_comment_is_a_hit(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "sample.ts",
        (
            "/** 运行记录。 */\n"
            "export interface Run {\n"
            "  id: number;\n"
            "}\n\n"
            "/** 累计对 id 求和。 */\n"
            "export function total(runs: Run[]): number {\n"
            "  // 内部实现说明\n"
            "  return runs.reduce((sum, run) => sum + run.id, 0);\n"
            "}\n"
        ),
    )
    found = comments.web_hits([source], required=True)
    assert found is not None
    assert list(found.values()) == [[(8, "// 内部实现说明")]]


@pytest.mark.skipif(not WEB_PROBE_READY, reason="需要 node 与 web/node_modules/typescript")
def test_web_comment_marker_inside_jsx_text_is_ignored(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "view.tsx",
        "export const Hint = () => <p>见 // 说明</p>;\n",
    )
    assert comments.web_hits([source], required=True) == {}


@pytest.mark.skipif(not WEB_PROBE_READY, reason="需要 node 与 web/node_modules/typescript")
def test_web_directive_is_exempt(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "probe.test.ts",
        "// @vitest-environment jsdom\nexport const x = 1;\n",
    )
    assert comments.web_hits([source], required=True) == {}


@pytest.mark.skipif(not WEB_PROBE_READY, reason="需要 node 与 web/node_modules/typescript")
def test_web_export_jsdoc_exempts_block_form_only(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "mixed.ts",
        "/** 契约。 */\n// 解释\nexport const x = 1;\n",
    )
    found = comments.web_hits([source], required=True)
    assert found is not None
    assert list(found.values()) == [[(2, "// 解释")]]


@pytest.mark.skipif(not WEB_PROBE_READY, reason="需要 node 与 web/node_modules/typescript")
def test_web_comment_marker_inside_template_literal_is_ignored(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "links.ts",
        (
            "export function join(scheme: string, host: string): string {\n"
            "  const base = `${scheme}//${host}`;\n"
            "  const filled = `${base}/* ${scheme} */`;\n"
            "  return filled;\n"
            "}\n"
            "// 解释\n"
            "export const one = 1;\n"
        ),
    )
    found = comments.web_hits([source], required=True)
    assert found is not None
    assert list(found.values()) == [[(6, "// 解释")]]


def test_web_scan_without_typescript_is_optional(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = _write(tmp_path / "src" / "a.ts", "// 注释\nexport const a = 1;\n")
    monkeypatch.setattr(comments, "WEB", tmp_path)
    assert comments.web_hits([source], required=False) is None

    if shutil.which("node") is not None:
        with pytest.raises(SystemExit):
            comments.web_hits([source], required=True)
