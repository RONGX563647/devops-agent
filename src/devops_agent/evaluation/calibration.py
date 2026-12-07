from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

MIN_CALIBRATION_N = 100
MIN_CALIBRATION_SPEARMAN = 0.7
SOFT_CALIBRATION_N = 30
SOFT_CALIBRATION_SPEARMAN = 0.6

LEVELS = ("off", "soft", "hard")

SCHEMA = """
CREATE TABLE IF NOT EXISTS oj_calibrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    metric TEXT NOT NULL,
    judge_model TEXT NOT NULL,
    rubric_sha TEXT NOT NULL DEFAULT '',
    n INTEGER NOT NULL,
    spearman REAL NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    reviewer TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}'
);
"""


def insert_calibration(
    conn: sqlite3.Connection,
    *,
    metric: str,
    judge_model: str,
    rubric_sha: str,
    n: int,
    spearman: float,
    active: bool,
    reviewer: str,
    meta: dict[str, Any] | None = None,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO oj_calibrations
            (metric, judge_model, rubric_sha, n, spearman, active, reviewer, created_at, meta_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            metric,
            judge_model,
            rubric_sha,
            int(n),
            float(spearman),
            int(bool(active)),
            reviewer,
            datetime.now(UTC).isoformat(),
            json.dumps(meta or {}, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.commit()
    return int(cursor.lastrowid or 0)


def active_calibration(
    conn: sqlite3.Connection, *, metric: str, judge_model: str, rubric_sha: str
) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT * FROM oj_calibrations
        WHERE active = 1 AND metric = ? AND judge_model = ? AND rubric_sha = ?
        ORDER BY id DESC LIMIT 1
        """,
        (metric, judge_model, rubric_sha),
    ).fetchone()
    return dict(row) if row is not None else None


def _meets(row: dict[str, Any] | None, n: int, rho: float) -> bool:
    if row is None or not str(row.get("reviewer", "")).strip():
        return False
    return int(row["n"]) >= n and float(row["spearman"]) >= rho


def _level_of(values: list[dict[str, Any] | None]) -> str:
    if not values:
        return "off"
    if all(_meets(row, MIN_CALIBRATION_N, MIN_CALIBRATION_SPEARMAN) for row in values):
        return "hard"
    if all(_meets(row, SOFT_CALIBRATION_N, SOFT_CALIBRATION_SPEARMAN) for row in values):
        return "soft"
    return "off"


def _next_level(n: int | None, rho: float | None) -> str:
    if n is None or rho is None:
        return "soft"
    if n >= MIN_CALIBRATION_N and rho >= MIN_CALIBRATION_SPEARMAN:
        return ""
    if n >= SOFT_CALIBRATION_N and rho >= SOFT_CALIBRATION_SPEARMAN:
        return "hard"
    return "soft"


def _progress(rows: list[dict[str, Any] | None]) -> dict[str, Any]:
    present = [row for row in rows if row is not None]
    n = min((int(row["n"]) for row in present), default=None)
    rho = min((float(row["spearman"]) for row in present), default=None)
    return {
        "n": n,
        "spearman": rho,
        "next": _next_level(n, rho),
        "soft": {"n": SOFT_CALIBRATION_N, "spearman": SOFT_CALIBRATION_SPEARMAN},
        "hard": {"n": MIN_CALIBRATION_N, "spearman": MIN_CALIBRATION_SPEARMAN},
    }


def _calibration_ids(values: list[dict[str, Any] | None]) -> list[int]:
    return sorted(
        int(row["id"])
        for row in values
        if row is not None and _meets(row, SOFT_CALIBRATION_N, SOFT_CALIBRATION_SPEARMAN)
    )


def calibration_gate(
    conn: sqlite3.Connection, *, metrics: list[str], judge_model: str, rubric_sha: str
) -> dict[str, Any]:
    rows = {
        metric: active_calibration(
            conn, metric=metric, judge_model=judge_model, rubric_sha=rubric_sha
        )
        for metric in metrics
    }
    values = list(rows.values())
    level = _level_of(values)
    progress = _progress(values)
    return {
        "checked": True,
        "valid": level == "hard",
        "level": level,
        "missing": [
            metric
            for metric, row in rows.items()
            if not _meets(row, MIN_CALIBRATION_N, MIN_CALIBRATION_SPEARMAN)
        ],
        "calibration_ids": _calibration_ids(values),
        "n": progress["n"],
        "spearman": progress["spearman"],
        "progress": progress,
    }
