from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from devops_agent.storage import repository as repo
from devops_agent.workflow.models import ProjectRecord, ServiceRecord, WorkflowError
from devops_agent.workflow.store import _conn


def _validate_service(
    name: str, ports: Sequence[int], depends_on: Sequence[str]
) -> tuple[str, list[str]]:
    clean = _text(name)
    if not clean:
        raise WorkflowError("workflow_invalid", "服务名不能为空", 422)
    for port in ports:
        if not 1 <= int(port) <= 65535:
            raise WorkflowError("workflow_invalid", f"端口非法: {port}", 422)
    names = [_text(dep) for dep in depends_on]
    if clean in names:
        raise WorkflowError("workflow_invalid", "服务不能依赖自身", 422)
    return clean, names


def _ensure_service_slot(conn: Any, project_id: str, name: str, depends_on: Sequence[str]) -> None:
    if repo.get_project(conn, project_id) is None:
        raise WorkflowError("workflow_not_found", "项目不存在", 404)
    for dep in depends_on:
        if repo.find_service_by_name(conn, project_id, dep) is None:
            raise WorkflowError("workflow_not_found", f"依赖的服务不存在: {dep}", 404)
    if repo.find_service_by_name(conn, project_id, name) is not None:
        raise WorkflowError("workflow_conflict", f"服务已存在: {name}", 409)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:12]}"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _text(value: Any) -> str:
    return str(value or "").strip()


class ProjectService:
    def __init__(self, db_path: Any = None) -> None:
        self._db_path = db_path

    def create(
        self, name: str, *, repo_url: str = "", branch: str = "main", owner: str = ""
    ) -> ProjectRecord:
        clean = _text(name)
        if not clean:
            raise WorkflowError("workflow_invalid", "项目名不能为空", 422)
        now = _now()
        with _conn(self._db_path) as conn:
            if repo.find_project_by_name(conn, clean) is not None:
                raise WorkflowError("workflow_conflict", f"项目已存在: {clean}", 409)
            row = repo.insert_project(
                conn,
                {
                    "id": _new_id("wfp"),
                    "name": clean,
                    "repo": _text(repo_url),
                    "branch": _text(branch),
                    "owner": _text(owner),
                    "created_at": now,
                    "updated_at": now,
                },
            )
        return ProjectRecord.from_row(row)

    def get(self, project_id: str) -> ProjectRecord:
        with _conn(self._db_path) as conn:
            row = repo.get_project(conn, project_id)
        if row is None:
            raise WorkflowError("workflow_not_found", "项目不存在", 404)
        return ProjectRecord.from_row(row)

    def list_all(self) -> list[ProjectRecord]:
        with _conn(self._db_path) as conn:
            return [ProjectRecord.from_row(row) for row in repo.list_projects(conn)]

    def add_service(
        self,
        project_id: str,
        name: str,
        *,
        image: str = "",
        ports: Sequence[int] = (),
        depends_on: Sequence[str] = (),
        health_path: str = "",
        env: dict[str, str] | None = None,
    ) -> ServiceRecord:
        clean, names = _validate_service(name, ports, depends_on)
        now = _now()
        with _conn(self._db_path) as conn:
            _ensure_service_slot(conn, project_id, clean, names)
            row = repo.insert_service(
                conn,
                {
                    "id": _new_id("wfs"),
                    "project_id": project_id,
                    "name": clean,
                    "image": _text(image),
                    "ports": json.dumps([int(p) for p in ports]),
                    "depends_on": json.dumps(names),
                    "health_path": _text(health_path),
                    "env_json": json.dumps({str(k): str(v) for k, v in (env or {}).items()}),
                    "created_at": now,
                    "updated_at": now,
                },
            )
        return ServiceRecord.from_row(row)

    def services(self, project_id: str) -> list[ServiceRecord]:
        with _conn(self._db_path) as conn:
            return [ServiceRecord.from_row(row) for row in repo.list_services(conn, project_id)]

    def service_order(self, project_id: str) -> list[str]:
        services = self.services(project_id)
        by_name = {svc.name: svc for svc in services}
        ordered: list[str] = []
        seen: set[str] = set()
        visiting: set[str] = set()

        def visit(name: str) -> None:
            if name in seen:
                return
            if name in visiting:
                raise WorkflowError("workflow_cycle", f"服务依赖成环: {name}", 422)
            visiting.add(name)
            for dep in by_name[name].depends_on:
                if dep in by_name:
                    visit(dep)
            visiting.discard(name)
            seen.add(name)
            ordered.append(name)

        for name in sorted(by_name):
            visit(name)
        return ordered

    def remove_service(self, service_id: str) -> bool:
        with _conn(self._db_path) as conn:
            row = repo.get_service(conn, service_id)
            if row is None:
                raise WorkflowError("workflow_not_found", "服务不存在", 404)
            dependents = [
                str(svc["name"])
                for svc in repo.list_services(conn, str(row["project_id"]))
                if str(row["name"]) in json.loads(svc["depends_on"] or "[]")
            ]
            if dependents:
                raise WorkflowError(
                    "workflow_conflict",
                    f"仍被依赖，不能删除: {', '.join(sorted(dependents))}",
                    409,
                )
            return repo.delete_service(conn, service_id)
