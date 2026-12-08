from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from devops_agent.capability import skills as skill_io
from devops_agent.capability.catalog import CapabilityCatalog
from devops_agent.capability.installer import CapabilityInstaller
from devops_agent.capability.lifecycle import CapabilityLifecycle
from devops_agent.capability.models import EffectiveCapabilities
from devops_agent.capability.probe import CapabilityProber
from devops_agent.capability.store import CapabilityStore, seed_builtins
from devops_agent.config import CapabilityPolicy, load_capability
from devops_agent.ports import CapabilityRunner


class CapabilityService:
    def __init__(
        self,
        policy: CapabilityPolicy | None = None,
        runner: CapabilityRunner | None = None,
        *,
        sandbox_runner: CapabilityRunner | None = None,
        db_path: Path | None = None,
        actor: str = "local",
    ) -> None:
        self.policy = policy if policy is not None else load_capability()
        self.runner = runner
        self.sandbox_runner = sandbox_runner
        self.db_path = db_path
        self.actor = actor
        self.store = CapabilityStore(self.policy, db_path=db_path, actor=actor)
        self.catalog = CapabilityCatalog(self.store)
        self.prober = CapabilityProber(self.store, self.policy, runner, sandbox_runner)
        self.lifecycle = CapabilityLifecycle(self.store, self.catalog, self.prober, self.policy)
        self.installer = CapabilityInstaller(
            self.store,
            self.catalog,
            self.lifecycle,
            self.prober,
            self.policy,
            sandbox_runner,
        )
        try:
            seed_builtins(self.store)
        except Exception:  # noqa: BLE001 - 内置登记失败不应让能力域整体不可用
            return

    def list_capabilities(
        self,
        *,
        kind: str | None = None,
        query: str = "",
        session_id: str = "",
    ) -> dict[str, Any]:
        return self.catalog.list_capabilities(kind=kind, query=query, session_id=session_id)

    def get(self, capability_id: str, *, audit_limit: int = 10) -> dict[str, Any]:
        return self.catalog.get(capability_id, audit_limit=audit_limit)

    def describe(self, capability_id: str, *, audit_limit: int = 10) -> dict[str, Any]:
        return self.catalog.describe(capability_id, audit_limit=audit_limit)

    def health(self) -> dict[str, Any]:
        return self.catalog.health()

    def audit(self, capability_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return self.catalog.audit(capability_id, limit)

    async def create_mcp(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self.lifecycle.create_mcp(payload)

    async def update_mcp(self, capability_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self.lifecycle.update_mcp(capability_id, payload)

    async def probe(self, capability_id: str) -> list[dict[str, Any]]:
        return await self.prober.probe(capability_id)

    async def enable(
        self,
        capability_id: str,
        *,
        scope: str = "global",
        scope_id: str = "",
    ) -> dict[str, Any]:
        return await self.lifecycle.enable(capability_id, scope=scope, scope_id=scope_id)

    async def disable(
        self,
        capability_id: str,
        *,
        scope: str = "global",
        scope_id: str = "",
    ) -> dict[str, Any]:
        return await self.lifecycle.disable(capability_id, scope=scope, scope_id=scope_id)

    async def set_binding(
        self,
        capability_id: str,
        *,
        scope: str,
        scope_id: str,
        enabled: bool,
    ) -> dict[str, Any]:
        return await self.lifecycle.set_binding(
            capability_id, scope=scope, scope_id=scope_id, enabled=enabled
        )

    def clear_binding(self, capability_id: str, *, scope: str, scope_id: str) -> dict[str, Any]:
        return self.lifecycle.clear_binding(capability_id, scope=scope, scope_id=scope_id)

    def delete(self, capability_id: str) -> None:
        self.lifecycle.delete(capability_id)

    async def import_skill(
        self,
        payload: skill_io.SkillPayload,
        *,
        placement: str = "local",
    ) -> dict[str, Any]:
        return await self.installer.import_skill(payload, placement=placement)

    async def install_link(
        self,
        link: str,
        *,
        placement: str = "auto",
        enable: bool = True,
        scope: str = "global",
        session_id: str = "",
    ) -> dict[str, Any]:
        return await self.installer.install_link(
            link,
            placement=placement,
            enable=enable,
            scope=scope,
            session_id=session_id,
        )

    def effective(self, session_id: str = "", profile: str = "workspace") -> EffectiveCapabilities:
        return self.catalog.effective(session_id, profile)


def open_service(
    *,
    runner: CapabilityRunner | None = None,
    sandbox_runner: CapabilityRunner | None = None,
    db_path: Path | None = None,
) -> CapabilityService:
    return CapabilityService(
        runner=runner,
        sandbox_runner=sandbox_runner,
        db_path=db_path,
    )


def resolve_effective(
    session_id: str = "",
    profile: str = "workspace",
    *,
    runner: CapabilityRunner | None = None,
    db_path: Path | None = None,
) -> EffectiveCapabilities:
    try:
        service = CapabilityService(runner=runner, db_path=db_path)
        return service.effective(session_id, profile)
    except Exception:  # noqa: BLE001 - 能力库损坏只应失去能力，不应失去对话
        return EffectiveCapabilities()


class CapabilityServiceFactory(Protocol):
    def __call__(self) -> CapabilityService: ...
