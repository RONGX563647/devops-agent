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
    alive = [
        str(row["id"])
        for row in conn.execute(
            "SELECT id FROM workflow_runs WHERE status IN ('running', 'parked')"
        )
    ]
    if not alive:
        return 0
    marks = ", ".join("?" for _ in alive)
    conn.execute(
        f"""UPDATE workflow_stages
            SET status = 'failed', ended_at = ?,
                output = CASE WHEN output = '' THEN ? ELSE output END
            WHERE status IN ('running', 'parked', 'awaiting_approval')
              AND run_id IN ({marks})""",
        (ended_at, reason, *alive),
    )
    conn.execute(
        f"""UPDATE workflow_approvals SET state = 'expired', decided_at = ?
            WHERE state = 'pending' AND run_id IN ({marks})""",
        (ended_at, *alive),
    )
    conn.execute(
        f"""UPDATE workflow_deploys
            SET status = 'failed', ended_at = ?,
                reason = CASE WHEN reason = '' THEN ? ELSE reason END
            WHERE status IN ('pending', 'approved', 'deploying')
              AND run_id IN ({marks})""",
        (ended_at, reason, *alive),
    )
    cursor = conn.execute(
        f"""UPDATE workflow_runs
            SET status = 'interrupted',
                ended_at = ?,
                error = CASE WHEN error = '' THEN ? ELSE error END
            WHERE id IN ({marks})""",
        (ended_at, reason, *alive),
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


def set_stage_input(conn: sqlite3.Connection, stage_id: str, value: str) -> bool:
    cursor = conn.execute(
        "UPDATE workflow_stages SET input = ? WHERE id = ?",
        (value, stage_id),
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
            decided_by, note, expires_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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
            record.get("expires_at"),
        ),
    )
    return get_approval(conn, str(record["id"])) or {}


def get_approval(conn: sqlite3.Connection, approval_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workflow_approvals WHERE id = ?", (approval_id,)).fetchone()
    return _workflow_row(row) if row is not None else None


def list_approvals(
    conn: sqlite3.Connection, run_id: str = "", *, state: str | None = None
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM workflow_approvals"
    clauses: list[str] = []
    params: list[Any] = []
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id)
    if state:
        clauses.append("state = ?")
        params.append(state)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY requested_at DESC, id"
    return [_workflow_row(row) for row in conn.execute(sql, params)]


def reap_expired_approvals(conn: sqlite3.Connection, *, now: str) -> int:
    stale = conn.execute(
        """SELECT id, run_id, stage_id FROM workflow_approvals
           WHERE state = 'pending' AND expires_at IS NOT NULL AND expires_at <= ?""",
        (now,),
    ).fetchall()
    if not stale:
        return 0
    conn.executemany(
        "UPDATE workflow_approvals SET state = 'expired', decided_at = ? WHERE id = ?",
        [(now, str(row["id"])) for row in stale],
    )
    conn.executemany(
        """UPDATE workflow_deploys SET status = 'failed', ended_at = ?, reason = '部署审批已过期'
           WHERE approval_id = ? AND status = 'pending'""",
        [(now, str(row["id"])) for row in stale],
    )
    for row in stale:
        if not row["stage_id"]:
            continue
        closed = conn.execute(
            """UPDATE workflow_stages
               SET status = 'failed', ended_at = ?,
                   output = CASE WHEN output = '' THEN '审批已过期' ELSE output END
               WHERE id = ? AND status = 'awaiting_approval'""",
            (now, str(row["stage_id"])),
        )
        if closed.rowcount:
            conn.execute(
                """UPDATE workflow_runs
                   SET status = 'failed', ended_at = ?,
                       error = CASE WHEN error = '' THEN '审批已过期' ELSE error END
                   WHERE id = ? AND status = 'parked'""",
                (now, str(row["run_id"])),
            )
    return len(stale)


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
    if cursor.rowcount == 0:
        return False
    _settle_deploy_by_approval(conn, approval_id, state, decided_at, decided_by, note)
    return True


def _settle_deploy_by_approval(
    conn: sqlite3.Connection,
    approval_id: str,
    state: str,
    decided_at: str,
    decided_by: str,
    note: str,
) -> None:
    if state == "approved":
        conn.execute(
            """UPDATE workflow_deploys SET status = 'approved'
               WHERE approval_id = ? AND status = 'pending'""",
            (approval_id,),
        )
        return
    reason = f"部署审批被 {decided_by} 拒绝"
    text = str(note or "").strip()
    if text:
        reason = f"{reason}：{text}"
    conn.execute(
        """UPDATE workflow_deploys
           SET status = 'failed', ended_at = ?, reason = ?
           WHERE approval_id = ? AND status = 'pending'""",
        (decided_at, reason, approval_id),
    )


def open_stage_approval(
    conn: sqlite3.Connection,
    *,
    stage_id: str,
    approval: dict[str, Any],
    output: str = "",
) -> dict[str, Any]:
    opened = conn.execute(
        """UPDATE workflow_stages
           SET status = 'awaiting_approval', ended_at = ?,
               output = CASE WHEN ? = '' THEN output ELSE ? END
           WHERE id = ? AND status IN ('running', 'parked')""",
        (approval["requested_at"], output, output, stage_id),
    )
    if opened.rowcount == 0:
        raise ValueError("workflow_stage_not_running")
    conn.execute(
        """UPDATE workflow_runs
           SET status = 'parked', output = CASE WHEN ? = '' THEN output ELSE ? END
           WHERE id = ? AND status = 'running'""",
        (output, output, approval["run_id"]),
    )
    for stale_id, stale_stage in _pending_approvals(
        conn, str(approval["run_id"]), str(approval["gate"])
    ):
        conn.execute(
            """UPDATE workflow_approvals
               SET state = 'rejected', decided_at = ?, decided_by = 'system', note = 'superseded'
               WHERE id = ?""",
            (approval["requested_at"], stale_id),
        )
        conn.execute(
            """UPDATE workflow_stages
               SET status = 'failed', ended_at = ?, output = '审批被新请求取代'
               WHERE id = ? AND status = 'awaiting_approval'""",
            (approval["requested_at"], stale_stage),
        )
    return insert_approval(conn, approval)


def _pending_approvals(conn: sqlite3.Connection, run_id: str, gate: str) -> list[tuple[str, str]]:
    return [
        (str(row["id"]), str(row["stage_id"]))
        for row in conn.execute(
            """SELECT id, stage_id FROM workflow_approvals
               WHERE run_id = ? AND gate = ? AND state = 'pending'""",
            (run_id, gate),
        )
    ]


def settle_stage_approval(
    conn: sqlite3.Connection,
    *,
    stage_id: str,
    approval: dict[str, Any],
) -> dict[str, Any]:
    decided = conn.execute(
        """UPDATE workflow_approvals
           SET state = ?, decided_at = ?, decided_by = ?, note = ?
           WHERE id = ? AND state = 'pending'""",
        (
            approval["state"],
            approval["decided_at"],
            approval["decided_by"],
            approval["note"],
            approval["id"],
        ),
    )
    if decided.rowcount == 0:
        raise ValueError("workflow_approval_decided")
    approved = approval["state"] == "approved"
    reason = "" if approved else _reject_text(approval)
    row = conn.execute(
        """UPDATE workflow_stages
           SET status = ?, ended_at = ?,
               output = CASE WHEN ? = '' THEN output ELSE ? END
           WHERE id = ? AND status = 'awaiting_approval'
           RETURNING run_id""",
        ("succeeded" if approved else "failed", approval["decided_at"], reason, reason, stage_id),
    ).fetchone()
    if row is not None:
        _settle_awaiting_run(conn, str(row["run_id"]), stage_id, approved, approval)
    return get_stage(conn, stage_id) or {}


def _settle_awaiting_run(
    conn: sqlite3.Connection,
    run_id: str,
    stage_id: str,
    approved: bool,
    approval: dict[str, Any],
) -> None:
    if not approved:
        conn.execute(
            """UPDATE workflow_runs
               SET status = 'failed', ended_at = ?,
                   error = CASE WHEN error = '' THEN ? ELSE error END
               WHERE id = ? AND status = 'parked'""",
            (approval["decided_at"], _reject_text(approval), run_id),
        )
        return
    remaining = conn.execute(
        """SELECT COUNT(*) AS n FROM workflow_stages
           WHERE run_id = ? AND id <> ? AND status IN ('queued','running','parked')""",
        (run_id, stage_id),
    ).fetchone()
    if remaining is not None and int(remaining["n"]) > 0:
        conn.execute(
            "UPDATE workflow_runs SET status = 'running' WHERE id = ? AND status = 'parked'",
            (run_id,),
        )
        return
    conn.execute(
        """UPDATE workflow_runs
           SET status = 'succeeded', ended_at = ?
           WHERE id = ? AND status = 'parked'""",
        (approval["decided_at"], run_id),
    )


def _reject_text(approval: dict[str, Any]) -> str:
    text = f"审批被 {approval['decided_by']} 拒绝"
    note = str(approval["note"] or "").strip()
    return f"{text}：{note}" if note else text
