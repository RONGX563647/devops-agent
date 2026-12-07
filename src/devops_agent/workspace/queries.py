from __future__ import annotations

from typing import Any

from devops_agent.config import WorkspacePolicy
from devops_agent.workspace.models import Repository, Workspace


def scope_id(workspace_id: str) -> str:
    return f"workspace:{workspace_id}"


def summary(workspace: Workspace, repository: Repository | None) -> dict[str, Any]:
    return {
        "id": workspace.id,
        "name": workspace.name,
        "owner": workspace.owner,
        "root_path": workspace.root_path,
        "default_profile": workspace.default_profile,
        "status": workspace.status,
        "created_at": workspace.created_at,
        "updated_at": workspace.updated_at,
        "archived_at": workspace.archived_at,
        "source": repository.source if repository else "",
        "managed": repository.managed if repository else False,
        "remote_url": repository.remote_url if repository else "",
        "branch": repository.branch if repository else "",
        "base_commit": repository.base_commit if repository else "",
        "detected_git": repository.detected_git if repository else False,
    }


def session_item(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_id": str(row.get("session_id") or ""),
        "title": str(row.get("title") or ""),
        "last_at": str(row.get("last_run_at") or row.get("bound_at") or ""),
        "run_count": int(row.get("run_count") or 0),
        "failed_count": int(row.get("failed_count") or 0),
        "bound_at": str(row.get("bound_at") or ""),
        "bound_by": str(row.get("bound_by") or ""),
        "archived_at": str(row.get("archived_at") or ""),
    }


def control(policy: WorkspacePolicy, *, git_available: bool) -> dict[str, Any]:
    return {
        "enabled": policy.enabled,
        "allow_local_import": policy.allow_local_import,
        "allow_git_import": policy.allow_git_import,
        "allowed_local_roots": list(policy.allowed_local_roots),
        "git_available": git_available,
        "max_workspaces": policy.max_workspaces,
        "default_profile": policy.default_profile,
    }


__all__ = ["control", "scope_id", "session_item", "summary"]
