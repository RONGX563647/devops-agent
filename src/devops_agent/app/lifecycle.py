from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from devops_agent.app.container import AppState
from devops_agent.app.workflow_bridge import build_workflow_launcher, reaper_notice
from devops_agent.config import load_sandbox
from devops_agent.conversation.ports import AgentRuntime
from devops_agent.conversation.runtime.bootstrap import (
    pick_runtime,
    warn_runtime,
    worker_count,
)
from devops_agent.conversation.runtime.prompt import resolve_workdir
from devops_agent.execution import ExecutionTarget, SandboxManager, SandboxUnavailable
from devops_agent.execution.subprocess_compat import install as install_subprocess_compat
from devops_agent.execution.subprocess_compat import report as subprocess_report
from devops_agent.ports import Readiness
from devops_agent.telemetry import reap_orphan_runs
from devops_agent.workflow import WorkflowService

logger = logging.getLogger(__name__)

_RECOVERY_DELAYS_S: tuple[float, ...] = (5.0, 10.0, 20.0, 30.0, 60.0)


class ExecutionLifecycle:
    def __init__(
        self,
        state: AppState,
        *,
        injected_runtime: AgentRuntime | None = None,
        recovery_delays: tuple[float, ...] = _RECOVERY_DELAYS_S,
        workflow_service: WorkflowService | None = None,
    ) -> None:
        self.state = state

        self.injected = injected_runtime
        self.manager: SandboxManager | None = None
        self._bootstrap: asyncio.Task[None] | None = None
        self._recovery: asyncio.Task[None] | None = None
        self._primary: str = ""
        self._recovery_delays = recovery_delays
        self._workflow_service = workflow_service

        self.state.sandbox_recovery = self

    async def start(self) -> None:
        self._reap()
        self._boot_workflow()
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
        self._stop_workflow()
        await self._cancel(self._recovery)
        self._recovery = None
        await self._cancel(self._bootstrap)
        self._bootstrap = None
        if self.manager is not None:
            self.manager.stop_reaper()
            await self.manager.close_all()
            self.manager = None

    async def wait(self) -> None:
        if self._bootstrap is not None:
            await self._bootstrap

    @staticmethod
    async def _cancel(task: asyncio.Task[None] | None) -> None:
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - 关闭阶段不抛出，但必须留痕
            logger.warning("后台执行面初始化收尾失败", exc_info=True)

    async def _ensure(self, primary: str | Path) -> None:
        assert self.manager is not None
        try:
            target = await self.manager.ensure(primary)
        except SandboxUnavailable as exc:
            self._fail(exc)
            self._schedule_recovery(primary)
        except Exception as exc:  # noqa: BLE001 - 未预期异常同样必须变成 FAILED
            logger.exception("执行面初始化出现未预期异常，按不可用处理")
            self._fail(SandboxUnavailable("sandbox_unavailable", str(exc)))
            self._schedule_recovery(primary)
        else:
            self._apply(target)

    def _apply(self, target: ExecutionTarget) -> None:
        self.state.execution = target
        self.state.runtime = pick_runtime(execution=target)
        self.state.sandbox_error = None
        self.state.readiness = Readiness.READY
        if target.degraded_reason:
            logger.warning("沙箱降级为 %s：%s", target.mode, target.degraded_reason)
        else:
            logger.info("执行面就绪：mode=%s tool_workdir=%s", target.mode, target.tool_workdir)
        warn_runtime(self.state.runtime)

    def _schedule_recovery(self, primary: str | Path) -> None:
        if self._recovery is not None or self.manager is None:
            return
        self._recovery = asyncio.create_task(self._recovery_loop(primary))

    async def _recovery_loop(self, primary: str | Path) -> None:
        assert self.manager is not None
        delays = self._recovery_delays
        attempt = 0
        while True:
            delay = delays[min(attempt, len(delays) - 1)]
            attempt += 1
            await asyncio.sleep(delay)
            if self.state.readiness is Readiness.READY:
                return
            try:
                await self.manager.retry()
                target = await self.manager.ensure(primary)
            except SandboxUnavailable:
                logger.debug("执行面仍未就绪，%.0f 秒后重试", delays[min(attempt, len(delays) - 1)])
                continue
            except Exception:  # noqa: BLE001 - 单次失败不该让恢复循环停摆
                logger.warning("执行面自动恢复尝试失败，继续等待", exc_info=True)
                continue
            self._apply(target)
            return

    def _fail(self, exc: SandboxUnavailable) -> None:
        self.state.sandbox_error = exc
        self.state.readiness = Readiness.FAILED
        logger.error("沙箱初始化失败，对话端点将返回 503：%s", exc)

    def _reap(self) -> None:
        reaped = reap_orphan_runs()
        if reaped:
            logger.warning("回收 %d 条悬挂运行记录（上次进程未收尾）", reaped)

    def _boot_workflow(self) -> None:
        workers = worker_count()
        service = self._workflow_service or WorkflowService()
        if workers > 1:
            self.state.workflow_refusal = reaper_notice(workers)
            logger.error("%s", self.state.workflow_refusal)
            return
        self.state.workflow_launcher = build_workflow_launcher(service, self.state)
        self._reap_expired_approvals(service)
        interrupted = service.reap_interrupted_runs()
        if interrupted:
            logger.warning("标记 %d 条 running/parked 工作流运行为 interrupted", interrupted)

    @staticmethod
    def _reap_expired_approvals(service: WorkflowService) -> None:
        try:
            expired = service.approvals().lapse()
        except Exception:  # noqa: BLE001 - 启动期回收失败不得阻断启动，但必须留痕
            logger.warning("回收过期审批失败，启动继续", exc_info=True)
            return
        if expired:
            logger.warning("标记 %d 条超时未处理的审批为 expired", expired)

    def _stop_workflow(self) -> None:
        launcher = self.state.workflow_launcher
        if launcher is not None:
            launcher.cancel_all()
            self.state.workflow_launcher = None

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
