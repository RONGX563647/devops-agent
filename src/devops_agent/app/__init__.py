from __future__ import annotations

from typing import Any

from devops_agent.app.main import create_app as create_app
from devops_agent.app.main import select_runtime as select_runtime
from devops_agent.conversation.ports import AgentRuntime
from devops_agent.conversation.runtime.bootstrap import describe_runtime

__all__ = ["app", "create_app", "runtime_status", "select_runtime"]

_app: Any = None


def _instance() -> Any:
    global _app
    if _app is None:
        _app = create_app()
    return _app


def __getattr__(name: str) -> Any:
    if name == "app":
        return _instance()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def runtime_status(runtime: AgentRuntime | None = None) -> dict[str, str]:
    current = _instance().state.runtime if runtime is None else runtime
    return describe_runtime(current)
