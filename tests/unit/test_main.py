import pytest
from fastapi.testclient import TestClient

from devops_agent.app import app, runtime_status, select_runtime
from devops_agent.conversation.ports import EchoRuntime

client = TestClient(app)


def test_health() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"

    assert "grep" in body["tools"]

    assert body["runtime"]["kind"] in ("echo", "agentscope")


def test_health_reports_echo_degradation() -> None:
    original = app.state.runtime
    app.state.runtime = EchoRuntime()
    try:
        body = client.get("/health").json()
    finally:
        app.state.runtime = original
    assert body["runtime"]["kind"] == "echo"
    assert "回显" in body["runtime"]["notice"]


def test_runtime_status_reports_model_for_real_runtime() -> None:
    status = runtime_status(object())  # type: ignore[arg-type]
    assert status["kind"] == "agentscope"
    assert status["notice"] == ""


def test_run_endpoint_is_removed() -> None:
    resp = client.post("/run", json={"session_id": "s1", "user_input": "hello"})
    assert resp.status_code == 404


def test_select_runtime_is_exposed() -> None:
    assert callable(select_runtime)


def test_select_runtime_falls_back_to_echo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEVOPS_AGENT_API_KEY", raising=False)
    assert isinstance(select_runtime(), EchoRuntime)
