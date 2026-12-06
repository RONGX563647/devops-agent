"""HTTP 路由装配 —— 顺序即契约，集中成一份可审的数据。

为什么单独成模块：`main.py` 原先在一个 `for` 循环里硬编码 19 个 router，
顺序只写在注释里。FastAPI 按注册顺序匹配路径，`/health` 必须早于流式端点；
新增路由的人不该去理解组合根的其余部分才知道该插在哪。

顺序分两段（改动时保持这个分组）：

1. 业务能力面：观测、执行面、评测、输入、密钥、工具、模型、配置、记忆、
   工作区、能力中心——互不重叠，顺序只影响可读性；
2. 网关基础面：`/health`、`/ready`、流式、确认、会话——**必须晚于**业务路由，
   且 health 在 stream 之前（流式端点带路径参数，先注册会吞掉探针）。

这里只做挂载，不构造应用、不读配置：依赖方向仍是「组合根 → 本模块」。
"""

from __future__ import annotations

from fastapi import APIRouter, FastAPI

from devops_agent.capability.adapters.http import router as capability_router
from devops_agent.config.adapters.http import router as config_router
from devops_agent.conversation.http import (
    confirm_router,
    context_router,
    health_router,
    model_config_router,
    session_router,
    stream_router,
)
from devops_agent.evaluation.adapters.http.edit import router as openjudge_edit_router
from devops_agent.evaluation.adapters.http.memory import router as memory_eval_router
from devops_agent.evaluation.adapters.http.read import router as openjudge_router
from devops_agent.execution.adapters.http import router as sandbox_router
from devops_agent.input.adapters.http import router as attachments_router
from devops_agent.memory.adapters.http import router as memory_router
from devops_agent.model.adapters.http import router as providers_router
from devops_agent.security.adapters.http import router as secrets_router
from devops_agent.telemetry.adapters.http import router as observability_router
from devops_agent.tooling.adapters.http import router as tools_router
from devops_agent.workspace.adapters.http import router as workspace_router

# 业务能力面：按模块名排列，便于 diff 时一眼看出新增/删除。
_BUSINESS_ROUTES: tuple[APIRouter, ...] = (
    observability_router,
    # 执行面状态 / 诊断 / 重试（SPEC-0023）
    sandbox_router,
    openjudge_router,
    openjudge_edit_router,
    memory_eval_router,
    attachments_router,
    secrets_router,
    tools_router,
    context_router,
    # 多网关模型目录（SPEC-0018）：网关清单 / 模型列表 / 能力卡
    providers_router,
    # 模型参数三层可配（SPEC-0001）：部署默认 / 会话覆盖 / 只读凭据
    model_config_router,
    # 配置中心（ADR-0005）：health / input / memory / gateway 的部署旋钮
    config_router,
    memory_router,
    # 工作区（SPEC-0021）：默认关闭，enabled=false 时全部 404
    workspace_router,
    # 能力中心（SPEC-0024）：Tool / MCP / Skill 的启停与执行位置
    capability_router,
)

# 网关基础面：健康探针必须先于流式端点注册，否则 `/health` 会被路径参数吞掉。
_GATEWAY_ROUTES: tuple[APIRouter, ...] = (
    health_router,
    stream_router,
    confirm_router,
    session_router,
)

ROUTES: tuple[APIRouter, ...] = _BUSINESS_ROUTES + _GATEWAY_ROUTES


def install_routes(app: FastAPI) -> None:
    """按 `ROUTES` 的声明顺序挂载全部路由（唯一入口，测试可对顺序断言）。"""
    for router in ROUTES:
        app.include_router(router)


__all__ = ["ROUTES", "install_routes"]
