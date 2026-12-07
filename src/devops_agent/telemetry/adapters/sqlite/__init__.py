from __future__ import annotations

from devops_agent.contract import PendingPayload
from devops_agent.ports import PendingRun
from devops_agent.storage import connect as connect
from devops_agent.storage import (
    default_db_path as default_db_path,
)
from devops_agent.storage import init_db as init_db
from devops_agent.storage import repository as repository
from devops_agent.telemetry.adapters.sqlite.recorder import MAX_SPAN_TEXT as MAX_SPAN_TEXT
from devops_agent.telemetry.adapters.sqlite.recorder import RunRecorder as RunRecorder
from devops_agent.telemetry.adapters.sqlite.recorder import utc_now as utc_now

__all__ = [
    "MAX_SPAN_TEXT",
    "PendingStore",
    "RunRecorder",
    "connect",
    "default_db_path",
    "init_db",
    "repository",
    "utc_now",
]


def _as_text(value: object) -> str | None:
    return None if value is None else str(value)


class PendingStore:
    def load(self, run_id: int) -> PendingRun | None:
        with repository.connect() as conn:
            repository.init_db(conn)
            row = repository.get_pending(conn, run_id)
        if row is None:
            return None
        return PendingRun(
            run_id=int(str(row["run_id"])),
            session_id=str(row["session_id"]),
            parked=bool(row["parked"]),
            expires_at=str(row["expires_at"] or ""),
            permission=str(row["permission"] or ""),
            payload=PendingPayload.from_json(_as_text(row["pending_json"])),
        )

    def resolve(self, run_id: int, *, now: str) -> bool:
        with repository.connect() as conn:
            repository.init_db(conn)
            return repository.unpark_run(conn, run_id, now=now)

    def bump_asks(self, run_id: int | None) -> int | None:
        if run_id is None:
            return None
        with repository.connect() as conn:
            repository.init_db(conn)
            return repository.bump_asks(conn, run_id)
