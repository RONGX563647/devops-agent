from __future__ import annotations

from typing import Any

MEMORY_RETRIEVE_START = "MEMORY_RETRIEVE_START"
MEMORY_RETRIEVE_END = "MEMORY_RETRIEVE_END"
MEMORY_TRIM = "MEMORY_TRIM"
MEMORY_COMPRESS_START = "MEMORY_COMPRESS_START"
MEMORY_COMPRESS_END = "MEMORY_COMPRESS_END"
MEMORY_WRITE_START = "MEMORY_WRITE_START"
MEMORY_WRITE_END = "MEMORY_WRITE_END"
CONTEXT_ASSEMBLED = "CONTEXT_ASSEMBLED"


CONTEXT_ESTIMATE_DELTA = "CONTEXT_ESTIMATE_DELTA"


REASON_NO_MEMORY = "no_memory"


REASON_BUDGET_EXHAUSTED = "budget_exhausted"


REASON_ALREADY_IN_CONTEXT = "already_in_context"
REASON_EPISODIC_UNAVAILABLE = "episodic_unavailable"
REASON_LONG_TERM_UNAVAILABLE = "long_term_unavailable"
REASON_WRITE_FAILED = "write_failed"
REASON_TURN_WRITE_FAILED = "turn_write_failed"

REASON_REPLY_INCOMPLETE = "reply_incomplete"
REASON_REQUEST_TRIM = "request_trim"

REASON_SUMMARY_DEGRADED = "summary_degraded"
REASON_SUMMARIZE_MODEL_UNAVAILABLE = "summarize_model_unavailable"


SPAN_MEMORY_EVENTS = frozenset(
    {MEMORY_RETRIEVE_END, MEMORY_TRIM, MEMORY_COMPRESS_END, MEMORY_WRITE_END}
)

MEMORY_EVENT_TYPES = frozenset(
    {
        MEMORY_RETRIEVE_START,
        MEMORY_RETRIEVE_END,
        MEMORY_TRIM,
        MEMORY_COMPRESS_START,
        MEMORY_COMPRESS_END,
        MEMORY_WRITE_START,
        MEMORY_WRITE_END,
        CONTEXT_ASSEMBLED,
        CONTEXT_ESTIMATE_DELTA,
    }
)


def frame(
    kind: str,
    *,
    layer: str = "",
    state: str = "ok",
    reason: str = "",
    **fields: Any,
) -> dict[str, Any]:
    payload = {"type": kind, "layer": layer, "state": state, "reason": reason, "memory": fields}
    return payload
