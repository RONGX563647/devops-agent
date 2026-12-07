from __future__ import annotations

from collections.abc import Callable
from typing import Any

from devops_agent.capability.catalog import CapabilityCatalog
from devops_agent.capability.models import CapabilityError
from devops_agent.capability.probe import CapabilityProber
from devops_agent.capability.spec import mcp_fields
from devops_agent.capability.store import CapabilityStore, new_id, now
from devops_agent.config import CapabilityPolicy

_SCOPES = {"global", "workspace", "session"}


def validate_scope(scope: str, scope_id: str) -> None:
    if scope not in _SCOPES:
        raise CapabilityError("capability_invalid", "未知绑定范围")
    if scope != "global" and not scope_id:
        raise CapabilityError("capability_invalid", "非全局绑定必须给出 scope_id")


class CapabilityLifecycle:
    def __init__(
        self,
        store: CapabilityStore,
        catalog: CapabilityCatalog,
        prober: CapabilityProber,
        policy: CapabilityPolicy,
    ) -> None:
        self.store = store
        self.catalog = catalog
        self.prober = prober
        self.policy = policy

    def name_checker(self, conn: Any) -> Callable[[str, str], str]:
        return lambda name, capability_id: self.store.validate_name(conn, name, capability_id)

    async def create_mcp(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.store.require_enabled()
        capability_id = new_id()
        stamp = now()
        with self.store.db() as conn:
            name, transport, placement, spec = mcp_fields(
                payload,
                None,
                allow_local_exec=self.policy.allow_local_exec,
                check_name=self.name_checker(conn),
            )
            count = len(self.store.rows(conn, kind="mcp"))
            if count >= self.policy.max_servers:
                raise CapabilityError("capability_limit_exceeded", "MCP 数量超过上限")
            self.store.insert(
                conn,
                {
                    "id": capability_id,
                    "kind": "mcp",
                    "name": name,
                    "description": str(payload.get("description") or ""),
                    "transport": transport,
                    "placement": placement,
                    "spec": spec,
                    "created_at": stamp,
                    "updated_at": stamp,
                },
            )
            self.store.audit(conn, capability_id, "create", {"transport": transport})
        try:
            await self.prober.probe(capability_id)
        except CapabilityError:
            return self.catalog.get(capability_id)
        return self.catalog.get(capability_id)

    async def update_mcp(self, capability_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.store.require_enabled()
        with self.store.db() as conn:
            current = self.store.get(conn, capability_id)
            name, transport, placement, spec = mcp_fields(
                payload,
                current,
                allow_local_exec=self.policy.allow_local_exec,
                check_name=self.name_checker(conn),
            )
            self.store.update(
                conn,
                capability_id,
                {
                    "name": name,
                    "description": str(payload.get("description") or current.description),
                    "transport": transport,
                    "placement": placement,
                    "health": "unknown",
                    "last_error": "",
                    "updated_at": now(),
                },
                spec=spec,
            )
            self.store.audit(conn, capability_id, "update", {"transport": transport})
        if current.enabled:
            try:
                await self.prober.probe(capability_id)
            except CapabilityError:
                pass
        return self.catalog.get(capability_id)

    async def enable(
        self,
        capability_id: str,
        *,
        scope: str = "global",
        scope_id: str = "",
    ) -> dict[str, Any]:
        self.store.require_enabled()
        await self.prober.probe(capability_id)
        with self.store.db() as conn:
            self.store.get(conn, capability_id)
            validate_scope(scope, scope_id)
            if scope == "global":
                self.store.update(
                    conn,
                    capability_id,
                    {"enabled": 1, "health": "ready", "last_error": "", "updated_at": now()},
                )
            self.store.bind(conn, capability_id, scope, scope_id, True)
            self.store.audit(conn, capability_id, "enable", {"scope": scope, "scope_id": scope_id})
        return self.catalog.get(capability_id)

    async def disable(
        self,
        capability_id: str,
        *,
        scope: str = "global",
        scope_id: str = "",
    ) -> dict[str, Any]:
        self.store.require_enabled()
        validate_scope(scope, scope_id)
        with self.store.db() as conn:
            self.store.get(conn, capability_id)
            if scope == "global":
                self.store.update(conn, capability_id, {"enabled": 0, "updated_at": now()})
                self.store.unbind(conn, capability_id, scope, scope_id)
            else:
                self.store.bind(conn, capability_id, scope, scope_id, False)
            self.store.audit(conn, capability_id, "disable", {"scope": scope, "scope_id": scope_id})
        return self.catalog.get(capability_id)

    async def set_binding(
        self,
        capability_id: str,
        *,
        scope: str,
        scope_id: str,
        enabled: bool,
    ) -> dict[str, Any]:
        self.store.require_enabled()
        if scope == "global":
            raise CapabilityError("capability_invalid", "global 绑定请走启用/停用接口")
        validate_scope(scope, scope_id)
        with self.store.db() as conn:
            self.store.get(conn, capability_id)
            self.store.bind(conn, capability_id, scope, scope_id, enabled)
            self.store.audit(
                conn,
                capability_id,
                "enable" if enabled else "disable",
                {"scope": scope, "scope_id": scope_id},
            )
        return self.catalog.get(capability_id)

    def clear_binding(self, capability_id: str, *, scope: str, scope_id: str) -> dict[str, Any]:
        self.store.require_enabled()
        if scope == "global":
            raise CapabilityError("capability_invalid", "global 绑定请走启用/停用接口")
        validate_scope(scope, scope_id)
        with self.store.db() as conn:
            self.store.get(conn, capability_id)
            self.store.unbind(conn, capability_id, scope, scope_id)
            self.store.audit(conn, capability_id, "unbind", {"scope": scope, "scope_id": scope_id})
        return self.catalog.get(capability_id)

    def delete(self, capability_id: str) -> None:
        self.store.require_enabled()
        with self.store.db() as conn:
            capability = self.store.get(conn, capability_id)
            if capability.spec.get("builtin"):
                raise CapabilityError("capability_invalid", "内置能力不可删除，只能停用")
            if capability.enabled or self.store.count_bindings(
                conn, capability_id, active_only=True
            ):
                raise CapabilityError("capability_binding_conflict", "仍在启用，先停用再删除")
            self.store.remove(conn, capability_id)
            self.store.audit(conn, capability_id, "delete")
