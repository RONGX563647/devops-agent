from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from devops_agent.config import WorkspacePolicy
from devops_agent.workspace import creation, errors, git, paths, sandbox, sessions, store
from devops_agent.workspace.models import (
    RepoInfo,
    Repository,
    Workspace,
    WorkspaceRef,
    WorkspaceSession,
    now_iso,
)


def _now() -> str:
    return now_iso()


def _default_secret(name: str) -> str | None:
    if not name:
        return None
    try:
        from devops_agent.security import get_vault  # noqa: PLC0415 - 可选依赖，懒加载
    except Exception:  # noqa: BLE001 - 缺依赖时按「无凭据」处理
        return None
    return get_vault().get(name)


@dataclass
class WorkspaceService:
    policy: WorkspacePolicy
    db_path: Path | None = None
    credential_resolver: Callable[[str], str | None] = _default_secret

    def create_local(
        self,
        name: str,
        path: str,
        default_profile: str | None = None,
        *,
        mode: str = "auto",
        branch: str = "",
    ) -> Workspace:
        return creation.local(
            self,
            name,
            path,
            mode=mode,
            branch=branch,
            default_profile=default_profile,
        )

    def create_git(
        self,
        name: str,
        url: str,
        *,
        branch: str = "",
        credential_ref: str = "",
        depth: int = 1,
        default_profile: str | None = None,
    ) -> Workspace:
        return creation.clone(
            self,
            name,
            url,
            branch=branch,
            credential_ref=credential_ref,
            depth=depth,
            default_profile=default_profile,
        )

    def list(self, *, status: str | None = None) -> list[dict[str, Any]]:
        self._require_enabled()
        with store.connect(self.db_path) as conn:
            items: list[dict[str, Any]] = []
            for workspace in store.list_workspaces(conn, status=status):
                repository = store.get_repository(conn, workspace.id)
                payload = store.summary(workspace, repository)
                payload["session_count"] = store.count_sessions(conn, workspace.id)
                items.append(payload)
        return items

    def detail(self, workspace_id: str) -> dict[str, Any]:
        self._require_enabled()
        with store.connect(self.db_path) as conn:
            workspace = store.get_workspace(conn, workspace_id)
            if workspace is None:
                raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
            repository = store.get_repository(conn, workspace_id)
            payload = store.summary(workspace, repository)
            payload["session_count"] = store.count_sessions(conn, workspace_id)
            payload["long_term_count"] = store.count_long_term(conn, store.scope_id(workspace_id))
            payload["sandbox"] = sandbox.summary(workspace, store.get_sandbox(conn, workspace_id))
        return payload

    def _updated_fields(
        self,
        conn: Any,
        workspace: Workspace,
        name: str | None,
        default_profile: str | None,
    ) -> dict[str, Any]:
        fields: dict[str, Any] = {"updated_at": _now()}
        if name is not None:
            clean = creation.clean_name(name)
            if clean != workspace.name:
                taken = store.find_active_by_name(conn, clean)
                if taken is not None and taken.id != workspace.id:
                    raise errors.WorkspaceError(errors.NAME_TAKEN, "名称已被占用")
                fields["name"] = clean
        if default_profile is not None:
            text = str(default_profile).strip()
            if not text:
                raise errors.WorkspaceError(errors.SOURCE_INVALID, "default_profile 不能为空")
            fields["default_profile"] = text
        return fields

    def update(
        self,
        workspace_id: str,
        *,
        name: str | None = None,
        default_profile: str | None = None,
    ) -> Workspace:
        self._require_enabled()
        with store.connect(self.db_path) as conn:
            workspace = store.get_workspace(conn, workspace_id)
            if workspace is None:
                raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
            fields = self._updated_fields(conn, workspace, name, default_profile)
            try:
                return store.update(conn, workspace, **fields)
            except sqlite3.IntegrityError as exc:
                raise errors.WorkspaceError(errors.NAME_TAKEN, "名称已被占用") from exc

    def archive(self, workspace_id: str) -> Workspace:
        self._require_enabled()
        with store.connect(self.db_path) as conn:
            workspace = store.get_workspace(conn, workspace_id)
            if workspace is None:
                raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
            if workspace.status == "archived":
                return workspace
            now = _now()
            return store.update(conn, workspace, status="archived", archived_at=now, updated_at=now)

    def restore(self, workspace_id: str) -> Workspace:
        self._require_enabled()
        with store.connect(self.db_path) as conn:
            workspace = store.get_workspace(conn, workspace_id)
            if workspace is None:
                raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
            if workspace.status == "active":
                return workspace
            taken_name = store.find_active_by_name(conn, workspace.name)
            taken_root = store.find_active_by_root(conn, workspace.root_path)
            if taken_name is not None or taken_root is not None:
                raise errors.WorkspaceError(errors.NAME_TAKEN, "名称或路径已被占用，无法恢复")
            try:
                return store.update(
                    conn, workspace, status="active", archived_at=None, updated_at=_now()
                )
            except sqlite3.IntegrityError as exc:
                raise errors.WorkspaceError(errors.NAME_TAKEN, "名称或路径已被占用") from exc

    def preflight_delete(self, workspace_id: str, *, force: bool = False) -> None:
        self._require_enabled()
        with store.connect(self.db_path) as conn:
            workspace = store.get_workspace(conn, workspace_id)
            if workspace is None:
                raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
            repository = store.get_repository(conn, workspace_id)
            self._assert_deletable(conn, workspace, repository, force=force)

    def _assert_no_sessions(self, conn: Any, workspace: Workspace, *, force: bool) -> None:
        sessions = store.list_sessions(conn, workspace.id)
        if sessions and not force:
            raise errors.WorkspaceError(
                errors.IN_USE,
                "仍有会话绑定该工作区；先解绑或 force=true",
                sessions=[item.session_id for item in sessions],
            )

    def _assert_clean(self, changed: Sequence[str], *, force: bool) -> None:
        if changed and self.policy.require_clean_on_delete and not force:
            raise errors.WorkspaceError(
                errors.DIRTY,
                "受管目录有未提交改动；先提交/清理，或 force=true",
                changed_files=changed,
            )

    def _assert_deletable(
        self,
        conn: Any,
        workspace: Workspace,
        repository: Repository | None,
        *,
        force: bool,
    ) -> None:
        self._assert_no_sessions(conn, workspace, force=force)
        if repository is None or not repository.managed:
            return
        self._assert_clean(git.status_porcelain(Path(workspace.root_path)), force=force)

    def delete(self, workspace_id: str, *, force: bool = False) -> dict[str, Any]:
        self._require_enabled()
        with store.connect(self.db_path) as conn:
            workspace = store.get_workspace(conn, workspace_id)
            if workspace is None:
                raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
            repository = store.get_repository(conn, workspace_id)
            self._assert_deletable(conn, workspace, repository, force=force)
            root = Path(workspace.root_path)
            patch, root_removed = self._cleanup_managed(repository, root, workspace_id, force=force)
            memory_deleted = store.delete_long_term(conn, store.scope_id(workspace_id))
            store.delete(conn, workspace_id)
        return {
            "id": workspace_id,
            "deleted": True,
            "managed": bool(repository.managed) if repository is not None else False,
            "root_removed": root_removed,
            "patch": patch,
            "memory_deleted": memory_deleted,
        }

    def _remove_managed(self, repository: Repository, root: Path) -> None:
        if not root.exists():
            return
        origin = git.main_root(root) if repository.source == "worktree" else None
        if origin is not None:
            git.worktree_remove(origin, root)
        else:
            git.remove_managed_dir(root)

    def _cleanup_managed(
        self,
        repository: Repository | None,
        root: Path,
        workspace_id: str,
        *,
        force: bool,
    ) -> tuple[str | None, bool]:
        if repository is None or not repository.managed:
            return None, False
        changed = git.status_porcelain(root)
        self._assert_clean(changed, force=force)
        patch = str(git.write_delete_patch(root, workspace_id)) if changed else None
        self._remove_managed(repository, root)
        return patch, True

    def list_patches(self, workspace_id: str) -> Sequence[dict[str, object]]:
        self._require_enabled()
        self.detail(workspace_id)
        return git.list_artifacts(workspace_id)

    def apply_patch(self, workspace_id: str, name: str) -> dict[str, object]:
        self._require_enabled()
        detail = self.detail(workspace_id)
        return git.apply_artifact(workspace_id, name, Path(str(detail["root_path"])))

    def prune_patches(self, workspace_id: str, *, older_than_days: int) -> Sequence[str]:
        self._require_enabled()
        self.detail(workspace_id)
        return git.prune_artifacts(workspace_id, older_than_days=older_than_days)

    def bind_session(self, session_id: str, workspace_id: str) -> WorkspaceSession:
        self._require_enabled()
        return sessions.bind(self, session_id, workspace_id)

    def resolve(self, session_id: str, requested_id: str | None = None) -> WorkspaceRef | None:
        return sessions.resolve(self, session_id, requested_id)

    def sessions_for(
        self,
        workspace_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        include_archived: bool = False,
    ) -> dict[str, Any]:
        self._require_enabled()
        return sessions.for_workspace(
            self,
            workspace_id,
            limit=limit,
            offset=offset,
            include_archived=include_archived,
        )

    def session_board(
        self, *, limit_per_workspace: int = 5, include_archived: bool = False
    ) -> dict[str, Any]:
        self._require_enabled()
        return sessions.board(
            self,
            limit_per_workspace=limit_per_workspace,
            include_archived=include_archived,
        )

    def session_detail(self, session_id: str) -> dict[str, Any]:
        self._require_enabled()
        return sessions.detail(self, session_id)

    def rename_session(self, session_id: str, title: str) -> dict[str, Any]:
        self._require_enabled()
        return sessions.rename(self, session_id, title)

    def archive_session(self, session_id: str, *, archived: bool = True) -> dict[str, Any]:
        self._require_enabled()
        return sessions.archive(self, session_id, archived=archived)

    def browse(self, path: str = "") -> dict[str, Any]:
        self._require_enabled()
        if not self.policy.allow_local_import:
            raise errors.WorkspaceError(errors.LOCAL_DISABLED, "部署未开启本地目录导入")
        roots = self.policy.allowed_local_roots
        base, items = paths.browse_children(path, roots)
        return {
            "root": str(base),
            "items": items,
            "parent": paths.parent_within(base, roots),
            "roots": paths.real_roots(roots),
        }

    def memory_items(
        self, workspace_id: str, *, limit: int = 50, offset: int = 0
    ) -> dict[str, Any]:
        self._require_enabled()
        scope_id = store.scope_id(workspace_id)
        with store.connect(self.db_path) as conn:
            workspace = store.get_workspace(conn, workspace_id)
            if workspace is None:
                raise errors.WorkspaceError(errors.NOT_FOUND, "工作区不存在")
            items = store.list_long_term(conn, scope_id, limit=limit, offset=offset)
            total = store.count_long_term(conn, scope_id)
        return {
            "workspace_id": workspace_id,
            "scope": "workspace",
            "scope_id": scope_id,
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    def control(self) -> dict[str, Any]:
        return store.control(self.policy, git_available=git.git_available())

    def _require_enabled(self) -> None:
        if not self.policy.enabled:
            raise errors.WorkspaceError(errors.DISABLED, "工作区功能未开启")


__all__ = ["RepoInfo", "WorkspaceService"]
