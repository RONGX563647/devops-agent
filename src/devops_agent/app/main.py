"""FastAPI 应用装配（composition root）—— 只做注入与挂载。

装配根最后执行：路由模块不 import 它，依赖方向始终是「路由 → 装配根」。进程级
状态收口在 `AppState` + `ApplicationContainer`，生命周期收口在
`app/lifecycle.py`，路由清单收口在 `app/routes.py`；本文件只剩四步：

1. 加载 `.env` 与静态配置校验（必须在任何「读 env 做决定」的代码之前）；
2. 构造强类型状态与依赖容器；
3. 装路由；
4. 启动告警（只喊一次，失败不影响服务可用）。

降级约定：运行时装配失败、网关策略读不到时**不拒绝启动**，退回 Echo / 代码默认并
打日志 —— 配置库坏了应该是「/health 显示降级」，不是「端口连不上」。唯一的例外是
`DEVOPS_AGENT_CONFIG_MODE` 拼错：那是静态配置错误，两种模式的语义完全不同，
必须立刻报错而不是猜一个。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI

from devops_agent.app.container import ApplicationContainer, AppState, build_state
from devops_agent.app.lifecycle import build_lifespan
from devops_agent.app.routes import install_routes
from devops_agent.capability import CapabilityService
from devops_agent.config import load_env, load_health, mode
from devops_agent.conversation.ports import AgentRuntime
from devops_agent.conversation.runtime.bootstrap import (
    describe_runtime,
    warn_concurrency,
    warn_memory_backend,
    warn_missing_tools,
    warn_runtime,
)

# 兼容再导出：测试与旧代码从 `devops_agent.app` 取 `select_runtime`。
from devops_agent.conversation.runtime.bootstrap import select_runtime as select_runtime
from devops_agent.execution import LocalCapabilityRunner, SandboxCapabilityRunner

APP_TITLE = "devops-agent"

logger = logging.getLogger(__name__)


def _machine_samples() -> list[tuple[float, float]]:
    """最新一批 OpenJudge 各赛道通过率，供健康分质量维度的机器侧样本。

    评测库属于 evaluation 模块，telemetry 的 domain 不能反向 import；装配根把
    这个读取函数注入容器。读不到评测库时返回空。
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


def create_app(*, runtime: AgentRuntime | None = None) -> FastAPI:
    """装配一个应用实例。

    1) 加载 .env（进程内只生效一次）并校验配置模式；
    2) 构造强类型状态 + 依赖容器，装上生命周期与路由；
    3) 注入跨域供应者（评测样本、能力服务工厂）；
    4) 启动告警。

    显式传 `runtime` 时跳过沙箱初始化（测试/嵌入式）；`.env` 仍要加载，因为观测库
    路径等配置也走 env。
    """
    # 1) .env 只加载一次，且早于任何「读 env 做决定」的代码
    load_env()
    # 配置模式是静态错误必须当场报：`dbb` 不该被当成 file 静默跑
    mode()

    # 2) 强类型状态 + 容器：`app.state` 就是 `AppState`，容器解析同一份对象
    state = build_state(runtime=runtime)
    application = FastAPI(
        title=APP_TITLE,
        lifespan=build_lifespan(state, injected_runtime=runtime),
    )
    # 强类型状态替代 Starlette State；消费方按属性读写，语义不变
    application.state = state  # type: ignore[assignment]
    ApplicationContainer(state)

    def capability_service() -> CapabilityService:
        """按当前执行面组装 runner：本地直连，远程时技能写进沙箱。"""
        execution = state.execution
        sandbox_runner = None
        if execution is not None and execution.mode != "local":
            sandbox_runner = SandboxCapabilityRunner(
                execution.backend,
                execution.tool_workdir,
                execution.sandbox_id,
            )
        return CapabilityService(runner=LocalCapabilityRunner(), sandbox_runner=sandbox_runner)

    # 3) 跨域供应者：评测库读取函数与能力服务工厂由组合根注入
    state.machine_samples = _machine_samples
    state.capability_service_factory = capability_service
    install_routes(application)
    # 4) 启动告警：只喊一次，且不 fail-fast（缺 rg 不该拒绝启动）
    _warn_startup(state, injected=runtime)
    return application


def _warn_startup(state: AppState, *, injected: AgentRuntime | None) -> None:
    """启动期告警；自身失败更不能拦住服务。"""
    try:
        warn_missing_tools()
        warn_memory_backend()
        warn_concurrency()
        # runtime 未注入时此刻只是 Echo 占位，真正装配在 lifespan 内，告警也在那里
        if injected is not None:
            warn_runtime(state.runtime)
    except Exception:  # noqa: BLE001 - 告警自身失败更不能拦住服务
        logger.warning("启动告警执行失败", exc_info=True)


app = create_app()


def runtime_status(runtime: AgentRuntime | None = None) -> dict[str, str]:
    """当前运行时的自述（兼容入口）。

    省略参数时读模块级 `app` 的运行时 —— 测试会替换 `app.state.runtime` 再断言这里。
    真正的实现只有 `bootstrap.describe_runtime` 一份，避免两处话术漂移。
    """
    current: Any = app.state.runtime if runtime is None else runtime
    return describe_runtime(current)
