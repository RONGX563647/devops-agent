"""MCP 工具包装：名字带命名空间、读写标注透传、调用走 runner（SPEC-0024 §6.3）。"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping

from devops_agent.capability.models import Capability, CapabilityTool
from devops_agent.ports import MaterializeResult, McpServerSpec, ProbeResult
from devops_agent.tooling import build_mcp_tools


class _Runner:
    def __init__(self) -> None:
        self.seen: list[tuple[str, Mapping[str, object]]] = []

    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        return ProbeResult(True)

    async def call_mcp(
        self, spec: McpServerSpec, tool_name: str, arguments: Mapping[str, object]
    ) -> str:
        self.seen.append((tool_name, arguments))
        return "result-text"

    async def materialize_skill(self, skill: object) -> MaterializeResult:
        return MaterializeResult(True)


def _server() -> Capability:
    return Capability(
        id="cap_1",
        kind="mcp",
        name="github-mcp",
        description="",
        transport="stdio",
        placement="local",
        spec={"command": "npx", "args": ["-y", "server"]},
        enabled=True,
        health="ready",
        tools=[
            CapabilityTool(
                name="search",
                description="搜索",
                input_schema={"type": "object", "properties": {}},
                read_only=True,
                exposed="mcp__github-mcp__search",
            )
        ],
    )


def test_build_mcp_tools_names_and_calls() -> None:
    """工具名是 mcp__<server>__<tool>，调用转发给 runner。"""
    runner = _Runner()
    tools = build_mcp_tools((_server(),), runner)
    assert [tool.name for tool in tools] == ["mcp__github-mcp__search"]
    assert tools[0].is_read_only is True

    async def invoke() -> str:
        chunk = await tools[0](query="abc")
        return chunk.content[0].text

    assert asyncio.run(invoke()) == "result-text"
    assert runner.seen == [("search", {"query": "abc"})]


def test_build_mcp_tools_skips_unexposed() -> None:
    """没有 exposed 名的工具不会进入 Toolkit。"""
    server = _server()
    server.tools[0].exposed = ""
    assert build_mcp_tools((server,), _Runner()) == []
