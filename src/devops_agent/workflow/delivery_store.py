from __future__ import annotations

from typing import Any

from devops_agent.storage import repository as repo
from devops_agent.workflow.store import WorkflowStore, _conn


class DeliveryStore(WorkflowStore):
    def insert_approval(self, record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.insert_approval(conn, record)

    def get_approval(self, approval_id: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.get_approval(conn, approval_id)

    def insert_project(self, record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.insert_project(conn, record)

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.get_project(conn, project_id)

    def find_project_by_name(self, name: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.find_project_by_name(conn, name)

    def list_projects(self) -> list[dict[str, Any]]:
        with _conn(self._db_path) as conn:
            return repo.list_projects(conn)

    def update_project(self, project_id: str, **fields: Any) -> bool:
        with _conn(self._db_path) as conn:
            return repo.update_project(conn, project_id, **fields)

    def insert_service(self, record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.insert_service(conn, record)

    def get_service(self, service_id: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.get_service(conn, service_id)

    def find_service_by_name(self, project_id: str, name: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.find_service_by_name(conn, project_id, name)

    def list_services(self, project_id: str) -> list[dict[str, Any]]:
        with _conn(self._db_path) as conn:
            return repo.list_services(conn, project_id)

    def delete_service(self, service_id: str) -> bool:
        with _conn(self._db_path) as conn:
            return repo.delete_service(conn, service_id)

    def insert_deployment(self, record: dict[str, Any]) -> dict[str, Any]:
        with _conn(self._db_path) as conn:
            return repo.insert_deployment(conn, record)

    def get_deployment(self, deployment_id: str) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.get_deployment(conn, deployment_id)

    def list_deployments(
        self,
        *,
        project_id: str | None = None,
        env: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        with _conn(self._db_path) as conn:
            return repo.list_deployments(conn, project_id=project_id, env=env, status=status)

    def update_deployment(self, deployment_id: str, **fields: Any) -> bool:
        with _conn(self._db_path) as conn:
            return repo.update_deployment(conn, deployment_id, **fields)

    def latest_succeeded_deployment(
        self, project_id: str, env: str, *, exclude_id: str = ""
    ) -> dict[str, Any] | None:
        with _conn(self._db_path) as conn:
            return repo.latest_succeeded_deployment(conn, project_id, env, exclude_id=exclude_id)


__all__ = ["DeliveryStore"]
