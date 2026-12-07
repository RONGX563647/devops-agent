"""执行面生命周期：三态迁移、后台异常归一、关闭顺序。"""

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
    """够用的 SandboxManager 替身：只记调用与返回/抛出行为。"""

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
        """清缓存重试；替身只记录调用，真实重探由随后的 ensure 体现。"""
        self.retried = True
        return {}

    async def close_all(self) -> None:
        self.closed = True


class _BlockingManager(_Manager):
    """ensure 永不返回：用来验证关闭阶段能取消后台 task。"""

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
    """替换生命周期模块的外部依赖，返回记录用的容器。"""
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
    """前若干次 ensure 失败、之后成功：模拟远端晚起 / 被重启后恢复。"""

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
    """远端晚起时后端要自己恢复，不能一直 503。

    远端执行面是别人的进程：它晚起、被重启、被内存回收都不该要求人来点「重试」
    或重启后端。没有这条恢复循环，一次远端抖动就会让整个应用永久 503。
    """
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
    """手动重试成功后，后台恢复循环要自己退出，不留下悬挂 task。"""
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
    """编程错误也必须落成 FAILED：否则后台 task 会被关闭阶段静默吞掉。"""
    manager = _Manager(RuntimeError("bug"))
    _install_fakes(monkeypatch, manager)
    state = AppState()

    asyncio.run(ExecutionLifecycle(state).start())
    assert state.readiness is Readiness.FAILED
    error = state.sandbox_error
    assert error is not None and getattr(error, "code", "") == "sandbox_unavailable"


def test_recover_clears_error_and_rebuilds_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    """重试必须把应用状态一起翻新，而不只是清 manager 缓存。

    启动失败留下的 `sandbox_error` 会让每个对话端点继续 503 —— 沙箱后来自己
    好了也没用，除非重试把错误标记与 runtime 一起换掉。
    """
    exc = SandboxUnavailable("sandbox_endpoint_unreachable", "服务端不可达")
    manager = _Manager(exc)
    _install_fakes(monkeypatch, manager, mode="docker")
    state = AppState()
    lifecycle = ExecutionLifecycle(state)

    async def scenario() -> None:
        await lifecycle.start()
        await lifecycle.wait()
        assert state.readiness is Readiness.FAILED
        # 沙箱恢复：manager 这次成功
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
    """重试仍失败：错误标记与 FAILED 都要留着，不能假装恢复。"""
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
        await asyncio.sleep(0)  # 让后台 task 真正跑起来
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
