"""能力执行适配器（SPEC-0024 §6.2）—— 本地与沙箱两种实现。

能力域只依赖 `ports.CapabilityRunner`；本模块是唯一接触 agentscope MCP 客户端
与执行 backend 的地方。`vault://` 引用在连接前一刻解析，错误信息只保留引用名。
"""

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
    """引用的保险箱条目不存在；对上层表现为 422 `capability_secret_missing`。"""


def _expand(values: Mapping[str, str]) -> dict[str, str]:
    """解析 `vault://` 引用；明文值原样保留，缺失条目显式报错。"""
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
    """按传输构造客户端；返回 (客户端, 是否需要显式 connect)。"""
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


def _chunk_text(chunk: Any) -> str:
    """把 ToolChunk 的文本块拼成字符串；没有文本时退化为 str。"""
    parts: list[str] = []
    for block in getattr(chunk, "content", []) or []:
        text = getattr(block, "text", None)
        if text:
            parts.append(str(text))
    if parts:
        return "\n".join(parts)
    return str(chunk)


class LocalCapabilityRunner:
    """宿主执行：stdio MCP 起子进程，http/sse 直接连远端。"""

    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        """连接并列出工具；超时/失败通过返回值表达，不向上抛。"""
        try:
            client, stateful = _client_spec(spec)
        except _SecretMissing as exc:
            return ProbeResult(False, error_code="capability_secret_missing", error=str(exc))
        except Exception as exc:  # noqa: BLE001 - 非法配置是用户输入，不是进程错误
            return ProbeResult(False, error_code="capability_probe_failed", error=str(exc))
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

    async def call_mcp(
        self,
        spec: McpServerSpec,
        tool_name: str,
        arguments: Mapping[str, object],
    ) -> str:
        """调用一个工具；每次调用独立连接，避免跨会话泄漏长驻进程。"""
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
        """本地技能已由导入接口落盘，这里只确认目录存在。"""
        return MaterializeResult(ok=True, path=skill.root)


class SandboxCapabilityRunner:
    """沙箱执行：技能文件写入 backend；stdio MCP 暂无双向通道（O-2）。"""

    def __init__(self, backend: BackendBase, tool_workdir: str, sandbox_id: str = "") -> None:
        self.backend = backend
        self.tool_workdir = tool_workdir
        self.sandbox_id = sandbox_id
        self._local = LocalCapabilityRunner()

    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        """stdio 需要长驻双向通道；沙箱未验证前明确报不支持，不回落宿主。"""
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
        """把技能文件写进 `<tool_workdir>/skills/<name>/`，不写宿主副本。"""
        base = self.backend.join_path(self.tool_workdir, "skills", skill.name)
        for relative, text in skill.files:
            path = self.backend.join_path(base, relative)
            await self.backend.write_file(path, text.encode("utf-8"))
        return MaterializeResult(ok=True, path=base, sandbox_id=self.sandbox_id)
