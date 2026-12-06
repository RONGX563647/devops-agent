"""run 结束回灌调度（SPEC-0026 §7.1）。

只钉三件事：远端沙箱 + 已绑定会话才调度；local/docker 不碰；流异常结束
（客户端断连）也要走 finally 调度。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest

from devops_agent.conversation.http import request_context


def _request() -> Any:
    return SimpleNamespace()


def _sandbox() -> SimpleNamespace:
    return SimpleNamespace(id="ws_1")


def test_schedule_skips_local_and_unbound(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, str, str]] = []

    async def fake_sync(request: Any, workspace_id: str, session_id: str) -> None:
        calls.append((request, workspace_id, session_id))

    monkeypatch.setattr(request_context, "_sync_after_run", fake_sync)

    async def main() -> None:
        request_context.schedule_run_end_sync(
            _request(), _sandbox(), "s1", SimpleNamespace(mode="local")
        )
        request_context.schedule_run_end_sync(
            _request(), None, "s1", SimpleNamespace(mode="opensandbox")
        )
        request_context.schedule_run_end_sync(
            _request(), _sandbox(), "", SimpleNamespace(mode="opensandbox")
        )
        await asyncio.sleep(0)

    asyncio.run(main())
    assert calls == []


def test_schedule_runs_for_bound_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []

    async def fake_sync(_request: Any, workspace_id: str, session_id: str) -> None:
        calls.append((workspace_id, session_id))

    monkeypatch.setattr(request_context, "_sync_after_run", fake_sync)

    async def main() -> None:
        request_context.schedule_run_end_sync(
            _request(), _sandbox(), "s1", SimpleNamespace(mode="opensandbox")
        )
        await asyncio.sleep(0)

    asyncio.run(main())
    assert calls == [("ws_1", "s1")]


def test_with_end_sync_forwards_frames_then_schedules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_sync(_request: Any, _workspace_id: str, session_id: str) -> None:
        calls.append(session_id)

    async def source() -> AsyncIterator[str]:
        yield "a"
        yield "b"

    monkeypatch.setattr(request_context, "_sync_after_run", fake_sync)

    async def main() -> list[str]:
        frames = [
            frame
            async for frame in request_context.with_end_sync(
                source(),
                request=_request(),
                workspace=_sandbox(),
                session_id="s1",
                execution=SimpleNamespace(mode="opensandbox"),
            )
        ]
        await asyncio.sleep(0)
        return frames

    assert asyncio.run(main()) == ["a", "b"]
    assert calls == ["s1"]


def test_with_end_sync_schedules_even_when_stream_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def fake_sync(_request: Any, _workspace_id: str, session_id: str) -> None:
        calls.append(session_id)

    async def source() -> AsyncIterator[str]:
        yield "a"
        raise RuntimeError("client disconnected")

    monkeypatch.setattr(request_context, "_sync_after_run", fake_sync)

    async def main() -> None:
        with pytest.raises(RuntimeError):
            async for _frame in request_context.with_end_sync(
                source(),
                request=_request(),
                workspace=_sandbox(),
                session_id="s1",
                execution=SimpleNamespace(mode="opensandbox"),
            ):
                pass
        await asyncio.sleep(0)

    asyncio.run(main())
    assert calls == ["s1"]
