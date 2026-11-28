"""`/health.sandbox` 与 required 失败时的 503。"""

from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from devops_agent.app import app
from devops_agent.conversation.adapters.agentscope.bootstrap import describe_sandbox
from devops_agent.execution.manager import SandboxUnavailable

client = TestClient(app)


class _Manager:
    def status(self) -> dict[str, object]:
        return {
            "mode": "opensandbox",
            "effective": "opensandbox",
            "provider": "opensandbox",
            "degraded": False,
            "reason": "",
            "workspace_id": "wid-1",
            "sandbox_id": "sbx-1",
            "image": "devops-agent-sandbox@sha256:abc",
            "host_workdir": "/host/ws",
            "tool_workdir": "/workspace",
            "containers": 1,
            "init_ms": 1800,
            "reused": None,
            "bootstrap_skipped": True,
        }


def test_describe_sandbox_without_manager_defaults_local() -> None:
    state = SimpleNamespace(sandbox_manager=None, execution=None, sandbox_error=None)
    payload = describe_sandbox(state)
    assert payload["effective"] == "local"
    assert payload["provider"] == "local"
    assert payload["degraded"] is False
    assert payload["reused"] is None
    assert payload["bootstrap_skipped"] is None


def test_describe_sandbox_reports_manager_status() -> None:
    state = SimpleNamespace(sandbox_manager=_Manager(), execution=None, sandbox_error=None)
    payload = describe_sandbox(state)
    assert payload["mode"] == "opensandbox"
    assert payload["provider"] == "opensandbox"
    assert payload["workspace_id"] == "wid-1"
    assert payload["sandbox_id"] == "sbx-1"
    assert payload["init_ms"] == 1800
    assert payload["containers"] == 1


def test_describe_sandbox_surfaces_required_failure() -> None:
    error = SandboxUnavailable("sandbox_image_build_failed", "boom")
    state = SimpleNamespace(sandbox_manager=None, execution=None, sandbox_error=error)
    payload = describe_sandbox(state)
    assert payload["degraded"] is True
    assert "sandbox_image_build_failed" in payload["reason"]


def test_health_includes_sandbox_section() -> None:
    body = client.get("/health").json()
    assert "sandbox" in body
    assert body["sandbox"]["effective"] in ("local", "docker")


def test_required_failure_returns_503() -> None:
    original = app.state.sandbox_error
    app.state.sandbox_error = SandboxUnavailable("sandbox_unavailable", "no daemon")
    try:
        response = client.post(
            "/run/stream",
            json={"session_id": "s1", "user_input": "hi"},
        )
    finally:
        app.state.sandbox_error = original
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["code"] == "sandbox_unavailable"
    assert detail["retryable"] is True
    assert detail["hint"]


def test_ready_false_while_pending() -> None:
    original = app.state.sandbox_pending
    try:
        app.state.sandbox_pending = True
        body = client.get("/ready").json()
        assert body["ready"] is False
        assert body["state"] == "checking"
    finally:
        app.state.sandbox_pending = original


def test_ready_unknown_without_manager() -> None:
    body = client.get("/ready").json()
    assert body["ready"] is False


def test_no_sandbox_error_does_not_block() -> None:
    """没有执行面错误时守卫是空操作，请求继续走到后续校验。"""
    original = app.state.sandbox_error
    app.state.sandbox_error = None
    try:
        response = client.post(
            "/run/stream",
            json={"session_id": "s1", "user_input": "hi", "permission": "nonexistent"},
        )
    finally:
        app.state.sandbox_error = original
    assert response.status_code == 403
