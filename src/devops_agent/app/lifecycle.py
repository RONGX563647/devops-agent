from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from devops_agent.app.container import AppState
from devops_agent.config import load_sandbox
from devops_agent.conversation.ports import AgentRuntime
from devops_agent.conversation.runtime.bootstrap import pick_runtime, warn_runtime
from devops_agent.conversation.runtime.prompt import resolve_workdir
from devops_agent.execution import SandboxManager, SandboxUnavailable
from devops_agent.execution.subprocess_compat import install as install_subprocess_compat
from devops_agent.execution.subprocess_compat import report as subprocess_report
from devops_agent.ports import Readiness
from devops_agent.telemetry import reap_orphan_runs

logger = logging.getLogger(__name__)


class ExecutionLifecycle:
    def __init__(self, state: AppState, *, injected_runtime: AgentRuntime | None = None) -> None:
        self.state = state

        self.injected = injected_runtime
        self.manager: SandboxManager | None = None
        self._bootstrap: asyncio.Task[None] | None = None
        self._primary: str = ""

        self.state.sandbox_recovery = self

    async def start(self) -> None:
        self._reap()
        self._install_subprocess_compat()
        if self.injected is not None:
            self.state.readiness = Readiness.READY
            return

        policy = load_sandbox()
        manager = SandboxManager(policy)
        self.manager = manager
        self.state.sandbox_manager = manager
        primary = resolve_workdir()
        self._primary = str(primary)
        manager.set_primary(primary)
        manager.start_reaper()
        self.state.readiness = Readiness.INITIALIZING
        if policy.mode == "local":
            await self._ensure(primary)
        else:
            self._bootstrap = asyncio.create_task(self._ensure(primary))

    async def recover(self) -> None:
        if self.manager is None or not self._primary:
            return
        await self.manager.retry()
        await self._ensure(Path(self._primary))

    async def stop(self) -> None:
        if self._bootstrap is not None:
            self._bootstrap.cancel()
            try:
                await self._bootstrap
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001 - 关闭阶段不抛出，但必须留痕
                logger.warning("后台执行面初始化收尾失败", exc_info=True)
            self._bootstrap = None
        if self.manager is not None:
            self.manager.stop_reaper()
            await self.manager.close_all()
            self.manager = None

    async def wait(self) -> None:
        if self._bootstrap is not None:
            await self._bootstrap

    async def _ensure(self, primary: str | Path) -> None:
        assert self.manager is not None
        try:
            target = await self.manager.ensure(primary)
        except SandboxUnavailable as exc:
            self._fail(exc)
        except Exception as exc:  # noqa: BLE001 - 未预期异常同样必须变成 FAILED
            logger.exception("执行面初始化出现未预期异常，按不可用处理")
            self._fail(SandboxUnavailable("sandbox_unavailable", str(exc)))
        else:
            self.state.execution = target
            self.state.runtime = pick_runtime(execution=target)
            self.state.sandbox_error = None
            self.state.readiness = Readiness.READY
            if target.degraded_reason:
                logger.warning("沙箱降级为 %s：%s", target.mode, target.degraded_reason)
            else:
                logger.info("执行面就绪：mode=%s tool_workdir=%s", target.mode, target.tool_workdir)
            warn_runtime(self.state.runtime)

    def _fail(self, exc: SandboxUnavailable) -> None:
        self.state.sandbox_error = exc
        self.state.readiness = Readiness.FAILED
        logger.error("沙箱初始化失败，对话端点将返回 503：%s", exc)

    def _reap(self) -> None:
        reaped = reap_orphan_runs()
        if reaped:
            logger.warning("回收 %d 条悬挂运行记录（上次进程未收尾）", reaped)

    def _install_subprocess_compat(self) -> None:
        if not install_subprocess_compat():
            logger.debug("子进程兼容层未安装（缺 agentscope 本地执行面）")
        if not subprocess_report().get("exec_available", True):
            logger.error(
                "子进程能力不可用：Bash/Glob/Grep 将无法执行；详见 /health.sandbox.subprocess"
            )


def build_lifespan(
    state: AppState, *, injected_runtime: AgentRuntime | None = None
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    lifecycle = ExecutionLifecycle(state, injected_runtime=injected_runtime)

    @asynccontextmanager
    async def lifespan(_application: FastAPI) -> AsyncIterator[None]:
        await lifecycle.start()
        try:
            yield
        finally:
            await lifecycle.stop()

    return lifespan


__all__ = ["ExecutionLifecycle", "build_lifespan"]
