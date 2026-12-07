from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from devops_agent.config import UnknownAgent, load_agent
from devops_agent.contract import REQUEST_ID_HEADER, SSE_HEADERS, SSE_MEDIA_TYPE
from devops_agent.conversation.application.lease import open_lease
from devops_agent.conversation.application.orchestrate import RunLimits, run_turn
from devops_agent.conversation.application.ports import RuntimePort
from devops_agent.conversation.http.payloads import RunRequest
from devops_agent.conversation.http.request_context import (
    execution_for,
    pending_store_of,
    profile_or_403,
    registry_of,
    resolve_workspace,
    run_tracker_factory_of,
    sandbox_ready,
    settings_of,
    with_end_sync,
)
from devops_agent.execution import isolation_of

router = APIRouter()


def _execution_meta(execution: object | None) -> dict[str, object] | None:
    if execution is None:
        return None
    mode = str(getattr(execution, "mode", "local"))
    reason = str(getattr(execution, "degraded_reason", ""))
    code = reason.split(":", 1)[0].strip() if reason else ""
    return {
        "mode": mode,
        "effective": mode,
        "isolation": isolation_of(mode),
        "degraded": bool(reason),
        "code": code,
    }


def _agent_or_4xx(agent_id: str | None) -> str:
    try:
        return load_agent(agent_id).key
    except UnknownAgent as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "agent_not_found", "agent_id": exc.key},
        ) from None


@router.post("/run/stream")
async def run_stream(
    req: RunRequest,
    request: Request,
    x_request_id: str | None = Header(default=None, alias=REQUEST_ID_HEADER),
) -> StreamingResponse:
    """SSE 流式端点：实时推送事件，并同步把事件落库为 run + spans。

    1) 档位：未开放的档位直接 403，不降级照跑；
    2) 占住会话：重建实例 / 409 会话忙 / 抢锁，三件事都在返回响应前同步完成；
    3) 交给编排层：帧流由 run.run_turn 生产，这里只负责装进响应。
    """

    sandbox_ready(request)

    profile = profile_or_403(req.permission)
    agent_key = _agent_or_4xx(req.agent_id)
    settings = settings_of(request)

    workspace = resolve_workspace(request, req.session_id, req.workspace_id)
    execution = await execution_for(request, workspace, req.session_id)
    meta = _execution_meta(execution or getattr(request.app.state, "execution", None))

    lease = await open_lease(
        registry_of(request),
        profile,
        req.session_id,
        factory=run_tracker_factory_of(request),
        web_search=req.web_search,
        settings=settings,
        request_id=x_request_id or "",
        workspace=workspace,
        execution=execution,
        agent_key=agent_key,
    )

    frames = with_end_sync(
        run_turn(
            lease=lease,
            port=RuntimePort(lease.entry.runtime),
            store=pending_store_of(request),
            limits=RunLimits.from_policy(settings.stream),
            session_id=req.session_id,
            user_input=req.user_input,
            attachments=req.attachments,
            meta=meta,
        ),
        request=request,
        workspace=workspace,
        session_id=req.session_id,
        execution=execution,
    )
    return StreamingResponse(
        frames,
        media_type=SSE_MEDIA_TYPE,
        headers=dict(SSE_HEADERS),
    )
