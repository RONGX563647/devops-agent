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

READONLY_TOOL_NAMES: tuple[str, ...] = ("bash", "read", "glob", "grep")
WRITE_TOOL_NAMES: tuple[str, ...] = ("write", "edit")
GITOPS_TOOL_NAMES: tuple[str, ...] = ("git_push", "gh_pr_create")

SEARCH_TOOL_NAME = "web_search"

TOOL_DISPLAY_NAMES: dict[str, str] = {
    "bash": "Bash",
    "read": "Read",
    "glob": "Glob",
    "grep": "Grep",
    "write": "Write",
    "edit": "Edit",
    "git_push": "GitPush",
    "gh_pr_create": "PRCreate",
    SEARCH_TOOL_NAME: SEARCH_TOOL_NAME,
}


def tool_display_name(tool: str) -> str:
    return TOOL_DISPLAY_NAMES.get(tool, tool)


def shell_name() -> str:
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
    "GITOPS_TOOL_NAMES",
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
    "TOOL_DISPLAY_NAMES",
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
    "tool_display_name",
]
