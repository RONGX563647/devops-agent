"""执行目标：local/docker/opensandbox 的路径与 shell 映射。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from agentscope.tool import LocalBackend
from agentscope.workspace import OpenSandboxWorkspace

from devops_agent.execution.boundary import build_docker_workspace, build_local_workspace
from devops_agent.execution.target import (
    CONTAINER_GLOB_HELPER,
    CONTAINER_SHELL,
    CONTAINER_WORKDIR,
    build_target,
)


class _PosixBackend(LocalBackend):
    """容器内 backend 的替身：`join_path` 按 POSIX 拼。

    宿主 `LocalBackend` 在 Windows 上会拼出反斜杠，用来验容器路径会把断言测歪。
    """

    def join_path(self, path: str, *paths: str) -> str:
        return "/".join([path.rstrip("/"), *(part.strip("/") for part in paths)])


def _fake_docker(host: Path, backend: LocalBackend | None = None):
    """构造一个未真正启动的 DockerWorkspace，并塞入可用 backend。

    `DockerWorkspace` 的 `_backend` 由 `initialize()` 设置；单测不触 Docker，
    因此直接注入一个本地 backend 只为让 `get_backend()` 可用。
    """
    workspace = build_docker_workspace(host_workdir=str(host))
    workspace._backend = backend or LocalBackend()  # noqa: SLF001 - 测试替身
    return workspace


def _fake_opensandbox(host: Path, backend: LocalBackend | None = None):
    """构造未启动的 OpenSandboxWorkspace，并注入 backend / sandbox id。"""
    workspace = OpenSandboxWorkspace(image="fake:1")
    workspace._backend = backend or LocalBackend()  # noqa: SLF001 - 测试替身
    # sandbox_id 是公开属性，内部读 _sandbox.id；这里只伪造句柄，不碰实现字段逻辑。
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
    # docker 模式六个工具共享同一个 backend
    assert target.backend_factory() is target.backend


def test_opensandbox_target_maps_container_path(tmp_path: Path) -> None:
    """OpenSandboxWorkspace 不是 DockerWorkspace 子类，必须单独分派。"""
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


def test_container_targets_carry_the_sandbox_glob_helper(tmp_path: Path) -> None:
    """容器模式必须给出沙箱内的 helper 路径；local 留空（用宿主那份）。

    回归点：`tooling/catalog` 自己构造 `Glob` 时不传路径，框架就会退回
    `importlib.resources` 解析的宿主路径，容器里必然找不到脚本。
    """
    local = build_target(build_local_workspace(str(tmp_path)), tmp_path)
    assert local.glob_helper_path == ""

    docker = build_target(_fake_docker(tmp_path, _PosixBackend()), tmp_path)
    sandbox = build_target(_fake_opensandbox(tmp_path, _PosixBackend()), tmp_path)
    for target in (docker, sandbox):
        assert target.glob_helper_path == CONTAINER_GLOB_HELPER
        assert target.glob_helper_path.startswith("/")


def test_glob_helper_falls_back_when_the_workspace_gives_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """取不到沙箱侧路径时宁可猜镜像位置，也不能退回宿主路径。"""
    workspace = _fake_docker(tmp_path, _PosixBackend())
    monkeypatch.setattr(
        type(workspace),
        "_glob_helper_path",
        property(lambda self: ""),
        raising=False,
    )
    target = build_target(workspace, tmp_path)

    assert target.glob_helper_path == CONTAINER_GLOB_HELPER
