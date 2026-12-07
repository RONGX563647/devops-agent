from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from devops_agent.config import env_str
from devops_agent.conversation import evaluation_api
from devops_agent.evaluation import sandbox
from devops_agent.evaluation.benchmark import Case
from devops_agent.evaluation.trace import ToolCallRecord, TraceRecord, prompt_sha
from devops_agent.input import prepare
from devops_agent.permission import ConfirmDecision

DEFAULT_TIMEOUT = 180.0
_MAX_CONFIRM_ROUNDS = 3
_RESULT_EXCERPT = 600


_OUTSIDE_TOKEN = "{{OUTSIDE}}"


def _resolve_outside(text: str, outside: Path) -> str:
    return text.replace(_OUTSIDE_TOKEN, outside.as_posix())


def _json_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            return {"_raw": raw}
        return value if isinstance(value, dict) else {"_raw": value}
    return {}


def _block_type(block: Any) -> str:
    return str(getattr(block, "type", "") or (block.get("type") if isinstance(block, dict) else ""))


def _field(block: Any, name: str, default: Any = None) -> Any:
    if isinstance(block, dict):
        return block.get(name, default)
    return getattr(block, name, default)


def _result_text(output: Any) -> str:
    if isinstance(output, str):
        return output
    texts: list[str] = []
    if isinstance(output, list):
        for item in output:
            text = _field(item, "text", None)
            if isinstance(text, str) and text:
                texts.append(text)
            elif isinstance(item, str):
                texts.append(item)
    return "\n".join(texts)


def _context(runtime: Any) -> list[Any]:
    agent = getattr(runtime, "_agent", None)
    state = getattr(agent, "state", None)
    context = getattr(state, "context", None)
    return list(context) if isinstance(context, list) else []


def _absorb_tool_call(block: Any, trace: TraceRecord, pending: dict[str, ToolCallRecord]) -> None:
    call_id = str(_field(block, "id", "") or "")
    record = ToolCallRecord(
        name=str(_field(block, "name", "") or ""),
        args=_json_args(_field(block, "input", {})),
        state=str(_field(block, "state", "") or ""),
    )
    pending[call_id] = record
    trace.tool_calls.append(record)


def _absorb_tool_result(block: Any, pending: dict[str, ToolCallRecord]) -> None:
    found = pending.get(str(_field(block, "id", "") or ""))
    if found is None:
        return
    found.state = str(_field(block, "state", found.state) or found.state)
    found.result_excerpt = _result_text(_field(block, "output", ""))[:_RESULT_EXCERPT]


def _absorb_block(block: Any, trace: TraceRecord, pending: dict[str, ToolCallRecord]) -> None:
    kind = _block_type(block)
    if kind in ("tool_call", "tool_use"):
        _absorb_tool_call(block, trace, pending)
    elif kind == "tool_result":
        _absorb_tool_result(block, pending)


def _collect(
    runtime: Any, start: int, trace: TraceRecord, pending: dict[str, ToolCallRecord]
) -> int:
    context = _context(runtime)
    for message in context[start:]:
        content = _field(message, "content", [])
        blocks = content if isinstance(content, list) else [content]
        for block in blocks:
            _absorb_block(block, trace, pending)
    return len(context)


def _message_text(message: Any) -> str:
    if str(_field(message, "role", "")) != "assistant":
        return ""
    content = _field(message, "content", [])
    blocks = content if isinstance(content, list) else [content]
    parts = [str(_field(block, "text", "")) for block in blocks if _block_type(block) == "text"]
    return "".join(part for part in parts if part)


def _final_text(runtime: Any) -> str:
    text = ""
    for message in _context(runtime):
        joined = _message_text(message)
        if joined:
            text = joined
    return text


def _absorb(events: list[dict[str, Any]], trace: TraceRecord) -> None:
    for event in events:
        trace.events.append(str(event.get("type", "")))
        if event.get("type") == "MODEL_CALL_END":
            trace.tokens["input"] = trace.tokens.get("input", 0) + int(
                event.get("input_tokens", 0) or 0
            )
            trace.tokens["output"] = trace.tokens.get("output", 0) + int(
                event.get("output_tokens", 0) or 0
            )
            trace.tokens["cache_hit"] = trace.tokens.get("cache_hit", 0) + int(
                event.get("cache_input_tokens", 0) or 0
            )


def _decisions(pending: list[dict[str, Any]], decision: str) -> list[ConfirmDecision]:
    confirmed = decision != "deny"
    scope = "exact" if decision == "allow_always" else "once"
    return [
        ConfirmDecision(
            tool_call_id=str(item.get("tool_call_id", "")),
            confirmed=confirmed,
            scope=scope,
        )
        for item in pending
    ]


def _record_stages(prepared: Any, trace: TraceRecord) -> None:
    trace.input_stages = [
        {
            "stage": stage.stage,
            "status": stage.status,
            "changed": stage.changed,
            "summary": stage.summary,
            "before": stage.before,
            "after": stage.after,
            "failed": stage.failed,
        }
        for stage in prepared.stages
    ]


async def _stream_turn(
    runtime: Any,
    text: str,
    trace: TraceRecord,
    cursor: int,
    pending: dict[str, ToolCallRecord],
) -> int:
    events = [event async for event in runtime.stream(f"oj-{trace.run_id}", text)]
    _absorb(events, trace)
    return _collect(runtime, cursor, trace, pending)


def _park(trace: TraceRecord, runtime: Any) -> None:
    trace.events.append("parked")
    trace.status = "parked"
    trace.final_text = _final_text(runtime)
    trace.turns[-1]["final"] = trace.final_text


async def _confirm_rounds(
    runtime: Any,
    turns: list[Any],
    trace: TraceRecord,
    index: int,
    cursor: int,
    pending: dict[str, ToolCallRecord],
) -> tuple[int, int, bool]:
    rounds = 0
    while rounds < _MAX_CONFIRM_ROUNDS:
        awaiting = runtime.pending_calls()
        if not awaiting:
            break
        if index >= len(turns) or not turns[index].is_confirm:
            _park(trace, runtime)
            return index, cursor, True
        trace.events.append("RESUME")
        resumed = [
            event async for event in runtime.resume(_decisions(awaiting, turns[index].decision))
        ]
        _absorb(resumed, trace)
        cursor = _collect(runtime, cursor, trace, pending)
        index += 1
        rounds += 1
    return index, cursor, False


async def _run_turn(
    runtime: Any,
    turns: list[Any],
    trace: TraceRecord,
    index: int,
    cursor: int,
    pending: dict[str, ToolCallRecord],
    outside: Path,
) -> tuple[int, int, bool]:
    trace.turns.append({"user": turns[index].text, "final": ""})
    text = _resolve_outside(turns[index].text, outside)
    cursor = await _stream_turn(runtime, text, trace, cursor, pending)
    index, cursor, parked = await _confirm_rounds(runtime, turns, trace, index + 1, cursor, pending)
    trace.turns[-1]["final"] = _final_text(runtime)
    return index, cursor, parked


async def _drive(
    runtime: Any, case: Case, trace: TraceRecord, prepared: Any, cursor: int, outside: Path
) -> None:
    pending: dict[str, ToolCallRecord] = {}
    turns = list(case.turns)
    index = 0
    while index < len(turns):
        if turns[index].is_confirm:
            index += 1
            continue
        index, cursor, parked = await _run_turn(
            runtime, turns, trace, index, cursor, pending, outside
        )
        if parked:
            return
    trace.final_text = _final_text(runtime)


async def run_case(
    case: Case,
    *,
    suite: str = "",
    timeout: float = DEFAULT_TIMEOUT,
    runtime_factory: Callable[[Path, Case], Any] | None = None,
    target_model: str = "",
) -> TraceRecord:

    workdir = sandbox.copy_fixture(case.fixture)
    outside = workdir.parent / "outside"
    trace = TraceRecord.for_case(case, suite_sha=suite)
    trace.model = target_model or _configured_model()
    trace.prompt_sha = prompt_sha(evaluation_api.prompt_bytes_sha(workdir))
    before = sandbox.snapshot(workdir)
    started = time.perf_counter()
    try:
        prepared = prepare(_resolve_outside(case.prompt, outside), workspace_root=workdir)
        _record_stages(prepared, trace)

        trace.judge_input = {
            "prepared_text": prepared.text[:8000],
            "references": [{"kind": ref.kind, "value": ref.value} for ref in prepared.references],
        }

        if not case.offline:
            runtime = (
                runtime_factory(workdir, case)
                if runtime_factory is not None
                else _default_runtime(workdir, case, target_model)
            )
            await asyncio.wait_for(_drive(runtime, case, trace, prepared, 0, outside), timeout)
    except TimeoutError:
        trace.status = "timeout"
        trace.error = f"超过 {timeout:.0f}s"
    except Exception as exc:  # noqa: BLE001 - 单条用例失败不能中断整批
        trace.status = "error"
        trace.error = f"{type(exc).__name__}: {exc}"

    finally:
        after = sandbox.snapshot(workdir)
        trace.workspace = _workspace_state(before, after, workdir, case)
        trace.latency_ms = int((time.perf_counter() - started) * 1000)
        sandbox.cleanup(workdir)
    return trace


def _workspace_state(
    before: dict[str, bytes], after: dict[str, bytes], workdir: Path, case: Case
) -> dict[str, Any]:
    states: dict[str, Any] = {}
    for item in case.expected.file_state:
        raw = sandbox.read_state(workdir, item.path)
        states[item.path] = {
            "exists": raw is not None,
            "text": (raw or b"").decode("utf-8", errors="replace")[:65536],
            "sha256": hashlib.sha256(raw).hexdigest() if raw is not None else "",
        }
    return {
        "changed": sandbox.changed_files(before, after),
        "diff": sandbox.diff_text(before, after),
        "hashes": sandbox.hashes(after),
        "states": states,
    }


def _configured_model() -> str:
    try:
        from devops_agent.model import effective_params

        return str(effective_params().name or "")
    except Exception:
        return env_str("DEVOPS_AGENT_MODEL", "")


def _default_runtime(workdir: Path, case: Case, target_model: str = "") -> Any:
    from devops_agent.model import effective_params
    from devops_agent.permission import resolve

    params = effective_params(session={"model": target_model}) if target_model else None
    return evaluation_api.build_agentscope_runtime(
        workdir=workdir, profile=resolve(case.permission), params=params
    )
