from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


SSE_MEDIA_TYPE: Final = "text/event-stream"

REQUEST_ID_HEADER: Final = "X-Request-ID"


SSE_HEADERS: Final[Mapping[str, str]] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

PING_FRAME: Final = ": ping\n\n"


EVENT_DONE: Final = "done"
EVENT_PARKED: Final = "parked"


FRAME_RUN_DONE: Final = "RUN_DONE"
FRAME_RUN_PARKED: Final = "RUN_PARKED"
FRAME_RUN_ERROR: Final = "RUN_ERROR"

FRAME_RUN_META: Final = "RUN_META"


PENDING_TOOL_CALLS: Final = "tool_calls"
PENDING_EXPIRES_AT: Final = "expires_at"


PENDING_STATUS: Final = "parked"


def sse_frame(payload: Mapping[str, Any]) -> str:
    return f"data: {json.dumps(dict(payload), ensure_ascii=False)}\n\n"


def named_frame(name: str, payload: Mapping[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(dict(payload), ensure_ascii=False)}\n\n"


@dataclass(frozen=True, slots=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


def done_frame(*, run_id: int | None, text: str, usage: TokenUsage) -> str:
    return named_frame(
        EVENT_DONE,
        {
            "type": FRAME_RUN_DONE,
            "run_id": run_id,
            "status": RunStatus.SUCCESS.value,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_input_tokens": usage.cache_input_tokens,
            "cache_creation_input_tokens": usage.cache_creation_input_tokens,
            "text": text,
        },
    )


def parked_frame(
    *,
    run_id: int | None,
    session_id: str,
    expires_at: str,
    tool_calls: Sequence[Mapping[str, Any]],
) -> str:
    return named_frame(
        EVENT_PARKED,
        {
            "type": FRAME_RUN_PARKED,
            "run_id": run_id,
            "session_id": session_id,
            "expires_at": expires_at,
            "tool_calls": [dict(item) for item in tool_calls],
        },
    )


def error_frame(message: str) -> str:
    return sse_frame({"type": FRAME_RUN_ERROR, "error": message})


@dataclass(frozen=True, slots=True)
class PendingPayload:
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    expires_at: str = ""

    def to_json(self) -> str:
        return json.dumps(
            {PENDING_TOOL_CALLS: self.tool_calls, PENDING_EXPIRES_AT: self.expires_at},
            ensure_ascii=False,
        )

    @classmethod
    def from_json(cls, raw: str | None) -> PendingPayload:
        try:
            data = json.loads(raw) if raw else {}
        except (ValueError, TypeError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        calls = data.get(PENDING_TOOL_CALLS)
        return cls(
            tool_calls=[dict(item) for item in calls] if isinstance(calls, list) else [],
            expires_at=str(data.get(PENDING_EXPIRES_AT) or ""),
        )
