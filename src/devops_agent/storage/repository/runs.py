from __future__ import annotations

import sqlite3

from devops_agent.records import RunRecord

from .rows import _run_from_row


def create_run(conn: sqlite3.Connection, run: RunRecord) -> int:
    if run.request_id:
        existing = conn.execute(
            "SELECT id FROM runs WHERE request_id=?", (run.request_id,)
        ).fetchone()
        if existing is not None:
            return int(existing["id"])
    cur = conn.execute(
        """INSERT INTO runs
           (session_id, domain, status, input, output, started_at, ended_at,
            duration_ms, model, total_tokens, health_score,
            input_tokens, output_tokens, request_id, permission,
            cache_input_tokens, cache_creation_input_tokens, work_ms, wall_ms, model_params,
            workspace_id, error)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            run.session_id,
            run.domain,
            run.status,
            run.input,
            run.output,
            run.started_at,
            run.ended_at,
            run.duration_ms,
            run.model,
            run.total_tokens,
            run.health_score,
            run.input_tokens,
            run.output_tokens,
            run.request_id or None,
            run.permission,
            run.cache_input_tokens,
            run.cache_creation_input_tokens,
            run.work_ms,
            run.wall_ms,
            run.model_params,
            run.workspace_id,
            run.error,
        ),
    )
    assert cur.lastrowid is not None
    return int(cur.lastrowid)


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    status: str,
    output: str,
    ended_at: str,
    duration_ms: int,
    total_tokens: int,
    health_score: float | None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_input_tokens: int = 0,
    cache_creation_input_tokens: int = 0,
    work_ms: int = 0,
    wall_ms: int = 0,
    error: str = "",
) -> None:
    conn.execute(
        """UPDATE runs SET status=?, output=?, ended_at=?, duration_ms=?,
           total_tokens=?, health_score=?, input_tokens=?, output_tokens=?,
           cache_input_tokens=?, cache_creation_input_tokens=?, work_ms=?, wall_ms=?,
           error=?
           WHERE id=?""",
        (
            status,
            output,
            ended_at,
            duration_ms,
            total_tokens,
            health_score,
            input_tokens,
            output_tokens,
            cache_input_tokens,
            cache_creation_input_tokens,
            work_ms,
            wall_ms,
            error,
            run_id,
        ),
    )


def reap_orphan_runs(
    conn: sqlite3.Connection, *, started_before: str, ended_at: str, reason: str
) -> int:
    cur = conn.execute(
        """UPDATE runs
              SET status='failed',
                  ended_at=?,
                  duration_ms=MAX(
                      0, CAST((julianday(?) - julianday(started_at)) * 86400000 AS INTEGER)
                  ),
                  error=CASE WHEN error='' THEN ? ELSE error END
            WHERE status='running'
              AND (ended_at IS NULL OR ended_at='')
              AND started_at < ?""",
        (ended_at, ended_at, reason, started_before),
    )
    return int(cur.rowcount)


def set_run_web_access(conn: sqlite3.Connection, run_id: int, payload: str) -> None:
    conn.execute("UPDATE runs SET web_access=? WHERE id=?", (payload, run_id))


def get_run(conn: sqlite3.Connection, run_id: int) -> RunRecord | None:
    row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    return _run_from_row(row) if row is not None else None


def list_runs(
    conn: sqlite3.Connection, limit: int = 50, workspace_id: str | None = None
) -> list[RunRecord]:
    where, params = _run_filters(None, None, None, None, workspace_id)
    rows = conn.execute(
        "SELECT * FROM runs" + where + " ORDER BY started_at DESC, id DESC LIMIT ?",
        (*params, limit),
    ).fetchall()
    return [_run_from_row(row) for row in rows]


def delete_run(conn: sqlite3.Connection, run_id: int) -> bool:
    cur = conn.execute("DELETE FROM runs WHERE id=?", (run_id,))
    return cur.rowcount > 0


def _run_filters(
    domain: str | None,
    status: str | None,
    since: str | None,
    until: str | None,
    workspace_id: str | None = None,
) -> tuple[str, list[object]]:
    clauses: list[str] = []
    params: list[object] = []
    if domain:
        clauses.append("domain=?")
        params.append(domain)
    if status:
        clauses.append("status=?")
        params.append(status)
    if since:
        clauses.append("started_at>=?")
        params.append(since)
    if until:
        clauses.append("started_at<=?")
        params.append(until)
    if workspace_id:
        clauses.append("workspace_id=?")
        params.append(workspace_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def query_runs(
    conn: sqlite3.Connection,
    *,
    domain: str | None = None,
    status: str | None = None,
    since: str | None = None,
    until: str | None = None,
    workspace_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[RunRecord]:
    where, params = _run_filters(domain, status, since, until, workspace_id)
    rows = conn.execute(
        "SELECT * FROM runs" + where + " ORDER BY started_at DESC, id DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    ).fetchall()
    return [_run_from_row(row) for row in rows]


def count_runs(
    conn: sqlite3.Connection,
    *,
    domain: str | None = None,
    status: str | None = None,
    since: str | None = None,
    until: str | None = None,
    workspace_id: str | None = None,
) -> int:
    where, params = _run_filters(domain, status, since, until, workspace_id)
    row = conn.execute("SELECT COUNT(*) AS n FROM runs" + where, params).fetchone()
    return int(row["n"])


def summary_rows(conn: sqlite3.Connection, workspace_id: str | None = None) -> list[RunRecord]:
    where, params = _run_filters(None, None, None, None, workspace_id)
    rows = conn.execute(
        """SELECT id, session_id, domain, status, started_at, ended_at, duration_ms,
                  model, total_tokens, health_score, input_tokens, output_tokens, request_id,
                  cache_input_tokens, cache_creation_input_tokens, input, output, permission,
                  work_ms, wall_ms, error, model_params, web_access, workspace_id
           FROM runs"""
        + where,
        params,
    ).fetchall()
    return [_run_from_row(row) for row in rows]


def park_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    pending_json: str,
    expires_at: str,
) -> bool:
    cur = conn.execute(
        "UPDATE runs SET parked=1, pending_json=?, expires_at=? WHERE id=? AND parked=0",
        (pending_json, expires_at, run_id),
    )
    return cur.rowcount > 0


def unpark_run(conn: sqlite3.Connection, run_id: int, *, now: str) -> bool:
    cur = conn.execute(
        """UPDATE runs SET parked=0, pending_json=NULL, expires_at=NULL
           WHERE id=? AND parked=1 AND (expires_at IS NULL OR expires_at > ?)""",
        (run_id, now),
    )
    return cur.rowcount > 0


def get_pending(conn: sqlite3.Connection, run_id: int) -> dict[str, object] | None:
    row = conn.execute(
        """SELECT id, session_id, parked, pending_json, expires_at, permission
           FROM runs WHERE id=?""",
        (run_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "run_id": int(row["id"]),
        "session_id": str(row["session_id"]),
        "parked": bool(row["parked"]),
        "pending_json": row["pending_json"],
        "expires_at": row["expires_at"],
        "permission": str(row["permission"] or ""),
    }


def active_run_for_session(conn: sqlite3.Connection, session_id: str) -> int | None:
    row = conn.execute(
        "SELECT id FROM runs WHERE session_id=? AND ended_at IS NULL ORDER BY id DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return int(row["id"]) if row is not None else None


def bump_asks(conn: sqlite3.Connection, run_id: int) -> int:
    conn.execute("UPDATE runs SET ask_count=ask_count+1 WHERE id=?", (run_id,))
    row = conn.execute("SELECT ask_count FROM runs WHERE id=?", (run_id,)).fetchone()
    return int(row["ask_count"]) if row is not None else 0
