"""会话 HTTP 面：流式、确认、会话、健康、上下文与模型参数端点。"""

from __future__ import annotations

from devops_agent.conversation.adapters.http.confirm import router as confirm_router
from devops_agent.conversation.adapters.http.context import router as context_router
from devops_agent.conversation.adapters.http.health import router as health_router
from devops_agent.conversation.adapters.http.model_config import (
    router as model_config_router,
)
from devops_agent.conversation.adapters.http.sessions import router as session_router
from devops_agent.conversation.adapters.http.stream import router as stream_router

__all__ = [
    "confirm_router",
    "context_router",
    "health_router",
    "model_config_router",
    "session_router",
    "stream_router",
]
