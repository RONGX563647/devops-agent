"""执行面诊断 —— 只读检查，不建容器、不改配置。

诊断面板回答的是「为什么用不了」，所以每一项都必须能落到一个动作：

- `pass`：这一项没问题；
- `fail`：这一项坏了，必须带 `fix`（可复制命令或一句话动作）；
- `skip`：当前部署不使用该能力，不把它算成失败（否则「本地模式」的诊断永远飘红）。

明确不做：不发远端业务请求、不拉镜像、不启动容器。把「检测」与「修复」分开，
避免用户在设置页点一下「运行诊断」就把集群拉满。
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from datetime import datetime
from typing import Any

import httpx

from devops_agent.config import SandboxPolicy
from devops_agent.execution.manager import docker_available

# 镜像检查超时：只做本地 inspect，不联网拉取
_INSPECT_TIMEOUT_S = 5.0

# OpenSandbox 健康检查超时：诊断是用户主动触发的，但不能挂住页面
_HEALTH_TIMEOUT_S = 3.0


def _item(
    check_id: str, label: str, status: str, detail: str = "", fix: str = ""
) -> dict[str, str]:
    """构造一条诊断项；`fix` 只在需要用户动手时出现。"""
    payload = {"id": check_id, "label": label, "status": status, "detail": detail}
    if fix:
        payload["fix"] = fix
    return payload


def _docker_cli() -> dict[str, str]:
    """Docker CLI 是否在 PATH。"""
    path = shutil.which("docker")
    if path is None:
        return _item(
            "docker_cli", "Docker CLI", "fail", "未找到 docker 命令", "安装 Docker Desktop"
        )
    return _item("docker_cli", "Docker CLI", "pass", path)


def _docker_daemon(has_cli: bool) -> dict[str, str]:
    """Docker daemon 是否响应；CLI 缺失时跳过而不是判失败。"""
    if not has_cli:
        return _item("docker_daemon", "Docker daemon", "skip", "Docker CLI 不可用")
    ok, reason = docker_available()
    if ok:
        return _item("docker_daemon", "Docker daemon", "pass")
    return _item(
        "docker_daemon", "Docker daemon", "fail", _detail(reason), "启动 Docker Desktop 后重试"
    )


def _docker_image(image: str, daemon_ok: bool) -> dict[str, str]:
    """基础镜像是否已在本地；不存在时给出可复制的 pull 命令。"""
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
    """OpenSandbox Python 包是否安装。"""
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
    """OpenSandbox 服务地址是否配置；未配置且不使用该模式时为 skip。"""
    domain = policy.opensandbox.domain
    if not domain:
        status = "fail" if policy.mode == "opensandbox" else "skip"
        fix = "设置 sandbox.opensandbox.domain" if status == "fail" else ""
        return _item("osb_domain", "OpenSandbox domain", status, "未配置", fix)
    return _item("osb_domain", "OpenSandbox domain", "pass", domain)


def _opensandbox_endpoint(policy: SandboxPolicy) -> dict[str, str]:
    """OpenSandbox 服务端是否真的在跑（`/health`）。

    这是「配了 domain 但服务端没起」的唯一直接证据：探测与启动路径都不发网络
    请求（启动期等远端会把「服务慢」变成「进程起不来」），所以这项由用户主动
    点「查看诊断」时才跑。只读健康检查：不建沙箱、不碰业务数据。
    """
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
            f"{type(exc).__name__}: {exc}",
            "启动 OpenSandbox 服务端（opensandbox-server），或检查 domain 配置",
        )
    if response.status_code >= 500:
        return _item(
            "osb_endpoint",
            "OpenSandbox 服务端",
            "fail",
            f"HTTP {response.status_code}",
            "查看 OpenSandbox 服务端日志",
        )
    return _item("osb_endpoint", "OpenSandbox 服务端", "pass", url)


def _detail(reason: str) -> str:
    """从 `code: detail` 里取人话部分（没有冒号就原样返回）。"""
    return reason.split(":", 1)[1].strip() if ":" in reason else reason


def run_checks(policy: SandboxPolicy) -> dict[str, Any]:
    """跑一遍只读诊断，返回 `{checked_at, checks}`；不修改任何配置。"""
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
