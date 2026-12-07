from __future__ import annotations

from typing import Any

from fastapi import Request

from devops_agent.contract import workspace_http
from devops_agent.ports import AppStatus, container_of
from devops_agent.workspace.adapters.sandbox_runtime import prepare
from devops_agent.workspace.errors import WorkspaceError
from devops_agent.workspace.models import WorkspaceRef
from devops_agent.workspace.service import WorkspaceService


def workspace_service_of(request: Request) -> WorkspaceService:
    return container_of(request).resolve(WorkspaceService)


def resolve_workspace(
    request: Request, session_id: str, requested_id: str | None
) -> WorkspaceRef | None:
    service = workspace_service_of(request)
    if not service.policy.enabled:
        return None
    try:
        return service.resolve(session_id, requested_id)
    except WorkspaceError as exc:
        raise workspace_http(exc.code) from None


async def execution_for(
    request: Request, workspace: WorkspaceRef | None, session_id: str = ""
) -> Any | None:
    if workspace is None:
        return None
    if container_of(request).resolve(AppStatus).sandbox_manager is None:
        return None
    return await prepare(request, workspace, session_id)


__all__ = ["execution_for", "resolve_workspace", "workspace_service_of"]
