from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from agentscope.tool import LocalBackend
from agentscope.workspace import OpenSandboxWorkspace

from devops_agent.execution.boundary import build_docker_workspace, build_local_workspace
from devops_agent.execution.target import CONTAINER_SHELL, CONTAINER_WORKDIR, build_target


def _fake_docker(host: Path):
    workspace = build_docker_workspace(host_workdir=str(host))
    workspace._backend = LocalBackend()  # noqa: SLF001 - 测试替身
    return workspace


def _fake_opensandbox(host: Path):
    workspace = OpenSandboxWorkspace(image="fake:1")
    workspace._backend = LocalBackend()  # noqa: SLF001 - 测试替身

    workspace._sandbox = SimpleNamespace(id="sbx-1")  # noqa: SLF001 - 测试替身
    return workspace


def test_local_target_maps_host_path(tmp_path: Path) -> None:
    workspace = build_local_workspace(str(tmp_path))
    target = build_target(workspace, tmp_path)

    assert target.mode == "local"
    assert target.tool_workdir == str(tmp_path)
    assert target.is_docker is False
    assert target.uses_shared_backend is False
    assert target.shell
    assert target.degraded_reason == ""
    assert target.init_ms == 0


def test_docker_target_maps_container_path(tmp_path: Path) -> None:
    workspace = _fake_docker(tmp_path)
    target = build_target(workspace, tmp_path, degraded_reason="")

    assert target.mode == "docker"
    assert target.tool_workdir == CONTAINER_WORKDIR
    assert target.shell == CONTAINER_SHELL
    assert target.is_docker is True
    assert target.uses_shared_backend is True
    assert target.host_workdir == tmp_path

    assert target.backend_factory() is target.backend


def test_opensandbox_target_maps_container_path(tmp_path: Path) -> None:
    workspace = _fake_opensandbox(tmp_path)
    target = build_target(workspace, tmp_path, init_ms=1234)

    assert target.mode == "opensandbox"
    assert target.tool_workdir == CONTAINER_WORKDIR
    assert target.shell == CONTAINER_SHELL
    assert target.is_docker is False
    assert target.uses_shared_backend is True
    assert target.sandbox_id == "sbx-1"
    assert target.init_ms == 1234
    assert target.backend_factory() is target.backend


def test_degraded_target_keeps_reason(tmp_path: Path) -> None:
    workspace = build_local_workspace(str(tmp_path))
    target = build_target(workspace, tmp_path, degraded_reason="docker_unavailable: no daemon")

    assert target.mode == "local"
    assert "docker_unavailable" in target.degraded_reason
