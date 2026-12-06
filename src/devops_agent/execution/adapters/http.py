"""执行面 HTTP 面（SPEC-0023）—— 状态、诊断、重试。

只做契约映射：状态机与探测全在 `SandboxManager`，检查项全在 `doctor`。
三条不变量：

1. `GET /api/sandbox/status` 只读，不触发初始化 —— 前端每 5s 轮询它不会把沙箱
   「点」起来；
2. `POST /api/sandbox/check` 只读诊断，不建容器、不拉镜像；
3. `POST /api/sandbox/retry` 才允许清缓存并重新探测，且并发由 manager 内部合并。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from devops_agent.config import load_sandbox
from devops_agent.execution.doctor import run_checks
from devops_agent.execution.manager import SandboxManager
from devops_agent.ports import container_of

router = APIRouter(prefix="/api", tags=["sandbox"])


def _manager(request: Request) -> SandboxManager | None:
    found = container_of(request).resolve_optional(SandboxManager)
    return found if isinstance(found, SandboxManager) else None


def _empty_status() -> dict[str, Any]:
    """没有装配 manager（如测试注入 runtime）时的最小自述：本机、无隔离。"""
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
    """清空负缓存与失败标记后重新探测 / 初始化，返回最新状态。"""
    manager = _manager(request)
    if manager is None:
        return _empty_status()
    return await manager.retry()


__all__ = ["router"]
