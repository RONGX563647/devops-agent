from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from devops_agent.contract import PING_FRAME, sse_frame
from devops_agent.ports import RunTracker

_Chunk = tuple[str, Any]


DEFAULT_HEARTBEAT_S = 15.0


async def _pump_events(
    source: AsyncIterator[dict[str, Any]], recorder: RunTracker, queue: asyncio.Queue[_Chunk]
) -> None:
    try:
        async for event in source:
            recorder.consume(event)
            await queue.put(("frame", sse_frame(event)))
    except BaseException as exc:  # noqa: BLE001 - 透传给下游重新抛出，不能静默吞掉
        await queue.put(("error", exc))
    finally:
        await queue.put(("done", None))


async def _heartbeat(queue: asyncio.Queue[_Chunk], interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        await queue.put(("frame", PING_FRAME))


async def _drain(queue: asyncio.Queue[_Chunk]) -> AsyncIterator[str]:
    while True:
        kind, payload = await queue.get()
        if kind == "done":
            return
        if kind == "error":
            raise payload
        yield payload


async def frames(
    source: AsyncIterator[dict[str, Any]],
    recorder: RunTracker,
    *,
    heartbeat: float | None = None,
) -> AsyncIterator[str]:
    interval = DEFAULT_HEARTBEAT_S if heartbeat is None else heartbeat
    queue: asyncio.Queue[_Chunk] = asyncio.Queue()
    pump_task = asyncio.create_task(_pump_events(source, recorder, queue))
    beat_task = asyncio.create_task(_heartbeat(queue, interval))
    try:
        async for frame in _drain(queue):
            yield frame
    finally:
        for task in (pump_task, beat_task):
            if not task.done():
                task.cancel()
        await asyncio.gather(pump_task, beat_task, return_exceptions=True)
