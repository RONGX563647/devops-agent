from __future__ import annotations

import json
import sqlite3

from .db import logger

MODEL_CONFIG_KEY = "model_config"


def save_session_model_config(
    conn: sqlite3.Connection, session_id: str, config: dict[str, object], *, updated_at: str
) -> None:
    payload = json.dumps(config, ensure_ascii=False, sort_keys=True) if config else ""
    conn.execute(
        """INSERT INTO session_states (session_id, state_json, permission, updated_at, model_config)
           VALUES (?, '', '', ?, ?)
           ON CONFLICT(session_id) DO UPDATE SET
             model_config=excluded.model_config,
             updated_at=excluded.updated_at""",
        (session_id, updated_at, payload),
    )


def load_session_model_config(conn: sqlite3.Connection, session_id: str) -> dict[str, object]:
    row = conn.execute(
        "SELECT model_config FROM session_states WHERE session_id=?", (session_id,)
    ).fetchone()
    if row is None:
        return {}
    raw = str(row["model_config"] or "")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("会话 %s 的 model_config 不是合法 JSON，按无覆盖处理", session_id)
        return {}
    return data if isinstance(data, dict) else {}


def load_setting(conn: sqlite3.Connection, key: str) -> tuple[dict[str, object], int] | None:
    row = conn.execute("SELECT value, version FROM settings WHERE key=?", (key,)).fetchone()
    if row is None:
        return None
    try:
        data = json.loads(str(row["value"] or "{}"))
    except json.JSONDecodeError:
        logger.warning("settings[%s] 不是合法 JSON，按空配置处理", key)
        data = {}
    return (data if isinstance(data, dict) else {}), int(row["version"] or 1)


def save_setting(
    conn: sqlite3.Connection,
    key: str,
    value: dict[str, object],
    *,
    expected_version: int | None,
    updated_at: str,
    updated_by: str = "local",
) -> int | None:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if expected_version is None:
        conn.execute(
            """INSERT INTO settings (key, value, version, updated_at, updated_by)
               VALUES (?, ?, 1, ?, ?)
               ON CONFLICT(key) DO UPDATE SET
                 value=excluded.value, version=settings.version+1,
                 updated_at=excluded.updated_at, updated_by=excluded.updated_by""",
            (key, payload, updated_at, updated_by),
        )
    else:
        cur = conn.execute(
            """INSERT INTO settings (key, value, version, updated_at, updated_by)
               VALUES (?, ?, 1, ?, ?)
               ON CONFLICT(key) DO UPDATE SET
                 value=excluded.value, version=settings.version+1,
                 updated_at=excluded.updated_at, updated_by=excluded.updated_by
               WHERE settings.version = ?""",
            (key, payload, updated_at, updated_by, expected_version),
        )
        if cur.rowcount == 0:
            return None
    row = conn.execute("SELECT version FROM settings WHERE key=?", (key,)).fetchone()
    return int(row["version"]) if row is not None else None


def current_setting_version(conn: sqlite3.Connection, key: str) -> int:
    saved = load_setting(conn, key)
    return saved[1] if saved is not None else 0
