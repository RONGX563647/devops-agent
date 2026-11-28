"""执行模块：本地/Docker/OpenSandbox 执行面与子进程兼容。

职责（不变量）：

- `boundary` 构造各类工作区，`manager` 负责模式选择与降级，`target` 描述本轮执行目标；
- `subprocess_compat` 只在需要的平台上安装兼容层；
- 本包是唯一允许接触 agentscope workspace 的执行面，其他模块通过 `ExecutionTarget` 消费。

明确不做：会话编排、权限判定、工具装配。
"""

from __future__ import annotations

from devops_agent.execution.adapters.capability_runner import (
    LocalCapabilityRunner as LocalCapabilityRunner,
)
from devops_agent.execution.adapters.capability_runner import (
    SandboxCapabilityRunner as SandboxCapabilityRunner,
)
from devops_agent.execution.boundary import (
    build_docker_workspace as build_docker_workspace,
)
from devops_agent.execution.boundary import (
    build_local_workspace as build_local_workspace,
)
from devops_agent.execution.boundary import (
    build_opensandbox_workspace as build_opensandbox_workspace,
)
from devops_agent.execution.manager import (
    SandboxManager as SandboxManager,
)
from devops_agent.execution.manager import (
    SandboxUnavailable as SandboxUnavailable,
)
from devops_agent.execution.manager import (
    describe_failure as describe_failure,
)
from devops_agent.execution.subprocess_compat import (
    install as install,
)
from devops_agent.execution.subprocess_compat import (
    report as report,
)
from devops_agent.execution.target import (
    ExecutionTarget as ExecutionTarget,
)
from devops_agent.execution.target import (
    build_target as build_target,
)
from devops_agent.execution.target import (
    isolation_of as isolation_of,
)

__all__ = [
    "ExecutionTarget",
    "LocalCapabilityRunner",
    "SandboxCapabilityRunner",
    "SandboxManager",
    "SandboxUnavailable",
    "build_docker_workspace",
    "build_local_workspace",
    "build_opensandbox_workspace",
    "build_target",
    "describe_failure",
    "install",
    "isolation_of",
    "report",
]
