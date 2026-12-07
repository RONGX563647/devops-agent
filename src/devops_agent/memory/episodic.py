from __future__ import annotations

from pathlib import Path
from typing import Any

from devops_agent.config import EpisodicPolicy
from devops_agent.memory.context import clip
from devops_agent.memory.store import MemoryStore


class EpisodicMemory:
    def __init__(self, policy: EpisodicPolicy, db_path: Path | None) -> None:
        self._policy = policy
        self._store = MemoryStore(db_path)

    def active(self, session_id: str) -> dict[str, Any] | None:
        if not self._policy.enabled:
            return None
        return self._store.active(session_id)

    def save(
        self,
        session_id: str,
        *,
        text: str,
        trigger: str,
        tokens_before: int,
        tokens_after: int,
        budget: int,
        artifacts: list[str] | None = None,
        pending: list[str] | None = None,
        errors: list[str] | None = None,
        source_run_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        if not text.strip():
            raise ValueError("中期卡片 text 不能为空")
        text = clip(text, self._policy.max_chars)
        return self._store.save_version(
            session_id,
            trigger=trigger,
            text=text,
            artifacts=list(artifacts or []),
            pending=list(pending or []),
            errors=list(errors or []),
            tokens_before=tokens_before,
            tokens_after=tokens_after,
            budget=budget,
            source_run_ids=list(source_run_ids or []),
            ttl_days=self._policy.ttl_days,
            max_versions=self._policy.max_versions,
        )

    def versions(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return self._store.versions(session_id, limit)

    def delete(self, memory_id: int) -> bool:
        return self._store.delete_version(memory_id)
