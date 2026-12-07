from __future__ import annotations

import os
import subprocess

import pytest

from devops_agent.execution.manager import docker_available

_DAEMON_OK, _DAEMON_WHY = docker_available()
pytestmark = pytest.mark.skipif(not _DAEMON_OK, reason=f"docker daemon 不可用（{_DAEMON_WHY}）")

_FAST_PATH_SCRIPT = (
    "test -f /root/.agentscope/_mcp_gateway_app.py && "
    "test -f /root/.agentscope/_glob_helper.py && "
    "test -x /root/.agentscope/.venv/bin/python && "
    "python3 /root/.agentscope/_glob_helper.py --pattern='**/*' --base-dir=/workspace "
    ">/dev/null && "
    "rg --version >/dev/null && pwd"
)

_TOOLCHAIN_SCRIPT = (
    "python3 -m pip --version >/dev/null && "
    "pytest --version >/dev/null && "
    "ruff --version >/dev/null && "
    "mypy --version >/dev/null && "
    "vulture --version >/dev/null && "
    "radon --version >/dev/null && "
    "lint-imports --help >/dev/null && "
    "node --version >/dev/null && npm --version >/dev/null && "
    "sqlite3 --version >/dev/null && jq --version >/dev/null && "
    "make --version >/dev/null && fd --version >/dev/null"
)


def _image() -> str:
    image = os.environ.get("DEVOPS_AGENT_SANDBOX_IMAGE")
    if not image:
        pytest.skip("设置 DEVOPS_AGENT_SANDBOX_IMAGE 后运行镜像 smoke")
    return image


def test_prebuilt_image_has_gateway_fast_path() -> None:
    result = subprocess.run(
        ["docker", "run", "--rm", _image(), "sh", "-c", _FAST_PATH_SCRIPT],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("/workspace")


def test_prebuilt_image_has_repo_dev_toolchain() -> None:
    result = subprocess.run(
        ["docker", "run", "--rm", _image(), "sh", "-c", _TOOLCHAIN_SCRIPT],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
