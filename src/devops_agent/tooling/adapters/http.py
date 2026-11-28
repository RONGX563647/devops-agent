"""工具能力 API —— 暴露已装配工具的 schema，以及外部依赖的就绪状态。

放在 tools 包而不是 observability：schema 来自框架装配区，观测层刻意不 import
agentscope（它只认普通 dict）。由 gateway/app.py 统一 include 两个 router。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from devops_agent.permission import UnknownProfile, default_profile, resolve
from devops_agent.tooling import (
    readiness_payload,
    resolve_effective,
    search_status,
    tool_schemas,
)

router = APIRouter(prefix="/api", tags=["tools"])


@router.get("/tools/schema", response_model=list[dict[str, Any]])
async def list_tool_schemas(
    profile: str | None = None,
    session_id: str = "",
) -> list[dict[str, Any]]:
    """按档位返回 name、description 与 parameters JSON Schema。

    profile 缺省取**默认档**（`workspace`，不是只读档）：与不传档位的会话装配一致；
    传了档位就必须和会话实际装配一致，否则「这个工具声明了什么」会答错。
    这里回答的是「工具声明了哪些参数」，不裁剪缺依赖的工具——那是
    `/api/context` 与 `/api/tools/preflight` 的职责。
    """
    try:
        resolved = resolve(profile or None)
    except UnknownProfile:
        resolved = default_profile()
    schemas = await tool_schemas(resolved.tools)
    if not session_id:
        return schemas
    # 带会话时合并能力域：只有开启且就绪的 MCP 工具才会出现。
    effective = resolve_effective(session_id, resolved.key)
    schemas.extend(
        {
            "type": "function",
            "function": {
                "name": tool.exposed,
                "description": tool.description,
                "parameters": tool.input_schema,
            },
        }
        for tool in effective.tools
    )
    return schemas


@router.get("/tools/preflight")
async def tool_preflight() -> dict[str, Any]:
    """外部依赖预检：哪个工具缺什么可执行文件、怎么装。

    工具在 Schema 里"声明存在"和"真的能跑"是两件事：`Grep` 声明得好好的，
    机器上没有 `rg` 时每次调用都以 exit 127 结束。前端把这里的结果和 schema
    一起展示，就能解释「为什么这个工具一用就报错」。
    """
    return readiness_payload()


@router.get("/tools/search")
async def search_tool_status() -> dict[str, Any]:
    """联网工具的就绪状态：前端据此决定「联网」按钮能不能点、为什么不能点。

    没有检索后端时按钮必须置灰并给出原因（缺哪个环境变量），而不是给一个
    点下去毫无反应的开关 —— 那种「空开关」是最难排查的一类缺陷。
    """
    return search_status()
