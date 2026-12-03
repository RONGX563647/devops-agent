"""AgentScope 适配器：装配、事件转译、压缩、提示词、会话注册表与监督。

本包是会话模块唯一允许 import `agentscope` 的位置。
"""

from __future__ import annotations

__all__ = [
    "assembly",
    "bootstrap",
    "chat_model",
    "compression",
    "confirm_bridge",
    "events",
    "frames",
    "profile_note",
    "prompt",
    "scope_runtime",
    "snapshot_codec",
    "supervisor",
    "workspace_note",
]
