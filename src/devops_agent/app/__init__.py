"""组合根公共入口：`create_app` 与惰性 `app` 单例。

唯一允许同时 import 多个模块适配器的地方（D9）。

`app` 走 PEP 562 惰性构造：`import devops_agent.app` 只加载装配代码，不读 .env、
不建 FastAPI 实例。ASGI 入口（`uvicorn devops_agent.app:app`）第一次取属性时才
构造；测试只 import `create_app` 时也不会白白跑一遍装配。
"""

from __future__ import annotations

from typing import Any

from devops_agent.app.main import create_app as create_app
from devops_agent.app.main import select_runtime as select_runtime
from devops_agent.conversation.ports import AgentRuntime
from devops_agent.conversation.runtime.bootstrap import describe_runtime

__all__ = ["app", "create_app", "runtime_status", "select_runtime"]

_app: Any = None


def _instance() -> Any:
    """模块级单例；只在真正访问 `app` 时构造。"""
    global _app
    if _app is None:
        _app = create_app()
    return _app


def __getattr__(name: str) -> Any:
    """PEP 562：`devops_agent.app:app` 与 `from devops_agent.app import app` 共用。"""
    if name == "app":
        return _instance()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def runtime_status(runtime: AgentRuntime | None = None) -> dict[str, str]:
    """当前运行时的自述（兼容入口）。

    省略参数时读模块级 app 的运行时 —— 测试会替换 `app.state.runtime` 再断言这里。
    真正的实现只有 `bootstrap.describe_runtime` 一份，避免两处话术漂移。
    """
    current = _instance().state.runtime if runtime is None else runtime
    return describe_runtime(current)
