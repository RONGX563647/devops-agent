"""会话快照持久化适配器 —— 只负责 DB 读写，不参与 LRU 与重建策略。

拆出去的原因：`SessionRegistry` 之前同时管缓存、档位切换、模型热替换、
工作区绑定与落库；其中「怎么读、怎么带版本写」是唯一与业务策略无关的一块。
读失败一律降级（当新会话/无覆盖），写失败由调用方决定是否吞掉。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from devops_agent.storage import repository as repo

logger = logging.getLogger(__name__)


class SessionStore:
    """`session_states` 的读写门面（带版本号的快照 + 会话级模型覆盖）。"""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path

    def load_state(self, session_id: str) -> tuple[str | None, int]:
        """取快照内容与版本；库不可用时视为新会话。"""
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
        """取该会话的参数覆盖；库不可用时当作无覆盖（回落部署默认）。"""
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
        """写会话级模型参数覆盖（session_states.model_config，归属 conversation）。"""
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
        """乐观并发写；返回新版本，冲突返回 `None`（由调用方决定如何告警）。"""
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
