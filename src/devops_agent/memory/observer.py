from __future__ import annotations

import hashlib
import inspect
import json
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from typing import Any, cast

from agentscope.agent import Agent
from agentscope.message import Msg
from agentscope.middleware import MiddlewareBase

from devops_agent.memory import calibration, events, health
from devops_agent.memory.runtime import MemoryRuntime, estimate_prefix_tokens
from devops_agent.memory.short_term import STAGE_REASON, trim_messages
from devops_agent.memory.summarize import normalize
from devops_agent.memory.tokens import count_messages, estimate_tokens, message_prose, message_text
from devops_agent.memory.tokens import default as tokenizer
from devops_agent.memory.turns import attach_note, is_user_turn


def _text_of(msg: Any) -> str:
    return message_text(msg)


def _prompt_tokens(usage: Any) -> int:
    if usage is None:
        return 0
    total = 0
    for name in ("input_tokens", "cache_input_tokens", "cache_creation_input_tokens"):
        total += int(getattr(usage, name, 0) or 0)
    return total


def _last_user_text(messages: list[Msg]) -> str:
    for msg in reversed(messages):
        if is_user_turn(msg):
            return _text_of(msg)
    return ""


def _last_assistant_text(agent: Agent) -> str:
    for msg in reversed(getattr(agent.state, "context", []) or []):
        if getattr(msg, "role", "") == "assistant":
            return message_prose(msg)
    return ""


def _input_text(inputs: Any) -> str:
    if inputs is None:
        return ""
    if isinstance(inputs, list):
        return _text_of(inputs[-1]) if inputs else ""
    return _text_of(inputs)


_ECHO_MIN_CHARS = 24


def _context_blob(messages: list[Any]) -> str:
    return normalize("\n".join(_text_of(msg) for msg in messages))


def _already_said(text: str, blob: str) -> bool:
    segments = [normalize(line) for line in text.splitlines()]
    meaningful = [seg for seg in segments if len(seg) >= _ECHO_MIN_CHARS]
    if not meaningful:
        return False
    return all(seg in blob for seg in meaningful)


def _drop_echoes(hits: list[Any], blob: str) -> list[Any]:
    body_blob = normalize(blob)
    if not body_blob:
        return hits
    return [hit for hit in hits if not _already_said(str(getattr(hit, "text", "")), body_blob)]


def _retrieve_outcome(
    *,
    note: str,
    has_card: bool,
    kept: int,
    requested: int,
    degraded: tuple[str, ...],
    degraded_reason: str,
) -> tuple[str, str]:
    if degraded:
        return "error", degraded_reason
    if note:
        return "hit", ""
    if requested and not kept:
        return "miss", events.REASON_ALREADY_IN_CONTEXT
    if has_card or kept:
        return "skipped", events.REASON_BUDGET_EXHAUSTED
    return "miss", events.REASON_NO_MEMORY


def _turn_key(reply: str, messages: list[Msg]) -> str:
    if reply:
        return reply
    head = _text_of(messages[0]) if messages else ""
    return "h:" + hashlib.sha256(head.encode("utf-8")).hexdigest()[:12]


def _tool_name(tool: dict[str, Any]) -> str:
    return str(tool.get("name", tool.get("function", {}).get("name", "")))


def _canonical_tools(tools: list[dict[str, Any]]) -> str:
    ordered = sorted(tools, key=_tool_name)
    return json.dumps(ordered, ensure_ascii=False, sort_keys=True, default=str)


def prefix_fingerprint(system_text: str, tools: list[dict[str, Any]]) -> str:
    names = sorted(_tool_name(tool) for tool in tools)
    body = system_text + "|" + ",".join(names) + "|" + _canonical_tools(tools)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def _message_key(msg: Msg) -> str:
    return json.dumps(msg.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, default=str)


def _first_diff(previous: list[str] | None, current: list[str]) -> int:
    if previous is None:
        return -1
    for index, (left, right) in enumerate(zip(previous, current, strict=False)):
        if left != right:
            return index
    return len(previous) if len(previous) != len(current) else -1


class MemoryMiddleware(MiddlewareBase):
    def __init__(self, runtime: MemoryRuntime) -> None:
        self._runtime = runtime
        self._policy = runtime.policy

        self._note_cache: dict[str, str] = {}
        self._assembled_turn = ""

        self._audited_turn = ""

        self._last_fingerprint = ""
        self._last_history: list[str] | None = None

    async def on_model_call(
        self,
        agent: Agent,
        input_kwargs: dict[str, Any],
        next_handler: Callable[..., Awaitable[Any]],
    ) -> Any:
        messages = list(input_kwargs.get("messages") or [])
        tools = list(input_kwargs.get("tools") or [])
        system_text = _text_of(messages[0]) if messages else ""
        prefix = estimate_prefix_tokens(system_text, tools)
        budget = self._runtime.budget(agent, prefix)
        trimmed, report = trim_messages(messages, self._policy.short_term, budget.history_limit)
        self._emit_trim(report)
        cache = self._observe_cache(system_text, tools, trimmed, report, prefix)
        turn = _turn_key(str(getattr(agent.state, "reply_id", "") or ""), trimmed)
        note = await self._note_for(agent, trimmed, turn, budget)
        if note:
            trimmed = attach_note(trimmed, note, kind="memory")
        self._emit_assembled_once(
            agent, turn, self._payload(messages, trimmed, tools, note, report, budget, cache)
        )
        result = await next_handler(messages=trimmed)
        return self._audit_once(result, trimmed, tools, turn, prefix)

    def _observe_cache(
        self,
        system_text: str,
        tools: list[dict[str, Any]],
        history: list[Msg],
        report: Any,
        prefix: int,
    ) -> dict[str, Any]:
        fingerprint = prefix_fingerprint(system_text, tools)
        keys = [_message_key(msg) for msg in history]
        changed_at = _first_diff(self._last_history, keys)
        reused = bool(self._last_fingerprint) and fingerprint == self._last_fingerprint
        self._last_history = keys
        self._last_fingerprint = fingerprint
        reusable = history if changed_at < 0 else history[:changed_at]
        return {
            "prefix_fingerprint": fingerprint,
            "prefix_reused": reused,
            "history_changed_at": changed_at,
            "history_changed_by": STAGE_REASON.get(report.stage, "none"),
            "cached_prefix_tokens": prefix + count_messages(reusable),
            "estimated": True,
        }

    def _emit_trim(self, report: Any) -> None:
        if not report.changed:
            return
        self._runtime.sink.emit(
            events.frame(
                events.MEMORY_TRIM,
                layer="short",
                reason=events.REASON_REQUEST_TRIM,
                **cast(dict[str, Any], report.as_dict()),
            )
        )

    async def _note_for(self, agent: Agent, messages: list[Msg], turn: str, budget: Any) -> str:
        if turn in self._note_cache:
            return self._note_cache[turn]
        note, _meta = await self._assemble(agent, messages, turn, budget)
        self._note_cache[turn] = note
        return note

    def _emit_assembled_once(self, agent: Agent, turn: str, payload: dict[str, Any]) -> None:
        if self._assembled_turn == turn:
            return
        self._assembled_turn = turn
        if not self._policy.context.enabled or not self._policy.context.assemble_event:
            return
        self._runtime.sink.emit(events.frame(events.CONTEXT_ASSEMBLED, **payload))

    def _audit_once(
        self,
        result: Any,
        messages: list[Msg],
        tools: list[dict[str, Any]],
        turn: str,
        prefix: int,
    ) -> Any:
        if not self._policy.context.estimate_audit:
            return result
        if inspect.isasyncgen(result):
            return self._audited_stream(result, messages, tools, turn, prefix)
        self._emit_estimate_delta(result, messages, turn, prefix)
        return result

    async def _audited_stream(
        self,
        stream: AsyncIterator[Any],
        messages: list[Msg],
        tools: list[dict[str, Any]],
        turn: str,
        prefix: int,
    ) -> AsyncIterator[Any]:
        last: Any = None
        async for chunk in stream:
            last = chunk
            yield chunk
        self._emit_estimate_delta(last, messages, turn, prefix)

    def _emit_estimate_delta(
        self, response: Any, messages: list[Msg], turn: str, prefix: int
    ) -> None:
        if self._audited_turn == turn:
            return
        actual = _prompt_tokens(getattr(response, "usage", None))
        if actual <= 0:
            return
        estimated = prefix + count_messages(messages, apply_drift=False)
        if estimated <= 0:
            return
        self._audited_turn = turn
        state, alpha = calibration.observe(estimated, actual)
        self._runtime.sink.emit(
            events.frame(
                events.CONTEXT_ESTIMATE_DELTA,
                estimated=estimated,
                actual=actual,
                ratio=round(actual / estimated, 3),
                state=state,
                alpha=round(alpha, 4),
                family=tokenizer().family,
            )
        )

    async def _assemble(
        self, agent: Agent, messages: list[Msg], turn: str, budget: Any
    ) -> tuple[str, dict[str, Any]]:
        query = _last_user_text(messages)
        self._runtime.sink.emit(
            events.frame(
                events.MEMORY_RETRIEVE_START,
                layer="long",
                scope=self._policy.long_term.scope,
                backend=self._runtime.backend_name,
            )
        )
        result = await self._runtime.recall(query)
        card = result.card

        hits = _drop_echoes(result.hits, _context_blob(messages))
        dropped = len(result.hits) - len(hits)
        marker = self._runtime.marker(card, hits, turn)
        note = self._runtime.note(card, hits, note_max_chars=self._runtime.note_limit(budget))
        state, reason = _retrieve_outcome(
            note=note,
            has_card=card is not None,
            kept=len(hits),
            requested=len(result.hits),
            degraded=result.degraded,
            degraded_reason=result.reason,
        )
        meta = {
            "episodic_version": marker["episodic_version"],
            "hits": len(hits),
            "ids": [hit.id for hit in hits],
            "scores": [round(hit.score, 3) for hit in hits],
            "kinds": [hit.kind for hit in hits],
            "echo_dropped": dropped,
            "injected_chars": len(note),
            "query": query[: self._policy.trace.query_preview_chars],
            "degraded": list(result.degraded),
            "errors": dict(result.errors),
            "retrieval": self._policy.long_term.retrieval,
        }
        self._runtime.sink.emit(
            events.frame(
                events.MEMORY_RETRIEVE_END,
                layer="long",
                state=state,
                reason=reason,
                **meta,
            )
        )
        return note, meta

    @staticmethod
    def _payload(
        original: list[Msg],
        messages: list[Msg],
        tools: list[dict[str, Any]],
        note: str,
        report: Any,
        budget: Any,
        cache: dict[str, Any],
    ) -> dict[str, Any]:
        system_tokens = estimate_tokens(_text_of(original[0])) if original else 0
        return {
            "zones": {
                "prefix": {
                    "system_tokens": system_tokens,
                    "tools_tokens": estimate_tokens(json.dumps(tools, ensure_ascii=False)),
                },
                "history": {
                    "messages": len(messages),
                    "chars": sum(len(_text_of(msg)) for msg in messages),
                    "tokens": report.tokens_after,
                },
                "tail": {"memory_note_chars": len(note), "injected": bool(note)},
                "output_reserve": budget.output_reserve,
            },
            "budget": budget.as_dict(),
            "injected_chars": len(note),
            "dropped": report.as_dict(),
            "cache": cache,
            "estimated": True,
        }

    async def on_reply(
        self,
        agent: Agent,
        input_kwargs: dict[str, Any],
        next_handler: Callable[..., AsyncGenerator[Any, None]],
    ) -> AsyncGenerator[Any, None]:
        completed = False
        try:
            async for event in next_handler():
                yield event
            completed = True
        finally:
            self._note_cache.clear()
            self._assembled_turn = ""
            self._audited_turn = ""
            if not completed:
                self._runtime.sink.emit(
                    events.frame(
                        events.MEMORY_WRITE_END,
                        layer="turn",
                        state="skipped",
                        reason=events.REASON_REPLY_INCOMPLETE,
                    )
                )
            else:
                try:
                    await self._runtime.write_turn(
                        _input_text(input_kwargs.get("inputs")), _last_assistant_text(agent)
                    )
                except Exception as exc:  # noqa: BLE001 - 写入失败只影响记忆
                    health.note_failure("turn", events.REASON_TURN_WRITE_FAILED)
                    self._runtime.sink.emit(
                        events.frame(
                            events.MEMORY_WRITE_END,
                            layer="turn",
                            state="error",
                            reason=events.REASON_TURN_WRITE_FAILED,
                            exc_type=type(exc).__name__,
                            exc_msg=str(exc)[:200],
                        )
                    )
