"""执行面 HTTP 面：状态 / 诊断 / 重试，以及未装配 manager 时的兜底。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from agentscope.workspace import LocalWorkspace
from fastapi import FastAPI
from fastapi.testclient import TestClient

from devops_agent.app.container import ApplicationContainer
from devops_agent.config import SandboxPolicy
from devops_agent.execution.adapters.http import router
from devops_agent.execution.manager import SandboxManager


class _FakeLocal(LocalWorkspace):
    """不落盘的本机替身：只计初始化/关闭次数。"""

    async def initialize(self) -> None:
        return None

    async def close(self) -> None:
        return None


def _manager(policy: SandboxPolicy) -> SandboxManager:
    return SandboxManager(
        policy, workspace_factory=lambda mode, host, p: _FakeLocal(workdir=str(host))
    )


def _client(manager: SandboxManager | None) -> TestClient:
    app = FastAPI()
    ApplicationContainer.install(app, sandbox_manager=manager)
    app.include_router(router)
    return TestClient(app)


def test_status_endpoint_reports_per_directory(tmp_path: Path) -> None:
    manager = _manager(SandboxPolicy(mode="local"))
    asyncio.run(manager.ensure(tmp_path))
    body = _client(manager).get("/api/sandbox/status").json()
    assert body["effective"] == "local"
    assert body["isolation"] == "none"
    assert body["workspaces"][0]["host_workdir"] == str(tmp_path.resolve())


def test_status_without_manager_is_local_unknown() -> None:
    body = _client(None).get("/api/sandbox/status").json()
    assert body["effective"] == "local"
    assert body["state"] == "unknown"
    assert body["workspaces"] == []


def test_check_endpoint_shape() -> None:
    body = _client(None).post("/api/sandbox/check").json()
    assert "checked_at" in body
    ids = {item["id"] for item in body["checks"]}
    assert {"docker_cli", "docker_daemon", "docker_image", "osb_package", "osb_domain"} <= ids


def test_retry_endpoint_returns_status(tmp_path: Path) -> None:
    manager = _manager(SandboxPolicy(mode="local"))

    async def scenario() -> None:
        await manager.ensure(tmp_path)

    asyncio.run(scenario())
    body = _client(manager).post("/api/sandbox/retry").json()
    assert body["effective"] == "local"


def test_retry_endpoint_calls_recovery_port(tmp_path: Path) -> None:
    """重试端点必须走恢复端口：应用级错误标记只有它能清掉。

    少了这一步，「重试」只清了 manager 缓存，而 `sandbox_error` 还在 —— 对话
    端点继续 503，用户只能重启进程。
    """
    manager = _manager(SandboxPolicy(mode="local"))
    called: list[str] = []

    class _Recovery:
        async def recover(self) -> None:
            called.append("recovered")

    app = FastAPI()
    ApplicationContainer.install(
        app,
        sandbox_manager=manager,
        sandbox_recovery=_Recovery(),
    )
    app.include_router(router)
    body = TestClient(app).post("/api/sandbox/retry").json()
    assert called == ["recovered"]
    assert body["effective"] == "local"


def test_execution_meta_maps_isolation_and_code() -> None:
    from devops_agent.conversation.http.stream import _execution_meta

    assert _execution_meta(None) is None
    docker = _execution_meta(SimpleNamespace(mode="docker", degraded_reason=""))
    assert docker == {
        "mode": "docker",
        "effective": "docker",
        "isolation": "container",
        "degraded": False,
        "code": "",
    }
    degraded = _execution_meta(
        SimpleNamespace(mode="local", degraded_reason="docker_unavailable: no daemon")
    )
    assert degraded is not None
    assert degraded["degraded"] is True
    assert degraded["code"] == "docker_unavailable"
