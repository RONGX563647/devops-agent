"""执行目标 —— 一次装配所需的全部执行面信息（双路径视图的唯一来源）。

`host_workdir` 是挂载 / 审计 / 文件归属的真实来源；`tool_workdir` 是模型与工具
看见的路径。local 模式两者相同；docker 模式宿主目录挂在 `/workspace`，模型只
能写容器内路径，而权限与审计仍以宿主路径为准。opensandbox 没有 bind mount：
沙箱内 `/workspace` 才是文件唯一所在，宿主目录降级为稳定键与审计标签。

这两条视图必须由同一个对象给出，否则会出现「提示词说 /workspace、权限只认宿主
目录」这种看起来对、文件就是找不到的偏差。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from agentscope.tool import BackendBase
from agentscope.workspace import DockerWorkspace, OpenSandboxWorkspace, WorkspaceBase

from devops_agent.contract import shell_name

# 容器 / 沙箱内的工作目录固定为 /workspace；shell 固定 /bin/sh。
CONTAINER_WORKDIR = "/workspace"
CONTAINER_SHELL = "/bin/sh"

# 容器内的 glob helper：与镜像的 `GATEWAY_HOME` 同源（`docker/sandbox.Dockerfile`
# 把两个脚本烘焙到 `/root/.agentscope`，未烘焙的镜像由 bootstrap 写同一位置）。
# 这是兜底值，正常路径由 workspace 自己给出。
CONTAINER_GLOB_HELPER = "/root/.agentscope/_glob_helper.py"

# 隔离级别：前端必须同时展示它与 mode，否则会把 local 当成沙箱。
_ISOLATION: dict[str, str] = {
    "local": "none",
    "docker": "container",
    "opensandbox": "remote",
}


def isolation_of(mode: str) -> str:
    """把生效模式映射成隔离级别；未知模式按无隔离处理。"""
    return _ISOLATION.get(mode, "none")


@dataclass(frozen=True, slots=True)
class ExecutionTarget:
    """一次装配实际生效的执行面。

    Attributes:
        mode: 实际生效模式（不是请求模式）——`auto` 回落时这里是 `local`。
        host_workdir: 挂载 / 审计使用的宿主目录；opensandbox 下仅作稳定键。
        tool_workdir: 模型与工具看到的路径（远程后端恒为 `/workspace`）。
        backend: 工具执行原语，来自已初始化的 workspace。
        shell: 系统提示里告知模型的 shell 语法。
        workspace: 已初始化的 workspace 句柄（关闭时用）。
        degraded_reason: 回落本机时的原因；正常为空串。
        sandbox_id: 远程沙箱实例标识（opensandbox 才有；未知时为空串）。
        init_ms: `ensure()` 创建 / 初始化耗时，用于验证预配置镜像的收益。
        isolation: 隔离级别（none / container / remote），由本模块唯一给出。
        glob_helper_path: 容器内 `_glob_helper.py` 路径；local 为空串（回落到
            宿主自带的那份）。
    """

    mode: Literal["local", "docker", "opensandbox"]
    host_workdir: Path
    tool_workdir: str
    backend: BackendBase
    shell: str
    workspace: WorkspaceBase | None = None
    degraded_reason: str = ""
    sandbox_id: str = ""
    init_ms: int = 0
    isolation: str = "none"
    glob_helper_path: str = ""

    @property
    def uses_shared_backend(self) -> bool:
        """docker / opensandbox 共用无状态 backend；local 逐工具新建。"""
        return self.mode != "local"

    @property
    def is_docker(self) -> bool:
        """是否运行在 Docker 容器内（保留给只关心 docker 的既有调用）。"""
        return self.mode == "docker"

    def backend_factory(self) -> BackendBase:
        """返回工具共享的 backend。

        远程后端的 backend 无会话状态，六个工具共用同一实例即可；local 模式不走
        这里（保持既有 `_WorkdirBackend` 逐工具实例的语义）。
        """
        return self.backend


def _glob_helper_path(workspace: WorkspaceBase) -> str:
    """容器内 glob helper 路径（沙箱侧，不是宿主路径）。

    框架只在私有属性 `_glob_helper_path` 上暴露这个值 —— 它自己装配工具时读的
    也是这一处；本仓库不走 `workspace.list_tools()`，所以在这里等价地取一次。
    取不到就回落到镜像烘焙位置：宁可猜一个容器内路径，也不能让 `Glob` 退回
    `importlib.resources` 解析出的**宿主**路径（在 Linux 容器里等于必失败）。
    """
    try:
        value = getattr(workspace, "_glob_helper_path", "")
    except (AttributeError, RuntimeError):
        return CONTAINER_GLOB_HELPER
    return value if isinstance(value, str) and value else CONTAINER_GLOB_HELPER


def build_target(
    workspace: WorkspaceBase,
    host_workdir: Path,
    degraded_reason: str = "",
    init_ms: int = 0,
    tool_workdir: str = "",
) -> ExecutionTarget:
    """按 workspace 真实类型生成执行目标（不按请求模式猜）。

    `OpenSandboxWorkspace` 不是 `DockerWorkspace` 的子类
    （MRO：OpenSandboxWorkspace → SandboxedWorkspaceBase → WorkspaceBase），
    因此必须先判 opensandbox，否则会被误判为 local。

    `tool_workdir` 只对 opensandbox 生效：绑定了工作区时它是 seed 后的
    `/workspace/repo`（或会话工作树），未绑定时保持 `/workspace`。
    docker 的挂载点与 local 的宿主目录都由后端事实决定，不接受覆盖 ——
    允许覆盖会让「提示词说 A、挂载在 B」重新变成可能。
    """
    if isinstance(workspace, OpenSandboxWorkspace):
        return ExecutionTarget(
            mode="opensandbox",
            host_workdir=host_workdir,
            tool_workdir=tool_workdir or CONTAINER_WORKDIR,
            backend=workspace.get_backend(),
            shell=CONTAINER_SHELL,
            workspace=workspace,
            degraded_reason=degraded_reason,
            sandbox_id=workspace.sandbox_id or "",
            init_ms=init_ms,
            isolation=isolation_of("opensandbox"),
            glob_helper_path=_glob_helper_path(workspace),
        )
    if isinstance(workspace, DockerWorkspace):
        return ExecutionTarget(
            mode="docker",
            host_workdir=host_workdir,
            tool_workdir=CONTAINER_WORKDIR,
            backend=workspace.get_backend(),
            shell=CONTAINER_SHELL,
            workspace=workspace,
            degraded_reason=degraded_reason,
            init_ms=init_ms,
            isolation=isolation_of("docker"),
            glob_helper_path=_glob_helper_path(workspace),
        )
    return ExecutionTarget(
        mode="local",
        host_workdir=host_workdir,
        tool_workdir=str(host_workdir),
        backend=workspace.get_backend(),
        shell=shell_name(),
        workspace=workspace,
        degraded_reason=degraded_reason,
        init_ms=init_ms,
        isolation=isolation_of("local"),
    )


__all__ = [
    "CONTAINER_GLOB_HELPER",
    "CONTAINER_SHELL",
    "CONTAINER_WORKDIR",
    "ExecutionTarget",
    "build_target",
    "isolation_of",
]
