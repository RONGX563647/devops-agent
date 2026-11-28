"""记忆模块：短/中/长期记忆、观察、注入与状态。

职责（不变量）：

- 通过 `MemoryRuntime` 对外提供装配后的记忆能力，`MemorySink` 负责写入；
- 读取会话快照/长期记忆时只经本模块的仓储门面，不直接写别人的表；
- 纯计算（token 估算、预算、BM25、摘要）与 IO（SQLite）分离，便于单测。

公共面同时提供常用符号与子模块两种取用方式：
`from devops_agent.memory import MemoryRuntime` 或
`from devops_agent.memory import runtime, budget`。
"""

from __future__ import annotations

from devops_agent.memory import budget as budget
from devops_agent.memory import context as context
from devops_agent.memory import observer as observer
from devops_agent.memory import runtime as runtime
from devops_agent.memory import scope as scope
from devops_agent.memory import sink as sink
from devops_agent.memory import snapshot as snapshot
from devops_agent.memory import status as status
from devops_agent.memory import tokens as tokens
from devops_agent.memory import turns as turns
from devops_agent.memory.context import clip as clip
from devops_agent.memory.observer import MemoryMiddleware as MemoryMiddleware
from devops_agent.memory.runtime import MemoryRuntime as MemoryRuntime
from devops_agent.memory.runtime import resolve_window as resolve_window
from devops_agent.memory.scope import resolve_scope_id as resolve_scope_id
from devops_agent.memory.sink import MemorySink as MemorySink
from devops_agent.memory.snapshot import record_restore_failure as record_restore_failure
from devops_agent.memory.snapshot import restore_stats as restore_stats
from devops_agent.memory.snapshot import stamp_snapshot as stamp_snapshot
from devops_agent.memory.status import memory_status as memory_status
from devops_agent.memory.tokens import estimate_tokens as estimate_tokens
from devops_agent.memory.turns import injected_note as injected_note

__all__ = [
    "MemoryMiddleware",
    "MemoryRuntime",
    "MemorySink",
    "budget",
    "clip",
    "context",
    "estimate_tokens",
    "events",
    "injected_note",
    "memory_status",
    "observer",
    "record_restore_failure",
    "resolve_scope_id",
    "resolve_window",
    "restore_stats",
    "runtime",
    "scope",
    "sink",
    "snapshot",
    "stamp_snapshot",
    "status",
    "tokens",
    "turns",
]
