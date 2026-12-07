"""凭据形状扫描的单测：真凭据被抓、占位形态放行、暂存态只看新增行。

这条门禁的价值全在「不误杀」上：它用的是运行时同一套脱敏规则，所以规则放宽
一下这里就会漏；反过来，它也必须放过测试夹具与文档里的假凭据，否则没人愿意
提交。两条都钉住。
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
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


check_secrets = _load("check_secrets")


def test_real_credential_shapes_are_found() -> None:
    text = "AWS_KEY = AKIA3JQ7X2PL4MZK8NQ2\n"
    hits = check_secrets._hits_in_text(text)
    assert hits, "已知前缀形态的凭据没被抓到"
    assert hits[0][0] == "aws_access_key"


def test_placeholder_markers_are_ignored() -> None:
    """夹具与文档里的假凭据必须放行 —— 否则这条门禁第一次跑就红。"""
    for value in (
        "AKIAIOSFODNN7CANARY",
        "AKIAIOSFODNN7EXAMPLE",
        "sk-CANARY-abcdefghijklmnop",
        "ghp_placeholderValue",
    ):
        assert check_secrets._hits_in_text(f"KEY = {value}\n") == [], value


def test_entropy_only_hits_are_not_credentials() -> None:
    """熵兜底会把标识符当凭据（全仓扫出 78 处噪声），只认形状明确的规则。"""
    assert check_secrets._hits_in_text("value = vault.PLACEHOLDER_PATTERN\n") == []


def test_allowed_directories_are_skipped() -> None:
    for path in ("tests/unit/test_x.py", "eval/openjudge/cases/a.jsonl", "docs/specs/x.md"):
        assert check_secrets._is_allowed(path), path
    assert not check_secrets._is_allowed("src/devops_agent/app.py")


def test_scan_tree_reports_path_and_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check_secrets, "_tracked_files", lambda root: ["app.py", "tests/x.py"])
    (tmp_path / "app.py").write_text("KEY = AKIA3JQ7X2PL4MZK8NQ2\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "x.py").write_text("KEY = AKIA3JQ7X2PL4MZK8NQ2\n", encoding="utf-8")
    problems = check_secrets.scan_tree(tmp_path)
    assert len(problems) == 1, problems
    assert problems[0].startswith("app.py:1:")
