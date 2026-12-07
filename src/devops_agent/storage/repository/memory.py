from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any


def _now() -> datetime:
    return datetime.now(UTC)


def _expires_at(days: int) -> str:
    return (_now() + timedelta(days=days)).isoformat()


def _stamp(conn: sqlite3.Connection) -> str:
    latest = conn.execute(
        "SELECT MAX(COALESCE(last_hit_at, created_at)) FROM long_term_memories"
    ).fetchone()[0]
    now = _now()
    if latest:
        previous = datetime.fromisoformat(str(latest))
        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=UTC)
        if previous >= now:
            now = previous + timedelta(microseconds=1)
    return now.isoformat()


def _loads(raw: Any) -> list[str]:
    try:
        value = json.loads(str(raw or "[]"))
    except (TypeError, ValueError):
        return []
    return [str(item) for item in value] if isinstance(value, list) else []


def _memory_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "session_id": str(row["session_id"]),
        "version": int(row["version"]),
        "is_active": bool(row["is_active"]),
        "trigger": str(row["trigger"]),
        "text": str(row["text"]),
        "artifacts": _loads(row["artifacts"]),
        "pending": _loads(row["pending"]),
        "errors": _loads(row["errors"]),
        "tokens_before": int(row["tokens_before"]),
        "tokens_after": int(row["tokens_after"]),
        "budget": int(row["budget"]),
        "source_run_ids": [int(item) for item in _loads(row["source_run_ids"])],
        "created_at": str(row["created_at"]),
        "expires_at": row["expires_at"],
    }


def save_memory_version(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    version: int,
    trigger: str,
    text: str,
    artifacts: list[str],
    pending: list[str],
    errors: list[str],
    tokens_before: int,
    tokens_after: int,
    budget: int,
    source_run_ids: list[int],
    ttl_days: int,
    max_versions: int,
) -> dict[str, Any]:
    created_at = _now().isoformat()
    expires = _expires_at(ttl_days)
    cur = conn.execute(
        """INSERT INTO session_memories
           (session_id, version, is_active, trigger, text, artifacts, pending, errors,
            tokens_before, tokens_after, budget, source_run_ids, created_at, expires_at)
           VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            session_id,
            version,
            trigger,
            text,
            json.dumps(artifacts, ensure_ascii=False),
            json.dumps(pending, ensure_ascii=False),
            json.dumps(errors, ensure_ascii=False),
            tokens_before,
            tokens_after,
            budget,
            json.dumps(source_run_ids),
            created_at,
            expires,
        ),
    )
    assert cur.lastrowid is not None
    new_id = int(cur.lastrowid)
    conn.execute(
        "UPDATE session_memories SET is_active=0 WHERE session_id=? AND id<>?",
        (session_id, new_id),
    )
    conn.execute("UPDATE session_memories SET is_active=1 WHERE id=?", (new_id,))
    conn.execute(
        """DELETE FROM session_memories WHERE session_id=? AND id NOT IN (
               SELECT id FROM session_memories WHERE session_id=?
               ORDER BY version DESC, id DESC LIMIT ?)""",
        (session_id, session_id, max(1, max_versions)),
    )
    row = conn.execute("SELECT * FROM session_memories WHERE id=?", (new_id,)).fetchone()
    return _memory_row(row)


def active_memory(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """SELECT * FROM session_memories
           WHERE session_id=? AND is_active=1 AND (expires_at IS NULL OR expires_at>?)""",
        (session_id, _now().isoformat()),
    ).fetchone()
    return _memory_row(row) if row is not None else None


def latest_version(conn: sqlite3.Connection, session_id: str) -> int:
    row = conn.execute(
        "SELECT MAX(version) AS v FROM session_memories WHERE session_id=?", (session_id,)
    ).fetchone()
    return int(row["v"] or 0)


def list_memory_versions(
    conn: sqlite3.Connection, session_id: str, limit: int = 20
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT * FROM session_memories WHERE session_id=?
           ORDER BY version DESC, id DESC LIMIT ?""",
        (session_id, max(1, limit)),
    ).fetchall()
    return [_memory_row(row) for row in rows]


def delete_memory_version(conn: sqlite3.Connection, memory_id: int) -> bool:
    cur = conn.execute("DELETE FROM session_memories WHERE id=?", (memory_id,))
    return cur.rowcount > 0


def delete_session_memories(conn: sqlite3.Connection, session_id: str) -> int:
    cur = conn.execute("DELETE FROM session_memories WHERE session_id=?", (session_id,))
    return int(cur.rowcount)


def _long_row(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    return {
        "id": int(row["id"]),
        "scope": str(row["scope"]),
        "scope_id": str(row["scope_id"]),
        "kind": str(row["kind"]),
        "text": str(row["text"]),
        "score": float(row["score"]),
        "hits": int(row["hits"] or 0) if "hits" in keys else 0,
        "last_hit_at": row["last_hit_at"] if "last_hit_at" in keys else None,
        "norm_text": row["norm_text"] if "norm_text" in keys else None,
        "created_at": str(row["created_at"]),
        "expires_at": row["expires_at"],
    }


def save_long_term(
    conn: sqlite3.Connection,
    *,
    scope: str,
    scope_id: str,
    kind: str,
    text: str,
    ttl_days: int,
    max_entries: int,
    norm_text: str = "",
) -> dict[str, Any]:
    normalized = norm_text or text
    existing = conn.execute(
        """SELECT id, hits, text FROM long_term_memories
           WHERE scope=? AND scope_id=?
             AND (norm_text=? OR (norm_text IS NULL AND text=?))""",
        (scope, scope_id, normalized, text),
    ).fetchone()
    if existing is not None:
        now = _stamp(conn)

        keep = text if len(text) >= len(str(existing["text"])) else str(existing["text"])
        conn.execute(
            """UPDATE long_term_memories
               SET hits=hits+1, last_hit_at=?, text=?, norm_text=? WHERE id=?""",
            (now, keep, normalized, int(existing["id"])),
        )
        return {
            "stored": False,
            "deduped": True,
            "id": int(existing["id"]),
            "hits": int(existing["hits"] or 0) + 1,
        }
    created_at = _stamp(conn)
    cur = conn.execute(
        """INSERT INTO long_term_memories
           (scope, scope_id, kind, text, score, hits, last_hit_at, norm_text,
            created_at, expires_at)
           VALUES (?, ?, ?, ?, 0, 1, NULL, ?, ?, ?)""",
        (scope, scope_id, kind, text, normalized, created_at, _expires_at(ttl_days)),
    )
    assert cur.lastrowid is not None
    new_id = int(cur.lastrowid)
    _prune_long_term(conn, scope, scope_id, max_entries)
    return {"stored": True, "deduped": False, "id": new_id, "hits": 1}


def merge_long_term(
    conn: sqlite3.Connection, memory_id: int, *, text: str, norm_text: str, kind: str
) -> dict[str, Any]:
    now = _stamp(conn)
    conn.execute(
        """UPDATE long_term_memories
           SET text=?, norm_text=?, kind=?, hits=hits+1, last_hit_at=?
           WHERE id=?""",
        (text, norm_text, kind, now, memory_id),
    )
    row = conn.execute(
        "SELECT id, hits FROM long_term_memories WHERE id=?", (memory_id,)
    ).fetchone()
    hits = int(row["hits"] or 0) if row is not None else 0
    return {"stored": False, "deduped": True, "merged": True, "id": memory_id, "hits": hits}


def touch_long_term(conn: sqlite3.Connection, memory_ids: list[int]) -> None:
    if not memory_ids:
        return
    now = _stamp(conn)
    conn.executemany(
        "UPDATE long_term_memories SET hits=hits+1, last_hit_at=? WHERE id=?",
        [(now, int(memory_id)) for memory_id in memory_ids],
    )


def _prune_long_term(conn: sqlite3.Connection, scope: str, scope_id: str, max_entries: int) -> None:
    conn.execute(
        """DELETE FROM long_term_memories WHERE scope=? AND scope_id=? AND id NOT IN (
               SELECT id FROM long_term_memories WHERE scope=? AND scope_id=?
               ORDER BY COALESCE(last_hit_at, created_at) DESC, id DESC LIMIT ?)""",
        (scope, scope_id, scope, scope_id, max(1, max_entries)),
    )


def list_long_term(
    conn: sqlite3.Connection,
    *,
    scope: str,
    scope_id: str,
    limit: int = 50,
    offset: int = 0,
    all_entries: bool = False,
    max_entries: int = 200,
) -> list[dict[str, Any]]:
    cap = max(1, max_entries) if all_entries else max(1, limit)
    rows = conn.execute(
        """SELECT * FROM long_term_memories
           WHERE scope=? AND scope_id=? AND (expires_at IS NULL OR expires_at>?)
           ORDER BY id DESC LIMIT ? OFFSET ?""",
        (scope, scope_id, _now().isoformat(), cap, 0 if all_entries else max(0, offset)),
    ).fetchall()
    return [_long_row(row) for row in rows]


def count_long_term(conn: sqlite3.Connection, scope: str, scope_id: str) -> int:
    row = conn.execute(
        """SELECT COUNT(*) AS n FROM long_term_memories
           WHERE scope=? AND scope_id=? AND (expires_at IS NULL OR expires_at>?)""",
        (scope, scope_id, _now().isoformat()),
    ).fetchone()
    return int(row["n"])


def store_counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        "episodic": int(conn.execute("SELECT COUNT(*) FROM session_memories").fetchone()[0]),
        "long_term": int(conn.execute("SELECT COUNT(*) FROM long_term_memories").fetchone()[0]),
    }


def list_all_long_term(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM long_term_memories ORDER BY id").fetchall()
    return [_long_row(row) for row in rows]


def update_long_term_text(
    conn: sqlite3.Connection, memory_id: int, *, text: str, norm_text: str
) -> bool:
    cur = conn.execute(
        "UPDATE long_term_memories SET text=?, norm_text=? WHERE id=?",
        (text, norm_text, memory_id),
    )
    return cur.rowcount > 0


def delete_long_term(conn: sqlite3.Connection, memory_id: int) -> bool:
    cur = conn.execute("DELETE FROM long_term_memories WHERE id=?", (memory_id,))
    return cur.rowcount > 0


def delete_long_term_scope(conn: sqlite3.Connection, scope: str, scope_id: str) -> int:
    cur = conn.execute(
        "DELETE FROM long_term_memories WHERE scope=? AND scope_id=?", (scope, scope_id)
    )
    return cur.rowcount


def delete_expired(conn: sqlite3.Connection) -> None:
    now = _now().isoformat()
    conn.execute(
        "DELETE FROM session_memories WHERE expires_at IS NOT NULL AND expires_at<=?", (now,)
    )
    conn.execute(
        "DELETE FROM long_term_memories WHERE expires_at IS NOT NULL AND expires_at<=?", (now,)
    )
