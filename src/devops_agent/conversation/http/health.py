"""GET /health —— 存活、运行时模式、工具外部依赖就绪状态。

只有一件事需要解释：**缺依赖不返回 5xx**。探针看到 5xx 会重启容器，而重启治不好
缺少的可执行文件，只会把一次可诊断的降级放大成重启循环。所以状态放 body，
由调用方判断要不要报警。
"""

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

# 存活标记：只要有响应就是它（进程活着）；真正的问题在 runtime / tools 两段里
HEALTH_STATUS_OK = "ok"


def config_status() -> dict[str, Any]:
    """配置库是否在降级：读不到覆盖时所有域都会静默回落代码默认值。

    只放布尔和一条错误原文：探针关心「现在坏没坏」，逐域明细在 `/api/config`。
    """
    snapshot = config_health.snapshot()
    try:
        mode = config_mode()
    except ValueError:
        # 非法模式（拼错）在 create_app 就会抛；这里兜底只为不让 /health 500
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
    """能力中心计数；库不可读时只降级这一段，不让 /health 500。"""
    probe = container_of(request).resolve_optional(CapabilityHealth)
    if probe is None:
        return {}
    try:
        return {"capabilities": probe()}
    except Exception:  # noqa: BLE001 - 能力库损坏只影响该段
        return {"capabilities": {"error": "unavailable"}}


def binding_status() -> dict[str, Any]:
    """沙箱绑定自述：开关、计数、以及「关了绑定却还在 opensandbox」的不一致。

    不一致标记不阻塞启动（回滚时人正需要这个组合能跑起来把开关关掉），
    但探针与设置页必须看得见 —— 否则 E-1 的「空沙箱」会静默复发。
    计数走 `workspace` 的公开入口：conversation 不深导入它的子模块（规则 D3）。
    """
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
    # 配置面：环境变量清单与非法值。密钥只回 `******`，值永不出现。
    config_block["env"] = config_doctor.env_rows()
    config_block["env_invalid"] = config_doctor.invalid_env_rows()
    return {
        "status": HEALTH_STATUS_OK,
        "runtime": describe_runtime(container.resolve(AgentRuntime)),
        # 会话面：部署是否满足「会话锁在进程内」的单 worker 前提。
        # 多 worker 时 safe=false，与启动日志说同一句话。
        "session": concurrency_status(),
        # 模型面：用的是哪个网关的哪个模型、窗口从哪来、哪个网关缺 key。
        # 与 runtime.kind 分开：后者说「真模型还是回显」，这里说「哪张能力卡」。
        "model": model_status(),
        # 执行面：模式 / 实际生效 / 降级原因；Docker 不可用或回落本机时这里可见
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
            # 表里实际有多少条：开关说「打算做什么」，条数说「真的存下来没有」
            "store": status["store"],
            # 快照损坏退回新会话的次数：非零说明「历史莫名清空」有据可查
            "restores": restore_stats(),
            # 检索算法与写入摘要：回滚时改的就是这两项，探针要能看见当前值
            "retrieval": status["retrieval"],
            "summarize": status["summarize"],
            # 预算闭合：ok=false 说明四项分账对不上阈值，压缩会比预算晚触发
            "budget": status["budget"],
            # 估算漂移：alpha 是实际/估算的中位数比率，1.0 表示没有修正
            "tokens": status["tokens"],
            # 只放一个布尔：探针关心「记忆现在是不是在降级」，明细在 /api/memory/status
            "degraded": bool(status["health"]["degraded"]),
        },
        "context": status["context"],
        **capability_status(request),
        **health_payload(),
    }
