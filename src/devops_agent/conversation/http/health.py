from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from devops_agent.config import doctor as config_doctor
from devops_agent.config import health as config_health
from devops_agent.config import mode as config_mode
from devops_agent.conversation.ports import AgentRuntime
from devops_agent.conversation.runtime.bootstrap import (
    concurrency_status,
    describe_runtime,
    describe_sandbox,
    model_status,
)
from devops_agent.execution import SandboxManager
from devops_agent.memory import memory_status, restore_stats
from devops_agent.ports import AppStatus, CapabilityHealth, container_of
from devops_agent.tooling import health_payload

router = APIRouter()


HEALTH_STATUS_OK = "ok"


def config_status() -> dict[str, Any]:
    snapshot = config_health.snapshot()
    try:
        mode = config_mode()
    except ValueError:
        mode = "invalid"
    return {
        "mode": mode,
        "degraded": bool(snapshot["degraded"]),
        "error": str(snapshot["error"]),
    }


@router.get("/ready")
def ready(request: Request) -> dict[str, Any]:
    """就绪探针：执行面初始化是否完成。

    与 `/health` 分开：`/health` 只证明进程活着，`/ready` 才说明「能不能接对话」。
    远程模式在后台初始化，这里在完成前返回 `ready=false`，调用方据此延后放量。
    """
    container = container_of(request)
    manager: SandboxManager | None = container.resolve_optional(SandboxManager)
    status = manager.status() if manager is not None else {}
    state = str(status.get("state", "unknown"))
    app_status: AppStatus = container.resolve(AppStatus)
    if app_status.sandbox_error is not None:
        state = "failed"
    elif app_status.sandbox_pending:
        state = "checking"
    return {
        "ready": state in ("ready", "degraded"),
        "state": state,
        "sandbox": status,
    }


def capability_status(request: Request) -> dict[str, Any]:
    probe = container_of(request).resolve_optional(CapabilityHealth)
    if probe is None:
        return {}
    try:
        return {"capabilities": probe()}
    except Exception:  # noqa: BLE001 - 能力库损坏只影响该段
        return {"capabilities": {"error": "unavailable"}}


def binding_status() -> dict[str, Any]:
    try:
        from devops_agent.config import load_sandbox, load_workspace  # noqa: PLC0415

        policy = load_workspace()
        mode = load_sandbox().mode
    except Exception:  # noqa: BLE001 - 配置坏了只影响这一段
        return {"enabled": False, "config_inconsistent": False}
    from devops_agent.workspace import sandbox_health  # noqa: PLC0415

    return {
        "config_inconsistent": mode == "opensandbox" and not policy.sandbox_binding,
        **sandbox_health(policy.sandbox_binding, mode),
    }


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    """存活 + 运行时模式 + 外部依赖。

    `runtime.kind` 说明跑的是真模型还是 Echo 回显：没有它，前端只能把回显当成
    「模型答非所问」；`tools` 段说明哪些外部依赖缺失（缺失时对应工具会持续失败）。
    """
    status = memory_status()
    container = container_of(request)
    sandbox = describe_sandbox(container.resolve(AppStatus))
    sandbox["binding"] = binding_status()
    config_block = config_status()

    config_block["env"] = config_doctor.env_rows()
    config_block["env_invalid"] = config_doctor.invalid_env_rows()
    return {
        "status": HEALTH_STATUS_OK,
        "runtime": describe_runtime(container.resolve(AgentRuntime)),
        "session": concurrency_status(),
        "model": model_status(),
        "sandbox": sandbox,
        "config": config_block,
        "memory": {
            "short_term": status["short_term"],
            "episodic": status["episodic"],
            "long_term": status["long_term"],
            "backend": status["backend"],
            "requested": status["requested"],
            "effective": status["effective"],
            "reason": status["reason"],
            "store": status["store"],
            "restores": restore_stats(),
            "retrieval": status["retrieval"],
            "summarize": status["summarize"],
            "budget": status["budget"],
            "tokens": status["tokens"],
            "degraded": bool(status["health"]["degraded"]),
        },
        "context": status["context"],
        **capability_status(request),
        **health_payload(),
    }
