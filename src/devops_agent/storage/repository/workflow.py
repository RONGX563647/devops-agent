from __future__ import annotations

import sqlite3
from typing import Any


def _workflow_row(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def insert_task(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_tasks
           (id, workspace_id, project_id, title, description, status, priority,
            source, source_ref, assignee, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["workspace_id"],
            record["project_id"],
            record["title"],
            record["description"],
            record["status"],
            record["priority"],
            record["source"],
            record["source_ref"],
            record["assignee"],
            record["created_at"],
            record["updated_at"],
        ),
    )
    return get_task(conn, str(record["id"])) or {}


def get_task(conn: sqlite3.Connection, task_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workflow_tasks WHERE id = ?", (task_id,)).fetchone()
    return _workflow_row(row) if row is not None else None


def list_tasks(
    conn: sqlite3.Connection, *, status: str | None = None, project_id: str | None = None
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM workflow_tasks"
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if project_id:
        clauses.append("project_id = ?")
        params.append(project_id)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY updated_at DESC, id"
    return [_workflow_row(row) for row in conn.execute(sql, params)]


def update_task_status(
    conn: sqlite3.Connection, task_id: str, status: str, updated_at: str
) -> bool:
    cursor = conn.execute(
        "UPDATE workflow_tasks SET status = ?, updated_at = ? WHERE id = ?",
        (status, updated_at, task_id),
    )
    return cursor.rowcount > 0


def insert_run(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_runs
           (id, task_id, pipeline, agent_key, status, input, output, error,
            created_at, started_at, ended_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["task_id"],
            record["pipeline"],
            record["agent_key"],
            record["status"],
            record["input"],
            record["output"],
            record["error"],
            record["created_at"],
            record["started_at"],
            record["ended_at"],
        ),
    )
    return get_run(conn, str(record["id"])) or {}


def get_run(conn: sqlite3.Connection, run_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
    return _workflow_row(row) if row is not None else None


def list_runs(conn: sqlite3.Connection, *, task_id: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM workflow_runs"
    params: list[Any] = []
    if task_id:
        sql += " WHERE task_id = ?"
        params.append(task_id)
    sql += " ORDER BY created_at DESC, id"
    return [_workflow_row(row) for row in conn.execute(sql, params)]


def update_run(
    conn: sqlite3.Connection,
    run_id: str,
    *,
    status: str,
    output: str,
    error: str,
    started_at: str | None,
    ended_at: str | None,
) -> bool:
    cursor = conn.execute(
        """UPDATE workflow_runs
           SET status = ?, output = ?, error = ?, started_at = ?, ended_at = ?
           WHERE id = ?""",
        (status, output, error, started_at, ended_at, run_id),
    )
    return cursor.rowcount > 0


def interrupt_runs(conn: sqlite3.Connection, *, ended_at: str, reason: str) -> int:
    cursor = conn.execute(
        """UPDATE workflow_runs
           SET status = 'interrupted',
               ended_at = ?,
               error = CASE WHEN error = '' THEN ? ELSE error END
           WHERE status IN ('running', 'parked')""",
        (ended_at, reason),
    )
    return int(cursor.rowcount)


def insert_stage(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_stages
           (id, run_id, seq, name, agent_key, status, attempt, input, output,
            started_at, ended_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["run_id"],
            record["seq"],
            record["name"],
            record["agent_key"],
            record["status"],
            record["attempt"],
            record["input"],
            record["output"],
            record["started_at"],
            record["ended_at"],
        ),
    )
    return get_stage(conn, str(record["id"])) or {}


def get_stage(conn: sqlite3.Connection, stage_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workflow_stages WHERE id = ?", (stage_id,)).fetchone()
    return _workflow_row(row) if row is not None else None


def list_stages(conn: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    return [
        _workflow_row(row)
        for row in conn.execute(
            "SELECT * FROM workflow_stages WHERE run_id = ? ORDER BY seq, id", (run_id,)
        )
    ]


def next_stage_seq(conn: sqlite3.Connection, run_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) AS seq FROM workflow_stages WHERE run_id = ?",
        (run_id,),
    ).fetchone()
    return int(row["seq"]) + 1 if row is not None else 1


def update_stage(
    conn: sqlite3.Connection,
    stage_id: str,
    *,
    status: str,
    output: str,
    started_at: str | None,
    ended_at: str | None,
) -> bool:
    cursor = conn.execute(
        """UPDATE workflow_stages
           SET status = ?, output = ?, started_at = ?, ended_at = ?
           WHERE id = ?""",
        (status, output, started_at, ended_at, stage_id),
    )
    return cursor.rowcount > 0


def insert_artifact(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_artifacts
           (id, run_id, stage_id, kind, path, sha256, summary, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["run_id"],
            record["stage_id"],
            record["kind"],
            record["path"],
            record["sha256"],
            record["summary"],
            record["created_at"],
        ),
    )
    return get_artifact(conn, str(record["id"])) or {}


def get_artifact(conn: sqlite3.Connection, artifact_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workflow_artifacts WHERE id = ?", (artifact_id,)).fetchone()
    return _workflow_row(row) if row is not None else None


def list_artifacts(conn: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    return [
        _workflow_row(row)
        for row in conn.execute(
            "SELECT * FROM workflow_artifacts WHERE run_id = ? ORDER BY created_at, id",
            (run_id,),
        )
    ]


def insert_approval(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_approvals
           (id, run_id, stage_id, gate, state, requested_at, decided_at,
            decided_by, note)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["run_id"],
            record["stage_id"],
            record["gate"],
            record["state"],
            record["requested_at"],
            record["decided_at"],
            record["decided_by"],
            record["note"],
        ),
    )
    return get_approval(conn, str(record["id"])) or {}


def get_approval(conn: sqlite3.Connection, approval_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workflow_approvals WHERE id = ?", (approval_id,)).fetchone()
    return _workflow_row(row) if row is not None else None


def list_approvals(conn: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    return [
        _workflow_row(row)
        for row in conn.execute(
            "SELECT * FROM workflow_approvals WHERE run_id = ? ORDER BY requested_at, id",
            (run_id,),
        )
    ]


def decide_approval(
    conn: sqlite3.Connection,
    approval_id: str,
    *,
    state: str,
    decided_at: str,
    decided_by: str,
    note: str,
) -> bool:
    cursor = conn.execute(
        """UPDATE workflow_approvals
           SET state = ?, decided_at = ?, decided_by = ?, note = ?
           WHERE id = ? AND state = 'pending'""",
        (state, decided_at, decided_by, note, approval_id),
    )
    return cursor.rowcount > 0
