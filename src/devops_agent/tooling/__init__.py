"""工具模块：工具目录、schema、预检、联网检索与敏感路径守卫。

职责（不变量）：

- 按名字装配 AgentScope 内置工具（`catalog`），工具名来自 `contract.tool_names`；
- 对外提供工具 schema（`schema`）、外部依赖预检（`preflight`）与检索状态（`web_search`）；
- 敏感路径守卫（`guard`）是工具级中间件，与 `permission` 的声明式规则互补；
- HTTP 端点在 `adapters/http.py`，只由组合根挂载。

允许依赖：`contract`、`config`、`permission`（档位决定工具集）。
明确不做：权限判定（委托 permission）、执行面（execution）、会话编排。
"""

from __future__ import annotations

from devops_agent.capability import open_service as open_service
from devops_agent.capability import resolve_effective as resolve_effective
from devops_agent.contract import READONLY_TOOL_NAMES as READONLY_TOOL_NAMES
from devops_agent.contract import WRITE_TOOL_NAMES as WRITE_TOOL_NAMES
from devops_agent.tooling.capability_manager import (
    build_capability_manager_tools as build_capability_manager_tools,
)
from devops_agent.tooling.catalog import BackendFactory as BackendFactory
from devops_agent.tooling.catalog import build_toolkit_for as build_toolkit_for
from devops_agent.tooling.mcp_tools import build_mcp_tools as build_mcp_tools
from devops_agent.tooling.preflight import health_payload as health_payload
from devops_agent.tooling.preflight import missing_tools as missing_tools
from devops_agent.tooling.preflight import readiness_payload as readiness_payload
from devops_agent.tooling.schema import tool_schemas as tool_schemas
from devops_agent.tooling.search_mode import SEARCH_MODE_ENV as SEARCH_MODE_ENV
from devops_agent.tooling.search_mode import forced_on as forced_on
from devops_agent.tooling.search_mode import search_mode as search_mode
from devops_agent.tooling.selection import ToolInventory as ToolInventory
from devops_agent.tooling.selection import resolve_inventory as resolve_inventory
from devops_agent.tooling.web_search import WebSearchTool as WebSearchTool
from devops_agent.tooling.web_search import build_backend as build_backend
from devops_agent.tooling.web_search import search_status as search_status

__all__ = [
    "BackendFactory",
    "READONLY_TOOL_NAMES",
    "SEARCH_MODE_ENV",
    "WRITE_TOOL_NAMES",
    "WebSearchTool",
    "build_backend",
    "build_capability_manager_tools",
    "build_mcp_tools",
    "build_toolkit_for",
    "forced_on",
    "health_payload",
    "missing_tools",
    "open_service",
    "readiness_payload",
    "resolve_effective",
    "search_status",
    "search_mode",
    "tool_schemas",
    "ToolInventory",
    "resolve_inventory",
]
