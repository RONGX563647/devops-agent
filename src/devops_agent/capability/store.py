from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devops_agent.capability import builtin as builtin_io
from devops_agent.capability.models import Capability, CapabilityError, CapabilityTool
from devops_agent.capability.spec import exposed_name, to_capability
from devops_agent.config import CapabilityPolicy
from devops_agent.storage import repository

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def now() -> str:
    return datetime.now(UTC).isoformat()


def new_id() -> str:
    return f"cap_{uuid.uuid4().hex[:16]}"


class CapabilityStore:
    def __init__(
        self,
        policy: CapabilityPolicy,
        *,
        db_path: Path | None = None,
        actor: str = "local",
    ) -> None:
        self.policy = policy
        self.db_path = db_path
        self.actor = actor

    @contextmanager
    def db(self) -> Iterator[Any]:
        with repository.connect(self.db_path) as conn:
            repository.init_db(conn)
            yield conn

    def resolve_path(self) -> Path:
        return self.db_path if self.db_path is not None else repository.default_db_path()

    def require_enabled(self) -> None:
        if not self.policy.enabled:
            raise CapabilityError("capability_not_found", "能力中心未启用")

    def rows(self, conn: Any, *, kind: str | None = None) -> list[dict[str, Any]]:
        return repository.list_capabilities(conn, kind=kind)

    def insert(self, conn: Any, record: dict[str, Any]) -> None:
        repository.insert_capability(conn, record)

    def update(
        self,
        conn: Any,
        capability_id: str,
        fields: dict[str, Any],
        *,
        spec: dict[str, Any] | None = None,
    ) -> None:
        payload = dict(fields)
        if spec is not None:
            payload["spec_json"] = json.dumps(spec, ensure_ascii=False, sort_keys=True)
        repository.update_capability(conn, capability_id, payload)

    def remove(self, conn: Any, capability_id: str) -> None:
        repository.purge_bindings(conn, capability_id)
        repository.soft_delete_capability(conn, capability_id, now())

    def get(self, conn: Any, capability_id: str) -> Capability:
        row = repository.get_capability(conn, capability_id)
        if row is None or row["deleted_at"]:
            raise CapabilityError("capability_not_found", "能力不存在或已删除")
        return self.hydrate(conn, row)

    def hydrate(self, conn: Any, row: dict[str, Any]) -> Capability:
        capability = to_capability(row)
        capability.tools = [
            CapabilityTool(
                name=item["tool_name"],
                description=item["description"],
                input_schema=item["input_schema"],
                read_only=item["read_only"],
                exposed=exposed_name(capability.name, item["tool_name"]),
            )
            for item in repository.list_mcp_tools(conn, capability.id)
        ]
        capability.bindings = repository.list_bindings(conn, capability.id)
        return capability

    def tool_rows(self, conn: Any, capability_id: str) -> list[dict[str, Any]]:
        return repository.list_mcp_tools(conn, capability_id)

    def replace_tools(self, conn: Any, capability_id: str, tools: Sequence[dict[str, Any]]) -> None:
        repository.replace_mcp_tools(conn, capability_id, list(tools), now())

    def audit(
        self,
        conn: Any,
        capability_id: str,
        action: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        repository.add_audit(conn, capability_id, action, detail or {}, now(), self.actor)

    def audit_entries(self, conn: Any, capability_id: str, limit: int) -> list[dict[str, Any]]:
        return repository.list_audit(conn, capability_id, limit)

    def record_probe(
        self,
        conn: Any,
        capability_id: str,
        *,
        health: str,
        error: str = "",
        detail: dict[str, Any],
    ) -> None:
        self.update(
            conn,
            capability_id,
            {
                "health": health,
                "last_error": error[:500],
                "last_probe_at": now(),
                "updated_at": now(),
            },
        )
        self.audit(conn, capability_id, "probe", detail)

    def bind(
        self,
        conn: Any,
        capability_id: str,
        scope: str,
        scope_id: str,
        enabled: bool,
    ) -> None:
        repository.upsert_binding(conn, capability_id, scope, scope_id, enabled, now())

    def unbind(self, conn: Any, capability_id: str, scope: str, scope_id: str) -> None:
        repository.delete_binding(conn, capability_id, scope, scope_id)

    def count_bindings(self, conn: Any, capability_id: str, *, active_only: bool) -> int:
        return repository.count_bindings(conn, capability_id, active_only=active_only)

    def validate_name(self, conn: Any, name: str, capability_id: str = "") -> str:
        if not _NAME_RE.fullmatch(name):
            raise CapabilityError("capability_invalid", "名称只允许小写字母、数字与 -")
        other = repository.find_capability_by_name(conn, name)
        if other is not None and other["id"] != capability_id:
            raise CapabilityError("capability_name_conflict", "名称已存在")
        return name

    def find_by_name(self, name: str) -> Capability | None:
        with self.db() as conn:
            row = repository.find_capability_by_name(conn, name)
            return self.hydrate(conn, row) if row is not None else None


def check_registration(store: CapabilityStore, name: str) -> None:
    with store.db() as conn:
        if repository.find_capability_by_name(conn, name) is not None:
            raise CapabilityError("capability_name_conflict", "名称已存在")
        if len(repository.list_capabilities(conn, kind="skill")) >= store.policy.max_skills:
            raise CapabilityError("capability_limit_exceeded", "技能数量超过上限")


def seed_builtins(store: CapabilityStore) -> None:
    if not store.policy.enabled or not store.policy.seed_builtins:
        return
    for item in builtin_io.BUILTIN_SKILLS:
        path = builtin_io.builtin_skill_path(item.name)
        if path is None:
            continue
        with store.db() as conn:
            if repository.get_capability(conn, item.id) is not None:
                continue
            stamp = now()
            repository.insert_capability(
                conn,
                {
                    "id": item.id,
                    "kind": "skill",
                    "name": item.name,
                    "description": item.description,
                    "transport": None,
                    "placement": "local",
                    "spec": {
                        "source": "builtin",
                        "builtin": True,
                        "local_path": str(path),
                        "entry": "SKILL.md",
                        "required_tools": [],
                        "file_manifest": [],
                    },
                    "enabled": True,
                    "health": "ready",
                    "created_at": stamp,
                    "updated_at": stamp,
                },
            )
            store.audit(conn, item.id, "create", {"builtin": True})
