from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from devops_agent.storage import repository as repo

logger = logging.getLogger(__name__)


class SessionStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path

    def load_state(self, session_id: str) -> tuple[str | None, int]:
        try:
            with repo.connect(self._db_path) as conn:
                repo.init_db(conn)
                saved = repo.load_session_state_versioned(conn, session_id)
        except Exception:  # noqa: BLE001 - 存储故障不该阻断对话
            logger.warning("读取会话快照失败: %s", session_id, exc_info=True)
            return None, 0
        if not saved or not saved[0]:
            return None, 0
        return saved[0], saved[2]

    def load_model_config(self, session_id: str) -> dict[str, Any]:
        try:
            with repo.connect(self._db_path) as conn:
                repo.init_db(conn)
                return repo.load_session_model_config(conn, session_id)
        except Exception:  # noqa: BLE001 - 存储故障不该挡住对话
            logger.warning("读取会话参数覆盖失败: %s", session_id, exc_info=True)
            return {}

    def save_model_config(
        self,
        session_id: str,
        overrides: dict[str, Any],
        *,
        updated_at: str,
    ) -> None:
        with repo.connect(self._db_path) as conn:
            repo.init_db(conn)
            repo.save_session_model_config(conn, session_id, overrides, updated_at=updated_at)

    def save_state(
        self,
        session_id: str,
        *,
        state_json: str,
        permission: str,
        updated_at: str,
        expected_version: int,
    ) -> int | None:
        with repo.connect(self._db_path) as conn:
            repo.init_db(conn)
            return repo.save_session_state(
                conn,
                session_id,
                state_json=state_json,
                permission=permission,
                updated_at=updated_at,
                expected_version=expected_version,
            )


__all__ = ["SessionStore"]
