"""AgentScope 适配器：装配、事件转译、压缩、提示词、会话注册表与监督。

本包是会话模块唯一允许 import `agentscope` 的位置。
"""

from __future__ import annotations

__all__ = [
    "assembly",
    "chat_model",
    "compression",
    "events",
    "profile_note",
    "prompt",
    "runtime",
    "scope_runtime",
    "sessions",
    "supervisor",
    "workspace_note",
]
