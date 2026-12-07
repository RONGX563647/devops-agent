from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from devops_agent.storage import repository as repo

ORPHAN_AFTER_SECONDS = 6 * 3600


ORPHAN_REASON = "Orphaned: 进程重启，本轮未收尾"


def reap_orphan_runs(
    db_path: Path | None = None,
    *,
    older_than: int = ORPHAN_AFTER_SECONDS,
    now: datetime | None = None,
) -> int:
    moment = now or datetime.now(UTC)
    cutoff = (moment - timedelta(seconds=older_than)).isoformat()
    try:
        with repo.connect(db_path) as conn:
            repo.init_db(conn)
            return repo.reap_orphan_runs(
                conn, started_before=cutoff, ended_at=moment.isoformat(), reason=ORPHAN_REASON
            )
    except Exception:  # noqa: BLE001 - 观测库坏了只影响观测，不能拦住服务启动
        return 0
