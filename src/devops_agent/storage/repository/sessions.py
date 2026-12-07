from __future__ import annotations

import sqlite3

_UPSERT = """INSERT INTO session_states
                 (session_id, state_json, permission, updated_at, version)
             VALUES (?, ?, ?, ?, 1)
             ON CONFLICT(session_id) DO UPDATE SET
               state_json=excluded.state_json,
               permission=excluded.permission,
               updated_at=excluded.updated_at,
               version=session_states.version + 1"""

_CONDITIONAL_UPDATE = """UPDATE session_states
                            SET state_json=?, permission=?, updated_at=?, version=version + 1
                          WHERE session_id=? AND version=?"""

_INSERT_IF_ABSENT = """INSERT INTO session_states
                          (session_id, state_json, permission, updated_at, version)
                      VALUES (?, ?, ?, ?, 1)
                      ON CONFLICT(session_id) DO NOTHING"""


def _version_of(conn: sqlite3.Connection, session_id: str) -> int | None:
    row = conn.execute(
        "SELECT version FROM session_states WHERE session_id=?", (session_id,)
    ).fetchone()
    return int(row[0]) if row is not None else None


def save_session_state(
    conn: sqlite3.Connection,
    session_id: str,
    *,
    state_json: str,
    permission: str,
    updated_at: str,
    expected_version: int | None = None,
) -> int | None:
    if expected_version is None:
        conn.execute(_UPSERT, (session_id, state_json, permission, updated_at))
        return _version_of(conn, session_id)

    cur = conn.execute(
        _CONDITIONAL_UPDATE,
        (state_json, permission, updated_at, session_id, expected_version),
    )
    if cur.rowcount:
        return expected_version + 1

    cur = conn.execute(_INSERT_IF_ABSENT, (session_id, state_json, permission, updated_at))
    return 1 if cur.rowcount else None


def load_session_state(conn: sqlite3.Connection, session_id: str) -> tuple[str, str] | None:
    row = conn.execute(
        "SELECT state_json, permission FROM session_states WHERE session_id=?", (session_id,)
    ).fetchone()
    if row is None:
        return None
    return str(row["state_json"] or ""), str(row["permission"] or "")


def load_session_state_versioned(
    conn: sqlite3.Connection, session_id: str
) -> tuple[str, str, int] | None:
    row = conn.execute(
        "SELECT state_json, permission, version FROM session_states WHERE session_id=?",
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    return str(row["state_json"] or ""), str(row["permission"] or ""), int(row["version"] or 0)


def delete_session_state(conn: sqlite3.Connection, session_id: str) -> bool:
    cur = conn.execute("DELETE FROM session_states WHERE session_id=?", (session_id,))
    return cur.rowcount > 0
