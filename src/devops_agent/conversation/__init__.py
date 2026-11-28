"""会话模块：一轮 run 的编排、确认生命周期与 AgentScope 装配。

分层（模块内六边形）：

- `application/`：与框架无关的用例编排（orchestrate / ending / lease / sse / input_prep）；
- `adapters/http/`：FastAPI 端点（stream / confirm / sessions / health / context / model_config）；
- `adapters/agentscope/`：AgentScope 装配、事件转译、提示词与会话注册表。

只依赖能力模块的公共 API；HTTP 只在 `adapters/http`，框架只在 `adapters/agentscope`。
包根不做 eager import，避免装配顺序上的循环。
"""

from __future__ import annotations

from devops_agent.conversation import evaluation_api as evaluation_api
from devops_agent.conversation.adapters.agentscope import profile_note as profile_note
from devops_agent.conversation.adapters.agentscope import prompt as prompt

__all__ = ["application", "evaluation_api", "http", "profile_note", "prompt"]
