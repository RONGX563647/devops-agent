"""会话能力管理工具：按档位装配、列表、会话启停与链接安装（SPEC-0025）。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path

from devops_agent.capability import CapabilityService
from devops_agent.config import CapabilityPolicy
from devops_agent.ports import DiscoveredTool, MaterializeResult, McpServerSpec, ProbeResult
from devops_agent.tooling import build_capability_manager_tools


class _Runner:
    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        return ProbeResult(
            True,
            tools=(DiscoveredTool("search", "搜索", {"type": "object"}, read_only=True),),
        )

    async def call_mcp(
        self, spec: McpServerSpec, tool_name: str, arguments: Mapping[str, object]
    ) -> str:
        return "ok"

    async def materialize_skill(self, skill: object) -> MaterializeResult:
        return MaterializeResult(True)


def _service(tmp_path: Path) -> CapabilityService:
    return CapabilityService(
        CapabilityPolicy(seed_builtins=False, allow_local_exec=True),
        _Runner(),
        db_path=tmp_path / "obs.db",
    )


async def _call(tool: object, **kwargs: object) -> dict:
    chunk = await tool(**kwargs)  # type: ignore[operator]
    return json.loads(chunk.content[0].text)


def test_only_readonly_gets_list(tmp_path: Path) -> None:
    """只读档不注册写工具。"""

    tools = build_capability_manager_tools(_service(tmp_path), "sess-1", "readonly")
    assert [tool.name for tool in tools] == ["capability_list"]


def test_list_and_session_toggle(tmp_path: Path) -> None:
    """列表可见；toggle 只写会话绑定，不改全局 enabled。"""

    service = _service(tmp_path)
    asyncio.run(
        service.create_mcp(
            {
                "name": "demo-mcp",
                "transport": "stdio",
                "placement": "local",
                "command": "npx",
            }
        )
    )
    tools = {
        tool.name: tool for tool in build_capability_manager_tools(service, "sess-1", "workspace")
    }
    listed = asyncio.run(_call(tools["capability_list"]))
    assert listed["ok"] is True
    assert listed["items"][0]["name"] == "demo-mcp"

    toggled = asyncio.run(_call(tools["capability_toggle"], name="demo-mcp", enabled=True))
    assert toggled["ok"] is True
    assert toggled["scope"] == "session"
    item = service.list_capabilities(session_id="sess-1")["items"][0]
    assert item["enabled"] is False
    assert item["effective"] is True


def test_install_link_tool_uses_session_scope(tmp_path: Path, monkeypatch: object) -> None:
    """安装工具固定会话范围，并把 service 的结果原样交给模型。"""

    service = _service(tmp_path)
    seen: dict[str, object] = {}

    async def fake_install(link: str, **kwargs: object) -> dict:
        seen.update({"link": link, **kwargs})
        return {"kind": "skill", "items": [{"name": "demo", "active": True}]}

    monkeypatch.setattr(service, "install_link", fake_install)  # type: ignore[attr-defined]
    tools = {
        tool.name: tool for tool in build_capability_manager_tools(service, "sess-1", "workspace")
    }
    result = asyncio.run(
        _call(tools["capability_install_link"], link="skill+https://example.com/a.zip")
    )
    assert result["ok"] is True
    assert result["scope"] == "session"
    assert seen["scope"] == "session"
    assert seen["session_id"] == "sess-1"
