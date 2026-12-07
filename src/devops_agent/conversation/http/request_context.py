from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import HTTPException, Request

from devops_agent.contract import ErrorCode, http_error, status_for
from devops_agent.conversation.ports import AgentRuntime
from devops_agent.conversation.runtime.bootstrap import Settings
from devops_agent.conversation.sessions import SessionRegistry
from devops_agent.execution import describe_failure
from devops_agent.permission import PermissionProfile, UnknownProfile, resolve
from devops_agent.ports import (
    AppStatus,
    PendingRunStore,
    RunTrackerFactory,
    container_of,
)
from devops_agent.workspace import (
    WorkspaceError,
)
from devops_agent.workspace import (
    execution_for as _execution_for,
)
from devops_agent.workspace import (
    resolve_workspace as resolve_workspace,
)
from devops_agent.workspace import (
    sync_workspace as sync_workspace,
)
from devops_agent.workspace import (
    workspace_service_of as workspace_service_of,
)

logger = logging.getLogger(__name__)


def profile_or_403(name: str | None) -> PermissionProfile:
    try:
        return resolve(name)
    except UnknownProfile:
        raise http_error(ErrorCode.PERMISSION_NOT_AVAILABLE) from None


def registry_for(request: Any) -> SessionRegistry:
    from devops_agent.conversation.runtime.assembly import (
        session_runtime_factory,
    )

    base: AgentRuntime = container_of(request).resolve(AgentRuntime)
    registry = getattr(request.app.state, "sessions", None)
    if registry is None or getattr(request.app.state, "sessions_base", None) is not base:
        registry = SessionRegistry(session_runtime_factory(base))
        request.app.state.sessions = registry
        request.app.state.sessions_base = base
    return registry


def registry_of(request: Request) -> SessionRegistry:
    return registry_for(request)


def settings_of(request: Request) -> Settings:
    return container_of(request).resolve(Settings)


def run_tracker_factory_of(request: Request) -> RunTrackerFactory:
    return container_of(request).resolve(RunTrackerFactory)


def pending_store_of(request: Request) -> PendingRunStore:
    return container_of(request).resolve(PendingRunStore)


def sandbox_http_error(code: str, message: str = "") -> HTTPException:
    return HTTPException(status_code=503, detail=describe_failure(code, message))


async def execution_for(
    request: Request, workspace: Any | None, session_id: str = ""
) -> Any | None:
    try:
        return await _execution_for(request, workspace, session_id)
    except HTTPException:
        raise
    except Exception as exc:
        code = getattr(exc, "code", None)
        if not isinstance(code, str) or not code:
            raise

        status = status_for(code) or 503
        raise HTTPException(
            status_code=status, detail=describe_failure(code, getattr(exc, "message", ""))
        ) from exc


def sandbox_ready(request: Request) -> None:
    status: AppStatus = container_of(request).resolve(AppStatus)
    error = status.sandbox_error
    if error is not None:
        code = getattr(error, "code", "sandbox_unavailable")
        raise sandbox_http_error(code, getattr(error, "message", ""))
    if status.sandbox_pending:
        raise sandbox_http_error("sandbox_initializing", "执行环境正在初始化，请稍后重试")


async def _sync_after_run(request: Any, workspace_id: str, session_id: str) -> None:
    try:
        await sync_workspace(request, workspace_id, session_id=session_id, reason="run_end")
    except WorkspaceError as exc:
        if exc.code != "sandbox_history_unavailable":
            logger.warning("run 结束回灌失败 workspace=%s code=%s", workspace_id, exc.code)
    except Exception:  # noqa: BLE001 - 后台收尾不能把异常抛回已结束的流
        logger.warning("run 结束回灌异常 workspace=%s", workspace_id, exc_info=True)


def schedule_run_end_sync(
    request: Any, workspace: Any | None, session_id: str, execution: Any | None
) -> None:
    if workspace is None or not session_id:
        return
    if str(getattr(execution, "mode", "")) != "opensandbox":
        return
    workspace_id = str(getattr(workspace, "id", "") or "")
    if not workspace_id:
        return
    try:
        asyncio.get_running_loop().create_task(_sync_after_run(request, workspace_id, session_id))
    except RuntimeError:
        logger.debug("没有运行中的事件循环，跳过 run_end 回灌")


async def with_end_sync(
    source: AsyncIterator[str],
    *,
    request: Any,
    workspace: Any | None,
    session_id: str,
    execution: Any | None,
) -> AsyncIterator[str]:
    try:
        async for frame in source:
            yield frame
    finally:
        schedule_run_end_sync(request, workspace, session_id, execution)
