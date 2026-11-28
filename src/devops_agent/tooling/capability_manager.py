"""会话级能力管理工具（SPEC-0025）—— 只在内置技能生效时装配。

工具是模型与 `CapabilityService` 之间的窄接口：列表、按会话启停、从链接安装。
写操作只在 workspace / execute / unrestricted 档位注册；只读档只保留查询。
能力域本身不 import agentscope，包装层留在 tooling。
"""

from __future__ import annotations

import json
from typing import Any

from agentscope.message import TextBlock
from agentscope.tool import FunctionTool, ToolBase, ToolChunk

from devops_agent.capability import CapabilityError, CapabilityService

_WRITE_PROFILES = {"workspace", "execute", "unrestricted"}


def _chunk(payload: dict[str, Any]) -> ToolChunk:
    return ToolChunk(content=[TextBlock(text=json.dumps(payload, ensure_ascii=False))])


def _error(exc: CapabilityError) -> ToolChunk:
    return _chunk({"ok": False, "error": exc.message, "code": exc.code})


def _list_tool(service: CapabilityService, session_id: str) -> ToolBase:
    async def call() -> ToolChunk:
        try:
            items = service.list_capabilities(session_id=session_id)["items"]
        except CapabilityError as exc:
            return _error(exc)
        return _chunk(
            {
                "ok": True,
                "items": [
                    {
                        "name": item["name"],
                        "kind": item["kind"],
                        "health": item["health"],
                        "placement": item["placement"],
                        "enabled": item["enabled"],
                        "effective": item["effective"],
                        "builtin": item["builtin"],
                        "tool_count": item["tool_count"],
                    }
                    for item in items
                ],
            }
        )

    return FunctionTool(
        call,
        name="capability_list",
        description="列出 MCP 与技能能力：状态、执行位置、当前会话是否生效、工具数。",
        input_schema={"type": "object", "properties": {}},
        is_read_only=True,
    )


def _toggle_tool(service: CapabilityService, session_id: str) -> ToolBase:
    async def call(name: str = "", enabled: bool = True) -> ToolChunk:
        if not session_id:
            return _chunk({"ok": False, "error": "当前会话没有 id，无法做会话级覆盖"})
        items = service.list_capabilities(session_id=session_id)["items"]
        target = next((item for item in items if item["name"] == name), None)
        if target is None:
            return _chunk({"ok": False, "error": f"没有名为 {name} 的能力"})
        try:
            if enabled:
                item = await service.enable(target["id"], scope="session", scope_id=session_id)
            else:
                item = await service.disable(target["id"], scope="session", scope_id=session_id)
        except CapabilityError as exc:
            return _error(exc)
        return _chunk(
            {
                "ok": True,
                "name": item["name"],
                "health": item["health"],
                "enabled": enabled,
                "scope": "session",
                "note": "下一轮生效",
            }
        )

    return FunctionTool(
        call,
        name="capability_toggle",
        description="在当前会话启用或停用指定名称的 MCP / 技能；只影响本会话，下一轮生效。",
        input_schema={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "能力名称（来自 capability_list）"},
                "enabled": {"type": "boolean", "description": "true 启用，false 停用"},
            },
            "required": ["name", "enabled"],
        },
        is_read_only=False,
    )


def _install_tool(service: CapabilityService, session_id: str) -> ToolBase:
    async def call(link: str = "", placement: str = "auto") -> ToolChunk:
        if not session_id:
            return _chunk({"ok": False, "error": "当前会话没有 id，无法安装到会话"})
        try:
            result = await service.install_link(
                link,
                placement=placement,
                enable=True,
                scope="session",
                session_id=session_id,
            )
        except CapabilityError as exc:
            return _error(exc)
        return _chunk({"ok": True, **result, "scope": "session", "note": "下一轮生效"})

    return FunctionTool(
        call,
        name="capability_install_link",
        description=(
            "从 HTTPS 链接安装技能 zip 或 MCP 配置 JSON 到当前会话。"
            "支持 skill+https://…zip、mcp+https://…json；只允许公网 HTTPS。"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "link": {"type": "string", "description": "HTTPS 链接或带 skill+/mcp+ 前缀"},
                "placement": {
                    "type": "string",
                    "enum": ["auto", "local", "opensandbox"],
                    "description": "stdio 的执行位置；默认 auto",
                },
            },
            "required": ["link"],
        },
        is_read_only=False,
    )


def build_capability_manager_tools(
    service: CapabilityService,
    session_id: str,
    profile: str,
) -> list[ToolBase]:
    """按档位生成管理工具；只读档不注册写操作。"""
    tools: list[ToolBase] = [_list_tool(service, session_id)]
    if profile in _WRITE_PROFILES:
        tools.append(_toggle_tool(service, session_id))
        tools.append(_install_tool(service, session_id))
    return tools
