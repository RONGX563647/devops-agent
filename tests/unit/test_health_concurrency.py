"""会话并发自述：多 worker 必须可见，而不是靠日志碰运气。

`SessionRegistry` 的锁与 Agent 实例都在进程内，`session_states` 又是整份覆盖写。
这里验证 `/health.session` 与启动告警对同一组环境变量给出一致结论。
"""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from devops_agent.app import app
from devops_agent.conversation.adapters.agentscope.bootstrap import (
    concurrency_status,
    warn_concurrency,
)


def _clear_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WEB_CONCURRENCY", raising=False)
    monkeypatch.delenv("UVICORN_WORKERS", raising=False)


def test_default_is_single_process(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_workers(monkeypatch)
    status = concurrency_status()
    assert status["mode"] == "single_process"
    assert status["workers"] == 1
    assert status["safe"] is True
    assert status["notice"] == ""


def test_multi_worker_is_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_workers(monkeypatch)
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    status = concurrency_status()
    assert status["mode"] == "multi_process"
    assert status["workers"] == 2
    assert status["safe"] is False
    assert "session_states" in str(status["notice"])


def test_uvicorn_workers_env_is_also_read(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_workers(monkeypatch)
    monkeypatch.setenv("UVICORN_WORKERS", "4")
    assert concurrency_status()["workers"] == 4


def test_invalid_worker_value_falls_back_to_single(monkeypatch: pytest.MonkeyPatch) -> None:
    """拼错的 env 不能把部署判成多进程；按单进程处理并保持 safe=true。"""
    _clear_workers(monkeypatch)
    monkeypatch.setenv("WEB_CONCURRENCY", "two")
    assert concurrency_status()["safe"] is True


def test_warn_concurrency_logs_only_when_unsafe(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _clear_workers(monkeypatch)
    with caplog.at_level(
        logging.WARNING,
        logger="devops_agent.conversation.adapters.agentscope.bootstrap",
    ):
        warn_concurrency()
        assert caplog.text == ""
        monkeypatch.setenv("WEB_CONCURRENCY", "2")
        warn_concurrency()
    assert "多 worker" in caplog.text


def test_health_includes_session_section(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_workers(monkeypatch)
    body = TestClient(app).get("/health").json()
    assert body["session"]["mode"] == "single_process"
    assert body["session"]["safe"] is True
