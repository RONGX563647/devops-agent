import shutil
from typing import Any

import pytest
from fastapi.testclient import TestClient

from devops_agent.app import app
from devops_agent.tooling import preflight


def test_check_binary_returns_path_when_present(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    assert preflight.check_binary("rg") == "/usr/bin/rg"


def test_check_binary_returns_none_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert preflight.check_binary("rg") is None


def test_readiness_marks_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight, "check_binary", lambda name: None)

    items = preflight.tool_readiness()
    assert [item.tool for item in items] == ["gh_pr_create", "git_push", "grep"]
    grep = next(item for item in items if item.tool == "grep")
    assert grep.binary == "rg"
    assert grep.available is False
    assert grep.path is None

    assert grep.install_hint.strip()
    assert "ripgrep" in grep.install_hint.lower() or "rg" in grep.install_hint


def test_readiness_marks_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight, "check_binary", lambda name: "/opt/bin/rg")

    grep = preflight.tool_readiness()[0]
    assert grep.available is True
    assert grep.path == "/opt/bin/rg"
    assert grep.as_dict()["available"] is True


def test_missing_tools_reflects_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight, "check_binary", lambda name: None)
    assert preflight.missing_tools() == ["gh_pr_create", "git_push", "grep"]

    monkeypatch.setattr(preflight, "check_binary", lambda name: "/opt/bin/rg")
    assert preflight.missing_tools() == []


def test_readiness_payload_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight, "check_binary", lambda name: None)

    payload = preflight.readiness_payload()
    assert payload["ok"] is False
    assert payload["missing"] == ["gh_pr_create", "git_push", "grep"]
    assert [item["tool"] for item in payload["tools"]] == ["gh_pr_create", "git_push", "grep"]


def test_health_payload_is_compact(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight, "check_binary", lambda name: None)

    payload: dict[str, Any] = preflight.health_payload()
    assert payload["tools"] == {
        "grep": {"available": False, "binary": "rg"},
        "git_push": {"available": False, "binary": "git"},
        "gh_pr_create": {"available": False, "binary": "gh"},
    }

    assert set(payload["sanitize"]) == {"sanitizer", "extractor", "degraded", "reason"}


def test_install_hint_falls_back_for_unknown_binary() -> None:
    hint = preflight._hint_for("frobnicator")
    assert "frobnicator" in hint
    assert "PATH" in hint


def test_install_hint_falls_back_for_unknown_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight.os, "name", "java")
    hint = preflight._hint_for("rg")
    assert "rg" in hint
    assert "PATH" in hint


def test_health_endpoint_reports_tool_readiness() -> None:
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["tools"]["grep"]["binary"] == "rg"
    assert body["tools"]["git_push"]["binary"] == "git"

    assert isinstance(body["tools"]["grep"]["available"], bool)


def test_preflight_endpoint_exposes_install_hint() -> None:
    client = TestClient(app)
    resp = client.get("/api/tools/preflight")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"ok", "tools", "missing"}
    tools = {item["tool"]: item for item in body["tools"]}
    assert set(tools) == {"grep", "git_push", "gh_pr_create"}
    assert tools["grep"]["install_hint"]
    assert body["missing"] == [name for name, item in tools.items() if not item["available"]]
    assert all(name == item["tool"] for name, item in tools.items())
