"""能力域的数据形状与错误（SPEC-0024 §4）—— 不 import 框架、不做 IO。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 错误码 → HTTP 状态：服务层只抛 CapabilityError，适配器统一翻译。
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
    """能力域的可预期错误；`code` 是前端与测试共同依赖的稳定契约。"""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code

    @property
    def status_code(self) -> int:
        """HTTP 状态码（未知码按 500，绝不静默伪装成 200）。"""
        return _STATUS.get(self.code, 500)


@dataclass(slots=True)
class CapabilityTool:
    """探测到的 MCP 工具（`exposed` 是加上命名空间后的模型可见名）。"""

    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)
    read_only: bool = False
    exposed: str = ""


@dataclass(slots=True)
class Capability:
    """一条能力注册记录（不含敏感值，spec 里的密钥只有 `vault://` 引用）。"""

    id: str
    kind: str  # mcp / skill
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
        """技能的宿主目录（MCP 返回空串）。"""
        return str(self.spec.get("local_path") or "")

    @property
    def ready(self) -> bool:
        """探测就绪：只有 ready 才可能被暴露。"""
        return self.health == "ready"

    def to_dict(self) -> dict[str, Any]:
        """对外的稳定形状：不返回 spec 里的敏感值（调用方已保证只有引用）。"""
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
        """详情形状：比列表多一份工具入参，列表端点不背这个体积。"""
        return {**self.to_dict(), "tools": self._tool_rows(with_schema=True)}

    def _tool_rows(self, *, with_schema: bool = False) -> list[dict[str, Any]]:
        """工具的对外投影；`input_schema` 只在详情里给，列表按数量级省掉。"""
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
        """只暴露非敏感字段；env/headers 的值已被服务层替换为引用名。

        `local_path` 是技能的宿主目录：用户要知道「它装在哪」才谈得上排查，
        而这条路径本来就写在 spec 里（不是密钥来源）。
        """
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
    """本轮真正暴露的能力；`hidden` 给出每一项未暴露的原因。"""

    mcp_servers: tuple[Capability, ...] = ()
    skills: tuple[Capability, ...] = ()
    hidden: tuple[dict[str, Any], ...] = ()

    @property
    def tools(self) -> tuple[CapabilityTool, ...]:
        """扁平工具清单（名字已命名空间化）。"""
        return tuple(tool for server in self.mcp_servers for tool in server.tools if tool.exposed)

    @property
    def skill_paths(self) -> tuple[str, ...]:
        """宿主可读的技能目录；Toolkit 用它加载 SKILL.md。"""
        return tuple(skill.local_path for skill in self.skills if skill.local_path)

    def to_dict(self) -> dict[str, Any]:
        """API 响应：与 SPEC-0024 §6.6 的 effective 示例一致。"""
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
