from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

from devops_agent.config import WorkspacePolicy
from devops_agent.storage import repository as repo
from devops_agent.workspace.models import (
    Repository,
    Workspace,
    WorkspaceSandbox,
    WorkspaceSession,
    WorkspaceWorktree,
    now_iso,
)

_INITIALIZED: set[str] = set()
_INIT_LOCK = threading.Lock()


@contextmanager
def connect(db_path: Path | None = None) -> Iterator[Any]:
    with repo.connect(db_path) as conn:
        path = db_path if db_path is not None else repo.default_db_path()
        key = str(Path(path).expanduser().resolve())
        with _INIT_LOCK:
            if key not in _INITIALIZED:
                repo.init_db(conn)
                _INITIALIZED.add(key)
        yield conn


def _workspace(row: dict[str, Any]) -> Workspace:
    return Workspace(
        id=str(row["id"]),
        name=str(row["name"]),
        owner=str(row["owner"]),
        root_path=str(row["root_path"]),
        default_profile=str(row["default_profile"]),
        status=str(row["status"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        archived_at=row.get("archived_at"),
    )


def _repository(row: dict[str, Any]) -> Repository:
    return Repository(
        workspace_id=str(row["workspace_id"]),
        source=str(row["source"]),
        managed=bool(row["managed"]),
        remote_url=str(row["remote_url"]),
        branch=str(row["branch"]),
        base_commit=str(row["base_commit"]),
        credential_ref=str(row["credential_ref"]),
        detected_git=bool(row["detected_git"]),
        created_at=str(row["created_at"]),
    )


def _session(row: dict[str, Any]) -> WorkspaceSession:
    return WorkspaceSession(
        session_id=str(row["session_id"]),
        workspace_id=str(row["workspace_id"]),
        bound_at=str(row["bound_at"]),
        bound_by=str(row["bound_by"]),
    )


def list_workspaces(conn: Any, *, status: str | None = None) -> list[Workspace]:
    return [_workspace(row) for row in repo.list_workspaces(conn, status=status)]


def get_workspace(conn: Any, workspace_id: str) -> Workspace | None:
    row = repo.get_workspace(conn, workspace_id)
    return _workspace(row) if row is not None else None


def get_repository(conn: Any, workspace_id: str) -> Repository | None:
    row = repo.get_repository(conn, workspace_id)
    return _repository(row) if row is not None else None


def find_active_by_name(conn: Any, name: str) -> Workspace | None:
    row = repo.find_active_by_name(conn, name)
    return _workspace(row) if row is not None else None


def find_active_by_root(conn: Any, root_path: str) -> Workspace | None:
    row = repo.find_active_by_root(conn, root_path)
    return _workspace(row) if row is not None else None


def count_workspaces(conn: Any, *, status: str | None = None) -> int:
    return repo.count_workspaces(conn, status=status)


def insert(conn: Any, workspace: Workspace, repository: Repository) -> None:
    repo.insert_workspace(
        conn,
        {
            "id": workspace.id,
            "name": workspace.name,
            "owner": workspace.owner,
            "root_path": workspace.root_path,
            "default_profile": workspace.default_profile,
            "status": workspace.status,
            "created_at": workspace.created_at,
            "updated_at": workspace.updated_at,
        },
        {
            "workspace_id": repository.workspace_id,
            "source": repository.source,
            "managed": repository.managed,
            "remote_url": repository.remote_url,
            "branch": repository.branch,
            "base_commit": repository.base_commit,
            "credential_ref": repository.credential_ref,
            "detected_git": repository.detected_git,
            "created_at": repository.created_at,
        },
    )


def update(conn: Any, workspace: Workspace, **fields: Any) -> Workspace:
    repo.update_workspace(conn, workspace.id, **fields)
    row = repo.get_workspace(conn, workspace.id)
    return _workspace(row) if row is not None else replace(workspace, **fields)


def delete(conn: Any, workspace_id: str) -> bool:
    return repo.delete_workspace(conn, workspace_id)


def _sandbox(row: dict[str, Any]) -> WorkspaceSandbox:
    return WorkspaceSandbox(
        workspace_id=str(row["workspace_id"]),
        sandbox_id=str(row["sandbox_id"]),
        bind_key=str(row["bind_key"]),
        state=str(row["state"]),
        image=str(row["image"]),
        epoch=int(row["epoch"]),
        seed_digest=str(row["seed_digest"]),
        seeded_at=row.get("seeded_at"),
        last_sync_at=row.get("last_sync_at"),
        error_code=str(row["error_code"]),
        updated_at=str(row["updated_at"]),
    )


def get_sandbox(conn: Any, workspace_id: str) -> WorkspaceSandbox | None:
    row = repo.get_workspace_sandbox(conn, workspace_id)
    return _sandbox(row) if row is not None else None


def insert_sandbox(conn: Any, sandbox: WorkspaceSandbox) -> None:
    repo.insert_workspace_sandbox(
        conn,
        {
            "workspace_id": sandbox.workspace_id,
            "sandbox_id": sandbox.sandbox_id,
            "bind_key": sandbox.bind_key,
            "state": sandbox.state,
            "image": sandbox.image,
            "epoch": sandbox.epoch,
            "seed_digest": sandbox.seed_digest,
            "seeded_at": sandbox.seeded_at,
            "last_sync_at": sandbox.last_sync_at,
            "error_code": sandbox.error_code,
            "updated_at": sandbox.updated_at,
        },
    )


def update_sandbox(conn: Any, workspace_id: str, **fields: Any) -> WorkspaceSandbox:
    repo.update_workspace_sandbox(conn, workspace_id, **fields)
    row = repo.get_workspace_sandbox(conn, workspace_id)
    if row is None:
        raise LookupError(f"workspace_sandboxes 无此工作区: {workspace_id}")
    return _sandbox(row)


def list_sandboxes(conn: Any, *, states: tuple[str, ...] = ()) -> list[WorkspaceSandbox]:
    return [_sandbox(row) for row in repo.list_workspace_sandboxes(conn, states=states)]


def _worktree(row: dict[str, Any]) -> WorkspaceWorktree:
    return WorkspaceWorktree(
        session_id=str(row["session_id"]),
        workspace_id=str(row["workspace_id"]),
        path=str(row["path"]),
        branch=str(row["branch"]),
        base_commit=str(row["base_commit"]),
        created_at=str(row["created_at"]),
        last_used_at=str(row["last_used_at"]),
        removed_at=row.get("removed_at"),
    )


def get_worktree(conn: Any, session_id: str) -> WorkspaceWorktree | None:
    row = repo.get_worktree(conn, session_id)
    return _worktree(row) if row is not None else None


def upsert_worktree(conn: Any, worktree: WorkspaceWorktree) -> None:
    repo.upsert_worktree(
        conn,
        {
            "session_id": worktree.session_id,
            "workspace_id": worktree.workspace_id,
            "path": worktree.path,
            "branch": worktree.branch,
            "base_commit": worktree.base_commit,
            "created_at": worktree.created_at,
            "last_used_at": worktree.last_used_at,
            "removed_at": worktree.removed_at,
        },
    )


def touch_worktree(conn: Any, session_id: str) -> None:
    repo.touch_worktree(conn, session_id, now=now_iso())


def list_worktrees(
    conn: Any, workspace_id: str, *, active_only: bool = True
) -> list[WorkspaceWorktree]:
    return [
        _worktree(row) for row in repo.list_worktrees(conn, workspace_id, active_only=active_only)
    ]


def mark_worktree_removed(conn: Any, session_id: str) -> None:
    repo.mark_worktree_removed(conn, session_id, now=now_iso())


def mark_worktrees_removed(conn: Any, workspace_id: str) -> None:
    repo.mark_worktrees_removed(conn, workspace_id, now=now_iso())


def bind_session(conn: Any, session: WorkspaceSession) -> None:
    repo.bind_session(
        conn,
        session_id=session.session_id,
        workspace_id=session.workspace_id,
        bound_at=session.bound_at,
        bound_by=session.bound_by,
    )


def get_session_binding(conn: Any, session_id: str) -> WorkspaceSession | None:
    row = repo.get_session_binding(conn, session_id)
    return _session(row) if row is not None else None


def list_sessions(conn: Any, workspace_id: str) -> list[WorkspaceSession]:
    return [_session(row) for row in repo.list_workspace_sessions(conn, workspace_id)]


def count_sessions(conn: Any, workspace_id: str, *, include_archived: bool = False) -> int:
    return repo.count_workspace_sessions(conn, workspace_id, include_archived=include_archived)


def get_session(conn: Any, session_id: str) -> dict[str, Any] | None:
    return repo.get_workspace_session(conn, session_id)


def session_stats(
    conn: Any,
    workspace_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    return repo.list_workspace_session_stats(
        conn, workspace_id, limit=limit, offset=offset, include_archived=include_archived
    )


def session_stat(conn: Any, session_id: str) -> dict[str, Any] | None:
    return repo.session_stat(conn, session_id)


def unbound_session_stat(conn: Any, session_id: str) -> dict[str, Any] | None:
    return repo.unbound_session_stat(conn, session_id)


def unbound_session_stats(conn: Any, *, limit: int = 50) -> list[dict[str, Any]]:
    return repo.list_unbound_session_stats(conn, limit=limit)


def rename_session(conn: Any, session_id: str, title: str) -> bool:
    return repo.set_session_title(conn, session_id, title)


def archive_session(conn: Any, session_id: str, archived_at: str | None) -> bool:
    return repo.set_session_archived(conn, session_id, archived_at)


def set_session_workspace(conn: Any, session_id: str, workspace_id: str) -> None:
    repo.set_session_workspace(conn, session_id, workspace_id)


def count_long_term(conn: Any, scope_id: str) -> int:
    return repo.count_long_term(conn, "workspace", scope_id)


def list_long_term(
    conn: Any, scope_id: str, *, limit: int = 50, offset: int = 0
) -> list[dict[str, Any]]:
    return repo.list_long_term(
        conn, scope="workspace", scope_id=scope_id, limit=limit, offset=offset
    )


def delete_long_term(conn: Any, scope_id: str) -> int:
    return repo.delete_long_term_scope(conn, "workspace", scope_id)


def claim_sandbox(conn: Any, workspace_id: str, *, owner: str, until: str, now: str) -> bool:
    return repo.claim_workspace_sandbox(conn, workspace_id, owner=owner, until=until, now=now)


def release_sandbox(conn: Any, workspace_id: str, *, owner: str, now: str) -> None:
    repo.release_workspace_sandbox(conn, workspace_id, owner=owner, now=now)


def record_orphan(
    conn: Any,
    *,
    sandbox_id: str,
    workspace_id: str,
    image: str = "",
    epoch: int = 0,
    reason: str = "",
) -> None:
    if not sandbox_id:
        return
    repo.record_sandbox_orphan(
        conn,
        sandbox_id=sandbox_id,
        workspace_id=workspace_id,
        image=image,
        epoch=epoch,
        reason=reason,
        now=now_iso(),
    )


def resolve_orphan(conn: Any, sandbox_id: str) -> None:
    if not sandbox_id:
        return
    repo.resolve_sandbox_orphan(conn, sandbox_id, now=now_iso())


def count_orphans(conn: Any) -> int:
    return repo.count_sandbox_orphans(conn)


def count_leased(conn: Any, *, now: str) -> int:
    return repo.count_leased_sandboxes(conn, now=now)


def count_active_worktrees(conn: Any) -> int:
    return repo.count_active_worktrees(conn)


__all__ = [
    "bind_session",
    "claim_sandbox",
    "connect",
    "count_active_worktrees",
    "count_leased",
    "count_long_term",
    "count_orphans",
    "count_sessions",
    "count_workspaces",
    "delete",
    "delete_long_term",
    "find_active_by_name",
    "archive_session",
    "find_active_by_root",
    "get_repository",
    "get_sandbox",
    "get_session",
    "get_session_binding",
    "get_workspace",
    "get_worktree",
    "insert",
    "insert_sandbox",
    "list_long_term",
    "list_sandboxes",
    "list_sessions",
    "list_workspaces",
    "list_worktrees",
    "mark_worktree_removed",
    "mark_worktrees_removed",
    "record_orphan",
    "release_sandbox",
    "rename_session",
    "resolve_orphan",
    "session_stat",
    "session_stats",
    "set_session_workspace",
    "touch_worktree",
    "unbound_session_stats",
    "upsert_worktree",
    "update",
    "update_sandbox",
]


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


def _row_text(row: dict[str, Any], key: str) -> str:
    return str(row.get(key) or "")


def _row_int(row: dict[str, Any], key: str) -> int:
    return int(row.get(key) or 0)


def session_item(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_id": _row_text(row, "session_id"),
        "title": _row_text(row, "title"),
        "last_at": _row_text(row, "last_run_at") or _row_text(row, "bound_at"),
        "run_count": _row_int(row, "run_count"),
        "failed_count": _row_int(row, "failed_count"),
        "bound_at": _row_text(row, "bound_at"),
        "bound_by": _row_text(row, "bound_by"),
        "archived_at": _row_text(row, "archived_at"),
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
