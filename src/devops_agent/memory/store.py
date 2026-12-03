"""记忆表门面 —— episodic / long-term / status 的唯一持久化入口。

记忆模块拥有 `session_memories` / `long_term_memories` / `memory_observations`。
此前四五个文件各自 `repo.connect()`，表归属虽对，但「一个模块一个 Store」的边界
不存在：换库路径、加事务或改表要改一圈。这里把连接与 init_db 收口到一处。

`long_term.py` 的「读全量 → 相似合并 → 写回」需要同一事务，暂时仍直接使用
repository；目标是后续把这段也收进 Store，当前 `max_repository_files` 允许 2。
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from devops_agent.storage import repository as repo


class MemoryStore:
    """记忆表的读写门面；每个方法开短连接（sqlite3 线程归属要求）。"""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path

    @contextlib.contextmanager
    def _conn(self) -> Iterator[Any]:
        with repo.connect(self._db_path) as conn:
            repo.init_db(conn)
            yield conn

    def active(self, session_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            return repo.active_memory(conn, session_id)

    def save_version(
        self,
        session_id: str,
        *,
        trigger: str,
        text: str,
        tokens_before: int,
        tokens_after: int,
        budget: int,
        artifacts: list[str],
        pending: list[str],
        errors: list[str],
        source_run_ids: list[int],
        ttl_days: int,
        max_versions: int,
    ) -> dict[str, Any]:
        with self._conn() as conn:
            version = repo.latest_version(conn, session_id) + 1
            return repo.save_memory_version(
                conn,
                session_id=session_id,
                version=version,
                trigger=trigger,
                text=text,
                artifacts=artifacts,
                pending=pending,
                errors=errors,
                tokens_before=tokens_before,
                tokens_after=tokens_after,
                budget=budget,
                source_run_ids=source_run_ids,
                ttl_days=ttl_days,
                max_versions=max_versions,
            )

    def versions(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._conn() as conn:
            return repo.list_memory_versions(conn, session_id, limit)

    def delete_version(self, memory_id: int) -> bool:
        with self._conn() as conn:
            return repo.delete_memory_version(conn, memory_id)

    def list_long_term(
        self,
        *,
        scope: str,
        scope_id: str,
        limit: int = 50,
        offset: int = 0,
        all_entries: bool = False,
        max_entries: int = 200,
    ) -> list[dict[str, Any]]:
        with self._conn() as conn:
            return repo.list_long_term(
                conn,
                scope=scope,
                scope_id=scope_id,
                limit=limit,
                offset=offset,
                all_entries=all_entries,
                max_entries=max_entries,
            )

    def count_long_term(self, scope: str, scope_id: str) -> int:
        with self._conn() as conn:
            return repo.count_long_term(conn, scope, scope_id)

    def list_all_long_term(self) -> list[dict[str, Any]]:
        """全库长期条目（跨作用域）：只给清理/迁移使用。"""
        with self._conn() as conn:
            return repo.list_all_long_term(conn)

    def update_long_term_text(self, memory_id: int, *, text: str, norm_text: str) -> bool:
        """只改正文与归一化键（清理历史噪音用）。"""
        with self._conn() as conn:
            return repo.update_long_term_text(conn, memory_id, text=text, norm_text=norm_text)

    def touch_long_term(self, memory_ids: list[int]) -> None:
        with self._conn() as conn:
            repo.touch_long_term(conn, memory_ids)

    def delete_long_term(self, memory_id: int) -> bool:
        with self._conn() as conn:
            return repo.delete_long_term(conn, memory_id)

    def delete_expired(self) -> None:
        with self._conn() as conn:
            repo.delete_expired(conn)

    def store_counts(self) -> dict[str, int]:
        with self._conn() as conn:
            return repo.store_counts(conn)


__all__ = ["MemoryStore"]
