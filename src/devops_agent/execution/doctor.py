from __future__ import annotations

import importlib.util
import shutil
import subprocess
from datetime import datetime
from typing import Any

import httpx

from devops_agent.config import SandboxPolicy
from devops_agent.execution.manager import docker_available

_INSPECT_TIMEOUT_S = 5.0


_HEALTH_TIMEOUT_S = 3.0


def _item(
    check_id: str, label: str, status: str, detail: str = "", fix: str = ""
) -> dict[str, str]:
    payload = {"id": check_id, "label": label, "status": status, "detail": detail}
    if fix:
        payload["fix"] = fix
    return payload


def _docker_cli() -> dict[str, str]:
    path = shutil.which("docker")
    if path is None:
        return _item(
            "docker_cli", "Docker CLI", "fail", "未找到 docker 命令", "安装 Docker Desktop"
        )
    return _item("docker_cli", "Docker CLI", "pass", path)


def _docker_daemon(has_cli: bool) -> dict[str, str]:
    if not has_cli:
        return _item("docker_daemon", "Docker daemon", "skip", "Docker CLI 不可用")
    ok, reason = docker_available()
    if ok:
        return _item("docker_daemon", "Docker daemon", "pass")
    return _item(
        "docker_daemon", "Docker daemon", "fail", _detail(reason), "启动 Docker Desktop 后重试"
    )


def _docker_image(image: str, daemon_ok: bool) -> dict[str, str]:
    if not daemon_ok:
        return _item("docker_image", "基础镜像", "skip", "Docker daemon 不可用")
    fix = f"docker pull {image}"
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", image],
            capture_output=True,
            text=True,
            timeout=_INSPECT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return _item("docker_image", "基础镜像", "fail", f"{type(exc).__name__}: {exc}", fix)
    if result.returncode == 0:
        return _item("docker_image", "基础镜像", "pass", image)
    return _item("docker_image", "基础镜像", "fail", f"本地不存在 {image}", fix)


def _opensandbox_package() -> dict[str, str]:
    if importlib.util.find_spec("opensandbox") is None:
        return _item(
            "osb_package",
            "OpenSandbox 包",
            "fail",
            "未安装 opensandbox",
            "pip install -e '.[opensandbox]'",
        )
    return _item("osb_package", "OpenSandbox 包", "pass")


def _opensandbox_domain(policy: SandboxPolicy) -> dict[str, str]:
    domain = policy.opensandbox.domain
    if not domain:
        status = "fail" if policy.mode == "opensandbox" else "skip"
        fix = "设置 sandbox.opensandbox.domain" if status == "fail" else ""
        return _item("osb_domain", "OpenSandbox domain", status, "未配置", fix)
    return _item("osb_domain", "OpenSandbox domain", "pass", domain)


def _opensandbox_endpoint(policy: SandboxPolicy) -> dict[str, str]:
    if policy.mode not in ("opensandbox", "auto"):
        return _item(
            "osb_endpoint",
            "OpenSandbox 服务端",
            "skip",
            f"当前执行模式为 {policy.mode}，不使用 OpenSandbox",
        )
    domain = policy.opensandbox.domain
    if not domain:
        return _item("osb_endpoint", "OpenSandbox 服务端", "skip", "未配置 domain")
    url = f"{policy.opensandbox.protocol}://{domain.rstrip('/')}/health"
    try:
        with httpx.Client(timeout=_HEALTH_TIMEOUT_S) as client:
            response = client.get(url)
    except httpx.HTTPError as exc:
        return _item(
            "osb_endpoint",
            "OpenSandbox 服务端",
            "fail",
            f"无法连接 {url}（{type(exc).__name__}: {exc}）",
            "确认 opensandbox-server 已启动，且 protocol/domain 与它实际监听的地址一致",
        )
    if response.text.lstrip()[:1] not in ("{", "["):
        return _item(
            "osb_endpoint",
            "OpenSandbox 服务端",
            "fail",
            f"该端口返回的不是 OpenSandbox（HTTP {response.status_code}）",
            "端口可能被别的服务占用：换一个端口，或改 sandbox.opensandbox.domain",
        )
    if response.status_code != 200:
        return _item(
            "osb_endpoint",
            "OpenSandbox 服务端",
            "fail",
            f"HTTP {response.status_code}",
            "查看 OpenSandbox 服务端日志",
        )
    return _item("osb_endpoint", "OpenSandbox 服务端", "pass", url)


def _detail(reason: str) -> str:
    return reason.split(":", 1)[1].strip() if ":" in reason else reason


def run_checks(policy: SandboxPolicy) -> dict[str, Any]:
    cli = _docker_cli()
    daemon = _docker_daemon(cli["status"] == "pass")
    checks = [
        cli,
        daemon,
        _docker_image(policy.docker.base_image, daemon["status"] == "pass"),
        _opensandbox_package(),
        _opensandbox_domain(policy),
        _opensandbox_endpoint(policy),
    ]
    return {
        "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "checks": checks,
    }


__all__ = ["run_checks"]
