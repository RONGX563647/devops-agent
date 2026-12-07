from __future__ import annotations

from typing import Any

from devops_agent.config import load_memory
from devops_agent.memory.runtime import MemoryRuntime
from devops_agent.memory.scope import resolve_scope_id
from devops_agent.memory.sink import MemorySink
from devops_agent.memory.store import MemoryStore


def memory_status() -> dict[str, Any]:
    policy = load_memory()
    runtime = MemoryRuntime("", policy, MemorySink(), None)
    state = runtime.status()
    state["store"] = store_counts()
    state["policy"] = {
        "short_term_ratio": policy.budget.short_term_ratio,
        "episodic_ratio": policy.budget.episodic_ratio,
        "long_term_ratio": policy.budget.long_term_ratio,
        "headroom_ratio": policy.budget.headroom_ratio,
    }
    return state


def store_counts() -> dict[str, int]:
    try:
        return MemoryStore().store_counts()
    except Exception:  # noqa: BLE001 - 计数失败只影响自述，不影响记忆读写
        return {"episodic": 0, "long_term": 0}


def session_counts(session_id: str) -> dict[str, int]:
    policy = load_memory()
    scope_id = resolve_scope_id(policy, session_id)
    try:
        store = MemoryStore()
        return {
            "versions": len(store.versions(session_id, 100)),
            "long_term": store.count_long_term(policy.long_term.scope, scope_id),
        }
    except Exception:  # noqa: BLE001
        return {"versions": 0, "long_term": 0}
