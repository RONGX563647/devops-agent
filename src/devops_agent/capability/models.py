from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

_STATUS: dict[str, int] = {
    "capability_not_found": 404,
    "capability_name_conflict": 409,
    "capability_disabled": 403,
    "capability_probe_failed": 409,
    "capability_probe_timeout": 409,
    "capability_transport_unsupported": 409,
    "capability_placement_unavailable": 409,
    "capability_skill_invalid": 422,
    "capability_link_invalid": 422,
    "capability_link_blocked": 422,
    "capability_link_failed": 502,
    "capability_secret_missing": 422,
    "capability_binding_conflict": 409,
    "capability_limit_exceeded": 422,
    "capability_invalid": 400,
}


class CapabilityError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code

    @property
    def status_code(self) -> int:
        return _STATUS.get(self.code, 500)


@dataclass(slots=True)
class CapabilityTool:
    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)
    read_only: bool = False
    exposed: str = ""


@dataclass(slots=True)
class Capability:
    id: str
    kind: str
    name: str
    description: str
    transport: str | None
    placement: str
    spec: dict[str, Any]
    enabled: bool
    health: str
    last_error: str = ""
    last_probe_at: str | None = None
    created_at: str = ""
    updated_at: str = ""
    tools: list[CapabilityTool] = field(default_factory=list)
    bindings: list[dict[str, Any]] = field(default_factory=list)

    @property
    def local_path(self) -> str:
        return str(self.spec.get("local_path") or "")

    @property
    def ready(self) -> bool:
        return self.health == "ready"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "description": self.description,
            "transport": self.transport,
            "placement": self.placement,
            "enabled": self.enabled,
            "health": self.health,
            "last_error": self.last_error,
            "last_probe_at": self.last_probe_at,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "tool_count": len(self.tools),
            "write_tool_count": sum(1 for tool in self.tools if not tool.read_only),
            "tools": self._tool_rows(),
            "builtin": bool(self.spec.get("builtin")),
            "bindings": list(self.bindings),
            "spec": self._public_spec(),
        }

    def detail_dict(self) -> dict[str, Any]:
        return {**self.to_dict(), "tools": self._tool_rows(with_schema=True)}

    def _tool_rows(self, *, with_schema: bool = False) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for tool in self.tools:
            row: dict[str, Any] = {
                "name": tool.name,
                "exposed": tool.exposed,
                "description": tool.description,
                "read_only": tool.read_only,
            }
            if with_schema:
                row["input_schema"] = tool.input_schema
            rows.append(row)
        return rows

    def _public_spec(self) -> dict[str, Any]:
        keep = {
            "command",
            "args",
            "url",
            "source",
            "entry",
            "local_path",
            "required_tools",
            "file_manifest",
            "has_scripts",
            "env_refs",
            "header_refs",
        }
        return {key: self.spec[key] for key in keep if key in self.spec}


@dataclass(slots=True)
class EffectiveCapabilities:
    mcp_servers: tuple[Capability, ...] = ()
    skills: tuple[Capability, ...] = ()
    hidden: tuple[dict[str, Any], ...] = ()

    @property
    def tools(self) -> tuple[CapabilityTool, ...]:
        return tuple(tool for server in self.mcp_servers for tool in server.tools if tool.exposed)

    @property
    def skill_paths(self) -> tuple[str, ...]:
        return tuple(skill.local_path for skill in self.skills if skill.local_path)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tools": [
                {
                    "name": tool.exposed,
                    "description": tool.description,
                    "read_only": tool.read_only,
                    "source": server.id,
                }
                for server in self.mcp_servers
                for tool in server.tools
                if tool.exposed
            ],
            "skills": [
                {"id": skill.id, "name": skill.name, "placement": skill.placement}
                for skill in self.skills
            ],
            "hidden": list(self.hidden),
        }
