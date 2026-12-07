from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from agentscope.tool import BackendBase
from agentscope.workspace import DockerWorkspace, OpenSandboxWorkspace, WorkspaceBase

from devops_agent.contract import shell_name

CONTAINER_WORKDIR = "/workspace"
CONTAINER_SHELL = "/bin/sh"


_ISOLATION: dict[str, str] = {
    "local": "none",
    "docker": "container",
    "opensandbox": "remote",
}


def isolation_of(mode: str) -> str:
    return _ISOLATION.get(mode, "none")


@dataclass(frozen=True, slots=True)
class ExecutionTarget:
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

    @property
    def uses_shared_backend(self) -> bool:
        return self.mode != "local"

    @property
    def is_docker(self) -> bool:
        return self.mode == "docker"

    def backend_factory(self) -> BackendBase:
        return self.backend


def build_target(
    workspace: WorkspaceBase,
    host_workdir: Path,
    degraded_reason: str = "",
    init_ms: int = 0,
    tool_workdir: str = "",
) -> ExecutionTarget:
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
    "CONTAINER_SHELL",
    "CONTAINER_WORKDIR",
    "ExecutionTarget",
    "build_target",
    "isolation_of",
]
