from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from devops_agent.contract import PENDING_STATUS, SSE_HEADERS, SSE_MEDIA_TYPE, ErrorCode, http_error
from devops_agent.conversation.application.lease import claim_entry, hold
from devops_agent.conversation.application.orchestrate import RunLimits, resume_turn
from devops_agent.conversation.application.ports import RuntimePort
from devops_agent.conversation.http.payloads import ConfirmRequest
from devops_agent.conversation.http.request_context import (
    execution_for,
    pending_store_of,
    profile_or_403,
    registry_of,
    resolve_workspace,
    run_tracker_factory_of,
    settings_of,
)
from devops_agent.conversation.sessions import SessionEntry, SessionRegistry
from devops_agent.permission import (
    PermissionProfile,
    UnknownProfile,
    default_profile,
    parse_decisions,
    resolve,
)
from devops_agent.ports import PendingRun, PendingRunStore
from devops_agent.telemetry import utc_now

router = APIRouter()


def _pending_or_4xx(store: PendingRunStore, run_id: int, session_id: str) -> PendingRun:
    row = store.load(run_id)
    if row is None:
        raise http_error(ErrorCode.RUN_NOT_FOUND)
    if not row.owned_by(session_id):
        raise http_error(ErrorCode.SESSION_MISMATCH)
    if not row.parked:
        raise http_error(ErrorCode.ALREADY_RESOLVED)
    if row.is_expired(utc_now()):
        raise http_error(ErrorCode.EXPIRED)
    return row


def _profile_for_run(row: PendingRun) -> PermissionProfile:
    try:
        return resolve(row.permission or None)
    except UnknownProfile:
        return default_profile()


@router.get("/run/{run_id}/pending")
def get_pending(run_id: int, session_id: str, request: Request) -> dict[str, Any]:
    """刷新后恢复：拿到挂起的命令原文，重建确认卡片。

    必须带 session_id 并校验归属 —— 只凭 run_id 就能读到别人待执行的命令原文，
    等于把「即将执行的破坏性操作」当公开信息。
    """
    row = _pending_or_4xx(pending_store_of(request), run_id, session_id)
    return {
        "run_id": run_id,
        "status": PENDING_STATUS,
        "expires_at": row.expires_at,
        "tool_calls": row.tool_calls,
    }


@router.post("/run/{run_id}/confirm")
async def confirm_run(run_id: int, req: ConfirmRequest, request: Request) -> StreamingResponse:
    """带着用户决策从挂起点继续跑同一个 run。

    1) 读挂起态并校验（404 / 403 / 409 都在返回响应前给出）；
    2) 定档位：请求带了就用它（挂起中切档），否则按 run 落库的档位重建；
    3) 校验决策非空，非法 scope 在 parse_decisions 里降级为 once；
    4) 取会话实例：带档位走 switch（原地热替换，保住 ASKING 状态），否则 acquire；
    5) 能力检查：运行时必须能 resume，否则 400（不是流里的错误帧）；
    6) 幂等解挂：条件 UPDATE 失败说明别人已经确认过，409；
    7) 拿锁并接管记录器，把帧流交给 run.resume_turn。
    """

    store = pending_store_of(request)
    row = _pending_or_4xx(store, run_id, req.session_id)

    profile = _profile_or_4xx(req, row)

    decisions = parse_decisions([item.model_dump() for item in req.results])
    if not decisions:
        raise http_error(ErrorCode.EMPTY_RESULTS)

    registry = registry_of(request)
    workspace = resolve_workspace(request, req.session_id, None)
    execution = await execution_for(request, workspace, req.session_id)
    entry = _entry_for(req, registry, profile, workspace, execution)

    if not RuntimePort(entry.runtime).resumable:
        raise http_error(ErrorCode.RUNTIME_NOT_RESUMABLE)

    if not store.resolve(run_id, now=utc_now()):
        raise http_error(ErrorCode.ALREADY_RESOLVED)

    settings = settings_of(request)
    lease = await hold(
        registry,
        entry,
        factory=run_tracker_factory_of(request),
        profile_key=profile.key,
        settings=settings,
        attach_run_id=run_id,
    )
    return StreamingResponse(
        resume_turn(
            lease=lease,
            port=RuntimePort(entry.runtime),
            store=store,
            limits=RunLimits.from_policy(settings.stream),
            decisions=decisions,
        ),
        media_type=SSE_MEDIA_TYPE,
        headers=dict(SSE_HEADERS),
    )


def _profile_or_4xx(req: ConfirmRequest, row: PendingRun) -> PermissionProfile:
    if not req.permission:
        return _profile_for_run(row)
    return profile_or_403(req.permission)


def _entry_for(
    req: ConfirmRequest,
    registry: SessionRegistry,
    profile: PermissionProfile,
    workspace: object | None = None,
    execution: object | None = None,
) -> SessionEntry:
    if req.permission:
        entry, _applied = registry.switch(
            req.session_id,
            profile,
            workspace=workspace,
            execution=execution,
            agent_key=_live_agent_key(registry, req.session_id),
        )
        if entry.lock.locked():
            raise http_error(ErrorCode.SESSION_BUSY)
        return entry
    return claim_entry(
        registry,
        profile,
        req.session_id,
        workspace=workspace,
        execution=execution,
        agent_key=_live_agent_key(registry, req.session_id),
    )


def _live_agent_key(registry: SessionRegistry, session_id: str) -> str:
    entry = registry.peek(session_id)
    return entry.agent_key if entry is not None else ""
