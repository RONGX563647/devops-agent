"""会话模块给评测子应用的最小门面。

评测需要「按档位装配 AgentScope 运行时」与「提示词指纹」，但不应 import 会话的
内部子包（那会形成跨模块深路径依赖）。这里集中导出两个稳定入口，评测只认本模块。
"""

from __future__ import annotations

from devops_agent.conversation.runtime.assembly import (
    build_agentscope_runtime as build_agentscope_runtime,
)
from devops_agent.conversation.runtime.assembly import (
    resolved_model_values as resolved_model_values,
)
from devops_agent.conversation.runtime.prompt import (
    prompt_bytes_sha as prompt_bytes_sha,
)
from devops_agent.conversation.runtime.prompt import (
    prompt_factors as prompt_factors,
)
from devops_agent.conversation.runtime.prompt import (
    prompt_fingerprint as prompt_fingerprint,
)

__all__ = [
    "build_agentscope_runtime",
    "prompt_bytes_sha",
    "prompt_factors",
    "prompt_fingerprint",
    "resolved_model_values",
]
