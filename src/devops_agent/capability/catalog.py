from __future__ import annotations

from typing import Any

from devops_agent.capability import detail as detail_io
from devops_agent.capability.models import Capability, EffectiveCapabilities
from devops_agent.capability.spec import tool_allowed
from devops_agent.capability.store import CapabilityStore


class CapabilityCatalog:
    def __init__(self, store: CapabilityStore) -> None:
        self.store = store

    def list_capabilities(
        self,
        *,
        kind: str | None = None,
        query: str = "",
        session_id: str = "",
    ) -> dict[str, Any]:
        self.store.require_enabled()
        needle = query.strip().lower()
        with self.store.db() as conn:
            items = [self.store.hydrate(conn, row) for row in self.store.rows(conn, kind=kind)]
        if needle:
            items = [
                item
                for item in items
                if needle in item.name.lower() or needle in item.description.lower()
            ]
        return {
            "items": [
                {**item.to_dict(), "effective": binding_on(item, session_id)} for item in items
            ]
        }

    def get(self, capability_id: str, *, audit_limit: int = 10) -> dict[str, Any]:
        self.store.require_enabled()
        with self.store.db() as conn:
            capability = self.store.get(conn, capability_id)
            audit = self.store.audit_entries(conn, capability_id, audit_limit)
        return {**capability.to_dict(), "audit": audit}

    def describe(self, capability_id: str, *, audit_limit: int = 10) -> dict[str, Any]:
        self.store.require_enabled()
        with self.store.db() as conn:
            capability = self.store.get(conn, capability_id)
            audit = self.store.audit_entries(conn, capability_id, audit_limit)
        return {
            **capability.detail_dict(),
            "audit": audit,
            "detail": detail_io.detail_block(capability),
        }

    def health(self) -> dict[str, Any]:
        with self.store.db() as conn:
            rows = self.store.rows(conn)
        enabled = [row for row in rows if row["enabled"]]
        counts: dict[str, int] = {}
        for row in enabled:
            counts[str(row["placement"])] = counts.get(str(row["placement"]), 0) + 1
        return {
            "total": len(rows),
            "enabled": len(enabled),
            "ready": sum(1 for row in enabled if row["health"] == "ready"),
            "unhealthy": sum(1 for row in enabled if row["health"] != "ready"),
            "by_placement": counts,
        }

    def audit(self, capability_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self.store.db() as conn:
            self.store.get(conn, capability_id)
            return self.store.audit_entries(conn, capability_id, limit)

    def effective(self, session_id: str = "", profile: str = "workspace") -> EffectiveCapabilities:
        self.store.require_enabled()
        with self.store.db() as conn:
            rows = self.store.rows(conn)
            capabilities = [self.store.hydrate(conn, row) for row in rows]
        selected: list[Capability] = []
        hidden: list[dict[str, Any]] = []
        for capability in capabilities:
            exposed, reason = _expose(capability, session_id, profile)
            if exposed is None:
                hidden.append({"id": capability.id, "reason": reason})
            else:
                selected.append(exposed)
        return EffectiveCapabilities(
            mcp_servers=tuple(item for item in selected if item.kind == "mcp"),
            skills=tuple(item for item in selected if item.kind == "skill"),
            hidden=tuple(hidden),
        )


def binding_on(capability: Capability, session_id: str) -> bool:
    if session_id:
        for binding in capability.bindings:
            if binding["scope"] == "session" and binding["scope_id"] == session_id:
                return bool(binding["enabled"])
    return capability.enabled


def _expose(capability: Capability, session_id: str, profile: str) -> tuple[Capability | None, str]:
    if not binding_on(capability, session_id):
        return None, "disabled"
    if capability.health != "ready":
        return None, "unhealthy"
    if capability.kind != "mcp":
        return capability, ""
    capability.tools = [tool for tool in capability.tools if tool_allowed(tool, profile)]
    if not capability.tools:
        return None, "permission"
    return capability, ""
