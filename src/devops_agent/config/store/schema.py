from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from devops_agent.config.files import repo_root

CONFIG_DB_ENV = "DEVOPS_AGENT_CONFIG_DB"
MODE_ENV = "DEVOPS_AGENT_CONFIG_MODE"

VALID_MODES = ("db", "file")

LOCK_TIMEOUT_S = 10.0

_DDL = """
CREATE TABLE IF NOT EXISTS config_entries (
    domain          TEXT NOT NULL,
    key             TEXT NOT NULL,
    value           TEXT NOT NULL,
    default_at_write TEXT NOT NULL DEFAULT '',
    updated_at      TEXT NOT NULL,
    updated_by      TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (domain, key)
);
CREATE TABLE IF NOT EXISTS config_domains (
    domain     TEXT PRIMARY KEY,
    version    INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS config_audit (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    domain    TEXT NOT NULL,
    key       TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    version   INTEGER NOT NULL,
    at        TEXT NOT NULL,
    by        TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_config_audit_domain ON config_audit(domain, id DESC);
"""


def mode() -> str:
    raw = os.environ.get(MODE_ENV, "db").strip().lower() or "db"
    if raw not in VALID_MODES:
        raise ValueError(f"{MODE_ENV}={raw!r} 不合法：只能是 {' / '.join(VALID_MODES)}")
    return raw


def db_enabled() -> bool:
    return mode() == "db"


def db_ready() -> bool:
    return db_enabled() and db_path().exists()


def db_path() -> Path:
    override = os.environ.get(CONFIG_DB_ENV)
    if override:
        return Path(override).expanduser().resolve()
    return repo_root() / "workspace" / "config.db"


@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    target = path if path is not None else db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, timeout=LOCK_TIMEOUT_S)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def transaction(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    target = path if path is not None else db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, timeout=LOCK_TIMEOUT_S, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        conn.execute("BEGIN IMMEDIATE")
    except Exception:
        conn.close()
        raise
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(_DDL)


__all__ = [
    "CONFIG_DB_ENV",
    "LOCK_TIMEOUT_S",
    "MODE_ENV",
    "VALID_MODES",
    "connect",
    "db_enabled",
    "db_path",
    "db_ready",
    "init_db",
    "mode",
    "transaction",
]
