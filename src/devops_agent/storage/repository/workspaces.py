from __future__ import annotations

import sqlite3
from typing import Any

_UPDATABLE = ("name", "default_profile", "status", "archived_at", "updated_at")


_SANDBOX_UPDATABLE = (
    "sandbox_id",
    "bind_key",
    "state",
    "image",
    "epoch",
    "seed_digest",
    "seeded_at",
    "last_sync_at",
    "error_code",
    "updated_at",
)


def _workspace_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "owner": str(row["owner"]),
        "root_path": str(row["root_path"]),
        "default_profile": str(row["default_profile"]),
        "status": str(row["status"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "archived_at": row["archived_at"],
    }


def _repository_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "workspace_id": str(row["workspace_id"]),
        "source": str(row["source"]),
        "managed": bool(row["managed"]),
        "remote_url": str(row["remote_url"]),
        "branch": str(row["branch"]),
        "base_commit": str(row["base_commit"]),
        "credential_ref": str(row["credential_ref"]),
        "detected_git": bool(row["detected_git"]),
        "created_at": str(row["created_at"]),
    }


def insert_workspace(
    conn: sqlite3.Connection,
    workspace: dict[str, Any],
    repository: dict[str, Any],
) -> None:
    conn.execute(
        """INSERT INTO workspaces
           (id, name, owner, root_path, default_profile, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            workspace["id"],
            workspace["name"],
            workspace["owner"],
            workspace["root_path"],
            workspace["default_profile"],
            workspace["status"],
            workspace["created_at"],
            workspace["updated_at"],
        ),
    )
    conn.execute(
        """INSERT INTO workspace_repositories
           (workspace_id, source, managed, remote_url, branch, base_commit,
            credential_ref, detected_git, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            repository["workspace_id"],
            repository["source"],
            1 if repository["managed"] else 0,
            repository["remote_url"],
            repository["branch"],
            repository["base_commit"],
            repository["credential_ref"],
            1 if repository["detected_git"] else 0,
            repository["created_at"],
        ),
    )


def list_workspaces(conn: sqlite3.Connection, *, status: str | None = None) -> list[dict[str, Any]]:
    if status:
        rows = conn.execute(
            "SELECT * FROM workspaces WHERE status=? ORDER BY created_at DESC, id DESC",
            (status,),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM workspaces ORDER BY created_at DESC, id DESC").fetchall()
    return [_workspace_row(row) for row in rows]


def get_workspace(conn: sqlite3.Connection, workspace_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workspaces WHERE id=?", (workspace_id,)).fetchone()
    return _workspace_row(row) if row is not None else None


def get_repository(conn: sqlite3.Connection, workspace_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM workspace_repositories WHERE workspace_id=?", (workspace_id,)
    ).fetchone()
    return _repository_row(row) if row is not None else None


def find_active_by_name(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM workspaces WHERE name=? AND status='active'", (name,)
    ).fetchone()
    return _workspace_row(row) if row is not None else None


def find_active_by_root(conn: sqlite3.Connection, root_path: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM workspaces WHERE root_path=? AND status='active'", (root_path,)
    ).fetchone()
    return _workspace_row(row) if row is not None else None


def count_workspaces(conn: sqlite3.Connection, *, status: str | None = None) -> int:
    if status:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM workspaces WHERE status=?", (status,)
        ).fetchone()
    else:
        row = conn.execute("SELECT COUNT(*) AS n FROM workspaces").fetchone()
    return int(row["n"])


def update_workspace(conn: sqlite3.Connection, workspace_id: str, **fields: Any) -> None:
    clean = {key: value for key, value in fields.items() if key in _UPDATABLE}
    if not clean:
        return
    assignments = ", ".join(f"{key}=?" for key in clean)
    conn.execute(
        f"UPDATE workspaces SET {assignments} WHERE id=?",  # noqa: S608 - 列名来自白名单
        (*clean.values(), workspace_id),
    )


def delete_workspace(conn: sqlite3.Connection, workspace_id: str) -> bool:
    cur = conn.execute("DELETE FROM workspaces WHERE id=?", (workspace_id,))
    return cur.rowcount > 0


def _sandbox_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "workspace_id": str(row["workspace_id"]),
        "sandbox_id": str(row["sandbox_id"]),
        "bind_key": str(row["bind_key"]),
        "state": str(row["state"]),
        "image": str(row["image"]),
        "epoch": int(row["epoch"]),
        "seed_digest": str(row["seed_digest"]),
        "seeded_at": row["seeded_at"],
        "last_sync_at": row["last_sync_at"],
        "error_code": str(row["error_code"]),
        "updated_at": str(row["updated_at"]),
    }


def get_workspace_sandbox(conn: sqlite3.Connection, workspace_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM workspace_sandboxes WHERE workspace_id=?", (workspace_id,)
    ).fetchone()
    return _sandbox_row(row) if row is not None else None


def insert_workspace_sandbox(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    conn.execute(
        """INSERT INTO workspace_sandboxes
           (workspace_id, sandbox_id, bind_key, state, image, epoch,
            seed_digest, seeded_at, last_sync_at, error_code, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            row["workspace_id"],
            row.get("sandbox_id", ""),
            row.get("bind_key", ""),
            row.get("state", "none"),
            row.get("image", ""),
            int(row.get("epoch", 0)),
            row.get("seed_digest", ""),
            row.get("seeded_at"),
            row.get("last_sync_at"),
            row.get("error_code", ""),
            row["updated_at"],
        ),
    )


def update_workspace_sandbox(conn: sqlite3.Connection, workspace_id: str, **fields: Any) -> None:
    clean = {key: value for key, value in fields.items() if key in _SANDBOX_UPDATABLE}
    if not clean:
        return
    assignments = ", ".join(f"{key}=?" for key in clean)
    conn.execute(
        f"UPDATE workspace_sandboxes SET {assignments} WHERE workspace_id=?",  # noqa: S608
        (*clean.values(), workspace_id),
    )


def claim_workspace_sandbox(
    conn: sqlite3.Connection,
    workspace_id: str,
    *,
    owner: str,
    until: str,
    now: str,
) -> bool:
    cur = conn.execute(
        """UPDATE workspace_sandboxes
           SET lease_owner=?, lease_until=?, updated_at=?
           WHERE workspace_id=?
             AND (lease_until='' OR lease_until < ? OR lease_owner=?)""",
        (owner, until, now, workspace_id, now, owner),
    )
    return cur.rowcount > 0


def release_workspace_sandbox(
    conn: sqlite3.Connection, workspace_id: str, *, owner: str, now: str
) -> None:
    conn.execute(
        """UPDATE workspace_sandboxes
           SET lease_owner='', lease_until='', updated_at=?
           WHERE workspace_id=? AND lease_owner=?""",
        (now, workspace_id, owner),
    )


def get_worktree(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM workspace_worktrees WHERE session_id=?", (session_id,)
    ).fetchone()
    return dict(row) if row is not None else None


def upsert_worktree(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    conn.execute(
        """INSERT INTO workspace_worktrees
           (session_id, workspace_id, path, branch, base_commit,
            created_at, last_used_at, removed_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(session_id) DO UPDATE SET
             workspace_id=excluded.workspace_id,
             path=excluded.path,
             branch=excluded.branch,
             base_commit=excluded.base_commit,
             last_used_at=excluded.last_used_at,
             removed_at=NULL""",
        (
            row["session_id"],
            row["workspace_id"],
            row["path"],
            row.get("branch", ""),
            row.get("base_commit", ""),
            row["created_at"],
            row["last_used_at"],
            row.get("removed_at"),
        ),
    )


def touch_worktree(conn: sqlite3.Connection, session_id: str, *, now: str) -> None:
    conn.execute(
        "UPDATE workspace_worktrees SET last_used_at=?, removed_at=NULL WHERE session_id=?",
        (now, session_id),
    )


def list_worktrees(
    conn: sqlite3.Connection, workspace_id: str, *, active_only: bool = True
) -> list[dict[str, Any]]:
    clause = " AND removed_at IS NULL" if active_only else ""
    rows = conn.execute(
        f"SELECT * FROM workspace_worktrees WHERE workspace_id=?{clause} "  # noqa: S608
        "ORDER BY last_used_at ASC",
        (workspace_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def mark_worktree_removed(conn: sqlite3.Connection, session_id: str, *, now: str) -> None:
    conn.execute(
        "UPDATE workspace_worktrees SET removed_at=? WHERE session_id=? AND removed_at IS NULL",
        (now, session_id),
    )


def mark_worktrees_removed(conn: sqlite3.Connection, workspace_id: str, *, now: str) -> None:
    conn.execute(
        "UPDATE workspace_worktrees SET removed_at=? WHERE workspace_id=? AND removed_at IS NULL",
        (now, workspace_id),
    )


def list_workspace_sandboxes(
    conn: sqlite3.Connection, *, states: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    if states:
        marks = ", ".join("?" for _ in states)
        rows = conn.execute(
            f"SELECT * FROM workspace_sandboxes WHERE state IN ({marks})",  # noqa: S608
            states,
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM workspace_sandboxes").fetchall()
    return [_sandbox_row(row) for row in rows]


def record_sandbox_orphan(
    conn: sqlite3.Connection,
    *,
    sandbox_id: str,
    workspace_id: str,
    image: str,
    epoch: int,
    reason: str,
    now: str,
) -> None:
    conn.execute(
        """INSERT INTO sandbox_orphans
           (sandbox_id, workspace_id, image, epoch, reason, created_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(sandbox_id) DO UPDATE SET
             workspace_id=excluded.workspace_id,
             image=excluded.image,
             epoch=excluded.epoch,
             reason=excluded.reason,
             created_at=excluded.created_at,
             resolved_at=NULL""",
        (sandbox_id, workspace_id, image, int(epoch), reason, now),
    )


def resolve_sandbox_orphan(conn: sqlite3.Connection, sandbox_id: str, *, now: str) -> None:
    conn.execute(
        """UPDATE sandbox_orphans SET resolved_at=?
           WHERE sandbox_id=? AND resolved_at IS NULL""",
        (now, sandbox_id),
    )


def count_sandbox_orphans(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) FROM sandbox_orphans WHERE resolved_at IS NULL").fetchone()
    return int(row[0]) if row is not None else 0


def count_leased_sandboxes(conn: sqlite3.Connection, *, now: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM workspace_sandboxes WHERE lease_until <> '' AND lease_until >= ?",
        (now,),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def count_active_worktrees(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM workspace_worktrees WHERE removed_at IS NULL"
    ).fetchone()
    return int(row[0]) if row is not None else 0


def bind_session(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    workspace_id: str,
    bound_at: str,
    bound_by: str,
) -> None:
    conn.execute(
        """INSERT INTO workspace_sessions (session_id, workspace_id, bound_at, bound_by)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(session_id) DO UPDATE SET
             workspace_id=excluded.workspace_id,
             bound_at=excluded.bound_at,
             bound_by=excluded.bound_by""",
        (session_id, workspace_id, bound_at, bound_by),
    )


def _session_row(row: sqlite3.Row, *, with_meta: bool = False) -> dict[str, Any]:
    data = {
        "session_id": str(row["session_id"]),
        "workspace_id": str(row["workspace_id"]),
        "bound_at": str(row["bound_at"]),
        "bound_by": str(row["bound_by"]),
    }
    if with_meta:
        data["title"] = str(row["title"] or "")
        data["archived_at"] = str(row["archived_at"] or "")
    return data


def get_session_binding(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM workspace_sessions WHERE session_id=?", (session_id,)
    ).fetchone()
    return _session_row(row) if row is not None else None


def list_workspace_sessions(conn: sqlite3.Connection, workspace_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM workspace_sessions WHERE workspace_id=? ORDER BY bound_at",
        (workspace_id,),
    ).fetchall()
    return [_session_row(row) for row in rows]


def count_workspace_sessions(
    conn: sqlite3.Connection, workspace_id: str, *, include_archived: bool = False
) -> int:
    sql = "SELECT COUNT(*) AS n FROM workspace_sessions WHERE workspace_id=?"
    params: list[Any] = [workspace_id]
    if not include_archived:
        sql += " AND archived_at IS NULL"
    row = conn.execute(sql, params).fetchone()
    return int(row["n"])


_TITLE_CHARS = 80


_TITLE_SQL = """COALESCE(
               NULLIF({alias}.title, ''),
               (SELECT substr(t.input, 1, {chars})
                  FROM runs AS t
                 WHERE t.session_id = {source}
                 ORDER BY t.started_at ASC, t.id ASC
                 LIMIT 1),
               '')"""


_SESSION_STATS_SQL = """
    SELECT {source} AS session_id,
           {bound_at} AS bound_at,
           {bound_by} AS bound_by,
           {archived_at} AS archived_at,
           COUNT(r.id) AS run_count,
           COALESCE(SUM(CASE WHEN r.status='failed' THEN 1 ELSE 0 END), 0) AS failed_count,
           MAX(r.started_at) AS last_run_at,
           {title} AS title
      FROM {frm}
      {where}
     GROUP BY {source}
"""


_SESSION_STATS_BOUND = {
    "source": "ws.session_id",
    "bound_at": "ws.bound_at",
    "bound_by": "ws.bound_by",
    "archived_at": "ws.archived_at",
    "title_alias": "ws",
    "title_source": "ws.session_id",
    "frm": "workspace_sessions ws LEFT JOIN runs r ON r.session_id = ws.session_id",
}

_SESSION_STATS_UNBOUND = {
    "source": "r.session_id",
    "bound_at": "NULL",
    "bound_by": "NULL",
    "archived_at": "NULL",
    "title_alias": "ws",
    "title_source": "r.session_id",
    "frm": "runs r LEFT JOIN workspace_sessions ws ON ws.session_id = r.session_id",
}


def _session_stats_sql(
    *,
    source: str,
    bound_at: str,
    bound_by: str,
    archived_at: str,
    title_alias: str,
    title_source: str,
    frm: str,
    where: str,
    order: str,
) -> str:
    return (
        _SESSION_STATS_SQL.format(
            source=source,
            bound_at=bound_at,
            bound_by=bound_by,
            archived_at=archived_at,
            title=_TITLE_SQL.format(
                alias=title_alias,
                source=title_source,
                chars=_TITLE_CHARS,
            ),
            frm=frm,
            where=where,
        )
        + order
    )


def _stats_text(row: sqlite3.Row, key: str) -> str:
    return str(row[key] or "")


def _stats_int(row: sqlite3.Row, key: str) -> int:
    return int(row[key] or 0)


def _session_stats_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "session_id": str(row["session_id"]),
        "bound_at": _stats_text(row, "bound_at"),
        "bound_by": _stats_text(row, "bound_by"),
        "title": _stats_text(row, "title"),
        "archived_at": _stats_text(row, "archived_at"),
        "run_count": _stats_int(row, "run_count"),
        "failed_count": _stats_int(row, "failed_count"),
        "last_run_at": _stats_text(row, "last_run_at"),
    }


def _session_rows(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [_session_stats_row(row) for row in rows]


def list_workspace_session_stats(
    conn: sqlite3.Connection,
    workspace_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    sql = _session_stats_sql(
        **_SESSION_STATS_BOUND,
        where="WHERE ws.workspace_id = ?"
        + ("" if include_archived else " AND ws.archived_at IS NULL"),
        order=" ORDER BY (ws.archived_at IS NOT NULL),"
        " COALESCE(MAX(r.started_at), ws.bound_at) DESC, ws.session_id DESC"
        " LIMIT ? OFFSET ?",
    )
    return _session_rows(conn.execute(sql, (workspace_id, limit, offset)).fetchall())


def list_unbound_session_stats(
    conn: sqlite3.Connection, *, limit: int = 50
) -> list[dict[str, Any]]:
    sql = _session_stats_sql(
        **_SESSION_STATS_UNBOUND,
        where=(
            "WHERE NOT EXISTS (SELECT 1 FROM workspace_sessions ws2"
            " WHERE ws2.session_id = r.session_id)"
        ),
        order=" ORDER BY COALESCE(MAX(r.started_at), '') DESC, r.session_id DESC LIMIT ?",
    )
    return _session_rows(conn.execute(sql, (limit,)).fetchall())


def unbound_session_stat(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    sql = _session_stats_sql(
        **_SESSION_STATS_UNBOUND,
        where=(
            "WHERE r.session_id = ? AND NOT EXISTS (SELECT 1 FROM workspace_sessions ws2"
            " WHERE ws2.session_id = r.session_id)"
        ),
        order="",
    )
    row = conn.execute(sql, (session_id,)).fetchone()
    return _session_rows([row])[0] if row is not None else None


def session_stat(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    sql = _session_stats_sql(
        **_SESSION_STATS_BOUND,
        where="WHERE ws.session_id = ?",
        order="",
    )
    row = conn.execute(sql, (session_id,)).fetchone()
    return _session_rows([row])[0] if row is not None else None


def get_workspace_session(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM workspace_sessions WHERE session_id=?", (session_id,)
    ).fetchone()
    return _session_row(row, with_meta=True) if row is not None else None


def set_session_title(conn: sqlite3.Connection, session_id: str, title: str) -> bool:
    cur = conn.execute(
        "UPDATE workspace_sessions SET title=? WHERE session_id=?", (title, session_id)
    )
    return cur.rowcount > 0


def set_session_archived(
    conn: sqlite3.Connection, session_id: str, archived_at: str | None
) -> bool:
    cur = conn.execute(
        "UPDATE workspace_sessions SET archived_at=? WHERE session_id=?",
        (archived_at, session_id),
    )
    return cur.rowcount > 0


def set_session_workspace(conn: sqlite3.Connection, session_id: str, workspace_id: str) -> None:
    conn.execute(
        "UPDATE session_states SET workspace_id=? WHERE session_id=?",
        (workspace_id, session_id),
    )


__all__ = [
    "bind_session",
    "count_workspace_sessions",
    "count_workspaces",
    "delete_workspace",
    "find_active_by_name",
    "find_active_by_root",
    "get_repository",
    "get_session_binding",
    "get_workspace",
    "get_workspace_sandbox",
    "get_workspace_session",
    "insert_workspace",
    "insert_workspace_sandbox",
    "list_unbound_session_stats",
    "list_workspace_sandboxes",
    "list_workspace_session_stats",
    "list_workspace_sessions",
    "list_workspaces",
    "session_stat",
    "set_session_archived",
    "set_session_title",
    "set_session_workspace",
    "update_workspace",
    "update_workspace_sandbox",
]
