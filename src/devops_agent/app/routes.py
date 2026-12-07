from __future__ import annotations

from fastapi import APIRouter, FastAPI

from devops_agent.capability.adapters.http import router as capability_router
from devops_agent.config.adapters.http import router as config_router
from devops_agent.conversation.http import (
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
from devops_agent.execution.adapters.http import router as sandbox_router
from devops_agent.input.adapters.http import router as attachments_router
from devops_agent.memory.adapters.http import router as memory_router
from devops_agent.model.adapters.http import router as providers_router
from devops_agent.security.adapters.http import router as secrets_router
from devops_agent.telemetry.adapters.http import router as observability_router
from devops_agent.tooling.adapters.http import router as tools_router
from devops_agent.workflow.adapters.http import router as workflow_router
from devops_agent.workspace.adapters.http import router as workspace_router

_BUSINESS_ROUTES: tuple[APIRouter, ...] = (
    observability_router,
    sandbox_router,
    openjudge_router,
    openjudge_edit_router,
    memory_eval_router,
    attachments_router,
    secrets_router,
    tools_router,
    context_router,
    providers_router,
    model_config_router,
    config_router,
    memory_router,
    workspace_router,
    capability_router,
    workflow_router,
)


_GATEWAY_ROUTES: tuple[APIRouter, ...] = (
    health_router,
    stream_router,
    confirm_router,
    session_router,
)

ROUTES: tuple[APIRouter, ...] = _BUSINESS_ROUTES + _GATEWAY_ROUTES


def install_routes(app: FastAPI) -> None:
    for router in ROUTES:
        app.include_router(router)


__all__ = ["ROUTES", "install_routes"]
