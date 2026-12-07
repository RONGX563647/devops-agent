from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from typing import Any

from devops_agent.capability.models import Capability, CapabilityError, CapabilityTool
from devops_agent.contract import READONLY_TOOL_NAMES, WRITE_TOOL_NAMES
from devops_agent.ports import DiscoveredTool, McpServerSpec

_TRANSPORTS = {"stdio", "http", "sse"}
_PLACEMENTS = {"local", "opensandbox", "auto", "remote"}
_PROFILE_WRITE = {"workspace", "execute", "unrestricted"}
_BUILTIN_TOOLS = frozenset(READONLY_TOOL_NAMES + WRITE_TOOL_NAMES)


def to_capability(row: dict[str, Any]) -> Capability:
    spec = json.loads(row["spec_json"] or "{}")
    return Capability(
        id=row["id"],
        kind=row["kind"],
        name=row["name"],
        description=row["description"],
        transport=row["transport"],
        placement=row["placement"],
        spec=spec if isinstance(spec, dict) else {},
        enabled=bool(row["enabled"]),
        health=row["health"],
        last_error=row["last_error"],
        last_probe_at=row["last_probe_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def tool_payload(tools: Sequence[DiscoveredTool]) -> list[dict[str, Any]]:
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": dict(tool.input_schema),
            "read_only": tool.read_only,
        }
        for tool in tools
    ]


def exposed_name(server_name: str, tool_name: str) -> str:
    return f"mcp__{_slug(server_name)}__{_slug(tool_name)}"


def tool_allowed(tool: CapabilityTool, profile: str) -> bool:
    if profile == "readonly":
        return tool.read_only
    if profile in _PROFILE_WRITE:
        return True
    return tool.read_only


def missing_tools(required_tools: Sequence[str]) -> list[str]:
    return [name for name in required_tools if name not in _BUILTIN_TOOLS]


def skill_health(required_tools: Sequence[str]) -> tuple[str, str]:
    missing = missing_tools(required_tools)
    if not missing:
        return "ready", ""
    return "unhealthy", f"缺少依赖工具: {', '.join(missing)}"


def mcp_fields(
    payload: dict[str, Any],
    current: Capability | None,
    *,
    allow_local_exec: bool,
    check_name: Callable[[str, str], str],
) -> tuple[str, str, str, dict[str, Any]]:
    name = check_name(
        _mcp_value(payload, "name", current, "").strip(),
        current.id if current is not None else "",
    )
    transport, placement = _transport_placement(
        _mcp_value(payload, "transport", current, "stdio"),
        _mcp_value(payload, "placement", current, "local"),
    )
    _check_local_exec(transport, placement, allow_local_exec)
    spec = _mcp_spec_payload(
        payload,
        transport,
        base=current.spec if current is not None else None,
    )
    return name, transport, placement, spec


def server_spec(capability: Capability, timeout_seconds: float) -> McpServerSpec:
    spec = capability.spec
    return McpServerSpec(
        capability_id=capability.id,
        name=capability.name,
        transport=str(capability.transport or "stdio"),
        placement=capability.placement,
        command=_spec_text(spec, "command"),
        args=_spec_args(spec),
        env=_spec_map(spec, "env"),
        url=_spec_text(spec, "url"),
        headers=_spec_map(spec, "headers"),
        timeout_seconds=timeout_seconds,
    )


def _slug(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)


def _spec_text(spec: dict[str, Any], key: str) -> str:
    return str(spec.get(key) or "")


def _spec_args(spec: dict[str, Any]) -> tuple[str, ...]:
    return tuple(str(item) for item in (spec.get("args") or ()))


def _spec_map(spec: dict[str, Any], key: str) -> dict[str, str]:
    return {str(k): str(v) for k, v in (spec.get(key) or {}).items()}


def _mcp_value(
    payload: dict[str, Any],
    key: str,
    current: Capability | None,
    default: str,
) -> str:
    value = payload.get(key)
    if value:
        return str(value)
    if current is not None:
        return str(getattr(current, key, "") or default)
    return default


def _transport_placement(transport: str, placement: str) -> tuple[str, str]:
    if transport not in _TRANSPORTS:
        raise CapabilityError("capability_invalid", "未知传输类型")
    if transport in {"http", "sse"}:
        return transport, "remote"
    if placement not in _PLACEMENTS or placement == "remote":
        raise CapabilityError("capability_invalid", "stdio 的执行位置只能是 local/opensandbox/auto")
    return transport, placement


def _check_local_exec(transport: str, placement: str, allow_local_exec: bool) -> None:
    if transport == "stdio" and placement in {"local", "auto"} and not allow_local_exec:
        raise CapabilityError(
            "capability_transport_unsupported",
            "宿主 stdio 执行未开启（capability.allow_local_exec=false）",
        )


def _mcp_spec_payload(
    payload: dict[str, Any],
    transport: str,
    *,
    base: dict[str, Any] | None = None,
) -> dict[str, Any]:
    previous = base or {}
    env = _pairs(payload.get("env", previous.get("env") or {}), "env")
    headers = _pairs(payload.get("headers", previous.get("headers") or {}), "headers")
    spec: dict[str, Any] = {
        "env": env,
        "headers": headers,
        "env_refs": _public_refs(env),
        "header_refs": _public_refs(headers),
    }
    if transport == "stdio":
        spec.update(_stdio_fields(payload, previous))
    else:
        spec["url"] = _remote_url(payload, previous)
    return spec


def _pairs(value: Any, label: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise CapabilityError("capability_invalid", f"{label} 必须是对象")
    return {str(key): str(item) for key, item in value.items()}


def _stdio_fields(payload: dict[str, Any], previous: dict[str, Any]) -> dict[str, Any]:
    command = str(payload.get("command") or previous.get("command") or "").strip()
    if not command:
        raise CapabilityError("capability_invalid", "stdio 传输必须提供 command")
    args = payload.get("args", previous.get("args") or [])
    if not isinstance(args, list):
        raise CapabilityError("capability_invalid", "args 必须是数组")
    return {"command": command, "args": [str(item) for item in args]}


def _remote_url(payload: dict[str, Any], previous: dict[str, Any]) -> str:
    url = str(payload.get("url") or previous.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise CapabilityError("capability_invalid", "远程 MCP 只允许 http/https")
    return url


def _public_refs(values: dict[str, Any]) -> dict[str, str]:
    refs: dict[str, str] = {}
    for key, value in values.items():
        text = str(value)
        refs[str(key)] = text if text.startswith("vault://") else "***"
    return refs
