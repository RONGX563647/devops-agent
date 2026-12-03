"""工作区请求依赖 —— 只依赖 config 与 workspace，不拉进 runtime/agentscope。

单独成模块的原因：工作区路由应能在无框架环境里单测，而 `deps.py` 为了会话注册表
必须 import runtime（进而 import agentscope）。这里保持叶子，`deps.py` 再转出。
"""

from __future__ import annotations

from typing import Any

from fastapi import Request

from devops_agent.config import load_workspace
from devops_agent.contract import workspace_http
from devops_agent.workspace.adapters.sandbox_runtime import prepare
from devops_agent.workspace.errors import WorkspaceError
from devops_agent.workspace.models import WorkspaceRef
from devops_agent.workspace.service import WorkspaceService


def workspace_service_of(request: Request) -> WorkspaceService:
    """取工作区服务：`app.state.workspace_service` 可注入（测试 / 部署自定义）。"""
    found = getattr(request.app.state, "workspace_service", None)
    if isinstance(found, WorkspaceService):
        return found
    return WorkspaceService(load_workspace())


def resolve_workspace(
    request: Request, session_id: str, requested_id: str | None
) -> WorkspaceRef | None:
    """解析本轮执行目录：开关关或未绑定都回落到旧路径（SPEC-0021 §6.1）。"""
    service = workspace_service_of(request)
    if not service.policy.enabled:
        return None
    try:
        return service.resolve(session_id, requested_id)
    except WorkspaceError as exc:
        raise workspace_http(exc.code) from None


async def execution_for(
    request: Request, workspace: WorkspaceRef | None, session_id: str = ""
) -> Any | None:
    """把工作区根换成该目录的执行面；未绑定返回 None（沿用启动期执行面）。

    为什么必须单独传执行面：运行时装配时一旦拿到 `execution`，就整体以它的
    `host_workdir` 为准、把 `workdir` 参数丢掉，于是「绑了工作区、还是在启动期
    的目录里跑」。执行面按目录缓存，所以每个工作区各取一份即可，不重复初始化。

    目录不存在时直接 409：执行面会「按需创建」目录，放任下去会得到一个空工作区，
    表现为「我明明 clone 过，怎么什么都没有」。

    `session_id` 只在远端沙箱模式下有意义：它决定本会话用哪棵工作树。传空串
    时退回仓库根（诊断 / 没有会话上下文的调用）。
    """
    if workspace is None:
        return None
    manager = getattr(request.app.state, "sandbox_manager", None)
    if manager is None:
        return None
    return await prepare(request, workspace, session_id)


__all__ = ["execution_for", "resolve_workspace", "workspace_service_of"]
