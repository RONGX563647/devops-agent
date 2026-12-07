from __future__ import annotations

import sqlite3

from devops_agent.records import SpanRecord

from .rows import _span_from_row


def add_span(conn: sqlite3.Connection, span: SpanRecord) -> int:
    cur = conn.execute(
        """INSERT INTO spans
           (run_id, type, name, start_offset_ms, duration_ms, input, output,
            tokens, status, error, input_tokens, output_tokens,
            cache_input_tokens, cache_creation_input_tokens, seq, parent_id, ttft_ms)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            span.run_id,
            span.type,
            span.name,
            span.start_offset_ms,
            span.duration_ms,
            span.input,
            span.output,
            span.tokens,
            span.status,
            span.error,
            span.input_tokens,
            span.output_tokens,
            span.cache_input_tokens,
            span.cache_creation_input_tokens,
            span.seq,
            span.parent_id,
            span.ttft_ms,
        ),
    )
    assert cur.lastrowid is not None
    return int(cur.lastrowid)


def list_spans(conn: sqlite3.Connection, run_id: int) -> list[SpanRecord]:
    rows = conn.execute(
        "SELECT * FROM spans WHERE run_id=? ORDER BY seq, start_offset_ms, id", (run_id,)
    ).fetchall()
    return [_span_from_row(row) for row in rows]


def _workspace_clause(workspace_id: str | None) -> tuple[str, tuple[str, ...]]:
    if not workspace_id:
        return "", ()
    return " AND run_id IN (SELECT id FROM runs WHERE workspace_id=?)", (workspace_id,)


def count_spans_by_type(
    conn: sqlite3.Connection, span_type: str, workspace_id: str | None = None
) -> tuple[int, int]:
    clause, extra = _workspace_clause(workspace_id)
    row = conn.execute(
        "SELECT COUNT(*) AS n, SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS f "
        "FROM spans WHERE type=?" + clause,
        (span_type, *extra),
    ).fetchone()
    return int(row["n"]), int(row["f"] or 0)


def span_stats(
    conn: sqlite3.Connection, workspace_id: str | None = None
) -> dict[str, dict[str, int]]:
    clause, extra = _workspace_clause(workspace_id)
    rows = conn.execute(
        """SELECT type,
                  COUNT(*) AS calls,
                  SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors,
                  COALESCE(SUM(tokens), 0) AS tokens,
                  COALESCE(SUM(input_tokens), 0) AS input_tokens,
                  COALESCE(SUM(output_tokens), 0) AS output_tokens,
                  COALESCE(SUM(cache_input_tokens), 0) AS cache_input_tokens
           FROM spans WHERE 1=1"""
        + clause
        + " GROUP BY type",
        extra,
    ).fetchall()
    return {
        str(row["type"]): {
            "calls": int(row["calls"]),
            "errors": int(row["errors"] or 0),
            "tokens": int(row["tokens"]),
            "input_tokens": int(row["input_tokens"]),
            "output_tokens": int(row["output_tokens"]),
            "cache_input_tokens": int(row["cache_input_tokens"]),
        }
        for row in rows
    }


def model_usage(
    conn: sqlite3.Connection, workspace_id: str | None = None
) -> list[dict[str, object]]:
    clause, extra = _workspace_clause(workspace_id)
    rows = conn.execute(
        """SELECT name,
                  COUNT(*) AS calls,
                  SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS errors,
                  COALESCE(SUM(input_tokens), 0) AS input_tokens,
                  COALESCE(SUM(output_tokens), 0) AS output_tokens,
                  COALESCE(SUM(cache_input_tokens), 0) AS cache_input_tokens,
                  SUM(CASE WHEN duration_ms IS NOT NULL THEN 1 ELSE 0 END) AS timed,
                  COALESCE(SUM(duration_ms), 0) AS duration_ms,
                  SUM(CASE WHEN ttft_ms > 0 THEN 1 ELSE 0 END) AS ttft_samples,
                  COALESCE(SUM(CASE WHEN ttft_ms > 0 THEN ttft_ms ELSE 0 END), 0) AS ttft_sum
           FROM spans
           WHERE type='model'"""
        + clause
        + """
           GROUP BY name
           ORDER BY calls DESC, name""",
        extra,
    ).fetchall()
    return [
        {
            "name": str(row["name"]),
            "calls": int(row["calls"]),
            "errors": int(row["errors"] or 0),
            "input_tokens": int(row["input_tokens"]),
            "output_tokens": int(row["output_tokens"]),
            "cache_input_tokens": int(row["cache_input_tokens"]),
            "avg_ms": (
                round(int(row["duration_ms"]) / int(row["timed"])) if int(row["timed"]) else None
            ),
            "ttft_samples": int(row["ttft_samples"] or 0),
            "avg_ttft_ms": (
                round(int(row["ttft_sum"]) / int(row["ttft_samples"]))
                if int(row["ttft_samples"] or 0)
                else None
            ),
        }
        for row in rows
    ]


def timing_samples(
    conn: sqlite3.Connection,
    span_type: str,
    limit: int = 500,
    workspace_id: str | None = None,
) -> list[int]:
    clause, extra = _workspace_clause(workspace_id)
    rows = conn.execute(
        "SELECT duration_ms FROM spans "
        "WHERE type=? AND duration_ms IS NOT NULL" + clause + " ORDER BY id DESC LIMIT ?",
        (span_type, *extra, limit),
    ).fetchall()
    return [int(row["duration_ms"]) for row in rows]


def ttft_samples(
    conn: sqlite3.Connection, limit: int = 500, workspace_id: str | None = None
) -> list[int]:
    clause, extra = _workspace_clause(workspace_id)
    rows = conn.execute(
        "SELECT ttft_ms FROM spans WHERE type='model' AND ttft_ms > 0"
        + clause
        + " ORDER BY id DESC LIMIT ?",
        (*extra, limit),
    ).fetchall()
    return [int(row["ttft_ms"]) for row in rows]


def error_spans(
    conn: sqlite3.Connection, limit: int = 500, workspace_id: str | None = None
) -> list[dict[str, str]]:
    clause, extra = _workspace_clause(workspace_id)
    rows = conn.execute(
        """SELECT type, name, COALESCE(error, '') AS error
           FROM spans WHERE status='error'"""
        + clause
        + " ORDER BY id DESC LIMIT ?",
        (*extra, limit),
    ).fetchall()
    return [
        {"type": str(row["type"]), "name": str(row["name"]), "error": str(row["error"] or "")}
        for row in rows
    ]
