from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from agentscope.message import TextBlock
from agentscope.tool import (
    BackendBase,
    Bash,
    Edit,
    FunctionTool,
    Glob,
    Grep,
    LocalBackend,
    Read,
    ToolBase,
    ToolChunk,
    ToolGroup,
    Toolkit,
    ToolMiddlewareBase,
    Write,
)

from devops_agent.capability import Capability, CapabilityTool
from devops_agent.contract import READONLY_TOOL_NAMES as READONLY_NAMES
from devops_agent.contract import WRITE_TOOL_NAMES as WRITE_NAMES
from devops_agent.contract import shell_name as shell_name
from devops_agent.permission import DecisionBuffer
from devops_agent.ports import CapabilityRunner, McpServerSpec
from devops_agent.tooling.gitops import build_gitops_tools
from devops_agent.tooling.guard import build_guard

READONLY_TOOL_NAMES: tuple[str, ...] = READONLY_NAMES
WRITE_TOOL_NAMES: tuple[str, ...] = WRITE_NAMES

Middlewares = Sequence[ToolMiddlewareBase] | None


BackendFactory = Callable[[], BackendBase]


_REMOTE_GLOB_HELPER_PATH = "/root/.agentscope/_glob_helper.py"


def _constant(tool: ToolBase) -> Callable[[], ToolBase]:
    def make() -> ToolBase:
        return tool

    return make


class _WorkdirBackend(LocalBackend):
    def __init__(self, workdir: str) -> None:
        self._cwd_root: str = workdir

    async def getcwd(self) -> str:
        return self._cwd_root


def _factories(
    cwd: str,
    middlewares: Middlewares,
    scope: str,
    extra: Mapping[str, ToolBase] | None = None,
    backend_factory: BackendFactory | None = None,
    decision_sink: DecisionBuffer | None = None,
    *,
    container: bool = False,
) -> dict[str, Callable[[], ToolBase]]:
    def backend() -> BackendBase:
        if backend_factory is not None:
            return backend_factory()
        return _WorkdirBackend(cwd)

    mws: list[ToolMiddlewareBase] = [
        build_guard(cwd, scope, decision_sink, container=container),
        *(middlewares or []),
    ]

    def glob_tool() -> ToolBase:
        instance = backend()
        helper = None if isinstance(instance, LocalBackend) else _REMOTE_GLOB_HELPER_PATH
        return Glob(middlewares=mws, backend=instance, glob_helper_path=helper)

    factories: dict[str, Callable[[], ToolBase]] = {
        "bash": lambda: Bash(cwd=cwd, middlewares=mws, backend=backend()),
        "read": lambda: Read(middlewares=mws, backend=backend()),
        "glob": glob_tool,
        "grep": lambda: Grep(middlewares=mws, backend=backend()),
        "write": lambda: Write(middlewares=mws, backend=backend()),
        "edit": lambda: Edit(middlewares=mws, backend=backend()),
    }
    for tool in build_gitops_tools(cwd, mws, backend_factory=backend_factory):
        factories[tool.name] = _constant(tool)
    for name, tool in (extra or {}).items():
        factories[name] = _constant(tool)
    return factories


def build_toolkit_for(
    names: Sequence[str],
    workdir: str | os.PathLike[str],
    middlewares: Middlewares = None,
    *,
    scope: str = "workspace",
    extra: Mapping[str, ToolBase] | None = None,
    backend_factory: BackendFactory | None = None,
    tool_cwd: str | None = None,
    skills: Sequence[str] | None = None,
    decision_sink: DecisionBuffer | None = None,
) -> Toolkit:
    cwd = tool_cwd or str(Path(workdir).resolve())
    factories = _factories(
        cwd,
        middlewares,
        scope,
        extra,
        backend_factory,
        decision_sink,
        container=bool(tool_cwd),
    )
    unknown = [name for name in names if name not in factories]
    if unknown:
        raise ValueError(f"未知工具: {', '.join(unknown)}")
    return Toolkit(
        tools=[factories[name]() for name in names],
        skills_or_loaders=list(skills) if skills else None,
    )


def build_toolkit(tools: Sequence[FunctionTool] | None = None) -> Toolkit:
    return Toolkit(list(tools) if tools else None)


def build_readonly_toolkit(
    workdir: str | os.PathLike[str],
    middlewares: Middlewares = None,
    *,
    scope: str = "readonly",
) -> Toolkit:
    return build_toolkit_for(READONLY_TOOL_NAMES, workdir, middlewares, scope=scope)


def readonly_group(tools: Sequence[FunctionTool]) -> ToolGroup:
    return ToolGroup(name="readonly", description="只读工具集", tools=list(tools))


def write_group(tools: Sequence[FunctionTool]) -> ToolGroup:
    return ToolGroup(name="write", description="写入工具集", tools=list(tools))


def _spec_text(value: Any) -> str:
    return str(value or "")


def _spec_args(value: Any) -> tuple[str, ...]:
    return tuple(str(item) for item in value or ())


def _spec_map(value: Any) -> dict[str, str]:
    return {str(key): str(item) for key, item in (value or {}).items()}


def _server_spec(server: Capability, timeout: float = 30.0) -> McpServerSpec:
    spec = server.spec
    return McpServerSpec(
        capability_id=server.id,
        name=server.name,
        transport=str(server.transport or "stdio"),
        placement=server.placement,
        command=_spec_text(spec.get("command")),
        args=_spec_args(spec.get("args")),
        env=_spec_map(spec.get("env")),
        url=_spec_text(spec.get("url")),
        headers=_spec_map(spec.get("headers")),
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
