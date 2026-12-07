from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from devops_agent.config import load_sandbox
from devops_agent.execution.doctor import run_checks
from devops_agent.execution.manager import SandboxManager
from devops_agent.ports import SandboxRecovery, container_of

router = APIRouter(prefix="/api", tags=["sandbox"])


def _manager(request: Request) -> SandboxManager | None:
    found = container_of(request).resolve_optional(SandboxManager)
    return found if isinstance(found, SandboxManager) else None


def _empty_status() -> dict[str, Any]:
    return {
        "requested": "local",
        "mode": "local",
        "effective": "local",
        "provider": "local",
        "isolation": "none",
        "state": "unknown",
        "required": False,
        "degraded": False,
        "reason": "",
        "code": "",
        "message": "",
        "hint": "",
        "retryable": False,
        "containers": 0,
        "init_ms": 0,
        "workspaces": [],
        "progress": {"stage": "unknown", "elapsed_ms": 0},
    }


@router.get("/sandbox/status")
def sandbox_status(request: Request) -> dict[str, Any]:
    """执行面状态：`effective` 是真实生效值，`workspaces` 逐目录给出明细。"""
    manager = _manager(request)
    return manager.status() if manager is not None else _empty_status()


@router.post("/sandbox/check")
def sandbox_check() -> dict[str, Any]:
    """只读诊断：Docker CLI / daemon / 镜像，OpenSandbox 包 / domain。"""
    return run_checks(load_sandbox())


@router.post("/sandbox/retry")
async def sandbox_retry(request: Request) -> dict[str, Any]:
    """重试执行面；成功则把应用状态一并翻新（就绪、错误标记、runtime）。

    只清 manager 缓存是不够的：启动失败留下的 `sandbox_error` 会让**每个**
    对话端点继续 503，沙箱后来自己好了也没用。恢复动作住在 `app`（它同时持有
    状态与运行时），这里按端口调用它。
    """
    recovery = container_of(request).resolve_optional(SandboxRecovery)
    if recovery is not None:
        await recovery.recover()
    manager = _manager(request)
    return manager.status() if manager is not None else _empty_status()


__all__ = ["router"]
