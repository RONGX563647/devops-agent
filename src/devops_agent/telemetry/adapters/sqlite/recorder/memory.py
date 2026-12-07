from __future__ import annotations

import json
from typing import Any

from devops_agent.records import SpanRecord
from devops_agent.telemetry.adapters.sqlite.recorder.usage import _as_int

MEMORY_SPAN_NAMES = {
    "MEMORY_RETRIEVE_END": "memory.retrieve",
    "MEMORY_TRIM": "memory.trim",
    "MEMORY_COMPRESS_END": "memory.compress",
    "MEMORY_WRITE_END": "memory.write",
    "CONTEXT_ASSEMBLED": "memory.assemble",
}

_MAX_TEXT = 20_000


def _detail(event: dict[str, object]) -> dict[str, Any]:
    raw = event.get("memory")
    detail: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
    detail["state"] = str(event.get("state", "ok") or "ok")
    reason = str(event.get("reason", "") or "")
    if reason:
        detail["reason"] = reason
    return detail


def _nested(detail: dict[str, Any], event: dict[str, object], key: str) -> Any:
    value = detail.get(key)
    return value if value not in (None, "") else event.get(key)


def memory_span(
    event: dict[str, object], *, run_id: int, seq: int, start_offset_ms: int
) -> SpanRecord | None:
    name = MEMORY_SPAN_NAMES.get(str(event.get("type", "")))
    if name is None:
        return None
    detail = _detail(event)
    status = "error" if detail["state"] == "error" else "ok"
    reason = str(detail.get("reason", ""))
    return SpanRecord(
        id=None,
        run_id=run_id,
        type="memory",
        name=name,
        start_offset_ms=start_offset_ms,
        duration_ms=_as_int(_nested(detail, event, "latency_ms") or 0),
        input=str(_nested(detail, event, "query") or reason)[:_MAX_TEXT],
        output=json.dumps(detail, ensure_ascii=False)[:_MAX_TEXT],
        tokens=0,
        status=status,
        error=reason if status == "error" and reason else None,
        seq=seq,
        parent_id=None,
    )
