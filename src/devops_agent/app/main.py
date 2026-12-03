"""FastAPI 应用装配（composition root）—— 只做注入与挂载。

装配根最后执行：路由模块不 import 它，依赖方向始终是「路由 → app」。
进程级单例（运行时 / 设置 / 会话注册表）经 `create_app()` 注入，而非 import 期副作用，
测试因此能拿独立实例；生产入口仍是模块级 `app = create_app()`。

三处顺序约束：
1. `load_env()` 只调一次，且早于任何「读 env 做决定」的代码；
2. 不把它放进 `select_runtime()` —— 否则测试里 monkeypatch.delenv 会被 .env 填回；
3. 启动告警在挂完路由之后，失败不影响服务可用。

降级约定：运行时装配失败、网关策略读不到时**不拒绝启动**，退回 Echo / 代码默认并
打日志 —— 配置库坏了应该是「/health 显示降级」，不是「端口连不上」。唯一的例外是
`DEVOPS_AGENT_CONFIG_MODE` 拼错：那是静态配置错误，两种模式的语义完全不同，
必须立刻报错而不是猜一个。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from devops_agent.capability import CapabilityService
from devops_agent.capability.adapters.http import router as capability_router
from devops_agent.config import load_env, load_health, load_sandbox, mode
from devops_agent.config.adapters.http import router as config_router
from devops_agent.conversation.adapters.agentscope.bootstrap import (
    describe_runtime,
    load_settings,
    pick_runtime,
    warn_concurrency,
    warn_memory_backend,
    warn_missing_tools,
    warn_runtime,
)

# 兼容再导出：测试与旧代码从 `gateway.app` 取 `select_runtime`。
from devops_agent.conversation.adapters.agentscope.bootstrap import select_runtime as select_runtime
from devops_agent.conversation.adapters.agentscope.prompt import resolve_workdir
from devops_agent.conversation.adapters.agentscope.runtime import AgentRuntime, EchoRuntime
from devops_agent.conversation.adapters.http import (
    confirm_router,
    context_router,
    health_router,
    model_config_router,
    session_router,
    stream_router,
)
from devops_agent.evaluation.adapters.http.edit import router as openjudge_edit_router
from devops_agent.evaluation.adapters.http.memory import router as memory_eval_router
from devops_agent.evaluation.adapters.http.read import router as openjudge_router
from devops_agent.execution import LocalCapabilityRunner, SandboxCapabilityRunner
from devops_agent.execution.adapters.http import router as sandbox_router
from devops_agent.execution.manager import SandboxManager, SandboxUnavailable
from devops_agent.execution.subprocess_compat import install as install_subprocess_compat
from devops_agent.execution.subprocess_compat import report as subprocess_report
from devops_agent.input.adapters.http import router as attachments_router
from devops_agent.memory.adapters.http import router as memory_router
from devops_agent.model.adapters.http import router as providers_router
from devops_agent.security.adapters.http import router as secrets_router
from devops_agent.telemetry import PendingStore, RunRecorder, reap_orphan_runs
from devops_agent.telemetry.adapters.http import router as observability_router
from devops_agent.tooling.adapters.http import router as tools_router
from devops_agent.workspace.adapters.http import router as workspace_router

APP_TITLE = "devops-agent"

logger = logging.getLogger(__name__)


def _machine_samples() -> list[tuple[float, float]]:
    """最新一批 OpenJudge 各赛道通过率，供健康分质量维度的机器侧样本。

    评测库属于 evaluation 模块，telemetry 的 domain 不能反向 import；装配根把
    这个读取函数注入到 `app.state.machine_samples`。读不到评测库时返回空。
    """
    from devops_agent.evaluation import store

    weight = load_health().source_weights.get("openjudge", 0.7)
    if weight <= 0:
        return []
    try:
        with store.connect() as conn:
            store.init_db(conn)
            batches = store.list_batches(conn, limit=1)
    except Exception:  # noqa: BLE001 - 评测库损坏只影响该维度，不能拖垮健康分
        return []
    if not batches:
        return []
    tracks = (batches[0].get("summary") or {}).get("tracks") or {}
    return [
        (float(stats["pass_rate"]), weight)
        for stats in tracks.values()
        if isinstance(stats, dict) and stats.get("pass_rate") is not None
    ]


async def _initialize_execution(
    application: FastAPI,
    manager: SandboxManager,
    primary: str | Path,
    *,
    pending: bool = False,
) -> None:
    """初始化主工作区执行面并装配运行时；失败只记录，由对话端点 503。

    `pending=true` 表示这是后台任务：成功 / 失败都要清掉 `sandbox_pending`，
    否则对话端点会永远停在「初始化中」。
    """
    try:
        target = await manager.ensure(primary)
    except SandboxUnavailable as exc:
        application.state.sandbox_error = exc
        logger.error("沙箱初始化失败，对话端点将返回 503：%s", exc)
    else:
        application.state.execution = target
        application.state.runtime = pick_runtime(execution=target)
        if target.degraded_reason:
            logger.warning("沙箱降级为 %s：%s", target.mode, target.degraded_reason)
        else:
            logger.info("执行面就绪：mode=%s tool_workdir=%s", target.mode, target.tool_workdir)
        warn_runtime(application.state.runtime)
    finally:
        if pending:
            application.state.sandbox_pending = False


def create_app(*, runtime: AgentRuntime | None = None) -> FastAPI:
    """装配一个应用实例。

    1) 加载 .env（进程内只生效一次；显式传 runtime 时跳过选择，但 env 仍要加载，
       因为观测库路径等配置也走 env）；
    2) 选定运行时并挂到 `app.state`（测试/部署可整体替换这个键）；
    3) 挂网关设置（策略来自部署配置）与会话注册表占位（懒建）；
    4) 挂路由：业务模块先、网关的 HTTP 面后；
    5) 启动期告警：缺外部工具、降级到 Echo。
    """
    # 1) .env 只加载一次，且早于任何「读 env 做决定」的代码
    load_env()
    # 1.5) 配置模式是静态错误必须当场报：`dbb` 不该被当成 file 静默跑
    mode()
    injected = runtime

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        """启动期初始化执行面，退出时关闭全部工作区。

        0) 先回收上次进程留下的悬挂 run —— 不回收的话它们永远停在 running，
           失败率被算低、前端一直显示「进行中」；
        1) 未显式注入 runtime 时，读 sandbox 策略并 `ensure()` 执行目标；
        2) 初始化成功后同步装配真实运行时（此时才有事件循环执行 async 初始化）；
        3) `required=true` 且失败时记录错误，对话端点据此返回 503（不回落宿主）；
        4) 关闭阶段统一 `close_all()`，容器残留只记录。
        """
        reaped = reap_orphan_runs()
        if reaped:
            logger.warning("回收 %d 条悬挂运行记录（上次进程未收尾）", reaped)
        manager: SandboxManager | None = None
        bootstrap: asyncio.Task[None] | None = None
        # 子进程兼容：Windows 上被 uvicorn 换成 SelectorEventLoop 时（--reload /
        # --workers），asyncio 起不了子进程，shell / glob / grep 会全废。只替换本地
        # 执行面的那一个入口，不动全局策略（那会弄坏 uvicorn 自己的重载）。
        if not install_subprocess_compat():
            logger.debug("子进程兼容层未安装（缺 agentscope 本地执行面）")
        # 装没装上都要以自述为准：没装上且循环不支持子进程时，Bash/Glob/Grep 全废，
        # 这条 error 是「工具为什么一个都跑不起来」唯一能在启动日志里看到的地方。
        if not subprocess_report().get("exec_available", True):
            logger.error(
                "子进程能力不可用：Bash/Glob/Grep 将无法执行；详见 /health.sandbox.subprocess"
            )
        if injected is None:
            policy = load_sandbox()
            manager = SandboxManager(policy)
            application.state.sandbox_manager = manager
            primary = resolve_workdir()
            manager.set_primary(primary)
            manager.start_reaper()
            # 本机模式初始化是毫秒级，保持同步（测试与既有部署行为不变）；
            # 远程模式首次拉镜像 / 连沙箱可能几十秒，改为后台初始化，先让端口可用。
            if policy.mode == "local":
                await _initialize_execution(application, manager, primary)
            else:
                application.state.sandbox_pending = True
                bootstrap = asyncio.create_task(
                    _initialize_execution(application, manager, primary, pending=True)
                )
        try:
            yield
        finally:
            if bootstrap is not None:
                bootstrap.cancel()
                try:
                    await bootstrap
                except (asyncio.CancelledError, Exception):  # noqa: BLE001 - 关闭阶段不抛出
                    pass
            if manager is not None:
                manager.stop_reaper()
                await manager.close_all()

    # 2) 运行时：显式注入优先；否则先放 Echo 占位，lifespan 内初始化执行面后再装配
    application = FastAPI(title=APP_TITLE, lifespan=lifespan)
    application.state.runtime = runtime if runtime is not None else EchoRuntime()
    application.state.execution = None
    application.state.sandbox_manager = None
    application.state.sandbox_error = None
    # 远程模式后台初始化期间为 True：对话端点据此 503，而不是用 Echo 占位跑
    application.state.sandbox_pending = False
    # 3) 策略与会话注册表：注册表懒建 —— 替换 runtime 后下一次请求自然用新工厂
    application.state.settings = load_settings()
    application.state.sessions = None
    application.state.sessions_base = None
    # 端口实现：conversation 只依赖 ports，具体适配器在这里注入（D9 组合根唯一）
    application.state.run_tracker_factory = RunRecorder
    application.state.pending_store = PendingStore()
    application.state.machine_samples = _machine_samples
    # 工作区服务可被测试/部署注入；未注入时按配置域懒建（enabled=false 时路由 404）
    application.state.workspace_service = None

    def capability_service() -> CapabilityService:
        """按当前执行面组装 runner：本地直连，远程时技能写进沙箱。"""
        execution = application.state.execution
        sandbox_runner = None
        if execution is not None and execution.mode != "local":
            sandbox_runner = SandboxCapabilityRunner(
                execution.backend,
                execution.tool_workdir,
                execution.sandbox_id,
            )
        return CapabilityService(runner=LocalCapabilityRunner(), sandbox_runner=sandbox_runner)

    application.state.capability_service_factory = capability_service
    # 4) 路由：外部能力模块在前，网关自己的 HTTP 面在后（/health 先于流式端点）
    for business_router in (
        observability_router,
        # 执行面状态 / 诊断 / 重试（SPEC-0023）
        sandbox_router,
        openjudge_router,
        openjudge_edit_router,
        memory_eval_router,
        attachments_router,
        secrets_router,
        tools_router,
        context_router,
        # 多网关模型目录（SPEC-0018）：网关清单 / 模型列表 / 能力卡
        providers_router,
        # 模型参数三层可配（SPEC-0001）：部署默认 / 会话覆盖 / 只读凭据
        model_config_router,
        # 配置中心（ADR-0005）：health / input / memory / gateway 的部署旋钮
        config_router,
        memory_router,
        # 工作区（SPEC-0021）：默认关闭，enabled=false 时全部 404
        workspace_router,
        # 能力中心（SPEC-0024）：Tool / MCP / Skill 的启停与执行位置
        capability_router,
    ):
        application.include_router(business_router)
    application.include_router(health_router)
    application.include_router(stream_router)
    application.include_router(confirm_router)
    application.include_router(session_router)
    # 5) 启动告警：只喊一次，且不 fail-fast（缺 rg 不该拒绝启动）
    try:
        warn_missing_tools()
        warn_memory_backend()
        warn_concurrency()
        # runtime 未注入时此刻只是 Echo 占位，真正装配在 lifespan 内，告警也在那里
        if injected is not None:
            warn_runtime(application.state.runtime)
    except Exception:  # noqa: BLE001 - 告警自身失败更不能拦住服务
        logger.warning("启动告警执行失败", exc_info=True)
    return application


app = create_app()


def runtime_status(runtime: AgentRuntime | None = None) -> dict[str, str]:
    """当前运行时的自述（兼容入口）。

    省略参数时读模块级 `app` 的运行时 —— 测试会替换 `app.state.runtime` 再断言这里。
    真正的实现只有 `bootstrap.describe_runtime` 一份，避免两处话术漂移。
    """
    current: Any = app.state.runtime if runtime is None else runtime
    return describe_runtime(current)
