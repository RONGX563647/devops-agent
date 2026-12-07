from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from agentscope.mcp import HttpMCPConfig, MCPClient, StdioMCPConfig
from agentscope.tool import BackendBase

from devops_agent.ports import (
    DiscoveredTool,
    MaterializeResult,
    McpServerSpec,
    ProbeResult,
    SkillFiles,
)
from devops_agent.security import resolver

_VAULT_PREFIX = "vault://"


class _SecretMissing(RuntimeError):
    pass


def _expand(values: Mapping[str, str]) -> dict[str, str]:
    resolve = resolver()
    expanded: dict[str, str] = {}
    for key, value in values.items():
        if value.startswith(_VAULT_PREFIX):
            name = value[len(_VAULT_PREFIX) :]
            secret = resolve(name)
            if secret is None:
                raise _SecretMissing(f"保险箱条目不存在: {name}")
            expanded[key] = secret
        else:
            expanded[key] = value
    return expanded


def _client_spec(spec: McpServerSpec) -> tuple[MCPClient, bool]:
    if spec.transport == "stdio":
        client = MCPClient(
            name=spec.name,
            is_stateful=True,
            mcp_config=StdioMCPConfig(
                command=spec.command,
                args=list(spec.args) or None,
                env=_expand(spec.env) or None,
            ),
            execution_timeout=spec.timeout_seconds,
        )
        return client, True
    client = MCPClient(
        name=spec.name,
        is_stateful=False,
        mcp_config=HttpMCPConfig(
            url=spec.url,
            headers=_expand(spec.headers) or None,
            timeout=spec.timeout_seconds,
        ),
        execution_timeout=spec.timeout_seconds,
    )
    return client, False


def _tool_from_raw(tool: Any) -> DiscoveredTool:
    annotations = getattr(tool, "annotations", None)
    return DiscoveredTool(
        name=str(tool.name),
        description=str(tool.description or ""),
        input_schema=dict(getattr(tool, "input_schema", None) or {}),
        read_only=bool(getattr(annotations, "read_only_hint", False)),
    )


async def _probe_client(client: MCPClient, spec: McpServerSpec, stateful: bool) -> ProbeResult:
    connected = False
    try:
        if stateful:
            await client.connect()
            connected = True
        raw = await asyncio.wait_for(client.list_raw_tools(), timeout=spec.timeout_seconds)
        return ProbeResult(True, tools=tuple(_tool_from_raw(item) for item in raw))
    except TimeoutError:
        return ProbeResult(False, error_code="capability_probe_timeout", error="探测超时")
    except _SecretMissing as exc:
        return ProbeResult(False, error_code="capability_secret_missing", error=str(exc))
    except Exception as exc:  # noqa: BLE001 - MCP 服务端错误要变成可读原因
        return ProbeResult(False, error_code="capability_probe_failed", error=str(exc))
    finally:
        if stateful and connected:
            await client.close(ignore_errors=True)


def _chunk_text(chunk: Any) -> str:
    parts: list[str] = []
    for block in getattr(chunk, "content", []) or []:
        text = getattr(block, "text", None)
        if text:
            parts.append(str(text))
    if parts:
        return "\n".join(parts)
    return str(chunk)


class LocalCapabilityRunner:
    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        try:
            client, stateful = _client_spec(spec)
        except _SecretMissing as exc:
            return ProbeResult(False, error_code="capability_secret_missing", error=str(exc))
        except Exception as exc:  # noqa: BLE001 - 非法配置是用户输入，不是进程错误
            return ProbeResult(False, error_code="capability_probe_failed", error=str(exc))
        return await _probe_client(client, spec, stateful)

    async def call_mcp(
        self,
        spec: McpServerSpec,
        tool_name: str,
        arguments: Mapping[str, object],
    ) -> str:
        client, stateful = _client_spec(spec)
        connected = False
        try:
            if stateful:
                await client.connect()
                connected = True
            tool = await client.get_tool(tool_name)
            result = await asyncio.wait_for(
                tool(**dict(arguments)),
                timeout=spec.timeout_seconds,
            )
            return _chunk_text(result)
        finally:
            if stateful and connected:
                await client.close(ignore_errors=True)

    async def materialize_skill(self, skill: SkillFiles) -> MaterializeResult:
        return MaterializeResult(ok=True, path=skill.root)


class SandboxCapabilityRunner:
    def __init__(self, backend: BackendBase, tool_workdir: str, sandbox_id: str = "") -> None:
        self.backend = backend
        self.tool_workdir = tool_workdir
        self.sandbox_id = sandbox_id
        self._local = LocalCapabilityRunner()

    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        if spec.transport == "stdio":
            return ProbeResult(
                False,
                error_code="capability_transport_unsupported",
                error="沙箱内 stdio MCP 通道尚未支持",
            )
        return await self._local.probe_mcp(spec)

    async def call_mcp(
        self,
        spec: McpServerSpec,
        tool_name: str,
        arguments: Mapping[str, object],
    ) -> str:
        if spec.transport == "stdio":
            raise RuntimeError("沙箱内 stdio MCP 通道尚未支持")
        return await self._local.call_mcp(spec, tool_name, arguments)

    async def materialize_skill(self, skill: SkillFiles) -> MaterializeResult:
        base = self.backend.join_path(self.tool_workdir, "skills", skill.name)
        for relative, text in skill.files:
            path = self.backend.join_path(base, relative)
            await self.backend.write_file(path, text.encode("utf-8"))
        return MaterializeResult(ok=True, path=base, sandbox_id=self.sandbox_id)
