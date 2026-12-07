from __future__ import annotations

import time
from collections import deque
from pathlib import Path

from devops_agent.records import SpanRecord
from devops_agent.storage import repository as repo
from devops_agent.telemetry.adapters.sqlite.recorder.timing import (
    _elapsed_ms,
    _pending_t0,
    span_duration,
)

MAX_ERROR_TEXT = 300


def failure_text(output: str) -> str | None:
    for line in output.splitlines():
        text = line.strip()
        if text:
            return text[:MAX_ERROR_TEXT]
    return None


class SpanSink:
    _db_path: Path
    _run_id: int | None = None
    _started_at: str = ""
    _offset_base_ms: int = 0
    _t0: int = 0
    _seq: int = 0
    _last_model_span_id: int | None = None
    _pending: dict[str, dict[str, object]]
    _model_pending: dict[str, deque[dict[str, object]]]

    def _rel_ms(self, t_ns: int) -> int:
        return self._offset_base_ms + max(0, (t_ns - self._t0) // 1_000_000)

    def _span_offset(self, pending: dict[str, object]) -> int:
        start_at = str(pending.get("start", "") or "")
        if pending.get("has_time") and start_at:
            return _elapsed_ms(self._started_at, start_at)
        return self._rel_ms(_pending_t0(pending))

    def _event_rel_ms(self, event: dict[str, object]) -> int:
        raw_at = str(event.get("created_at", "") or "")
        if raw_at:
            return _elapsed_ms(self._started_at, raw_at)
        return self._rel_ms(time.perf_counter_ns())

    def _open_model(self, reply: str) -> dict[str, object] | None:
        queue = self._model_pending.get(reply)
        return queue[0] if queue else None

    def _mark_first_token(self, event: dict[str, object]) -> None:
        pending = self._open_model(str(event.get("reply_id", "")))
        if pending is None or pending.get("ttft_ms") is not None:
            return
        start = self._span_offset(pending)
        pending["ttft_ms"] = max(0, self._event_rel_ms(event) - start)

    def _pop_model(self, reply: str) -> dict[str, object] | None:
        queue = self._model_pending.get(reply)
        if not queue:
            return None
        pending = queue.popleft()
        if not queue:
            self._model_pending.pop(reply, None)
        return pending

    def _close_span(
        self,
        key: str,
        end_at: str,
        end_ns: int,
        tokens: int,
        *,
        name: str | None = None,
        status: str = "ok",
        error: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_input_tokens: int = 0,
        cache_creation_input_tokens: int = 0,
    ) -> None:
        pending = self._pending.pop(key, None)
        if pending is None:
            return
        self._write_span(
            pending,
            end_at,
            end_ns,
            tokens,
            name=name,
            status=status,
            error=error,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_input_tokens=cache_input_tokens,
            cache_creation_input_tokens=cache_creation_input_tokens,
        )

    def _write_span(
        self,
        pending: dict[str, object],
        end_at: str,
        end_ns: int,
        tokens: int,
        *,
        name: str | None = None,
        status: str = "ok",
        error: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_input_tokens: int = 0,
        cache_creation_input_tokens: int = 0,
    ) -> None:

        if self._run_id is None:
            return

        start_at = str(pending.get("start", ""))
        is_tool = str(pending.get("type", "model")) == "tool"

        self._seq += 1
        span = SpanRecord(
            id=None,
            run_id=self._run_id,
            type=str(pending.get("type", "model")),
            name=name or str(pending.get("name", "step")),
            start_offset_ms=self._span_offset(pending),
            duration_ms=span_duration(pending, start_at, end_at, end_ns),
            input=str(pending.get("input", "")),
            output=str(pending.get("output", "")),
            tokens=tokens,
            status=status,
            error=error
            or (failure_text(str(pending.get("output", ""))) if status == "error" else None),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_input_tokens=cache_input_tokens,
            cache_creation_input_tokens=cache_creation_input_tokens,
            seq=self._seq,
            parent_id=self._last_model_span_id if is_tool else None,
            ttft_ms=int(str(pending.get("ttft_ms") or 0)),
        )
        with repo.connect(self._db_path) as conn:
            span_id = repo.add_span(conn, span)

        if not is_tool:
            self._last_model_span_id = span_id
