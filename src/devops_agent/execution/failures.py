from __future__ import annotations

from enum import StrEnum


class FailureCode(StrEnum):
    UNAVAILABLE = "sandbox_unavailable"
    IMAGE_BUILD_FAILED = "sandbox_image_build_failed"
    START_FAILED = "sandbox_start_failed"
    TIMEOUT = "sandbox_timeout"
    PACKAGE_MISSING = "sandbox_package_missing"
    ENDPOINT_MISSING = "sandbox_endpoint_missing"
    AUTH_FAILED = "sandbox_auth_failed"
    IMAGE_UNAVAILABLE = "sandbox_image_unavailable"
    BOOTSTRAP_FAILED = "sandbox_bootstrap_failed"
    INITIALIZING = "sandbox_initializing"
    ENDPOINT_UNREACHABLE = "sandbox_endpoint_unreachable"
    ENDPOINT_CONFLICT = "sandbox_endpoint_conflict"
    WORKSPACE_SANDBOX_REQUIRED = "workspace_sandbox_required"
    DOCKER_UNAVAILABLE = "docker_unavailable"


_FAILURE_HINTS: dict[str, tuple[str, bool]] = {
    FailureCode.DOCKER_UNAVAILABLE: ("安装 Docker 或启动 Docker Desktop 后重试", True),
    FailureCode.UNAVAILABLE: ("安装 Docker 或启动 Docker Desktop 后重试", True),
    FailureCode.IMAGE_BUILD_FAILED: ("更换 sandbox.docker.base_image 或检查镜像仓库凭据", True),
    FailureCode.START_FAILED: ("检查端口占用、内存与镜像入口", True),
    FailureCode.TIMEOUT: ("提高超时时间或检查网络", True),
    FailureCode.PACKAGE_MISSING: ("pip install -e '.[opensandbox]'", False),
    FailureCode.ENDPOINT_MISSING: ("设置 sandbox.opensandbox.domain", False),
    FailureCode.AUTH_FAILED: ("设置 DEVOPS_AGENT_SANDBOX_OSB_API_KEY", False),
    FailureCode.IMAGE_UNAVAILABLE: ("更换 sandbox.opensandbox.image", True),
    FailureCode.BOOTSTRAP_FAILED: ("使用黄金镜像或检查 bootstrap 脚本", True),
    FailureCode.ENDPOINT_UNREACHABLE: (
        "OpenSandbox 服务端不可达：确认它已启动，且 sandbox.opensandbox.domain 指向它",
        True,
    ),
    FailureCode.ENDPOINT_CONFLICT: (
        "domain 指向的端口不是 OpenSandbox 服务（返回了网页）："
        "端口可能被别的服务占用，换一个端口或改 sandbox.opensandbox.domain",
        True,
    ),
    FailureCode.INITIALIZING: ("执行环境正在初始化，请稍后重试", True),
    FailureCode.WORKSPACE_SANDBOX_REQUIRED: (
        "工作区已绑定沙箱，沙箱不可用时不会回落到宿主目录；恢复沙箱后重试",
        True,
    ),
}


class SandboxUnavailable(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}" if message else code)


def hint_for(code: str) -> tuple[str, bool]:
    return _FAILURE_HINTS.get(code, ("", True))


def describe_failure(code: str, detail: str = "") -> dict[str, object]:
    hint, retryable = hint_for(code)
    return {
        "code": code,
        "message": detail or hint or code,
        "hint": hint,
        "retryable": retryable,
    }


def code_of(reason: str) -> str:
    code = reason.split(":", 1)[0].strip()
    return code or FailureCode.UNAVAILABLE


def detail_of(reason: str) -> str:
    return reason.split(":", 1)[1].strip() if ":" in reason else ""


__all__ = [
    "FailureCode",
    "SandboxUnavailable",
    "code_of",
    "describe_failure",
    "detail_of",
    "hint_for",
]
