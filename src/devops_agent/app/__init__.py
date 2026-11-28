"""组合根：创建 FastAPI 实例、装配运行时、注入端口与挂载路由。

唯一允许同时 import 多个模块适配器的地方（D9）。
"""

from __future__ import annotations

from devops_agent.app.main import app as app
from devops_agent.app.main import create_app as create_app
from devops_agent.app.main import runtime_status as runtime_status
from devops_agent.app.main import select_runtime as select_runtime

__all__ = ["app", "create_app", "runtime_status", "select_runtime"]
