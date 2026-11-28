"""运行时模块（迁移中）：装配、会话、事件转译与提示词。

Phase 7 会把本包拆入 `conversation`（用例与 AgentScope 适配器）与 `app`（组合根），
当前保留子模块路径以降低迁移风险。包根只列公共子模块，不做 eager import。
"""

from __future__ import annotations

__all__ = [
    "assembly",
    "compression",
    "events",
    "profile_note",
    "prompt",
    "runtime",
    "scope_runtime",
    "sessions",
]
