from __future__ import annotations

import sqlite3


def _add_columns(
    conn: sqlite3.Connection, table: str, columns: tuple[tuple[str, str], ...]
) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, kind in columns:
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def migrate_case_columns(conn: sqlite3.Connection) -> None:
    _add_columns(
        conn,
        "oj_cases",
        (
            ("judge_norm", "REAL"),
            ("rule_passed", "INTEGER"),
            ("violations", "INTEGER"),
            ("trial", "INTEGER NOT NULL DEFAULT 0"),
            ("tier", "TEXT NOT NULL DEFAULT 'must_pass'"),
        ),
    )
    _add_columns(conn, "oj_rubrics", (("reviewed_at", "TEXT NOT NULL DEFAULT ''"),))
    _add_columns(conn, "oj_batches", (("calibration_id", "INTEGER"),))
    _add_columns(conn, "oj_runs", (("trials", "INTEGER NOT NULL DEFAULT 1"),))
    conn.commit()
