from __future__ import annotations

import sqlite3
from typing import Any

from .workflow import _workflow_row


def insert_deploy(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_deploys
           (id, run_id, project_id, env, status, commit_sha, image, rollback_point,
            rollback_of, approval_id, reason, health_path, health_state,
            created_at, ended_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["run_id"],
            record.get("project_id", ""),
            record["env"],
            record["status"],
            record["commit_sha"],
            record["image"],
            record["rollback_point"],
            record["rollback_of"],
            record["approval_id"],
            record["reason"],
            record.get("health_path", ""),
            record.get("health_state", "unknown"),
            record["created_at"],
            record["ended_at"],
        ),
    )
    return get_deploy(conn, str(record["id"])) or {}


def get_deploy(conn: sqlite3.Connection, deploy_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workflow_deploys WHERE id = ?", (deploy_id,)).fetchone()
    return _workflow_row(row) if row is not None else None


def list_deploys(
    conn: sqlite3.Connection, run_id: str = "", *, env: str | None = None
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM workflow_deploys"
    clauses: list[str] = []
    params: list[Any] = []
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id)
    if env:
        clauses.append("env = ?")
        params.append(env)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY created_at DESC, id"
    return [_workflow_row(row) for row in conn.execute(sql, params)]


def last_succeeded_deploy(conn: sqlite3.Connection, project_id: str, env: str) -> str:
    row = conn.execute(
        """SELECT id FROM workflow_deploys
           WHERE project_id = ? AND env = ? AND status = 'succeeded'
           ORDER BY ended_at DESC, created_at DESC, id DESC
           LIMIT 1""",
        (project_id, env),
    ).fetchone()
    return "" if row is None else str(row["id"])


def finish_deploy(
    conn: sqlite3.Connection,
    deploy_id: str,
    *,
    status: str,
    reason: str,
    commit: str,
    ended_at: str,
) -> dict[str, Any]:
    cursor = conn.execute(
        """UPDATE workflow_deploys
           SET status = ?, reason = CASE WHEN ? = '' THEN reason ELSE ? END,
               commit_sha = CASE WHEN ? = '' THEN commit_sha ELSE ? END,
               ended_at = ?
           WHERE id = ? AND status IN ('pending','approved','deploying')""",
        (status, reason, reason, commit, commit, ended_at, deploy_id),
    )
    if cursor.rowcount == 0:
        raise ValueError("workflow_deploy_closed")
    return get_deploy(conn, deploy_id) or {}


def begin_deploy(
    conn: sqlite3.Connection, deploy_id: str, *, project_id: str, env: str
) -> dict[str, Any]:
    previous = conn.execute(
        """SELECT id FROM workflow_deploys
           WHERE project_id = ? AND env = ? AND status = 'succeeded' AND id != ?
           ORDER BY ended_at DESC, created_at DESC, id DESC
           LIMIT 1""",
        (project_id, env, deploy_id),
    ).fetchone()
    cursor = conn.execute(
        """UPDATE workflow_deploys SET status = 'deploying', rollback_point = ?
           WHERE id = ? AND status IN ('pending','approved')""",
        ("" if previous is None else str(previous["id"]), deploy_id),
    )
    if cursor.rowcount == 0:
        raise ValueError("workflow_deploy_closed")
    return get_deploy(conn, deploy_id) or {}


def attach_deploy_approval(
    conn: sqlite3.Connection, deploy_id: str, approval_id: str
) -> dict[str, Any]:
    cursor = conn.execute(
        "UPDATE workflow_deploys SET approval_id = ? WHERE id = ?",
        (approval_id, deploy_id),
    )
    if cursor.rowcount == 0:
        raise ValueError("workflow_deploy_not_found")
    return get_deploy(conn, deploy_id) or {}


def insert_rollback_deploy(
    conn: sqlite3.Connection, *, source: dict[str, Any], record: dict[str, Any]
) -> dict[str, Any]:
    closed = conn.execute(
        """UPDATE workflow_deploys
           SET status = 'rolled_back', ended_at = ?,
               reason = CASE WHEN reason = '' THEN 'rolled back' ELSE reason END
           WHERE id = ? AND status IN ('succeeded','failed')""",
        (record["created_at"], source["id"]),
    )
    if closed.rowcount == 0:
        raise ValueError("workflow_deploy_not_rollbackable")
    return insert_deploy(conn, record)


def set_deploy_health(
    conn: sqlite3.Connection,
    deploy_id: str,
    *,
    state: str,
    path: str,
    checked_at: str,
) -> dict[str, Any]:
    cursor = conn.execute(
        """UPDATE workflow_deploys
           SET health_state = ?, health_path = ?, health_checked_at = ?
           WHERE id = ?""",
        (state, path, checked_at, deploy_id),
    )
    if cursor.rowcount == 0:
        raise ValueError("workflow_deploy_not_found")
    return get_deploy(conn, deploy_id) or {}
