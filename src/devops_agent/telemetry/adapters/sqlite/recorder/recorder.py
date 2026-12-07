from __future__ import annotations

import json
import time
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devops_agent.records import InputStageRecord, RunRecord, SpanRecord
from devops_agent.storage import repository as repo
from devops_agent.telemetry.adapters.sqlite.recorder.audit import WebAccessLog
from devops_agent.telemetry.adapters.sqlite.recorder.input_stage import input_stage_record
from devops_agent.telemetry.adapters.sqlite.recorder.sink import SpanSink
from devops_agent.telemetry.adapters.sqlite.recorder.timing import (
    _iso_to_epoch_ms,
    _work_ms,
    utc_now,
)
from devops_agent.telemetry.adapters.sqlite.recorder.usage import _as_int, _token_delta

MAX_SPAN_TEXT = 8_000

MEMORY_SPAN_NAMES = {
    "MEMORY_RETRIEVE_END": "memory.retrieve",
    "MEMORY_TRIM": "memory.trim",
    "MEMORY_COMPRESS_END": "memory.compress",
    "MEMORY_WRITE_END": "memory.write",
    "CONTEXT_ASSEMBLED": "memory.assemble",
}


class RunRecorder(SpanSink):
    def __init__(
        self,
        db_path: Path | None = None,
        *,
        domain: str = "debug",
        model: str = "",
        request_id: str = "",
        permission: str = "",
        model_params: dict[str, object] | None = None,
        workspace_id: str = "",
    ) -> None:
        self._db_path = db_path or repo.default_db_path()
        self._domain = domain
        self._model = model
        self._request_id = request_id
        self._permission = permission

        self._workspace_id = workspace_id

        self._model_params = json.dumps(model_params or {}, ensure_ascii=False, sort_keys=True)
        self._run_id: int | None = None
        self._started_at = ""
        self._started_monotonic_ms = 0

        self._t0 = time.perf_counter_ns()
        self._offset_base_ms = 0

        self._seq = 0
        self._last_model_span_id: int | None = None
        self._input_tokens = 0
        self._output_tokens = 0

        self._cache_input_tokens = 0
        self._cache_creation_input_tokens = 0
        self._final_text = ""
        self._finished_reason = ""

        self._run_error = ""
        self._finished = False
        self._pending: dict[str, dict[str, object]] = {}

        self._model_pending: dict[str, deque[dict[str, object]]] = {}

        self._last_tool_key = ""

        self._input_stages: list[InputStageRecord] = []

        self._web_access = WebAccessLog()

    def start(self, session_id: str, user_input: str) -> int:
        if self._run_id is not None:
            return self._run_id
        self._started_at = utc_now()
        self._started_monotonic_ms = _iso_to_epoch_ms(self._started_at)
        self._t0 = time.perf_counter_ns()
        self._offset_base_ms = 0
        run = RunRecord(
            id=None,
            session_id=session_id,
            domain=self._domain,
            status="running",
            input=user_input,
            output="",
            started_at=self._started_at,
            ended_at=None,
            duration_ms=None,
            model=self._model,
            total_tokens=0,
            health_score=None,
            request_id=self._request_id,
            permission=self._permission,
            model_params=self._model_params,
            workspace_id=self._workspace_id,
        )
        with repo.connect(self._db_path) as conn:
            repo.init_db(conn)
            self._run_id = repo.create_run(conn, run)
        return self._run_id

    def attach(self, run_id: int, session_id: str) -> int:
        with repo.connect(self._db_path) as conn:
            repo.init_db(conn)
            record = repo.get_run(conn, run_id)
            spans = repo.list_spans(conn, run_id)
        if record is None or record.session_id != session_id:
            raise LookupError(f"run {run_id} 不存在或不属于会话 {session_id}")
        self._run_id = run_id
        self._started_at = record.started_at
        self._started_monotonic_ms = _iso_to_epoch_ms(record.started_at)

        self._offset_base_ms = max(
            0,
            int(datetime.now(UTC).timestamp() * 1000) - self._started_monotonic_ms,
        )
        self._t0 = time.perf_counter_ns()
        self._seq = max((span.seq for span in spans), default=0)
        model_ids = [span.id for span in spans if span.type == "model" and span.id is not None]
        self._last_model_span_id = max(model_ids, default=None)
        self._final_text = record.output
        self._input_tokens = record.input_tokens
        self._output_tokens = record.output_tokens
        self._cache_input_tokens = record.cache_input_tokens
        self._cache_creation_input_tokens = record.cache_creation_input_tokens
        self._permission = record.permission or self._permission
        self._finished = False
        return run_id

    _HANDLERS = {
        "MODEL_CALL_START": "_on_model_start",
        "MODEL_CALL_END": "_on_model_end",
        "TOOL_CALL_START": "_on_tool_start",
        "TOOL_CALL_DELTA": "_on_tool_args_delta",
        "TOOL_CALL_END": "_on_tool_end",
        "TOOL_RESULT_TEXT_DELTA": "_on_tool_result_delta",
        "TOOL_RESULT_END": "_on_tool_end",
        "TEXT_BLOCK_DELTA": "_on_text_delta",
        "THINKING_BLOCK_DELTA": "_on_thinking_delta",
        "EXCEED_MAX_ITERS": "_on_exceed_iters",
        "REPLY_END": "_on_reply_end",
        "INPUT_PARSE_STAGE": "_on_input_stage",
        **{name: "_on_memory" for name in MEMORY_SPAN_NAMES},
    }

    def consume(self, event: dict[str, object]) -> None:
        if self._run_id is None:
            return
        etype = str(event.get("type", ""))
        handler_name = self._HANDLERS.get(etype)
        if handler_name is None:
            return
        getattr(self, handler_name)(event)

    def _on_model_start(self, event: dict[str, object]) -> None:
        raw_at = str(event.get("created_at", "") or "")
        reply = str(event.get("reply_id", ""))
        self._model_pending.setdefault(reply, deque()).append(
            {
                "type": "model",
                "name": str(event.get("model_name", "model")),
                "start": raw_at,
                "has_time": bool(raw_at),
                "t0": time.perf_counter_ns(),
            }
        )

    def _on_model_end(self, event: dict[str, object]) -> None:
        in_tok, out_tok, cache_read, cache_write = _token_delta(event)
        self._input_tokens += in_tok
        self._output_tokens += out_tok
        self._cache_input_tokens += cache_read
        self._cache_creation_input_tokens += cache_write
        reply = str(event.get("reply_id", ""))
        pending = self._pop_model(reply)
        if pending is None:
            return
        self._write_span(
            pending,
            str(event.get("created_at", "") or ""),
            time.perf_counter_ns(),
            in_tok + out_tok,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cache_input_tokens=cache_read,
            cache_creation_input_tokens=cache_write,
        )

    def _on_tool_start(self, event: dict[str, object]) -> None:
        key = str(event.get("tool_call_id", ""))
        raw_at = str(event.get("created_at", "") or "")
        self._last_tool_key = key
        self._pending[key] = {
            "type": "tool",
            "name": str(event.get("tool_call_name", "tool")),
            "start": raw_at,
            "has_time": bool(raw_at),
            "t0": time.perf_counter_ns(),
            "input": "",
            "output": "",
        }

    def _on_tool_args_delta(self, event: dict[str, object]) -> None:
        self._append_tool_text(event, "input")

    def _on_tool_result_delta(self, event: dict[str, object]) -> None:
        self._append_tool_text(event, "output")

    def _append_tool_text(self, event: dict[str, object], field: str) -> None:
        key = str(event.get("tool_call_id", "")) or self._last_tool_key
        pending = self._pending.get(key)
        if pending is None or pending.get("type") != "tool":
            return
        merged = str(pending.get(field, "")) + str(event.get("delta", ""))
        pending[field] = merged[-MAX_SPAN_TEXT:]

    def _on_tool_end(self, event: dict[str, object]) -> None:
        state = event.get("state")
        ok = str(event.get("type")) == "TOOL_CALL_END" or str(state).lower() in (
            "ok",
            "success",
            "succeeded",
        )
        self._close_span(
            str(event.get("tool_call_id", "")),
            str(event.get("created_at", "") or ""),
            time.perf_counter_ns(),
            0,
            status="ok" if ok else "error",
            error=None if ok else str(event.get("error") or "") or None,
        )

    def _on_text_delta(self, event: dict[str, object]) -> None:
        self._mark_first_token(event)
        self._final_text += str(event.get("delta", ""))

    def _on_thinking_delta(self, event: dict[str, object]) -> None:
        self._mark_first_token(event)

    def _on_exceed_iters(self, event: dict[str, object]) -> None:
        self._finished_reason = "exceed_max_iters"
        pending = self._pop_model(str(event.get("reply_id", "")))
        if pending is None:
            return
        self._write_span(
            pending,
            str(event.get("created_at", "") or ""),
            time.perf_counter_ns(),
            0,
            name="exceed_max_iters",
        )

    def _on_reply_end(self, event: dict[str, object]) -> None:
        self._finished_reason = str(event.get("finished_reason", "")) or "completed"

        if not self._run_error:
            self._run_error = str(event.get("error") or "")

    def _on_input_stage(self, event: dict[str, object]) -> None:
        self._input_stages.append(
            input_stage_record(event, run_id=self._run_id or 0, seq=len(self._input_stages))
        )

    def _on_memory(self, event: dict[str, object]) -> None:
        if self._run_id is None:
            return
        span = memory_span(
            event,
            run_id=self._run_id,
            seq=self._seq + 1,
            start_offset_ms=self._rel_ms(time.perf_counter_ns()),
        )
        if span is None:
            return
        self._seq += 1
        with repo.connect(self._db_path) as conn:
            repo.add_span(conn, span)

    def _finish_terminal_fields(self, status: str | None, error: str | None) -> tuple[str, str]:
        final_status = status
        if final_status is None:
            final_status = (
                "failed" if self._finished_reason in ("error", "exceed_max_iters") else "success"
            )
        reason = (
            error
            or self._run_error
            or (
                ""
                if final_status == "success"
                else f"本轮以 {self._finished_reason or 'error'} 结束，事件未携带异常详情"
            )
        )
        return final_status, reason

    def _finish_usage_fields(self) -> tuple[int, int, int, int, int]:
        return (
            self._input_tokens + self._output_tokens,
            self._input_tokens,
            self._output_tokens,
            self._cache_input_tokens,
            self._cache_creation_input_tokens,
        )

    def finish(self, status: str | None = None, error: str | None = None) -> int:

        if self._run_id is None:
            return -1
        if self._finished:
            return self._run_id

        ended_at = utc_now()
        duration = int(datetime.now(UTC).timestamp() * 1000) - self._started_monotonic_ms
        final_status, reason = self._finish_terminal_fields(status, error)
        total_tokens, in_tokens, out_tokens, cache_in, cache_write = self._finish_usage_fields()
        with repo.connect(self._db_path) as conn:
            spans = repo.list_spans(conn, self._run_id)
            wall_ms = max(0, duration)
            work_ms = _work_ms(spans, wall_ms)

            repo.add_input_stages(conn, self._run_id, self._input_stages)
            repo.finish_run(
                conn,
                self._run_id,
                status=final_status,
                output=self._final_text,
                ended_at=ended_at,
                duration_ms=max(0, duration),
                total_tokens=total_tokens,
                health_score=None,
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                cache_input_tokens=cache_in,
                cache_creation_input_tokens=cache_write,
                work_ms=work_ms,
                wall_ms=wall_ms,
                error=reason,
            )

        self._web_access.flush(self._db_path, self._run_id)

        self._input_stages = []
        self._finished = True
        return self._run_id

    def note_web_access(self, **fields: object) -> None:
        self._web_access.note(**fields)

    @property
    def run_id(self) -> int | None:
        return self._run_id

    def park(self, pending_json: str, expires_at: str) -> bool:
        if self._run_id is None:
            return False
        with repo.connect(self._db_path) as conn:
            return repo.park_run(
                conn, self._run_id, pending_json=pending_json, expires_at=expires_at
            )

    @property
    def final_text(self) -> str:
        return self._final_text

    @property
    def token_usage(self) -> tuple[int, int]:
        return self._input_tokens, self._output_tokens

    @property
    def cache_usage(self) -> tuple[int, int]:
        return self._cache_input_tokens, self._cache_creation_input_tokens


_MEMORY_MAX_TEXT = 20_000


def _memory_detail(event: dict[str, object]) -> dict[str, Any]:
    raw = event.get("memory")
    detail: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
    detail["state"] = str(event.get("state", "ok") or "ok")
    reason = str(event.get("reason", "") or "")
    if reason:
        detail["reason"] = reason
    return detail


def _memory_nested(detail: dict[str, Any], event: dict[str, object], key: str) -> Any:
    value = detail.get(key)
    return value if value not in (None, "") else event.get(key)


def memory_span(
    event: dict[str, object], *, run_id: int, seq: int, start_offset_ms: int
) -> SpanRecord | None:
    name = MEMORY_SPAN_NAMES.get(str(event.get("type", "")))
    if name is None:
        return None
    detail = _memory_detail(event)
    status = "error" if detail["state"] == "error" else "ok"
    reason = str(detail.get("reason", ""))
    return SpanRecord(
        id=None,
        run_id=run_id,
        type="memory",
        name=name,
        start_offset_ms=start_offset_ms,
        duration_ms=_as_int(_memory_nested(detail, event, "latency_ms") or 0),
        input=str(_memory_nested(detail, event, "query") or reason)[:_MEMORY_MAX_TEXT],
        output=json.dumps(detail, ensure_ascii=False)[:_MEMORY_MAX_TEXT],
        tokens=0,
        status=status,
        error=reason if status == "error" and reason else None,
        seq=seq,
        parent_id=None,
    )
