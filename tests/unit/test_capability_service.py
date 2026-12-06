"""能力域用例：三重闸门、绑定优先级、探测失败与数量上限（SPEC-0024 §9）。"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from devops_agent.app.container import ApplicationContainer
from devops_agent.capability import CapabilityError, CapabilityService
from devops_agent.capability.adapters.http import router
from devops_agent.config import CapabilityPolicy
from devops_agent.ports import DiscoveredTool, MaterializeResult, McpServerSpec, ProbeResult


class FakeRunner:
    """可编程 runner：探测结果与调用结果都由测试决定。"""

    def __init__(self, result: ProbeResult | None = None) -> None:
        self.result = result or ProbeResult(
            True,
            tools=(
                DiscoveredTool("echo", "回显", {"type": "object"}, read_only=True),
                DiscoveredTool("write_file", "写文件", {"type": "object"}, read_only=False),
            ),
        )
        self.calls: list[tuple[str, str, Mapping[str, object]]] = []

    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        return self.result

    async def call_mcp(
        self, spec: McpServerSpec, tool_name: str, arguments: Mapping[str, object]
    ) -> str:
        self.calls.append((spec.name, tool_name, arguments))
        return "echo-ok"

    async def materialize_skill(self, skill: object) -> MaterializeResult:
        return MaterializeResult(True, path="skills/x", sandbox_id="sbx-1")


def _service(
    tmp_path: Path, runner: FakeRunner | None = None, **policy: object
) -> CapabilityService:
    defaults: dict[str, object] = {"allow_local_exec": True, "seed_builtins": False}
    defaults.update(policy)
    return CapabilityService(
        CapabilityPolicy(**defaults),
        runner or FakeRunner(),
        db_path=tmp_path / "obs.db",
    )


async def _create(service: CapabilityService, name: str = "github-mcp") -> dict:
    return await service.create_mcp(
        {
            "name": name,
            "description": "GitHub 只读查询",
            "transport": "stdio",
            "placement": "local",
            "command": "npx",
            "args": ["-y", "server"],
            "env": {"GITHUB_TOKEN": "vault://github-token"},
        }
    )


def test_create_probe_enable_and_effective(tmp_path: Path) -> None:
    """开启后三重闸门全部满足，工具名带命名空间。"""

    async def scenario() -> None:
        service = _service(tmp_path)
        created = await _create(service)
        assert created["enabled"] is False
        assert created["health"] == "ready"
        assert created["tool_count"] == 2
        assert created["spec"]["env_refs"] == {"GITHUB_TOKEN": "vault://github-token"}

        enabled = await service.enable(created["id"])
        assert enabled["enabled"] is True
        effective = service.effective()
        assert [tool.exposed for tool in effective.tools] == [
            "mcp__github-mcp__echo",
            "mcp__github-mcp__write_file",
        ]
        assert effective.hidden == ()

    asyncio.run(scenario())


def test_disabled_capability_is_hidden(tmp_path: Path) -> None:
    """未开启的能力完全不可见（I-1）。"""

    async def scenario() -> None:
        service = _service(tmp_path)
        await _create(service)
        effective = service.effective()
        assert effective.mcp_servers == ()
        assert effective.hidden[0]["reason"] == "disabled"

    asyncio.run(scenario())


def test_probe_failure_keeps_disabled(tmp_path: Path) -> None:
    """探测失败：创建仍成功但 health=failed，启用返回 409 且不写 enabled。"""

    async def scenario() -> None:
        failure = ProbeResult(False, error_code="capability_probe_failed", error="boom")
        service = _service(tmp_path, FakeRunner(failure))
        created = await _create(service)
        assert created["health"] == "failed"
        assert created["enabled"] is False
        with pytest.raises(CapabilityError) as excinfo:
            await service.enable(created["id"])
        assert excinfo.value.code == "capability_probe_failed"
        assert service.get(created["id"])["enabled"] is False

    asyncio.run(scenario())


def test_session_binding_overrides_global(tmp_path: Path) -> None:
    """会话关闭只影响该会话，全局绑定不变（验收 4）。"""

    async def scenario() -> None:
        service = _service(tmp_path)
        created = await _create(service)
        await service.enable(created["id"])
        await service.set_binding(created["id"], scope="session", scope_id="sess-a", enabled=False)

        assert service.effective("sess-a").mcp_servers == ()
        assert len(service.effective("sess-b").mcp_servers) == 1
        assert service.get(created["id"])["enabled"] is True

    asyncio.run(scenario())


def test_session_disable_keeps_global_on(tmp_path: Path) -> None:
    """会话停用写 explicit false，不删除绑定、不改全局意图。"""

    async def scenario() -> None:
        service = _service(tmp_path)
        created = await _create(service)
        await service.enable(created["id"])
        await service.disable(created["id"], scope="session", scope_id="sess-a")
        assert service.effective("sess-a").mcp_servers == ()
        assert len(service.effective("sess-b").mcp_servers) == 1
        assert service.get(created["id"])["enabled"] is True

    asyncio.run(scenario())


def test_readonly_filters_write_tools(tmp_path: Path) -> None:
    """只读档看不到 readOnlyHint=false 的工具（验收 5）。"""

    async def scenario() -> None:
        service = _service(tmp_path)
        created = await _create(service)
        await service.enable(created["id"])
        readonly = service.effective("", "readonly")
        assert [tool.name for tool in readonly.tools] == ["echo"]
        auto = service.effective("", "auto")
        assert [tool.name for tool in auto.tools] == ["echo"]

    asyncio.run(scenario())


def test_name_conflict_and_delete_guard(tmp_path: Path) -> None:
    """名称唯一；仍有绑定时删除返回 409。"""

    async def scenario() -> None:
        service = _service(tmp_path)
        created = await _create(service)
        with pytest.raises(CapabilityError) as excinfo:
            await _create(service)
        assert excinfo.value.code == "capability_name_conflict"

        await service.enable(created["id"])
        with pytest.raises(CapabilityError) as excinfo:
            service.delete(created["id"])
        assert excinfo.value.code == "capability_binding_conflict"

        await service.disable(created["id"])
        service.delete(created["id"])
        with pytest.raises(CapabilityError):
            service.get(created["id"])

    asyncio.run(scenario())


def test_clear_binding_falls_back_to_global(tmp_path: Path) -> None:
    """撤销会话覆盖后回落到全局；global 不走这个接口。"""

    async def scenario() -> None:
        service = _service(tmp_path)
        created = await _create(service)
        await service.enable(created["id"])
        await service.set_binding(created["id"], scope="session", scope_id="sess-a", enabled=False)
        assert service.effective("sess-a").mcp_servers == ()

        cleared = service.clear_binding(created["id"], scope="session", scope_id="sess-a")
        assert [entry for entry in cleared["bindings"] if entry["scope"] == "session"] == []
        assert len(service.effective("sess-a").mcp_servers) == 1
        # 幂等：再撤销一次也不报错
        service.clear_binding(created["id"], scope="session", scope_id="sess-a")

        with pytest.raises(CapabilityError) as excinfo:
            service.clear_binding(created["id"], scope="global", scope_id="")
        assert excinfo.value.code == "capability_invalid"

    asyncio.run(scenario())


def test_delete_purges_inactive_bindings(tmp_path: Path) -> None:
    """停用后可以删：显式关闭留下的绑定行不该永久挡住删除。"""

    async def scenario() -> None:
        service = _service(tmp_path)
        created = await _create(service)
        await service.enable(created["id"])
        # 会话级停用写的是 enabled=0 的行，不是删除
        await service.disable(created["id"], scope="session", scope_id="sess-a")
        assert service.get(created["id"])["bindings"]

        await service.disable(created["id"])
        service.delete(created["id"])
        with pytest.raises(CapabilityError):
            service.get(created["id"])

    asyncio.run(scenario())


def test_limits_and_local_exec_default_off(tmp_path: Path) -> None:
    """数量上限与宿主 stdio 开关都生效。"""

    async def scenario() -> None:
        service = _service(tmp_path, allow_local_exec=False, max_servers=1)
        with pytest.raises(CapabilityError) as excinfo:
            await _create(service)
        assert excinfo.value.code == "capability_transport_unsupported"

        service = _service(tmp_path, max_servers=1)
        await _create(service, "one")
        with pytest.raises(CapabilityError) as excinfo:
            await _create(service, "two")
        assert excinfo.value.code == "capability_limit_exceeded"

    asyncio.run(scenario())


def test_http_create_and_probe(tmp_path: Path) -> None:
    """HTTP 契约：创建 → 探测 → 列表；错误码保持结构化 detail。"""
    service = _service(tmp_path)
    app = FastAPI()
    ApplicationContainer.install(app, capability_service_factory=lambda: service)
    app.include_router(router)
    client = TestClient(app)

    created = client.post(
        "/api/capabilities",
        json={
            "name": "demo-mcp",
            "transport": "stdio",
            "placement": "local",
            "command": "echo",
        },
    )
    assert created.status_code == 201, created.text
    capability_id = created.json()["id"]
    probed = client.post(f"/api/capabilities/{capability_id}/probe")
    assert probed.status_code == 200
    assert len(probed.json()["tools"]) == 2
    assert client.get("/api/capabilities").json()["items"][0]["name"] == "demo-mcp"

    conflict = client.post(
        "/api/capabilities",
        json={"name": "demo-mcp", "transport": "stdio", "command": "echo"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "capability_name_conflict"


def test_tools_schema_merges_enabled_mcp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """带 session_id 的 schema 才合并 MCP；关闭时一个 mcp__ 都不出现（验收 1/2）。"""
    from devops_agent.tooling.adapters.http import router as tools_router

    monkeypatch.setenv("DEVOPS_AGENT_DB_PATH", str(tmp_path / "obs.db"))
    service = CapabilityService(
        CapabilityPolicy(allow_local_exec=True, seed_builtins=False), FakeRunner()
    )

    async def enable() -> None:
        created = await _create(service)
        await service.enable(created["id"])

    asyncio.run(enable())
    app = FastAPI()
    app.include_router(tools_router)
    client = TestClient(app)

    plain = client.get("/api/tools/schema").json()
    assert not [item for item in plain if item["function"]["name"].startswith("mcp__")]

    merged = client.get("/api/tools/schema", params={"session_id": "sess-1"}).json()
    names = {item["function"]["name"] for item in merged}
    assert "mcp__github-mcp__echo" in names

    asyncio.run(
        service.set_binding(
            service.list_capabilities()["items"][0]["id"],
            scope="session",
            scope_id="sess-1",
            enabled=False,
        )
    )
    hidden = client.get("/api/tools/schema", params={"session_id": "sess-1"}).json()
    assert not [item for item in hidden if item["function"]["name"].startswith("mcp__")]


def test_describe_adds_tool_schema_and_mcp_config(tmp_path: Path) -> None:
    """详情比列表多两样：工具入参、启动方式与凭据名（值仍然不出现）。"""

    async def scenario() -> None:
        service = _service(tmp_path)
        created = await _create(service)
        detail = service.describe(created["id"])

        block = detail["detail"]
        assert block["command"] == "npx"
        assert block["args"] == ["-y", "server"]
        # 只给键名：`env` 的真实值不进任何响应
        assert block["env_keys"] == ["GITHUB_TOKEN"]
        assert "vault://github-token" not in str(block)

        # 详情里的工具带入参；列表里不带（体积与列表无关）
        assert detail["tools"][0]["input_schema"] == {"type": "object"}
        listed = service.list_capabilities()["items"][0]
        assert "input_schema" not in listed["tools"][0]
        assert "detail" not in listed

    asyncio.run(scenario())
