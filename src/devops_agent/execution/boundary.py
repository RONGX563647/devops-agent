from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from agentscope.workspace import DockerWorkspace, LocalWorkspace, OpenSandboxWorkspace

from devops_agent.config import env_str

OSB_API_KEY_ENV = "DEVOPS_AGENT_SANDBOX_OSB_API_KEY"


def build_local_workspace(
    workdir: str,
    skill_paths: Sequence[str] | None = None,
) -> LocalWorkspace:
    return LocalWorkspace(workdir=workdir, skill_paths=list(skill_paths) if skill_paths else None)


def build_docker_workspace(
    base_image: str = "python:3.11-slim",
    host_workdir: str | None = None,
    env: dict[str, str] | None = None,
    *,
    extra_pip: Sequence[str] | None = None,
    gateway_port: int = 5600,
) -> DockerWorkspace:
    return DockerWorkspace(
        base_image=base_image,
        host_workdir=host_workdir,
        env=env,
        extra_pip=list(extra_pip) if extra_pip else None,
        gateway_port=gateway_port,
    )


def opensandbox_workspace_id(host_workdir: str) -> str:

    resolved = str(Path(host_workdir).expanduser().resolve())
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()
    return f"devops-agent-{digest[:16]}"


def _network_policy(raw: dict[str, object]) -> Any:
    if not raw:
        return None
    from opensandbox.models.sandboxes import NetworkPolicy

    kwargs: dict[str, Any] = dict(raw)
    return NetworkPolicy(**kwargs)


def build_opensandbox_workspace(
    *,
    workspace_id: str,
    image: str = "python:3.11-slim",
    domain: str = "",
    protocol: Literal["http", "https"] = "https",
    request_timeout_seconds: float = 60.0,
    timeout_seconds: int = 1800,
    gateway_port: int = 5600,
    env: dict[str, str] | None = None,
    extra_pip: Sequence[str] | None = None,
    resource: dict[str, str] | None = None,
    network_policy: dict[str, object] | None = None,
    entrypoint: Sequence[str] | None = None,
) -> OpenSandboxWorkspace:
    return OpenSandboxWorkspace(
        workspace_id=workspace_id,
        image=image,
        api_key=env_str(OSB_API_KEY_ENV, ""),
        domain=domain,
        protocol=protocol,
        request_timeout_seconds=request_timeout_seconds,
        timeout_seconds=timeout_seconds,
        gateway_port=gateway_port,
        env=dict(env) if env else None,
        extra_pip=list(extra_pip) if extra_pip else None,
        resource=dict(resource) if resource else None,
        network_policy=_network_policy(network_policy or {}),
        entrypoint=list(entrypoint) if entrypoint else None,
    )


__all__ = [
    "OSB_API_KEY_ENV",
    "build_docker_workspace",
    "build_local_workspace",
    "build_opensandbox_workspace",
    "opensandbox_workspace_id",
]
