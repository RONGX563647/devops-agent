from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


SNAPSHOT_VERSION_KEY = "snapshot_version"


_stats: dict[str, Any] = {"restore_failures": 0, "last_error": ""}


def stamp_snapshot(state: Any, version: int) -> None:
    middle = getattr(state, "middle_context", None)
    if not isinstance(middle, dict):
        return
    middle[SNAPSHOT_VERSION_KEY] = int(version)
    state.middle_context = middle


def record_restore_failure(session_id: str, exc: Exception) -> None:
    _stats["restore_failures"] += 1
    _stats["last_error"] = f"{type(exc).__name__}: {exc}"
    logger.warning(
        "会话快照恢复失败，按新会话处理: session=%s error=%s: %s",
        session_id,
        type(exc).__name__,
        exc,
        exc_info=True,
    )


def restore_stats() -> dict[str, Any]:
    return dict(_stats)


def reset_restore_stats() -> None:
    _stats["restore_failures"] = 0
    _stats["last_error"] = ""
