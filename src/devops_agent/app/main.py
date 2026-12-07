from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI

from devops_agent.app.container import ApplicationContainer, AppState, build_state
from devops_agent.app.lifecycle import build_lifespan
from devops_agent.app.routes import install_routes
from devops_agent.capability import CapabilityService
from devops_agent.config import load_env, mode
from devops_agent.conversation.ports import AgentRuntime
from devops_agent.conversation.runtime.bootstrap import select_runtime as select_runtime
from devops_agent.conversation.runtime.bootstrap import (
    warn_concurrency,
    warn_memory_backend,
    warn_missing_tools,
    warn_runtime,
)
from devops_agent.execution import LocalCapabilityRunner, SandboxCapabilityRunner

APP_TITLE = "devops-agent"

logger = logging.getLogger(__name__)


def _machine_samples() -> list[tuple[float, float]]:
    from devops_agent.evaluation.store import machine_samples  # noqa: PLC0415 - 保持启动轻量

    return machine_samples()


def create_app(*, runtime: AgentRuntime | None = None) -> FastAPI:

    load_env()

    mode()

    state = build_state(runtime=runtime)
    application = FastAPI(
        title=APP_TITLE,
        lifespan=build_lifespan(state, injected_runtime=runtime),
    )

    application.state = state  # type: ignore[assignment]
    ApplicationContainer(state)

    def capability_service() -> CapabilityService:
        execution = state.execution
        sandbox_runner = None
        if execution is not None and execution.mode != "local":
            sandbox_runner = SandboxCapabilityRunner(
                execution.backend,
                execution.tool_workdir,
                execution.sandbox_id,
            )
        return CapabilityService(runner=LocalCapabilityRunner(), sandbox_runner=sandbox_runner)

    state.machine_samples = _machine_samples
    state.capability_service_factory = capability_service
    install_routes(application)

    _warn_startup(state, injected=runtime)
    return application


def _warn_startup(state: AppState, *, injected: AgentRuntime | None) -> None:
    try:
        warn_missing_tools()
        warn_memory_backend()
        warn_concurrency()

        if injected is not None:
            warn_runtime(state.runtime)
    except Exception:  # noqa: BLE001 - 告警自身失败更不能拦住服务
        logger.warning("启动告警执行失败", exc_info=True)


def __getattr__(name: str) -> Any:
    if name == "app":
        from devops_agent.app import _instance  # noqa: PLC0415 - 避免导入期循环

        return _instance()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
