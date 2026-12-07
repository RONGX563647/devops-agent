from __future__ import annotations

from pathlib import Path

import pytest

from devops_agent.permission.compile import WORKDIRS_ENV, compile_context
from devops_agent.permission.model import PROFILES


def test_docker_workdir_is_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(WORKDIRS_ENV, raising=False)
    context = compile_context(PROFILES["workspace"], workdir="/workspace")
    assert "/workspace" in context.working_directories


def test_container_workdir_keeps_its_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(WORKDIRS_ENV, raising=False)
    dirs = compile_context(PROFILES["workspace"], workdir="/workspace/").working_directories
    assert list(dirs) == ["/workspace"]
    assert not Path(next(iter(dirs))).drive


def test_container_workdir_from_env_is_verbatim(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(WORKDIRS_ENV, "/data")
    dirs = compile_context(PROFILES["workspace"]).working_directories
    assert list(dirs) == ["/data"]
    assert not Path(next(iter(dirs))).drive


def test_host_workdir_is_still_resolved(tmp_path: Path) -> None:
    dirs = compile_context(PROFILES["workspace"], workdir=tmp_path / "sub" / "..")
    assert list(dirs.working_directories) == [str(tmp_path.resolve())]


def test_host_workdir_is_not_registered_in_docker_mode(tmp_path: Path) -> None:
    assert (
        str(tmp_path)
        not in compile_context(PROFILES["workspace"], workdir="/workspace").working_directories
    )


def test_env_workdirs_still_merge(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(WORKDIRS_ENV, str(tmp_path))
    context = compile_context(PROFILES["workspace"], workdir="/workspace")
    assert str(tmp_path) in context.working_directories
    assert "/workspace" in context.working_directories
