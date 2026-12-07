from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal

from devops_agent.config import GatewayStreamPolicy
from devops_agent.contract import (
    FRAME_RUN_META,
    PING_FRAME,
    PendingPayload,
    RunStatus,
    TokenUsage,
    done_frame,
    error_frame,
    parked_frame,
    sse_frame,
)
from devops_agent.conversation.application.input_prep import (
    load_attachments,
    prepare_input,
    redact_for_record,
)
from devops_agent.conversation.application.lease import SessionLease
from devops_agent.conversation.application.ports import RuntimePort
from devops_agent.conversation.application.sse import frames
from devops_agent.input import parse_events
from devops_agent.permission import ConfirmDecision
from devops_agent.ports import PendingRunStore, RunTracker

logger = logging.getLogger(__name__)


SETTLE_FAILED = "上一次的确认还没结清（模型又被要求了一次确认），请先在卡片上作答再发新消息。"


@dataclass(frozen=True, slots=True)
class PreparedPayload:
    text: str
    frames: list[dict[str, Any]]


def run_turn(
    *,
    lease: SessionLease,
    port: RuntimePort,
    store: PendingRunStore,
    limits: RunLimits,
    session_id: str,
    user_input: str,
    attachments: Sequence[str] = (),
    meta: Mapping[str, Any] | None = None,
) -> AsyncIterator[str]:

    async def body() -> AsyncIterator[str]:

        if meta:
            yield sse_frame({"type": FRAME_RUN_META, "execution": dict(meta)})

        lease.recorder.start(session_id, redact_for_record(user_input))

        if not await settle_abandoned(port, limits):
            raise RuntimeError(SETTLE_FAILED)

        prepared = prepare_payload(user_input, list(attachments), lease.recorder, port)
        for frame in prepared.frames:
            yield sse_frame(frame)

        async for chunk in finish_or_park(
            lease=lease,
            port=port,
            store=store,
            limits=limits,
            source=port.runtime.stream(session_id, prepared.text),
        ):
            yield chunk

    return _guarded(lease, body)


def resume_turn(
    *,
    lease: SessionLease,
    port: RuntimePort,
    store: PendingRunStore,
    limits: RunLimits,
    decisions: Sequence[ConfirmDecision],
) -> AsyncIterator[str]:

    async def body() -> AsyncIterator[str]:
        async for chunk in finish_or_park(
            lease=lease,
            port=port,
            store=store,
            limits=limits,
            source=port.resume(decisions),
        ):
            yield chunk

    return _guarded(lease, body)


async def _guarded(
    lease: SessionLease, body: Callable[[], AsyncIterator[str]]
) -> AsyncIterator[str]:
    try:
        yield PING_FRAME
        async for frame in body():
            yield frame
    except Exception as exc:  # noqa: BLE001 - 任何异常都要落库并转成前端可读的帧
        lease.recorder.finish(status=RunStatus.FAILED.value, error=f"{type(exc).__name__}: {exc}")
        yield error_frame(str(exc))
    finally:
        lease.close()


async def settle_abandoned(port: RuntimePort, limits: RunLimits) -> bool:
    for _ in range(limits.settle_rounds):
        pending = port.pending()
        if not pending:
            return True
        if not port.resumable:
            return False

        async for _frame in port.resume(_rejections(pending)):
            pass
    return not port.pending()


def prepare_payload(
    user_input: str, attachments: Sequence[str], recorder: RunTracker, port: RuntimePort
) -> PreparedPayload:
    prepared = prepare_input(user_input, load_attachments(list(attachments)))
    if prepared is None:
        return PreparedPayload(text=user_input, frames=[])
    stage_frames = parse_events(prepared)
    for frame in stage_frames:
        recorder.consume(frame)
    expand = next((stage for stage in prepared.stages if stage.stage == "expand"), None)
    recorder.note_web_access(
        fallback=prepared.fallback,
        prefetch=expand.summary if expand is not None else "",
    )
    text = prepared.text + _fallback_note(prepared.fallback, port)
    return PreparedPayload(text=text, frames=stage_frames)


def _fallback_note(fallback: str, port: RuntimePort) -> str:
    if not fallback:
        return ""
    if port.web_search() is True:
        advice = "可调用 web_search 补检索；同一地址不要重复抓取。"
    else:
        advice = "未授予检索工具：请用 shell 自取或直接说明缺口，不要重复抓同一地址。"
    return f"\n\n[网络获取] {fallback}。{advice}"


async def finish_or_park(
    *,
    lease: SessionLease,
    port: RuntimePort,
    store: PendingRunStore,
    limits: RunLimits,
    source: AsyncIterator[dict[str, Any]],
) -> AsyncIterator[str]:
    async for frame in frames(source, lease.recorder, heartbeat=limits.heartbeat_seconds):
        yield frame
    pending = port.pending()
    if pending:
        asks = store.bump_asks(lease.recorder.run_id)
        if decide_ending(pending=pending, asks=asks, limits=limits) is Ending.OVER_ASK_LIMIT:
            async for frame in _reject_over_limit(port, lease.recorder, limits, pending):
                yield frame
            pending = port.pending()
    if not pending:
        yield finish_frame(lease.recorder)
        return
    yield park(lease, port, limits)


def finish_frame(recorder: RunTracker) -> str:
    run_id = recorder.finish()
    return done_frame(run_id=run_id, text=recorder.final_text, usage=usage_of(recorder))


async def _reject_over_limit(
    port: RuntimePort,
    recorder: RunTracker,
    limits: RunLimits,
    pending: Sequence[Mapping[str, Any]],
) -> AsyncIterator[str]:
    if not port.resumable:
        return
    async for frame in frames(
        port.resume(_rejections(pending)), recorder, heartbeat=limits.heartbeat_seconds
    ):
        yield frame


def park(lease: SessionLease, port: RuntimePort, limits: RunLimits) -> str:
    payload = PendingPayload(tool_calls=port.pending(), expires_at=limits.expires_at())
    lease.recorder.park(payload.to_json(), payload.expires_at)
    return parked_frame(
        run_id=lease.recorder.run_id,
        session_id=lease.session_id,
        expires_at=payload.expires_at,
        tool_calls=payload.tool_calls,
    )


def usage_of(recorder: RunTracker) -> TokenUsage:
    input_tokens, output_tokens = recorder.token_usage
    cache_read, cache_write = recorder.cache_usage
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_input_tokens=cache_read,
        cache_creation_input_tokens=cache_write,
    )


def _rejections(pending: Sequence[Mapping[str, Any]]) -> list[ConfirmDecision]:
    return [
        ConfirmDecision(tool_call_id=str(item.get("tool_call_id", "")), confirmed=False)
        for item in pending
    ]


class Ending(StrEnum):
    DONE = "done"
    PARKED = "parked"
    OVER_ASK_LIMIT = "over_ask_limit"


@dataclass(frozen=True, slots=True)
class RunLimits:
    ask_limit: int = 3
    park_ttl_seconds: int = 600
    settle_rounds: int = 2
    heartbeat_seconds: float = 15.0
    on_counter_unavailable: Literal["reject", "park"] = "reject"

    @classmethod
    def from_policy(cls, policy: GatewayStreamPolicy) -> RunLimits:
        return cls(
            ask_limit=policy.ask_limit,
            park_ttl_seconds=policy.park_ttl_seconds,
            settle_rounds=policy.settle_rounds,
            heartbeat_seconds=policy.heartbeat_seconds,
            on_counter_unavailable=policy.on_counter_unavailable,
        )

    def expires_at(self, now: datetime | None = None) -> str:
        moment = now or datetime.now(UTC)
        return (moment + timedelta(seconds=self.park_ttl_seconds)).isoformat()


def decide_ending(
    *,
    pending: Sequence[Mapping[str, Any]],
    asks: int | None,
    limits: RunLimits,
) -> Ending:
    if not pending:
        return Ending.DONE
    if asks is None:
        return Ending.OVER_ASK_LIMIT if limits.on_counter_unavailable == "reject" else Ending.PARKED
    return Ending.OVER_ASK_LIMIT if asks > limits.ask_limit else Ending.PARKED
