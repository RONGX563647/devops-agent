"""记忆模块：短/中/长期记忆、观察、注入与状态。

职责（不变量）：

- 通过 `MemoryRuntime` 对外提供装配后的记忆能力，`MemorySink` 负责写入；
- 读取会话快照/长期记忆时只经本模块的仓储门面，不直接写别人的表；
- 纯计算（token 估算、预算、BM25、摘要）与 IO（SQLite）分离，便于单测。

公共面只暴露子模块（`from devops_agent.memory import runtime, budget`），
避免在包初始化时把所有实现一次性加载，也避免跨模块深路径 import。
"""

from __future__ import annotations

__all__ = [
    "budget",
    "context",
    "observer",
    "runtime",
    "scope",
    "sink",
    "snapshot",
    "status",
    "tokens",
    "turns",
]
