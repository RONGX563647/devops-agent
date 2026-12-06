"""工作区领域（SPEC-0021）—— 一工作区一代码库，共享长期记忆、隔离会话。

本包不 import agentscope，也不反向依赖 gateway：领域与存储可以在无框架环境里单测。
"""

from devops_agent.workspace.adapters.bindings import (
    execution_for as execution_for,
)
from devops_agent.workspace.adapters.bindings import (
    resolve_workspace as resolve_workspace,
)
from devops_agent.workspace.adapters.bindings import (
    workspace_service_of as workspace_service_of,
)
from devops_agent.workspace.adapters.sandbox_runtime import sync_workspace as sync_workspace
from devops_agent.workspace.errors import WorkspaceError
from devops_agent.workspace.models import (
    RepoInfo,
    Repository,
    Workspace,
    WorkspaceRef,
    WorkspaceSandbox,
    WorkspaceSession,
)
from devops_agent.workspace.sandbox import health as sandbox_health
from devops_agent.workspace.service import WorkspaceService

__all__ = [
    "RepoInfo",
    "Repository",
    "Workspace",
    "WorkspaceError",
    "WorkspaceRef",
    "WorkspaceSandbox",
    "WorkspaceService",
    "WorkspaceSession",
    "execution_for",
    "resolve_workspace",
    "sandbox_health",
    "sync_workspace",
    "workspace_service_of",
]
