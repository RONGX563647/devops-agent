from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from devops_agent.evaluation.store import _rows, now_iso


def _now() -> str:
    return now_iso()


def claim_run(
    conn: sqlite3.Connection,
    *,
    track: str,
    total: int,
    judge: bool,
    concurrency: int,
    trials: int = 1,
) -> int | None:
    now = _now()
    try:
        cursor = conn.execute(
            """
            INSERT INTO oj_runs
                (status, track, total, done, judge, concurrency, trials,
                 started_at, updated_at, finished_at)
            VALUES ('running', ?, ?, 0, ?, ?, ?, ?, ?, '')
            """,
            (track, total, 1 if judge else 0, concurrency, max(1, int(trials)), now, now),
        )
    except sqlite3.IntegrityError:
        conn.rollback()
        return None
    conn.commit()
    return int(cursor.lastrowid or 0)


def update_progress(conn: sqlite3.Connection, run_id: int, done: int) -> None:
    conn.execute(
        "UPDATE oj_runs SET done = ?, updated_at = ? WHERE id = ?",
        (max(0, done), _now(), run_id),
    )
    conn.commit()


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    status: str,
    batch_id: int | None = None,
    error: str = "",
) -> None:
    now = _now()
    conn.execute(
        """
        UPDATE oj_runs
           SET status = ?, batch_id = ?, error = ?, updated_at = ?, finished_at = ?,
               done = CASE WHEN ? = 'done' THEN total ELSE done END
         WHERE id = ?
        """,
        (status, batch_id, error, now, now, status, run_id),
    )
    conn.commit()


def get_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    rows = _rows(conn, "SELECT * FROM oj_runs WHERE id = ?", (run_id,))
    if not rows:
        return None
    return _run_out(rows[0])


def active_run(conn: sqlite3.Connection) -> dict[str, Any] | None:
    rows = _rows(
        conn,
        "SELECT * FROM oj_runs WHERE status IN ('pending', 'running') ORDER BY id DESC LIMIT 1",
    )
    return _run_out(rows[0]) if rows else None


def list_runs(conn: sqlite3.Connection, *, limit: int = 10) -> list[dict[str, Any]]:
    rows = _rows(conn, "SELECT * FROM oj_runs ORDER BY id DESC LIMIT ?", (max(1, min(limit, 50)),))
    return [_run_out(row) for row in rows]


def _run_out(row: dict[str, Any]) -> dict[str, Any]:

    row["judge"] = bool(row.get("judge"))
    row["batch_id"] = int(row["batch_id"]) if row.get("batch_id") else None
    return row


def reap_stale_runs(conn: sqlite3.Connection, *, max_age_seconds: int = 600) -> int:
    cutoff = (datetime.now(UTC) - timedelta(seconds=max_age_seconds)).isoformat()
    now = _now()
    cursor = conn.execute(
        """
        UPDATE oj_runs
           SET status = 'failed', error = 'interrupted', updated_at = ?, finished_at = ?
         WHERE status IN ('pending', 'running') AND updated_at < ?
        """,
        (now, now, cutoff),
    )
    conn.commit()
    return int(cursor.rowcount or 0)
