from __future__ import annotations

import asyncio
from typing import Any

from devops_agent.capability import links as link_io
from devops_agent.capability import skills as skill_io
from devops_agent.capability.catalog import CapabilityCatalog
from devops_agent.capability.lifecycle import CapabilityLifecycle, validate_scope
from devops_agent.capability.models import CapabilityError
from devops_agent.capability.probe import CapabilityProber
from devops_agent.capability.spec import skill_health
from devops_agent.capability.store import CapabilityStore, check_registration, new_id, now
from devops_agent.config import CapabilityPolicy
from devops_agent.ports import CapabilityRunner

_PLACEMENTS = {"local", "opensandbox", "auto", "remote"}


class CapabilityInstaller:
    def __init__(
        self,
        store: CapabilityStore,
        catalog: CapabilityCatalog,
        lifecycle: CapabilityLifecycle,
        prober: CapabilityProber,
        policy: CapabilityPolicy,
        sandbox_runner: CapabilityRunner | None = None,
    ) -> None:
        self.store = store
        self.catalog = catalog
        self.lifecycle = lifecycle
        self.prober = prober
        self.policy = policy
        self.sandbox_runner = sandbox_runner

    async def import_skill(
        self,
        payload: skill_io.SkillPayload,
        *,
        placement: str = "local",
    ) -> dict[str, Any]:
        self.store.require_enabled()
        if placement not in _PLACEMENTS:
            raise CapabilityError("capability_invalid", "未知执行位置")
        if placement == "opensandbox" and self.sandbox_runner is None:
            raise CapabilityError("capability_placement_unavailable", "没有可用的沙箱执行面")
        check_registration(self.store, payload.name)
        capability_id = new_id()
        target = skill_io.write_skill(payload, skill_io.skill_root(self.store.resolve_path()))
        spec = payload.to_spec(str(target))
        health, last_error = skill_health(payload.required_tools)
        stamp = now()
        with self.store.db() as conn:
            self.store.insert(
                conn,
                {
                    "id": capability_id,
                    "kind": "skill",
                    "name": payload.name,
                    "description": payload.description,
                    "transport": None,
                    "placement": placement,
                    "spec": spec,
                    "health": health,
                    "last_error": last_error,
                    "created_at": stamp,
                    "updated_at": stamp,
                },
            )
            self.store.audit(
                conn,
                capability_id,
                "create",
                {"kind": "skill", "files": len(payload.files), "has_scripts": payload.has_scripts},
            )
        if placement == "opensandbox":
            await self.prober.materialize(capability_id, payload)
        return self.catalog.get(capability_id)

    async def install_link(
        self,
        link: str,
        *,
        placement: str = "auto",
        enable: bool = True,
        scope: str = "global",
        session_id: str = "",
    ) -> dict[str, Any]:
        self.store.require_enabled()
        if not self.policy.allow_link_import:
            raise CapabilityError("capability_link_invalid", "链接导入未开启")
        validate_scope(scope, session_id if scope != "global" else "")
        target = link_io.classify_link(link)
        data = await asyncio.to_thread(
            link_io.download_bytes,
            target.url,
            max_bytes=self.policy.max_skill_bytes,
            timeout=self.policy.link_timeout_seconds,
        )
        kind = link_io.sniff_kind(target, data)
        if kind == "skill":
            return await self.install_skill_link(target, data, placement, enable, scope, session_id)
        return await self.install_mcp_link(target, data, placement, enable, scope, session_id)

    async def install_skill_link(
        self,
        target: link_io.LinkTarget,
        data: bytes,
        placement: str,
        enable: bool,
        scope: str,
        session_id: str,
    ) -> dict[str, Any]:
        payload = skill_io.load_skill_zip(data, max_bytes=self.policy.max_skill_bytes)
        payload.source = "link"
        item = await self.import_skill(
            payload, placement="local" if placement == "auto" else placement
        )
        return await self.finish_link(
            item, target, kind="skill", enable=enable, scope=scope, session_id=session_id
        )

    async def install_mcp_link(
        self,
        target: link_io.LinkTarget,
        data: bytes,
        placement: str,
        enable: bool,
        scope: str,
        session_id: str,
    ) -> dict[str, Any]:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CapabilityError("capability_link_invalid", "MCP 配置不是 UTF-8") from exc
        items: list[dict[str, Any]] = []
        for entry in link_io.parse_mcp_config(text):
            if entry.payload is None:
                items.append({"name": entry.name, "error": entry.error})
                continue
            item = await self.install_mcp_entry(entry.payload, placement)
            if isinstance(item, CapabilityError):
                items.append({"name": entry.name, "error": item.message, "error_code": item.code})
                continue
            items.append(
                await self.finish_link(
                    item, target, kind="mcp", enable=enable, scope=scope, session_id=session_id
                )
            )
        return {"kind": "mcp", "host": target.host, "items": items}

    async def install_mcp_entry(
        self, payload: dict[str, Any], placement: str
    ) -> dict[str, Any] | CapabilityError:
        candidate = dict(payload)
        candidate["placement"] = self.link_placement(candidate, placement)
        try:
            return await self.lifecycle.create_mcp(candidate)
        except CapabilityError as exc:
            if exc.code != "capability_name_conflict":
                return exc
            existing = self.store.find_by_name(str(candidate.get("name") or ""))
            return existing.to_dict() if existing is not None else exc

    def link_placement(self, payload: dict[str, Any], requested: str) -> str:
        if str(payload.get("transport") or "") in {"http", "sse"}:
            return "remote"
        if requested in {"local", "opensandbox"}:
            return requested
        if self.policy.allow_local_exec:
            return "local"
        if self.sandbox_runner is not None:
            return "opensandbox"
        return "local"

    async def finish_link(
        self,
        item: dict[str, Any],
        target: link_io.LinkTarget,
        *,
        kind: str,
        enable: bool,
        scope: str,
        session_id: str,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {
            "kind": kind,
            "name": item["name"],
            "id": item["id"],
            "health": item["health"],
            "enabled": item["enabled"],
            "active": item["enabled"],
            "error": "",
        }
        with self.store.db() as conn:
            self.store.audit(conn, item["id"], "import_link", {"kind": kind, "host": target.host})
        if enable:
            try:
                enabled_item = await self.lifecycle.enable(
                    item["id"], scope=scope, scope_id=session_id if scope != "global" else ""
                )
            except CapabilityError as exc:
                result["error"] = exc.message
                result["error_code"] = exc.code
            else:
                result.update(
                    enabled=enabled_item["enabled"],
                    health=enabled_item["health"],
                    active=True,
                )
        return result
