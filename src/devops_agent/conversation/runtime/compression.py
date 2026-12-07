from __future__ import annotations

from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any, cast

from agentscope.agent import Agent
from agentscope.middleware import MiddlewareBase

from devops_agent.memory import MemoryRuntime, resolve_window
from devops_agent.memory import events as memory_events

CONTEXT_BUDGET = "CONTEXT_BUDGET"
CONTEXT_COMPRESSION_START = "CONTEXT_COMPRESSION_START"
CONTEXT_COMPRESSION_END = "CONTEXT_COMPRESSION_END"


def context_budget(agent: Agent) -> dict[str, Any]:
    size, ratio, _reserve = resolve_window(agent)
    return {
        "type": CONTEXT_BUDGET,
        "threshold": int(ratio * size),
        "context_size": size,
        "trigger_ratio": ratio,
    }


async def count_context_tokens(agent: Agent) -> int:
    try:
        kwargs = await agent._prepare_model_input()  # noqa: SLF001 - 与框架计数口径一致
        return int(await agent.model.count_tokens(**kwargs))
    except Exception:  # noqa: BLE001 - 计数失败不该中断一次正常压缩
        return 0


class CompressionSink:
    def __init__(self) -> None:
        self._frames: deque[dict[str, Any]] = deque()

    def emit(self, frame: dict[str, Any]) -> None:
        self._frames.append(frame)

    def drain(self) -> list[dict[str, Any]]:
        frames = list(self._frames)
        self._frames.clear()
        return frames


def _summary_text(summary: object) -> str:
    if isinstance(summary, str):
        return summary
    parts: list[str] = []
    for block in summary if isinstance(summary, list) else []:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            parts.append(text)
    return "\n".join(parts)


class CompressionMiddleware(MiddlewareBase):
    def __init__(self, sink: CompressionSink, memory: MemoryRuntime | None = None) -> None:
        self._sink = sink

        self._memory = memory

    async def on_compress_context(
        self,
        agent: Agent,
        input_kwargs: dict[str, Any],
        next_handler: Callable[..., Awaitable[None]],
    ) -> None:
        size, ratio, _reserve = resolve_window(agent)
        threshold = int(ratio * size)
        before = await count_context_tokens(agent)
        summary_before = getattr(agent.state, "summary", "") or ""
        context_before = len(agent.state.context)
        self._sink.emit(
            {
                "type": CONTEXT_COMPRESSION_START,
                "before_tokens": before,
                "threshold": threshold,
            }
        )
        trigger = "context_threshold"
        self._emit_memory(
            memory_events.MEMORY_COMPRESS_START,
            trigger=trigger,
            tokens_before=before,
            budget=threshold,
        )
        try:
            await next_handler()
        except Exception as exc:
            self._emit_memory(
                memory_events.MEMORY_COMPRESS_END,
                state="error",
                reason=f"{type(exc).__name__}: {exc}",
                trigger=trigger,
                tokens_before=before,
                tokens_after=before,
                budget=threshold,
            )
            raise
        after = await count_context_tokens(agent)
        summary_now = getattr(agent.state, "summary", "") or ""
        compressed = summary_now != summary_before or len(agent.state.context) != context_before
        self._sink.emit(
            {
                "type": CONTEXT_COMPRESSION_END,
                "before_tokens": before,
                "after_tokens": after,
                "threshold": threshold,
                "compressed": compressed,
                "summary_chars": len(_summary_text(summary_now)),
            }
        )
        self._after_compress(compressed, summary_now, before, after, threshold, trigger)

    def _emit_memory(self, kind: str, **fields: object) -> None:
        if self._memory is None:
            return
        self._memory.sink.emit(
            memory_events.frame(kind, layer="episodic", **cast(dict[str, Any], fields))
        )

    def _after_compress(
        self,
        compressed: bool,
        summary_now: object,
        before: int,
        after: int,
        threshold: int,
        trigger: str,
    ) -> None:
        if self._memory is None:
            return
        if compressed:
            self._memory.record_compression(
                _summary_text(summary_now),
                before=before,
                after=after,
                threshold=threshold,
                trigger=trigger,
            )
            return
        self._emit_memory(
            memory_events.MEMORY_COMPRESS_END,
            state="skipped",
            reason="below_threshold",
            trigger=trigger,
            tokens_before=before,
            tokens_after=after,
            budget=threshold,
        )
