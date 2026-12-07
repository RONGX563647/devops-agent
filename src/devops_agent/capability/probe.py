from __future__ import annotations

from typing import Any

from devops_agent.capability import skills as skill_io
from devops_agent.capability.models import Capability, CapabilityError
from devops_agent.capability.spec import missing_tools, server_spec, tool_payload
from devops_agent.capability.store import CapabilityStore, now
from devops_agent.config import CapabilityPolicy
from devops_agent.ports import CapabilityRunner, McpServerSpec, ProbeResult, SkillFiles


class CapabilityProber:
    def __init__(
        self,
        store: CapabilityStore,
        policy: CapabilityPolicy,
        runner: CapabilityRunner | None = None,
        sandbox_runner: CapabilityRunner | None = None,
    ) -> None:
        self.store = store
        self.policy = policy
        self.runner = runner
        self.sandbox_runner = sandbox_runner

    def runner_for(self, placement: str) -> CapabilityRunner | None:
        if placement == "opensandbox":
            return self.sandbox_runner
        return self.runner

    def server_spec(self, capability: Capability) -> McpServerSpec:
        return server_spec(capability, float(self.policy.probe_timeout_seconds))

    async def probe(self, capability_id: str) -> list[dict[str, Any]]:
        self.store.require_enabled()
        with self.store.db() as conn:
            capability = self.store.get(conn, capability_id)
            if capability.kind == "skill":
                return self.probe_skill(conn, capability)
            spec = self.server_spec(capability)
            tools = await self.probe_mcp(spec)
            self.check_tool_limits(conn, capability_id, tools)
            self.store.replace_tools(
                conn,
                capability_id,
                [
                    {
                        "tool_name": tool.name,
                        "description": tool.description,
                        "input_schema": dict(tool.input_schema),
                        "read_only": tool.read_only,
                    }
                    for tool in tools.tools
                ],
            )
            self.store.record_probe(
                conn,
                capability_id,
                health="ready",
                detail={"tools": len(tools.tools), "ok": True},
            )
            return tool_payload(tools.tools)

    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        runner = self.runner_for(spec.placement)
        if runner is None:
            raise CapabilityError("capability_placement_unavailable", "没有可用的执行 runner")
        result = await runner.probe_mcp(spec)
        if result.ok:
            return result
        code = result.error_code or "capability_probe_failed"
        with self.store.db() as conn:
            self.store.record_probe(
                conn,
                spec.capability_id,
                health="failed",
                error=result.error,
                detail={"ok": False, "error": code},
            )
        raise CapabilityError(code, result.error)

    def probe_skill(self, conn: Any, capability: Capability) -> list[dict[str, Any]]:
        required = [str(item) for item in capability.spec.get("required_tools") or []]
        missing = missing_tools(required)
        if missing:
            message = f"缺少依赖工具: {', '.join(missing)}"
            self.store.record_probe(
                conn,
                capability.id,
                health="unhealthy",
                error=message,
                detail={"ok": False, "missing": missing},
            )
            raise CapabilityError("capability_probe_failed", message)
        self.store.record_probe(conn, capability.id, health="ready", detail={"ok": True})
        return []

    def check_tool_limits(self, conn: Any, capability_id: str, result: ProbeResult) -> None:
        if len(result.tools) > self.policy.max_tools_per_server:
            raise CapabilityError("capability_limit_exceeded", "单服务工具数超过上限")
        total = len(result.tools)
        for row in self.store.rows(conn, kind="mcp"):
            if row["id"] != capability_id:
                total += len(self.store.tool_rows(conn, row["id"]))
        if total > self.policy.max_tools_total:
            raise CapabilityError("capability_limit_exceeded", "工具总数超过上限")

    async def materialize(self, capability_id: str, payload: skill_io.SkillPayload) -> None:
        if self.sandbox_runner is None:
            raise CapabilityError("capability_placement_unavailable", "没有可用的沙箱执行面")
        result = await self.sandbox_runner.materialize_skill(
            SkillFiles(
                capability_id=capability_id,
                name=payload.name,
                root=payload.name,
                files=tuple(
                    (path, data.decode("utf-8", errors="replace"))
                    for path, data in payload.files.items()
                ),
            )
        )
        with self.store.db() as conn:
            if result.ok:
                self.store.audit(conn, capability_id, "probe", {"sandbox": result.sandbox_id})
                return
            self.store.update(
                conn,
                capability_id,
                {"health": "failed", "last_error": result.error[:500], "updated_at": now()},
            )
            self.store.audit(
                conn, capability_id, "probe", {"ok": False, "sandbox_error": result.error}
            )
