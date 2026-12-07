from __future__ import annotations

import sqlite3

from devops_agent.records import InputStageRecord

from .rows import _input_stage_from_row


def add_input_stages(conn: sqlite3.Connection, run_id: int, stages: list[InputStageRecord]) -> int:
    if not stages:
        return 0
    conn.executemany(
        """INSERT INTO input_stages
           (run_id, seq, stage, label, status, changed, summary,
            before_chars, after_chars, items, duration_ms, detail, failed)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                run_id,
                stage.seq,
                stage.stage,
                stage.label,
                stage.status,
                1 if stage.changed else 0,
                stage.summary,
                stage.before,
                stage.after,
                stage.items,
                stage.duration_ms,
                stage.detail,
                stage.failed,
            )
            for stage in stages
        ],
    )
    return len(stages)


def list_input_stages(conn: sqlite3.Connection, run_id: int) -> list[InputStageRecord]:
    rows = conn.execute(
        "SELECT * FROM input_stages WHERE run_id=? ORDER BY seq, id", (run_id,)
    ).fetchall()
    return [_input_stage_from_row(row) for row in rows]
