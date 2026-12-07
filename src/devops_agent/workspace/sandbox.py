from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from devops_agent.workspace import store
from devops_agent.workspace.models import Workspace, WorkspaceSandbox, now_iso

REPO_PATH = "/workspace/repo"


LOCAL_SOURCES = ("local", "worktree")


def execution_mode(source: str, global_mode: str) -> str:
    return "local" if source in LOCAL_SOURCES else global_mode


SESSION_WORKTREE_ROOT = "/workspace/sessions"

STATE_NONE = "none"
STATE_PROVISIONING = "provisioning"
STATE_READY = "ready"
STATE_PAUSED = "paused"
STATE_LOST = "lost"
STATE_DELETING = "deleting"

STATES = (STATE_NONE, STATE_PROVISIONING, STATE_READY, STATE_PAUSED, STATE_LOST, STATE_DELETING)


ATTACHABLE = (STATE_READY, STATE_PAUSED)


def legacy_bind_key(root_path: str) -> str:
    resolved = str(Path(root_path).expanduser().resolve())
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()
    return f"devops-agent-{digest[:16]}"


def bind_key_for(workspace: Workspace) -> str:
    return workspace.id or legacy_bind_key(workspace.root_path)


def ensure_row(
    conn: Any,
    workspace: Workspace,
    *,
    image: str = "",
    prefer_legacy: bool = False,
) -> WorkspaceSandbox:
    existing = store.get_sandbox(conn, workspace.id)
    if existing is not None:
        if not existing.bind_key:
            key = legacy_bind_key(workspace.root_path) if prefer_legacy else bind_key_for(workspace)
            return store.update_sandbox(
                conn,
                workspace.id,
                bind_key=key,
                seed_digest="",
                updated_at=now_iso(),
            )
        return existing
    sandbox = WorkspaceSandbox(
        workspace_id=workspace.id,
        bind_key=bind_key_for(workspace),
        state=STATE_NONE,
        image=image,
        updated_at=now_iso(),
    )
    store.insert_sandbox(conn, sandbox)
    return sandbox


def record_state(
    conn: Any,
    workspace_id: str,
    state: str,
    *,
    error_code: str = "",
    sandbox_id: str | None = None,
    image: str = "",
    epoch: int | None = None,
    seed_digest: str | None = None,
) -> WorkspaceSandbox:
    fields: dict[str, Any] = {"state": state, "updated_at": now_iso()}
    if error_code:
        fields["error_code"] = error_code
    elif state in (STATE_READY, STATE_PAUSED):
        fields["error_code"] = ""
    if sandbox_id is not None:
        fields["sandbox_id"] = sandbox_id
    if image:
        fields["image"] = image
    if epoch is not None:
        fields["epoch"] = int(epoch)
    if seed_digest is not None:
        fields["seed_digest"] = seed_digest
    if state == STATE_READY:
        fields["seeded_at"] = now_iso()
    return store.update_sandbox(conn, workspace_id, **fields)


def set_error(conn: Any, workspace_id: str, error_code: str) -> WorkspaceSandbox:
    return store.update_sandbox(conn, workspace_id, error_code=error_code, updated_at=now_iso())


def claim(conn: Any, workspace_id: str, *, owner: str, ttl_seconds: float) -> bool:
    now = datetime.now(UTC)
    until = (now + timedelta(seconds=max(float(ttl_seconds), 1.0))).isoformat(timespec="seconds")
    return store.claim_sandbox(
        conn,
        workspace_id,
        owner=owner,
        until=until,
        now=now.isoformat(timespec="seconds"),
    )


def release(conn: Any, workspace_id: str, *, owner: str) -> None:
    store.release_sandbox(conn, workspace_id, owner=owner, now=now_iso())


def clear_error(conn: Any, workspace_id: str) -> WorkspaceSandbox:
    return set_error(conn, workspace_id, "")


def mark_lost(conn: Any, workspace_id: str, *, reason: str = "") -> WorkspaceSandbox:
    current = store.get_sandbox(conn, workspace_id)
    epoch = (current.epoch if current is not None else 0) + 1
    row = record_state(
        conn,
        workspace_id,
        STATE_LOST,
        error_code=reason or "sandbox_lost",
        sandbox_id="",
        epoch=epoch,
        seed_digest="",
    )

    store.mark_worktrees_removed(conn, workspace_id)
    return row


def mark_seeded(
    conn: Any,
    workspace_id: str,
    *,
    digest: str,
    sandbox_id: str = "",
    epoch: int | None = None,
) -> WorkspaceSandbox:
    fields: dict[str, Any] = {
        "seed_digest": digest,
        "seeded_at": now_iso(),
        "error_code": "",
        "updated_at": now_iso(),
    }
    if sandbox_id:
        fields["sandbox_id"] = sandbox_id
    if epoch is not None:
        fields["epoch"] = int(epoch)
    return store.update_sandbox(conn, workspace_id, **fields)


def mark_deleting(conn: Any, workspace_id: str, *, reason: str = "") -> WorkspaceSandbox:
    return record_state(
        conn, workspace_id, STATE_DELETING, error_code=reason or "sandbox_destroying"
    )


def touch_sync(conn: Any, workspace_id: str) -> WorkspaceSandbox:
    return store.update_sandbox(conn, workspace_id, last_sync_at=now_iso())


def repo_path_of(sandbox: WorkspaceSandbox | None) -> str:
    return REPO_PATH if sandbox is not None and sandbox.bounded else ""


def worktree_name(session_id: str) -> str:
    digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()
    return f"wt-{digest[:8]}"


def worktree_path(session_id: str) -> str:
    return f"{SESSION_WORKTREE_ROOT}/{worktree_name(session_id)}"


def branch_name(workspace_id: str, session_id: str) -> str:
    return f"agent/{workspace_id}-{worktree_name(session_id)[3:]}"


def summary(workspace: Workspace, sandbox: WorkspaceSandbox | None) -> dict[str, object]:
    if sandbox is None:
        return {
            "state": STATE_NONE,
            "bound": False,
            "sandbox_id": "",
            "image": "",
            "epoch": 0,
            "bind_key": "",
            "repo_path": "",
            "seeded_at": None,
            "last_sync_at": None,
            "error_code": "",
        }
    return {
        "state": sandbox.state,
        "bound": sandbox.bounded,
        "sandbox_id": sandbox.sandbox_id,
        "image": sandbox.image,
        "epoch": sandbox.epoch,
        "bind_key": sandbox.bind_key,
        "repo_path": repo_path_of(sandbox),
        "seeded_at": sandbox.seeded_at,
        "last_sync_at": sandbox.last_sync_at,
        "error_code": sandbox.error_code,
    }


def counts(conn: Any) -> dict[str, object]:
    from devops_agent.workspace.sandbox_seed import (  # noqa: PLC0415 - 避免包初始化环
        HOST_DIRTY,
        SEED_BEHIND,
    )

    payload = _tally(
        store.list_sandboxes(conn),
        store.count_orphans(conn),
        behind=SEED_BEHIND,
        dirty=HOST_DIRTY,
    )
    payload["leased_workspaces"] = store.count_leased(conn, now=now_iso())
    payload["worktrees_active"] = store.count_active_worktrees(conn)
    return payload


def _tally(
    rows: list[WorkspaceSandbox],
    open_orphans: int,
    *,
    behind: str,
    dirty: str,
) -> dict[str, object]:
    tally: dict[str, Any] = {
        "bound_workspaces": 0,
        "lost_workspaces": 0,
        "behind_workspaces": 0,
        "dirty_workspaces": 0,
        "orphan_risk": open_orphans > 0,
        "open_orphans": open_orphans,
    }
    for row in rows:
        tally["bound_workspaces"] += int(row.bounded)
        tally["lost_workspaces"] += int(row.state == STATE_LOST)
        tally["behind_workspaces"] += int(row.error_code == behind)
        tally["dirty_workspaces"] += int(row.error_code == dirty)

        if row.state == STATE_DELETING:
            tally["orphan_risk"] = True
    return tally


def health(enabled: bool, mode: str) -> dict[str, object]:
    payload: dict[str, object] = {
        "enabled": enabled,
        "config_inconsistent": mode == "opensandbox" and not enabled,
        "bound_workspaces": 0,
        "lost_workspaces": 0,
        "behind_workspaces": 0,
        "dirty_workspaces": 0,
        "leased_workspaces": 0,
        "worktrees_active": 0,
        "orphan_risk": False,
        "open_orphans": 0,
    }
    try:
        with store.connect() as conn:
            payload.update(counts(conn))
    except Exception:  # noqa: BLE001 - 表还没建 / 库不可读时按 0 报
        pass
    return payload


__all__ = [
    "ATTACHABLE",
    "LOCAL_SOURCES",
    "REPO_PATH",
    "SESSION_WORKTREE_ROOT",
    "STATES",
    "STATE_DELETING",
    "STATE_LOST",
    "STATE_NONE",
    "STATE_PAUSED",
    "STATE_PROVISIONING",
    "STATE_READY",
    "bind_key_for",
    "branch_name",
    "claim",
    "clear_error",
    "counts",
    "ensure_row",
    "execution_mode",
    "health",
    "legacy_bind_key",
    "mark_deleting",
    "mark_lost",
    "mark_seeded",
    "record_state",
    "release",
    "repo_path_of",
    "set_error",
    "summary",
    "touch_sync",
    "worktree_name",
    "worktree_path",
]
