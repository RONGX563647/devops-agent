from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from devops_agent.storage import repository as repo


@contextlib.contextmanager
def _conn(db_path: Path | None) -> Iterator[Any]:
    with repo.connect(db_path) as conn:
        repo.init_db(conn)
        yield conn


class WorkflowStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path

    def insert_task(self, record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.insert_task(conn, record)

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.get_task(conn, task_id)

    def list_tasks(
        self, *, status: str | None = None, project_id: str | None = None
    ) -> list[dict[str, Any]]:
        with _conn(self._db_path) as conn:
            return repo.list_tasks(conn, status=status, project_id=project_id)

    def update_task_status(self, task_id: str, status: str, updated_at: str) -> bool:
        with _conn(self._db_path) as conn:
            return repo.update_task_status(conn, task_id, status, updated_at)

    def insert_run(self, record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.insert_workflow_run(conn, record)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.get_workflow_run(conn, run_id)

    def list_runs(self, task_id: str | None = None) -> list[dict[str, Any]]:
        with _conn(self._db_path) as conn:
            return repo.list_workflow_runs(conn, task_id=task_id)

    def update_run(
        self,
        run_id: str,
        *,
        status: str,
        output: str,
        error: str,
        started_at: str | None,
        ended_at: str | None,
    ) -> bool:
        with _conn(self._db_path) as conn:
            return repo.update_workflow_run(
                conn,
                run_id,
                status=status,
                output=output,
                error=error,
                started_at=started_at,
                ended_at=ended_at,
            )

    def interrupt_runs(self, *, ended_at: str, reason: str) -> int:
        with _conn(self._db_path) as conn:
            return repo.interrupt_workflow_runs(conn, ended_at=ended_at, reason=reason)

    def insert_stage(self, record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            if not record.get("seq"):
                record = {**record, "seq": repo.next_stage_seq(conn, str(record["run_id"]))}
            return repo.insert_stage(conn, record)

    def get_stage(self, stage_id: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.get_stage(conn, stage_id)

    def list_stages(self, run_id: str) -> list[dict[str, Any]]:
        with _conn(self._db_path) as conn:
            return repo.list_stages(conn, run_id)

    def update_stage(
        self,
        stage_id: str,
        *,
        status: str,
        output: str,
        started_at: str | None,
        ended_at: str | None,
    ) -> bool:
        with _conn(self._db_path) as conn:
            return repo.update_stage(
                conn,
                stage_id,
                status=status,
                output=output,
                started_at=started_at,
                ended_at=ended_at,
            )

    def set_stage_input(self, stage_id: str, value: str) -> bool:
        with _conn(self._db_path) as conn:
            return repo.set_stage_input(conn, stage_id, value)

    def insert_artifact(self, record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.insert_artifact(conn, record)

    def list_artifacts(self, run_id: str) -> list[dict[str, Any]]:
        with _conn(self._db_path) as conn:
            return repo.list_artifacts(conn, run_id)


class ApprovalStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path

    def insert(self, record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.insert_approval(conn, record)

    def get(self, approval_id: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.get_approval(conn, approval_id)

    def list(self, run_id: str = "", state: str | None = None) -> list[dict[str, Any]]:
        with _conn(self._db_path) as conn:
            return repo.list_approvals(conn, run_id, state=state)

    def reap_expired(self, *, now: str) -> int:
        with _conn(self._db_path) as conn:
            return repo.reap_expired_approvals(conn, now=now)

    def open_stage(
        self, *, stage_id: str, approval: dict[str, Any], output: str = ""
    ) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.open_stage_approval(
                conn, stage_id=stage_id, approval=approval, output=output
            )

    def settle_stage(self, *, stage_id: str, approval: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.settle_stage_approval(conn, stage_id=stage_id, approval=approval)

    def decide(
        self,
        approval_id: str,
        *,
        state: str,
        decided_at: str,
        decided_by: str,
        note: str,
    ) -> bool:
        with _conn(self._db_path) as conn:
            return repo.decide_approval(
                conn,
                approval_id,
                state=state,
                decided_at=decided_at,
                decided_by=decided_by,
                note=note,
            )


class DeployStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path

    def insert(self, record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.insert_deploy(conn, record)

    def get(self, deploy_id: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.get_deploy(conn, deploy_id)

    def list(self, run_id: str = "", env: str | None = None) -> list[dict[str, Any]]:
        with _conn(self._db_path) as conn:
            return repo.list_deploys(conn, run_id, env=env)

    def last_succeeded_deploy(self, project_id: str, env: str) -> str:
        with _conn(self._db_path) as conn:
            return repo.last_succeeded_deploy(conn, project_id, env)

    def finish(
        self, deploy_id: str, *, status: str, reason: str, commit: str, ended_at: str
    ) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.finish_deploy(
                conn,
                deploy_id,
                status=status,
                reason=reason,
                commit=commit,
                ended_at=ended_at,
            )

    def begin(self, deploy_id: str, *, project_id: str, env: str) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.begin_deploy(conn, deploy_id, project_id=project_id, env=env)

    def attach_approval(self, deploy_id: str, approval_id: str) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.attach_deploy_approval(conn, deploy_id, approval_id)

    def set_health(
        self, deploy_id: str, *, state: str, path: str, checked_at: str
    ) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.set_deploy_health(
                conn, deploy_id, state=state, path=path, checked_at=checked_at
            )

    def rollback(self, *, source: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.insert_rollback_deploy(conn, source=source, record=record)


__all__ = ["ApprovalStore", "DeployStore", "WorkflowStore"]
