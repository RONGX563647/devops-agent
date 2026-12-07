from __future__ import annotations

from devops_agent.contract import PendingPayload
from devops_agent.ports import PendingRun
from devops_agent.storage import repository as repo


def _as_text(value: object) -> str | None:
    return None if value is None else str(value)


class PendingStore:
    def load(self, run_id: int) -> PendingRun | None:
        with repo.connect() as conn:
            repo.init_db(conn)
            row = repo.get_pending(conn, run_id)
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
        with repo.connect() as conn:
            repo.init_db(conn)
            return repo.unpark_run(conn, run_id, now=now)

    def bump_asks(self, run_id: int | None) -> int | None:
        if run_id is None:
            return None
        with repo.connect() as conn:
            repo.init_db(conn)
            return repo.bump_asks(conn, run_id)


__all__ = ["PendingStore"]
