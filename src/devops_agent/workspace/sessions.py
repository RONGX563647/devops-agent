from __future__ import annotations

from typing import TYPE_CHECKING, Any

from devops_agent.workspace import errors, sandbox, store
from devops_agent.workspace.models import WorkspaceRef, WorkspaceSession, now_iso

if TYPE_CHECKING:
    from devops_agent.workspace.service import WorkspaceService


def bind(service: WorkspaceService, session_id: str, workspace_id: str) -> WorkspaceSession:
    session = str(session_id or "").strip()
    if not session:
        raise errors.WorkspaceError(errors.SOURCE_INVALID, "session_id 不能为空")
    with store.connect(service.db_path) as conn:
        workspace = store.get_workspace(conn, workspace_id)
        if workspace is None:
            raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
        if workspace.status != "active":
            raise errors.WorkspaceError(errors.ARCHIVED, "工作区已归档，不能绑定")
        existing = store.get_session_binding(conn, session)
        if existing is not None:
            if existing.workspace_id != workspace_id:
                raise errors.WorkspaceError(
                    errors.ALREADY_BOUND,
                    "会话已绑定其他工作区",
                    workspace_id=existing.workspace_id,
                )
            return existing
        binding = WorkspaceSession(
            session_id=session,
            workspace_id=workspace_id,
            bound_at=now_iso(),
            bound_by="local",
        )
        store.bind_session(conn, binding)
        store.set_session_workspace(conn, session, workspace_id)
    return binding


def resolve(
    service: WorkspaceService, session_id: str, requested_id: str | None = None
) -> WorkspaceRef | None:
    if not service.policy.enabled:
        return None
    requested = str(requested_id or "").strip() or None
    with store.connect(service.db_path) as conn:
        binding = store.get_session_binding(conn, session_id)
        if requested is not None:
            return _bind_and_ref(conn, session_id, requested, binding)
        return _bound_ref(conn, binding)


def _bind_and_ref(
    conn: Any,
    session_id: str,
    requested: str,
    binding: WorkspaceSession | None,
) -> WorkspaceRef:
    workspace = store.get_workspace(conn, requested)
    if workspace is None:
        raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
    if workspace.status != "active":
        raise errors.WorkspaceError(errors.ARCHIVED, "工作区已归档")
    if binding is not None and binding.workspace_id != requested:
        raise errors.WorkspaceError(
            errors.ALREADY_BOUND,
            "会话已绑定其他工作区，需新开会话",
            workspace_id=binding.workspace_id,
        )
    if binding is None:
        store.bind_session(
            conn,
            WorkspaceSession(
                session_id=session_id,
                workspace_id=requested,
                bound_at=now_iso(),
                bound_by="local",
            ),
        )
        store.set_session_workspace(conn, session_id, requested)
    return _ref(conn, workspace)


def _ref(conn: Any, workspace: Any) -> WorkspaceRef:
    repository = store.get_repository(conn, workspace.id)
    row = store.get_sandbox(conn, workspace.id)
    return WorkspaceRef(
        id=workspace.id,
        root_path=workspace.root_path,
        name=workspace.name,
        source=repository.source if repository is not None else "",
        remote_url=repository.remote_url if repository is not None else "",
        branch=repository.branch if repository is not None else "",
        sandbox_state=row.state if row is not None else "",
        sandbox_id=row.sandbox_id if row is not None else "",
        repo_path=sandbox.repo_path_of(row),
        sandbox_error=row.error_code if row is not None else "",
    )


def _bound_ref(conn: Any, binding: WorkspaceSession | None) -> WorkspaceRef | None:
    if binding is None:
        return None
    workspace = store.get_workspace(conn, binding.workspace_id)
    if workspace is None:
        return None
    if workspace.status != "active":
        raise errors.WorkspaceError(errors.ARCHIVED, "工作区已归档")
    return _ref(conn, workspace)


def for_workspace(
    service: WorkspaceService,
    workspace_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
    include_archived: bool = False,
) -> dict[str, Any]:
    with store.connect(service.db_path) as conn:
        workspace = store.get_workspace(conn, workspace_id)
        if workspace is None:
            raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
        rows = store.session_stats(
            conn, workspace_id, limit=limit, offset=offset, include_archived=include_archived
        )
        total = store.count_sessions(conn, workspace_id, include_archived=include_archived)
    return {
        "workspace_id": workspace_id,
        "items": [store.session_item(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def board(
    service: WorkspaceService, *, limit_per_workspace: int = 5, include_archived: bool = False
) -> dict[str, Any]:
    with store.connect(service.db_path) as conn:
        groups: list[dict[str, Any]] = []
        for workspace in store.list_workspaces(conn):
            repository = store.get_repository(conn, workspace.id)
            payload = store.summary(workspace, repository)
            payload["session_count"] = store.count_sessions(
                conn, workspace.id, include_archived=include_archived
            )
            rows = store.session_stats(
                conn,
                workspace.id,
                limit=limit_per_workspace,
                include_archived=include_archived,
            )
            payload["sessions"] = [store.session_item(row) for row in rows]
            groups.append(payload)
        unbound = [
            store.session_item(row)
            for row in store.unbound_session_stats(conn, limit=limit_per_workspace)
        ]
    return {"items": _ordered(groups), "unbound": unbound}


def _ordered(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        [item for item in groups if item["status"] == "active"],
        key=_activity,
        reverse=True,
    ) + sorted(
        [item for item in groups if item["status"] != "active"],
        key=_activity,
        reverse=True,
    )


def _activity(group: dict[str, Any]) -> str:
    stamps = [item["last_at"] for item in group["sessions"] if item.get("last_at")]
    return max(stamps) if stamps else str(group.get("updated_at") or "")


def _ref_value(ref: WorkspaceRef | None, name: str) -> str:
    return str(getattr(ref, name, "") or "") if ref is not None else ""


def _load_detail(conn: Any, session_id: str) -> tuple[dict[str, Any], WorkspaceRef | None]:
    row = store.session_stat(conn, session_id)
    workspace = None
    if row is not None:
        binding = store.get_session_binding(conn, session_id)
        workspace = store.get_workspace(conn, binding.workspace_id) if binding else None
    else:
        row = store.unbound_session_stat(conn, session_id)
    if row is None:
        raise errors.WorkspaceError(errors.NOT_FOUND, "会话不存在")
    return row, _ref(conn, workspace) if workspace is not None else None


def _detail_payload(row: dict[str, Any], ref: WorkspaceRef | None) -> dict[str, Any]:
    payload = store.session_item(row)
    payload.update(
        {
            "workspace_id": _ref_value(ref, "id"),
            "workspace_name": _ref_value(ref, "name"),
            "root_path": _ref_value(ref, "root_path"),
            "source": _ref_value(ref, "source"),
            "branch": _ref_value(ref, "branch"),
        }
    )
    return payload


def detail(service: WorkspaceService, session_id: str) -> dict[str, Any]:
    with store.connect(service.db_path) as conn:
        row, ref = _load_detail(conn, session_id)
    return _detail_payload(row, ref)


_MAX_TITLE = 120


def _clean_title(title: str) -> str:
    text = " ".join(str(title or "").split())
    if not text:
        raise errors.WorkspaceError(errors.SOURCE_INVALID, "标题不能为空")
    if len(text) > _MAX_TITLE:
        raise errors.WorkspaceError(errors.SOURCE_INVALID, f"标题不能超过 {_MAX_TITLE} 字符")
    return text


def rename(service: WorkspaceService, session_id: str, title: str) -> dict[str, Any]:
    clean = _clean_title(title)
    with store.connect(service.db_path) as conn:
        if store.get_session(conn, session_id) is None:
            raise errors.WorkspaceError(errors.NOT_FOUND, "会话不存在或未归属工作区")
        store.rename_session(conn, session_id, clean)
    return {"session_id": session_id, "title": clean}


def archive(service: WorkspaceService, session_id: str, *, archived: bool = True) -> dict[str, Any]:
    with store.connect(service.db_path) as conn:
        row = store.get_session(conn, session_id)
        if row is None:
            raise errors.WorkspaceError(errors.NOT_FOUND, "会话不存在或未归属工作区")
        stamp = now_iso() if archived else None
        store.archive_session(conn, session_id, stamp)
    return {"session_id": session_id, "archived_at": stamp or ""}


__all__ = ["archive", "bind", "board", "detail", "for_workspace", "rename", "resolve"]
