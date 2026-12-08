from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from devops_agent.workflow.delivery_store import DeliveryStore
from devops_agent.workflow.models import WorkflowError

_PORT_MIN = 1
_PORT_MAX = 65535

DEFAULT_HEALTH_PATH = "/health"


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


def require_text(value: str, field: str) -> str:
    text = value.strip()
    if not text:
        raise WorkflowError("workflow_invalid", f"{field} 不能为空", 422)
    return text


def to_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def from_json(text: str, fallback: Any) -> Any:
    try:
        return json.loads(text) if text else fallback
    except json.JSONDecodeError:
        return fallback


def _decode_service(row: dict[str, Any]) -> dict[str, Any]:
    ports = from_json(str(row.get("ports", "")), [])
    depends_on = from_json(str(row.get("depends_on", "")), [])
    env = from_json(str(row.get("env_json", "")), {})
    decoded = {key: value for key, value in row.items() if key != "env_json"}
    return {
        **decoded,
        "ports": ports if isinstance(ports, list) else [],
        "depends_on": depends_on if isinstance(depends_on, list) else [],
        "env": env if isinstance(env, dict) else {},
    }


def _ports(value: Sequence[int]) -> list[int]:
    ports = list(value)
    for port in ports:
        if not isinstance(port, int) or isinstance(port, bool):
            raise WorkflowError("workflow_invalid", f"端口必须是整数: {port!r}", 422)
        if not _PORT_MIN <= port <= _PORT_MAX:
            raise WorkflowError("workflow_invalid", f"端口超出范围 1..65535: {port}", 422)
    return ports


def _depends_on(value: Sequence[str]) -> list[str]:
    return [require_text(str(item), "depends_on") for item in value]


def _health_path(value: str) -> str:
    text = require_text(value or DEFAULT_HEALTH_PATH, "health_path")
    if not text.startswith("/"):
        raise WorkflowError("workflow_invalid", f"health_path 必须以 / 开头: {text}", 422)
    return text


class ProjectService:
    def __init__(self, store: DeliveryStore | None = None) -> None:
        self._store = store if store is not None else DeliveryStore()

    def create_project(
        self,
        name: str,
        *,
        repo: str = "",
        branch: str = "main",
        owner: str = "",
        workspace_id: str = "",
    ) -> dict[str, Any]:
        clean_name = require_text(name, "name")
        if self._store.find_project_by_name(clean_name) is not None:
            raise WorkflowError("workflow_project_duplicate", f"项目已存在: {clean_name}", 409)
        now = now_iso()
        record = {
            "id": new_id("wfpr"),
            "name": clean_name,
            "repo": repo,
            "branch": branch or "main",
            "owner": owner,
            "workspace_id": workspace_id,
            "created_at": now,
            "updated_at": now,
        }
        return self._store.insert_project(record)

    def list_projects(self) -> list[dict[str, Any]]:
        return self._store.list_projects()

    def get_project(self, project_id: str) -> dict[str, Any]:
        row = self._store.get_project(project_id)
        if row is None:
            raise WorkflowError("workflow_project_not_found", "项目不存在", 404)
        return row

    def update_project(self, project_id: str, **fields: Any) -> dict[str, Any]:
        self.get_project(project_id)
        self._store.update_project(project_id, **{**fields, "updated_at": now_iso()})
        return self.get_project(project_id)

    def add_service(
        self,
        project_id: str,
        name: str,
        *,
        image: str = "",
        ports: Sequence[int] = (),
        depends_on: Sequence[str] = (),
        health_path: str = DEFAULT_HEALTH_PATH,
        resources: str = "",
        env: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        self.get_project(project_id)
        clean_name = require_text(name, "name")
        if self._store.find_service_by_name(project_id, clean_name) is not None:
            raise WorkflowError("workflow_service_duplicate", f"服务已存在: {clean_name}", 409)
        now = now_iso()
        record = {
            "id": new_id("wfsv"),
            "project_id": project_id,
            "name": clean_name,
            "image": image,
            "ports": to_json(_ports(ports)),
            "depends_on": to_json(_depends_on(depends_on)),
            "health_path": _health_path(health_path),
            "resources": resources,
            "env_json": to_json(dict(env or {})),
            "created_at": now,
            "updated_at": now,
        }
        return _decode_service(self._store.insert_service(record))

    def list_services(self, project_id: str) -> list[dict[str, Any]]:
        self.get_project(project_id)
        return [_decode_service(row) for row in self._store.list_services(project_id)]

    def delete_service(self, service_id: str) -> bool:
        if self._store.get_service(service_id) is None:
            raise WorkflowError("workflow_service_not_found", "服务不存在", 404)
        return self._store.delete_service(service_id)


__all__ = [
    "DEFAULT_HEALTH_PATH",
    "ProjectService",
    "from_json",
    "new_id",
    "now_iso",
    "require_text",
    "to_json",
]
