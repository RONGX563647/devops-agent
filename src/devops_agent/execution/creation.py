from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path

from agentscope.workspace import WorkspaceBase

from devops_agent.config import SandboxPolicy
from devops_agent.execution.boundary import (
    build_docker_workspace,
    build_local_workspace,
    build_opensandbox_workspace,
    opensandbox_workspace_id,
)
from devops_agent.execution.failures import FailureCode, SandboxUnavailable
from devops_agent.execution.probes import classify
from devops_agent.execution.resolver import Mode
from devops_agent.execution.target import ExecutionTarget, build_target

logger = logging.getLogger(__name__)

WorkspaceFactory = Callable[..., WorkspaceBase]


def default_factory(
    mode: Mode, host_workdir: Path, policy: SandboxPolicy, bind_key: str = ""
) -> WorkspaceBase:
    if mode == "docker":
        docker = policy.docker
        return build_docker_workspace(
            base_image=docker.base_image,
            host_workdir=str(host_workdir),
            env=dict(docker.env),
            extra_pip=docker.extra_pip,
            gateway_port=docker.gateway_port,
        )
    if mode == "opensandbox":
        osb = policy.opensandbox
        return build_opensandbox_workspace(
            workspace_id=bind_key or opensandbox_workspace_id(str(host_workdir)),
            image=osb.image,
            domain=osb.domain,
            protocol=osb.protocol,
            request_timeout_seconds=osb.request_timeout_seconds,
            timeout_seconds=osb.timeout_seconds,
            gateway_port=osb.gateway_port,
            env=dict(osb.env),
            extra_pip=osb.extra_pip,
            resource=dict(osb.resource),
            network_policy=dict(osb.network_policy),
            entrypoint=osb.entrypoint,
        )
    return build_local_workspace(str(host_workdir))


def cache_key(
    policy: SandboxPolicy, mode: Mode, host: Path, *, bind_key: str = ""
) -> tuple[str, str, str]:
    if mode == "docker":
        image = policy.docker.base_image
    elif mode == "opensandbox":
        image = policy.opensandbox.image
    else:
        image = ""
    identity = bind_key if mode == "opensandbox" and bind_key else str(host)
    return mode, identity, image


async def safe_close(workspace: WorkspaceBase | None) -> None:
    if workspace is None:
        return
    try:
        await workspace.close()
    except Exception:  # noqa: BLE001 - 关闭失败不应掩盖真正的错误
        logger.warning("关闭执行面失败，容器可能残留", exc_info=True)


class WorkspaceCreator:
    def __init__(
        self,
        policy: SandboxPolicy,
        factory: Callable[..., WorkspaceBase] = default_factory,
    ) -> None:
        self.policy = policy
        self._factory = factory

    async def create(
        self,
        mode: Mode,
        host: Path,
        reason: str,
        *,
        bind_key: str = "",
        tool_workdir: str = "",
        bound: bool = False,
    ) -> ExecutionTarget:
        extra = {"bind_key": bind_key} if bind_key else {}
        workspace = self._factory(mode, host, self.policy, **extra)
        started = time.perf_counter()
        try:
            await workspace.initialize()
        except Exception as exc:  # noqa: BLE001 - 失败语义由配置决定
            await safe_close(workspace)
            return await self._recover(mode, host, reason, exc, bound=bound)
        init_ms = int((time.perf_counter() - started) * 1000)
        return build_target(
            workspace,
            host,
            degraded_reason=reason,
            init_ms=init_ms,
            tool_workdir=tool_workdir,
        )

    async def _recover(
        self,
        mode: Mode,
        host: Path,
        reason: str,
        exc: Exception,
        *,
        bound: bool,
    ) -> ExecutionTarget:
        if mode == "local":
            raise exc
        if bound:
            raise SandboxUnavailable(
                FailureCode.WORKSPACE_SANDBOX_REQUIRED,
                f"沙箱启动失败，且该工作区已绑定沙箱（不许回落本机）：{exc}",
            ) from exc
        code = classify(exc, mode)
        message = f"{code}: {exc}"
        if self.policy.required:
            raise SandboxUnavailable(code, str(exc)) from exc
        logger.warning("%s 执行面初始化失败，回落本机（%s）", mode, message)
        return await self.create("local", host, message)


__all__ = [
    "WorkspaceCreator",
    "WorkspaceFactory",
    "cache_key",
    "default_factory",
    "safe_close",
]
