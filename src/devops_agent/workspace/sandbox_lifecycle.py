from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from devops_agent.workspace import sandbox, store

logger = logging.getLogger(__name__)


ORPHAN_TIMEOUT_MIN = 10


def connection_config(
    *,
    domain: str,
    protocol: str,
    api_key: str,
    request_timeout_seconds: float,
) -> Any:
    try:
        from opensandbox.config.connection import ConnectionConfig  # noqa: PLC0415 - 可选依赖
    except Exception:  # noqa: BLE001 - 可选依赖缺失不是错误
        return None

    kwargs: dict[str, Any] = {"protocol": protocol}
    if api_key:
        kwargs["api_key"] = api_key
    if domain:
        kwargs["domain"] = domain
    if request_timeout_seconds:
        kwargs["request_timeout"] = timedelta(seconds=request_timeout_seconds)
    return ConnectionConfig(**kwargs)


async def destroy(sandbox_id: str, *, config: Any) -> str:
    if not sandbox_id:
        return "unsupported"
    try:
        from opensandbox import Sandbox  # noqa: PLC0415 - 可选依赖
    except Exception:  # noqa: BLE001 - 未装 extra 时无法销毁，按不支持处理
        return "unsupported"
    try:
        handle = await Sandbox.connect(sandbox_id=sandbox_id, connection_config=config)
    except Exception:  # noqa: BLE001 - 平台已回收 / 凭据变化
        logger.warning("重定位沙箱 %s 失败，按已消失处理", sandbox_id, exc_info=True)
        return "failed"
    for method in ("destroy", "kill", "delete"):
        action = getattr(handle, method, None)
        if action is None:
            continue
        try:
            result = action()
            if hasattr(result, "__await__"):
                await result
            return "destroyed"
        except Exception:  # noqa: BLE001 - 换下一个方法
            logger.warning("沙箱 %s 的 %s() 失败", sandbox_id, method, exc_info=True)
    return "unsupported"


def reap_orphans(conn: Any, *, now: datetime | None = None) -> int:
    moment = now or datetime.now(UTC)
    deadline = (moment - timedelta(minutes=ORPHAN_TIMEOUT_MIN)).isoformat(timespec="seconds")
    count = 0
    for row in store.list_sandboxes(conn, states=(sandbox.STATE_DELETING,)):
        if row.updated_at and row.updated_at < deadline and row.error_code != "orphan_unconfirmed":
            store.update_sandbox(
                conn,
                row.workspace_id,
                error_code="orphan_unconfirmed",
                updated_at=moment.isoformat(timespec="seconds"),
            )
            count += 1
    return count


__all__ = ["ORPHAN_TIMEOUT_MIN", "connection_config", "destroy", "reap_orphans"]
