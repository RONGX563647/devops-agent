"""请求级依赖 —— 只负责「从应用状态里取到对象」，不含任何业务判断。

FastAPI 的依赖注入就是这一层的全部机制，不额外包一层容器：
`app.state` 上的三个键（runtime / settings / sessions）是装配根写下的，
这里的函数负责把它们取出来并给出明确的缺省行为。

取舍：`settings_of` 在缺省时回落 `Settings.load()`，而不是抛错 —— 测试会直接替换
`app.state.runtime` 来跑端点，那种场景下没装配 settings 也应能跑（用 yaml 默认值）。
"""

from __future__ import annotations

from typing import Any, cast

from fastapi import HTTPException, Request

from devops_agent.contract import ErrorCode, http_error, status_for
from devops_agent.conversation.sessions import SessionRegistry
from devops_agent.conversation.settings import Settings
from devops_agent.execution import describe_failure
from devops_agent.permission import PermissionProfile, UnknownProfile, resolve
from devops_agent.ports import PendingRunStore, RunTrackerFactory
from devops_agent.workspace import (
    execution_for as _execution_for,
)
from devops_agent.workspace import (
    resolve_workspace as resolve_workspace,
)
from devops_agent.workspace import (
    workspace_service_of as workspace_service_of,
)


def profile_or_403(name: str | None) -> PermissionProfile:
    """解析请求里的档位；未开放或不存在一律 403，不静默降级。

    静默降级到默认档会让「我明明选了放开档」变成「怎么还是不行」，更难排查；
    也更危险 —— 客户端以为自己在放开档，实际被降成只读。
    """
    try:
        return resolve(name)
    except UnknownProfile:
        raise http_error(ErrorCode.PERMISSION_NOT_AVAILABLE) from None


def registry_for(request: Any) -> SessionRegistry:
    """取请求所属 app 的会话注册表，首次访问时按当前 app.state.runtime 建工厂。

    注册表与「它基于哪个 runtime 实例」一起记住：测试 / 部署替换
    app.state.runtime 后必须重建，否则会一直用旧实例的工厂。
    放在 HTTP 适配器而不是 `conversation.sessions`：后者只负责 LRU 与落库，
    不依赖 AgentScope 装配；把组合逻辑留在请求边界，会话模块保持框架无关。
    """
    from devops_agent.conversation.runtime.assembly import (
        session_runtime_factory,  # 避开循环 import
    )

    base = getattr(request.app.state, "runtime", None)
    registry = getattr(request.app.state, "sessions", None)
    if registry is None or getattr(request.app.state, "sessions_base", None) is not base:
        registry = SessionRegistry(session_runtime_factory(base))
        request.app.state.sessions = registry
        request.app.state.sessions_base = base
    return registry


def registry_of(request: Request) -> SessionRegistry:
    """取会话注册表（模型配置端点共用同一份）。"""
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


def sandbox_http_error(code: str, message: str = "") -> HTTPException:
    """把执行面错误码翻成 503 + 结构化 detail（前端直接展示 code/message/hint）。"""
    return HTTPException(status_code=503, detail=describe_failure(code, message))


async def execution_for(
    request: Request, workspace: Any | None, session_id: str = ""
) -> Any | None:
    """把工作区根换成该目录的执行面；失败统一映射成 503，不让 500 泄露原始异常。

    工作区模块抛的是领域异常（带 `code` 属性），这里只做一次翻译：分层不变，
    HTTP 语义集中在本层。`workspace_root_missing` 等已是 HTTPException 的照常透传。

    `session_id` 决定远端沙箱里本会话用哪棵工作树（SPEC-0026 §8.1）。
    """
    try:
        return await _execution_for(request, workspace, session_id)
    except HTTPException:
        raise
    except Exception as exc:
        code = getattr(exc, "code", None)
        if not isinstance(code, str) or not code:
            raise
        # 工作区类错误码有自己的状态语义（400 参数错 / 409 冲突 / 503 不可用）；
        # 一律按 503 会把「仓库里有密钥」这种改配置就能解决的事说成服务故障。
        status = status_for(code) or 503
        raise HTTPException(
            status_code=status, detail=describe_failure(code, getattr(exc, "message", ""))
        ) from exc


def sandbox_ready(request: Request) -> None:
    """执行面未就绪时拒绝对话（503），不回落宿主。

    两种情况都拒绝：`required=true` 初始化失败（带原因码），以及远程模式仍在
    后台初始化（`sandbox_initializing`）。前端据此区分「坏了」与「再等等」。
    """
    state = request.app.state
    error = getattr(state, "sandbox_error", None)
    if error is not None:
        code = getattr(error, "code", "sandbox_unavailable")
        raise sandbox_http_error(code, getattr(error, "message", ""))
    if getattr(state, "sandbox_pending", False):
        raise sandbox_http_error("sandbox_initializing", "执行环境正在初始化，请稍后重试")
