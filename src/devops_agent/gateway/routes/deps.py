"""请求级依赖 —— 只负责「从应用状态里取到对象」，不含任何业务判断。

FastAPI 的依赖注入就是这一层的全部机制，不额外包一层容器：
`app.state` 上的三个键（runtime / settings / sessions）是装配根写下的，
这里的函数负责把它们取出来并给出明确的缺省行为。

取舍：`settings_of` 在缺省时回落 `Settings.load()`，而不是抛错 —— 测试会直接替换
`app.state.runtime` 来跑端点，那种场景下没装配 settings 也应能跑（用 yaml 默认值）。
"""

from __future__ import annotations

from typing import cast

from fastapi import HTTPException, Request

from devops_agent.contract import STATUS_OF, ErrorCode, http_error
from devops_agent.gateway.routes.workspace_deps import (
    execution_for as execution_for,
)
from devops_agent.gateway.routes.workspace_deps import (
    resolve_workspace as resolve_workspace,
)
from devops_agent.gateway.routes.workspace_deps import (
    workspace_service_of as workspace_service_of,
)
from devops_agent.gateway.settings import Settings
from devops_agent.governance.model import PermissionProfile
from devops_agent.governance.presets import UnknownProfile, resolve
from devops_agent.ports import PendingRunStore, RunTrackerFactory
from devops_agent.runtime.sessions import SessionRegistry, registry_for


def profile_or_403(name: str | None) -> PermissionProfile:
    """解析请求里的档位；未开放或不存在一律 403，不静默降级。

    静默降级到默认档会让「我明明选了放开档」变成「怎么还是不行」，更难排查；
    也更危险 —— 客户端以为自己在放开档，实际被降成只读。
    """
    try:
        return resolve(name)
    except UnknownProfile:
        raise http_error(ErrorCode.PERMISSION_NOT_AVAILABLE) from None


def registry_of(request: Request) -> SessionRegistry:
    """取会话注册表（实现见 runtime/sessions.registry_for，模型配置端点共用同一份）。"""
    return registry_for(request)


def settings_of(request: Request) -> Settings:
    """取本进程的网关设置；未装配时回落到配置默认（测试替身友好）。"""
    found = getattr(request.app.state, "settings", None)
    return found if isinstance(found, Settings) else Settings.load()


def run_tracker_factory_of(request: Request) -> RunTrackerFactory:
    """取装配根注入的记录器工厂；缺装配是编排错误，直接报而不是静默降级。"""
    factory = getattr(request.app.state, "run_tracker_factory", None)
    if factory is None:
        raise RuntimeError("run_tracker_factory 未装配：请通过 create_app() 启动应用")
    return cast(RunTrackerFactory, factory)


def pending_store_of(request: Request) -> PendingRunStore:
    """取装配根注入的挂起态存储；缺装配是编排错误，直接报。"""
    store = getattr(request.app.state, "pending_store", None)
    if store is None:
        raise RuntimeError("pending_store 未装配：请通过 create_app() 启动应用")
    return cast(PendingRunStore, store)


def sandbox_ready(request: Request) -> None:
    """`required=true` 且执行面初始化失败时拒绝对话（503），不回落宿主。

    原因码沿用 `SandboxUnavailable.code`（如 `sandbox_image_build_failed`），
    前端据此区分「daemon 没起」与「镜像构建失败」；没有错误时是空操作。
    """
    error = getattr(request.app.state, "sandbox_error", None)
    if error is None:
        return
    raise HTTPException(
        status_code=STATUS_OF[ErrorCode.SANDBOX_UNAVAILABLE],
        detail=getattr(error, "code", ErrorCode.SANDBOX_UNAVAILABLE.value),
    )
