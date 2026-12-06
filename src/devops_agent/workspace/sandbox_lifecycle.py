"""沙箱生命周期：suspend / destroy / 孤儿收敛（SPEC-0026 §7.2/§7.4）。

`close()` 的语义不能复用：框架的 `close()` 只做 `pause()`，为的是下次能 resume
同一台沙箱。删除工作区要的是**不可恢复**的销毁 —— 两者混用会得到一个「删了但还能
连回来」的沙箱，账单继续走。

反直觉的坑：`_teardown_backend` 在 `pause()` 之后把 `self._sandbox = None`，
所以「先 close 再 kill」拿不到对象。正确顺序是 **先读 `sandbox_id`** → close →
用 id 重新定位 → 销毁。若 SDK 确实没有销毁能力，就退化为 pause + `deleting`
+ 平台 TTL 兜底，并在 `/health` 如实报 `orphan_risk` —— 不假装删掉了。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from devops_agent.workspace import sandbox, store

logger = logging.getLogger(__name__)

# `deleting` 超过这个时长仍未确认 → 记 `orphan_unconfirmed`，行保留（留证不删）
ORPHAN_TIMEOUT_MIN = 10


def connection_config(
    *,
    domain: str,
    protocol: str,
    api_key: str,
    request_timeout_seconds: float,
) -> Any:
    """自建 ConnectionConfig；未装 `[opensandbox]` extra 时返回 None。

    不调 `workspace._connection_config()`：那是私有方法，小版本升级就断。
    `api_key` 仍只从环境变量来，不经配置库、不进日志。

    返回 None 而不是抛：调用方（删除工作区）拿不到 config 就该退化成
    「销毁不支持 + 平台 TTL」，而不是把删除整体打成 500。
    """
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
    """销毁远端实例；返回 `destroyed` / `unsupported` / `failed`。

    只调公开 API：`Sandbox.connect(...)` + 终止方法。SDK 1.3.0 实测有
    `destroy()`（= kill + close）与 `kill()`，**没有** `delete()`；按
    `destroy → kill → delete` 的顺序试，第一个成功的即为结果。
    """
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
    """收敛 `deleting` 超时的行：记 `orphan_unconfirmed`，**不删行**。

    删行等于放弃对「可能还在跑、还在计费」的沙箱的唯一线索；留一行错误码，
    排障时能直接看到是哪个实例没确认销毁。
    """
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
