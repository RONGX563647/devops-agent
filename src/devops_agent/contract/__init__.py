"""线协议共享内核：运行状态、SSE 帧契约与错误码。

模块职责（不变量）：

- 只被 import，不 import 任何业务模块；改帧字段 / 错误码不必读会话锁与编排顺序；
- 所有跨模块 DTO、状态枚举、事件类型都从这里取，避免出现第二份字符串；
- 导入顺序 status → frames → errors，frames 依赖 status，errors 独立。

明确不做：HTTP 状态码映射之外的 Web 逻辑、持久化、配置读取。
"""

from __future__ import annotations

from devops_agent.contract.errors import (
    STATUS_OF as STATUS_OF,
)
from devops_agent.contract.errors import (
    ErrorCode as ErrorCode,
)
from devops_agent.contract.errors import (
    http_error as http_error,
)
from devops_agent.contract.errors import (
    status_for as status_for,
)
from devops_agent.contract.errors import (
    workspace_http as workspace_http,
)
from devops_agent.contract.events import (
    EVENT_BASE_FIELDS as EVENT_BASE_FIELDS,
)
from devops_agent.contract.events import (
    EVENT_MEMORY_FIELDS as EVENT_MEMORY_FIELDS,
)
from devops_agent.contract.events import (
    EVENT_SCALAR_FIELDS as EVENT_SCALAR_FIELDS,
)
from devops_agent.contract.events import (
    EVENT_SCHEMA_VERSION as EVENT_SCHEMA_VERSION,
)
from devops_agent.contract.events import (
    EVENT_TYPES as EVENT_TYPES,
)
from devops_agent.contract.events import (
    SPAN_EVENT_TYPES as SPAN_EVENT_TYPES,
)
from devops_agent.contract.events import (
    contract_error as contract_error,
)
from devops_agent.contract.events import (
    unknown_event_types as unknown_event_types,
)
from devops_agent.contract.frames import (
    EVENT_DONE as EVENT_DONE,
)
from devops_agent.contract.frames import (
    EVENT_PARKED as EVENT_PARKED,
)
from devops_agent.contract.frames import (
    FRAME_RUN_DONE as FRAME_RUN_DONE,
)
from devops_agent.contract.frames import (
    FRAME_RUN_ERROR as FRAME_RUN_ERROR,
)
from devops_agent.contract.frames import (
    FRAME_RUN_META as FRAME_RUN_META,
)
from devops_agent.contract.frames import (
    FRAME_RUN_PARKED as FRAME_RUN_PARKED,
)
from devops_agent.contract.frames import (
    PENDING_EXPIRES_AT as PENDING_EXPIRES_AT,
)
from devops_agent.contract.frames import (
    PENDING_STATUS as PENDING_STATUS,
)
from devops_agent.contract.frames import (
    PENDING_TOOL_CALLS as PENDING_TOOL_CALLS,
)
from devops_agent.contract.frames import (
    PING_FRAME as PING_FRAME,
)
from devops_agent.contract.frames import (
    REQUEST_ID_HEADER as REQUEST_ID_HEADER,
)
from devops_agent.contract.frames import (
    SSE_HEADERS as SSE_HEADERS,
)
from devops_agent.contract.frames import (
    SSE_MEDIA_TYPE as SSE_MEDIA_TYPE,
)
from devops_agent.contract.frames import (
    PendingPayload as PendingPayload,
)
from devops_agent.contract.frames import (
    RunStatus as RunStatus,
)
from devops_agent.contract.frames import (
    TokenUsage as TokenUsage,
)
from devops_agent.contract.frames import (
    done_frame as done_frame,
)
from devops_agent.contract.frames import (
    error_frame as error_frame,
)
from devops_agent.contract.frames import (
    named_frame as named_frame,
)
from devops_agent.contract.frames import (
    parked_frame as parked_frame,
)
from devops_agent.contract.frames import (
    sse_frame as sse_frame,
)

# 工具名的唯一事实来源：权限按名字选工具，装配按名字建工具，必须同一份列表。
READONLY_TOOL_NAMES: tuple[str, ...] = ("bash", "read", "glob", "grep")
WRITE_TOOL_NAMES: tuple[str, ...] = ("write", "edit")
# 联网检索由独立 net 维度授予，不放进只读集（否则只读档自动获得出站能力）。
SEARCH_TOOL_NAME = "web_search"


def shell_name() -> str:
    """当前平台 shell 的可读名称，供系统提示告知模型该用哪种语法。"""
    import os

    return "cmd.exe (Windows)" if os.name == "nt" else "/bin/sh"


__all__ = [
    "EVENT_BASE_FIELDS",
    "EVENT_DONE",
    "EVENT_MEMORY_FIELDS",
    "EVENT_PARKED",
    "EVENT_SCALAR_FIELDS",
    "EVENT_SCHEMA_VERSION",
    "EVENT_TYPES",
    "FRAME_RUN_DONE",
    "FRAME_RUN_ERROR",
    "FRAME_RUN_META",
    "FRAME_RUN_PARKED",
    "PENDING_EXPIRES_AT",
    "PENDING_STATUS",
    "PENDING_TOOL_CALLS",
    "PING_FRAME",
    "READONLY_TOOL_NAMES",
    "REQUEST_ID_HEADER",
    "SEARCH_TOOL_NAME",
    "SPAN_EVENT_TYPES",
    "SSE_HEADERS",
    "SSE_MEDIA_TYPE",
    "STATUS_OF",
    "WRITE_TOOL_NAMES",
    "ErrorCode",
    "PendingPayload",
    "RunStatus",
    "TokenUsage",
    "contract_error",
    "done_frame",
    "error_frame",
    "http_error",
    "named_frame",
    "parked_frame",
    "shell_name",
    "sse_frame",
    "unknown_event_types",
    "workspace_http",
    "status_for",
]
