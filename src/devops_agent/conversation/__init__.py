"""会话模块：一轮 run 的编排、确认生命周期与两类适配器。

分层（模块内六边形）：

- `ports.py`：framework-free 的 `AgentRuntime` 协议，application 的唯一依赖；
- `application/`：与框架无关的用例编排（orchestrate / ending / lease / sse / input_prep）；
- `http/`：FastAPI 端点（stream / confirm / sessions / health / context / model_config）；
- `runtime/`：AgentScope 装配、事件转译、提示词与会话注册表。

依赖方向固定为 `application -> ports <- runtime/http`；application 不得 import
`runtime` 或 `http`，框架只能出现在 `runtime/`，HTTP 只能出现在 `http/`。
包根不做 eager import，避免装配顺序上的循环。
"""

from __future__ import annotations

from devops_agent.conversation import evaluation_api as evaluation_api
from devops_agent.conversation.runtime import profile_note as profile_note
from devops_agent.conversation.runtime import prompt as prompt

__all__ = [
    "application",
    "evaluation_api",
    "http",
    "ports",
    "profile_note",
    "prompt",
    "sessions",
]
