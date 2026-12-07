from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class McpServerSpec:
    capability_id: str
    name: str
    transport: str
    placement: str
    command: str = ""
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    url: str = ""
    headers: Mapping[str, str] = field(default_factory=dict)
    timeout_seconds: float = 8.0


@dataclass(frozen=True, slots=True)
class DiscoveredTool:
    name: str
    description: str = ""
    input_schema: Mapping[str, object] = field(default_factory=dict)
    read_only: bool = False


@dataclass(frozen=True, slots=True)
class ProbeResult:
    ok: bool
    tools: tuple[DiscoveredTool, ...] = ()
    error_code: str = ""
    error: str = ""


@dataclass(frozen=True, slots=True)
class SkillFiles:
    capability_id: str
    name: str
    root: str
    files: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class MaterializeResult:
    ok: bool
    path: str = ""
    sandbox_id: str = ""
    error: str = ""


class CapabilityRunner(Protocol):
    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult: ...

    async def call_mcp(
        self,
        spec: McpServerSpec,
        tool_name: str,
        arguments: Mapping[str, object],
    ) -> str: ...

    async def materialize_skill(self, skill: SkillFiles) -> MaterializeResult: ...


def tools_from_schemas(schemas: Sequence[Mapping[str, object]]) -> tuple[DiscoveredTool, ...]:
    tools: list[DiscoveredTool] = []
    for item in schemas:
        name = str(item.get("name") or "")
        if not name:
            continue
        schema = item.get("input_schema") or item.get("inputSchema") or {}
        tools.append(
            DiscoveredTool(
                name=name,
                description=str(item.get("description") or ""),
                input_schema=schema if isinstance(schema, Mapping) else {},
                read_only=bool(item.get("read_only") or item.get("readOnlyHint")),
            )
        )
    return tuple(tools)
