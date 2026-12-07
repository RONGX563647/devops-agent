from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agentscope.message import TextBlock
from agentscope.tool import FunctionTool, ToolBase, ToolChunk

from devops_agent.capability import Capability, CapabilityTool
from devops_agent.ports import CapabilityRunner, McpServerSpec


def _server_spec(server: Capability, timeout: float = 30.0) -> McpServerSpec:
    spec = server.spec
    return McpServerSpec(
        capability_id=server.id,
        name=server.name,
        transport=str(server.transport or "stdio"),
        placement=server.placement,
        command=str(spec.get("command") or ""),
        args=tuple(str(item) for item in spec.get("args") or ()),
        env={str(key): str(value) for key, value in (spec.get("env") or {}).items()},
        url=str(spec.get("url") or ""),
        headers={str(key): str(value) for key, value in (spec.get("headers") or {}).items()},
        timeout_seconds=timeout,
    )


def _tool_for(server: Capability, tool: CapabilityTool, runner: CapabilityRunner) -> ToolBase:
    spec = _server_spec(server)

    async def call(**kwargs: Any) -> ToolChunk:
        text = await runner.call_mcp(spec, tool.name, kwargs)
        return ToolChunk(content=[TextBlock(text=text)])

    return FunctionTool(
        call,
        name=tool.exposed,
        description=tool.description,
        input_schema=dict(tool.input_schema),
        is_read_only=tool.read_only,
    )


def build_mcp_tools(
    servers: Mapping[str, Capability] | tuple[Capability, ...],
    runner: CapabilityRunner,
) -> list[ToolBase]:
    items = servers.values() if isinstance(servers, Mapping) else servers
    return [
        _tool_for(server, tool, runner) for server in items for tool in server.tools if tool.exposed
    ]
