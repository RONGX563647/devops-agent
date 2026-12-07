from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from devops_agent.app import lifecycle as lifecycle_module
from devops_agent.app.container import AppState
from devops_agent.app.lifecycle import ExecutionLifecycle, build_lifespan
from devops_agent.execution import SandboxUnavailable
from devops_agent.ports import Readiness


class _Manager:
    def __init__(self, outcome: Any = None) -> None:
        self.outcome = outcome
        self.primary = ""
        self.reaper = "idle"
        self.closed = False
        self.started = False
        self.retried = False

    def set_primary(self, primary: Any) -> None:
        self.primary = str(primary)

    def start_reaper(self) -> None:
        self.reaper = "running"

    def stop_reaper(self) -> None:
        self.reaper = "stopped"

    async def ensure(self, _primary: Any) -> Any:
        self.started = True
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome

    async def retry(self) -> dict[str, object]:
        self.retried = True
        return {}

    async def close_all(self) -> None:
        self.closed = True


class _BlockingManager(_Manager):
    def __init__(self) -> None:
        super().__init__()
        self.cancelled = asyncio.Event()

    async def ensure(self, _primary: Any) -> Any:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise


def _install_fakes(
    monkeypatch: pytest.MonkeyPatch,
    manager: _Manager,
    *,
    mode: str = "local",
) -> dict[str, Any]:
    seen: dict[str, Any] = {"warned": [], "compat": 0}

    def fake_manager(_policy: Any) -> _Manager:
        return manager

    monkeypatch.setattr(lifecycle_module, "SandboxManager", fake_manager)
    monkeypatch.setattr(lifecycle_module, "load_sandbox", lambda: SimpleNamespace(mode=mode))
    monkeypatch.setattr(lifecycle_module, "resolve_workdir", lambda: "/workspace")
    monkeypatch.setattr(lifecycle_module, "reap_orphan_runs", lambda: 0)
    monkeypatch.setattr(lifecycle_module, "install_subprocess_compat", lambda: True)
    monkeypatch.setattr(lifecycle_module, "subprocess_report", lambda: {"exec_available": True})
    monkeypatch.setattr(
        lifecycle_module, "pick_runtime", lambda execution=None: ("runtime", execution)
    )
    monkeypatch.setattr(
        lifecycle_module, "warn_runtime", lambda runtime: seen["warned"].append(runtime)
    )
    return seen


def _target() -> SimpleNamespace:
    return SimpleNamespace(
        mode="local",
        tool_workdir="/workspace",
        host_workdir=Path("/workspace"),
        sandbox_id="",
        backend=None,
        degraded_reason="",
    )


def test_local_success_sets_ready_and_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _Manager(_target())
    seen = _install_fakes(monkeypatch, manager)
    state = AppState()
    lifecycle = ExecutionLifecycle(state)

    asyncio.run(lifecycle.start())
    assert state.readiness is Readiness.READY
    assert state.sandbox_pending is False
    assert manager.primary == "/workspace"
    assert manager.reaper == "running"
    assert seen["warned"]

    asyncio.run(lifecycle.stop())
    assert manager.reaper == "stopped"
    assert manager.closed is True


def test_sandbox_unavailable_becomes_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    exc = SandboxUnavailable("sandbox_image_build_failed", "boom")
    manager = _Manager(exc)
    _install_fakes(monkeypatch, manager)
    state = AppState()

    asyncio.run(ExecutionLifecycle(state).start())
    assert state.readiness is Readiness.FAILED
    assert state.sandbox_error is exc
    assert state.execution is None


class _FlakyManager(_Manager):
    def __init__(self, fail_times: int) -> None:
        super().__init__()
        self.fail_times = fail_times
        self.attempts = 0

    async def ensure(self, primary: Any) -> Any:
        self.attempts += 1
        if self.attempts <= self.fail_times:
            raise SandboxUnavailable("sandbox_endpoint_unreachable", "服务端不可达")
        return _target()


def test_remote_failure_recovers_in_background(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _FlakyManager(fail_times=1)
    _install_fakes(monkeypatch, manager, mode="docker")
    state = AppState()
    lifecycle = ExecutionLifecycle(state, recovery_delays=(0.01, 0.01))

    async def scenario() -> None:
        await lifecycle.start()
        await lifecycle.wait()
        assert state.readiness is Readiness.FAILED
        for _ in range(200):
            await asyncio.sleep(0.01)
            if state.readiness is Readiness.READY:
                break
        assert state.readiness is Readiness.READY
        assert state.sandbox_error is None
        assert state.execution is not None
        await lifecycle.stop()

    asyncio.run(scenario())


def test_recovery_stops_when_already_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _FlakyManager(fail_times=1)
    _install_fakes(monkeypatch, manager, mode="docker")
    state = AppState()
    lifecycle = ExecutionLifecycle(state, recovery_delays=(0.01, 0.01))

    async def scenario() -> None:
        await lifecycle.start()
        await lifecycle.wait()
        await lifecycle.recover()
        assert state.readiness is Readiness.READY
        await asyncio.sleep(0.05)
        await lifecycle.stop()

    asyncio.run(scenario())


def test_unexpected_error_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _Manager(RuntimeError("bug"))
    _install_fakes(monkeypatch, manager)
    state = AppState()

    asyncio.run(ExecutionLifecycle(state).start())
    assert state.readiness is Readiness.FAILED
    error = state.sandbox_error
    assert error is not None and getattr(error, "code", "") == "sandbox_unavailable"


def test_recover_clears_error_and_rebuilds_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    exc = SandboxUnavailable("sandbox_endpoint_unreachable", "服务端不可达")
    manager = _Manager(exc)
    _install_fakes(monkeypatch, manager, mode="docker")
    state = AppState()
    lifecycle = ExecutionLifecycle(state)

    async def scenario() -> None:
        await lifecycle.start()
        await lifecycle.wait()
        assert state.readiness is Readiness.FAILED

        manager.outcome = _target()
        await lifecycle.recover()

    asyncio.run(scenario())
    assert state.readiness is Readiness.READY
    assert state.sandbox_error is None
    assert state.execution is not None
    assert state.runtime == ("runtime", state.execution)


def test_recover_keeps_failed_state_when_still_broken(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exc = SandboxUnavailable("sandbox_endpoint_unreachable", "服务端不可达")
    manager = _Manager(exc)
    _install_fakes(monkeypatch, manager, mode="docker")
    state = AppState()
    lifecycle = ExecutionLifecycle(state)

    async def scenario() -> None:
        await lifecycle.start()
        await lifecycle.wait()
        await lifecycle.recover()

    asyncio.run(scenario())
    assert state.readiness is Readiness.FAILED
    assert state.sandbox_error is not None


def test_remote_mode_is_pending_until_background_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = _Manager(_target())
    _install_fakes(monkeypatch, manager, mode="docker")
    state = AppState()
    lifecycle = ExecutionLifecycle(state)

    async def scenario() -> None:
        await lifecycle.start()
        assert state.readiness is Readiness.INITIALIZING
        assert state.sandbox_pending is True
        await lifecycle.wait()

    asyncio.run(scenario())
    assert state.readiness is Readiness.READY
    assert state.sandbox_pending is False


def test_injected_runtime_skips_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _Manager(_target())
    _install_fakes(monkeypatch, manager)
    state = AppState()
    lifecycle = ExecutionLifecycle(state, injected_runtime=object())  # type: ignore[arg-type]

    asyncio.run(lifecycle.start())
    assert state.readiness is Readiness.READY
    assert lifecycle.manager is None
    assert manager.started is False


def test_stop_cancels_background_task(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _BlockingManager()
    _install_fakes(monkeypatch, manager, mode="docker")
    state = AppState()
    lifecycle = ExecutionLifecycle(state)

    async def scenario() -> None:
        await lifecycle.start()
        await asyncio.sleep(0)
        await lifecycle.stop()

    asyncio.run(scenario())
    assert manager.cancelled.is_set()
    assert manager.closed is True


def test_build_lifespan_wraps_start_and_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _Manager(_target())
    _install_fakes(monkeypatch, manager)
    state = AppState()

    lifespan = build_lifespan(state)

    async def scenario() -> None:
        async with lifespan(None):  # type: ignore[arg-type] - FastAPI 参数未使用
            assert state.readiness is Readiness.READY

    asyncio.run(scenario())
    assert manager.closed is True


def test_recovery_backoff_is_monotonic_and_capped() -> None:
    delays = lifecycle_module._RECOVERY_DELAYS_S
    assert delays[0] > 0
    assert all(left <= right for left, right in zip(delays, delays[1:], strict=False))
    schedule = [delays[min(attempt, len(delays) - 1)] for attempt in range(len(delays) + 2)]
    assert schedule[-1] == delays[-1]
    assert schedule[-3:] == [delays[-1]] * 3
