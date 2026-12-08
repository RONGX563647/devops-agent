from __future__ import annotations

import importlib.util
import shutil
import subprocess

from devops_agent.config import SandboxPolicy
from devops_agent.execution.failures import FailureCode

_PROBE_TIMEOUT_S = 5.0

_OPENSANDBOX_MARKERS: tuple[tuple[tuple[str, ...], FailureCode], ...] = (
    (
        (
            "all connection attempts failed",
            "network connectivity error",
            "connection refused",
            "failed to establish a new connection",
            "winerror 10061",
            "actively refused",
            "积极拒绝",
        ),
        FailureCode.ENDPOINT_UNREACHABLE,
    ),
    (("<html", "<!doctype html", "<head>"), FailureCode.ENDPOINT_CONFLICT),
    (("bootstrap",), FailureCode.BOOTSTRAP_FAILED),
    (("401", "403", "auth", "unauthorized", "permission"), FailureCode.AUTH_FAILED),
    (("image", "manifest"), FailureCode.IMAGE_UNAVAILABLE),
)


def docker_available() -> tuple[bool, str]:
    if shutil.which("docker") is None:
        return False, f"{FailureCode.DOCKER_UNAVAILABLE}: 未找到 docker 命令"
    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=_PROBE_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{FailureCode.DOCKER_UNAVAILABLE}: {type(exc).__name__}: {exc}"
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "").strip().splitlines()
        detail = tail[-1] if tail else f"exit {result.returncode}"
        return False, f"{FailureCode.DOCKER_UNAVAILABLE}: {detail}"
    return True, ""


def opensandbox_available(policy: SandboxPolicy) -> tuple[bool, str]:
    if importlib.util.find_spec("opensandbox") is None:
        return False, (
            f"{FailureCode.PACKAGE_MISSING}: 未安装 opensandbox（pip install -e '.[opensandbox]'）"
        )
    if not policy.opensandbox.domain:
        return False, f"{FailureCode.ENDPOINT_MISSING}: 未配置 sandbox.opensandbox.domain"
    return True, ""


def classify(exc: BaseException, mode: str) -> FailureCode:
    text = f"{type(exc).__name__}: {exc}".lower()
    if "timeout" in text or "timed out" in text:
        return FailureCode.TIMEOUT
    if mode == "opensandbox":
        return _classify_opensandbox(text)
    if "image" in text or "build" in text:
        return FailureCode.IMAGE_BUILD_FAILED
    return FailureCode.START_FAILED


def _classify_opensandbox(text: str) -> FailureCode:
    for markers, code in _OPENSANDBOX_MARKERS:
        if any(marker in text for marker in markers):
            return code
    return FailureCode.START_FAILED


__all__ = [
    "classify",
    "docker_available",
    "opensandbox_available",
]
