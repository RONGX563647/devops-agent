"""执行面生命周期 —— 启动初始化、后台引导与关闭，全部状态迁移收口在这里。

为什么从 `main.py` 抽出来：lifespan 原先同时做悬挂 run 回收、子进程兼容、沙箱
ensure、后台 task、reaper 与 close_all，且直接改 `app.state` 的三个字段。它无法
脱离 FastAPI 单测，异常路径也只能靠读代码推断。

现在只有一个状态机：

    READY ──start(remote)──▶ INITIALIZING ──ensure 成功──▶ READY
                                    │
                                    └──ensure 失败/异常──▶ FAILED

- `_ensure` 把 `SandboxUnavailable` 与**任何未预期异常**都归一到 `FAILED`：否则
  后台 task 里的编程错误会被关闭阶段吞掉，进程以 Echo 静默跑下去；
- `sandbox_pending` 不再单独写，读的是 `Readiness.INITIALIZING`；
- 本机模式保持同步初始化（毫秒级），远程模式才起后台 task（首次拉镜像可能几十秒）。

关闭顺序固定：先取消后台 task，再停 reaper，最后 `close_all()`。取消任务时不记
错误日志（那是正常退出），真实异常才留痕。
"""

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
    """一次进程生命周期的执行面编排；可由测试用替身 manager 驱动。"""

    def __init__(self, state: AppState, *, injected_runtime: AgentRuntime | None = None) -> None:
        self.state = state
        # 显式注入 runtime（测试/嵌入式）时不自建沙箱，生命周期只做兼容层与回收
        self.injected = injected_runtime
        self.manager: SandboxManager | None = None
        self._bootstrap: asyncio.Task[None] | None = None
        self._primary: str = ""
        # 把自己注册成恢复入口：`execution` 的重试端点按端口调用，不反向 import 组合根。
        self.state.sandbox_recovery = self

    async def start(self) -> None:
        """启动执行面。

        1) 回收上次进程遗留的悬挂 run；
        2) 安装子进程兼容层并按自述决定是否报错；
        3) 未注入 runtime 时按策略建 manager；本机同步初始化，远程后台初始化。
        """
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
        """重试执行面初始化，并把结果写回应用状态（`SandboxRecovery` 端口）。

        为什么必须有这一步：启动失败时 `sandbox_error` 会留在应用状态里，此后
        **每个对话端点都 503**，即使沙箱后来自己好了。只清 manager 缓存不够 ——
        错误标记与 runtime 都要一起翻新，否则「重试」按钮点了跟没点一样。
        """
        if self.manager is None or not self._primary:
            # 显式注入 runtime 的部署没有沙箱可恢复；状态保持原样。
            return
        await self.manager.retry()
        await self._ensure(Path(self._primary))

    async def stop(self) -> None:
        """先取消后台引导，再停 reaper，最后关闭全部工作区。"""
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
        """等待后台初始化结束（测试与诊断用）；没有后台任务时立即返回。"""
        if self._bootstrap is not None:
            await self._bootstrap

    async def _ensure(self, primary: str | Path) -> None:
        """初始化目标执行面；把失败写进状态，而不是让异常逃出后台 task。"""
        assert self.manager is not None  # start() 保证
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
        """统一失败出口：记录原因、置 FAILED，对话端点据此 503。"""
        self.state.sandbox_error = exc
        self.state.readiness = Readiness.FAILED
        logger.error("沙箱初始化失败，对话端点将返回 503：%s", exc)

    def _reap(self) -> None:
        reaped = reap_orphan_runs()
        if reaped:
            logger.warning("回收 %d 条悬挂运行记录（上次进程未收尾）", reaped)

    def _install_subprocess_compat(self) -> None:
        """Windows + Selector 循环的窄补丁；装没装上都要按自述决定是否报错。"""
        if not install_subprocess_compat():
            logger.debug("子进程兼容层未安装（缺 agentscope 本地执行面）")
        if not subprocess_report().get("exec_available", True):
            logger.error(
                "子进程能力不可用：Bash/Glob/Grep 将无法执行；详见 /health.sandbox.subprocess"
            )


def build_lifespan(
    state: AppState, *, injected_runtime: AgentRuntime | None = None
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """构造 FastAPI lifespan；生命周期对象只创建一次，启动/关闭各走一步。"""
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
