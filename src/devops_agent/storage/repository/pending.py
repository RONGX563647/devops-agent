from __future__ import annotations

import sqlite3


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
