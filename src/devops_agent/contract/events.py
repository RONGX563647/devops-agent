from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

EVENT_SCHEMA_VERSION: Final = 1


EVENT_BASE_FIELDS: Final[tuple[str, ...]] = (
    "type",
    "created_at",
    "session_id",
    "reply_id",
)


EVENT_SCALAR_FIELDS: Final[tuple[str, ...]] = (
    "name",
    "role",
    "model_name",
    "tool_call_id",
    "tool_call_name",
    "block_id",
    "delta",
    "state",
    "hint",
    "source",
    "finished_reason",
    "input_tokens",
    "output_tokens",
    "cache_input_tokens",
    "cache_creation_input_tokens",
    "text",
    "behavior",
    "layer",
    "tool",
    "rule",
)


EVENT_MEMORY_FIELDS: Final[tuple[str, ...]] = (
    "layer",
    "state",
    "reason",
    "memory",
    "zones",
    "budget",
    "injected_chars",
    "dropped",
    "estimated",
    "snapshot_version",
    "chars",
    "query",
    "hits",
    "ids",
    "scores",
    "backend",
    "scope",
    "top_k",
    "tokens_before",
    "tokens_after",
    "version",
    "trigger",
    "latency_ms",
    "stored",
    "deduped",
    "consolidated",
    "dropped_tool_results",
    "dropped_turns",
    "deduped_reads",
    "reclaimed_chars",
    "summary_chars",
)


SPAN_EVENT_TYPES: Final[frozenset[str]] = frozenset(
    {
        "MODEL_CALL_START",
        "MODEL_CALL_END",
        "TOOL_CALL_START",
        "TOOL_CALL_END",
        "TOOL_RESULT_END",
        "REQUIRE_USER_CONFIRM",
        "EXCEED_MAX_ITERS",
        "MEMORY_RETRIEVE_END",
        "MEMORY_TRIM",
        "MEMORY_COMPRESS_END",
        "MEMORY_WRITE_END",
    }
)


EVENT_TYPES: Final[frozenset[str]] = frozenset(
    {
        "CONTEXT_ASSEMBLED",
        "CONTEXT_BUDGET",
        "CONTEXT_COMPRESSION_END",
        "CONTEXT_COMPRESSION_START",
        "EXCEED_MAX_ITERS",
        "EXTERNAL_EXECUTION_RESULT",
        "HINT_BLOCK",
        "INPUT_PARSE_END",
        "INPUT_PARSE_STAGE",
        "INPUT_PARSE_START",
        "MEMORY_COMPRESS_END",
        "MEMORY_RETRIEVE_END",
        "MEMORY_TRIM",
        "MEMORY_WRITE_END",
        "MODEL_CALL_END",
        "MODEL_CALL_START",
        "PERMISSION_DECISION",
        "REPLY_END",
        "REPLY_START",
        "REQUIRE_EXTERNAL_EXECUTION",
        "REQUIRE_USER_CONFIRM",
        "RUN_DONE",
        "RUN_ERROR",
        "RUN_META",
        "RUN_PARKED",
        "TEXT_BLOCK_DELTA",
        "THINKING_BLOCK_DELTA",
        "THINKING_BLOCK_END",
        "THINKING_BLOCK_START",
        "TOOL_CALL_DELTA",
        "TOOL_CALL_END",
        "TOOL_CALL_START",
        "TOOL_RESULT_DATA_DELTA",
        "TOOL_RESULT_END",
        "TOOL_RESULT_START",
        "TOOL_RESULT_TEXT_DELTA",
        "UNKNOWN",
        "USER_CONFIRM_RESULT",
        "USER_INTERRUPT",
    }
)


def contract_error(event: Mapping[str, Any]) -> str | None:
    event_type = event.get("type")
    if not isinstance(event_type, str) or not event_type:
        return "type 必须是非空字符串"
    for key in EVENT_BASE_FIELDS:
        if key == "type":
            continue
        value = event.get(key, "")
        if not isinstance(value, str):
            return f"{key} 必须是字符串"
    return None


def unknown_event_types(events: list[Mapping[str, Any]]) -> list[str]:
    seen = {str(item.get("type", "")) for item in events}
    seen.discard("")
    return sorted(seen - EVENT_TYPES)


__all__ = [
    "EVENT_BASE_FIELDS",
    "EVENT_MEMORY_FIELDS",
    "EVENT_SCALAR_FIELDS",
    "EVENT_SCHEMA_VERSION",
    "EVENT_TYPES",
    "SPAN_EVENT_TYPES",
    "contract_error",
    "unknown_event_types",
]
