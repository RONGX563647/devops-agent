"""能力域服务 —— 注册、启停、绑定解析与三重闸门（SPEC-0024 §4/§6.3）。

不变量：

- 未开启、未就绪或权限不允许的能力都不进入 `EffectiveCapabilities`；
- 开启前必须探测成功，失败不落 `enabled=1`；
- `placement=opensandbox` 且无沙箱时显式报错，不静默回落宿主；
- 密钥只以 `vault://` 引用出现在响应与审计里。
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devops_agent.capability import skills as skill_io
from devops_agent.capability.models import (
    Capability,
    CapabilityError,
    CapabilityTool,
    EffectiveCapabilities,
)
from devops_agent.config import CapabilityPolicy, load_capability
from devops_agent.contract import READONLY_TOOL_NAMES, WRITE_TOOL_NAMES
from devops_agent.ports import CapabilityRunner, McpServerSpec, ProbeResult, SkillFiles
from devops_agent.storage import repository

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_TRANSPORTS = {"stdio", "http", "sse"}
_PLACEMENTS = {"local", "opensandbox", "auto", "remote"}
# 只读档只能看见只读工具；auto 档拒绝写型工具（SPEC-0024 §6.4）。
_PROFILE_WRITE = {"workspace", "execute", "unrestricted"}

_BUILTIN_TOOLS = frozenset(READONLY_TOOL_NAMES + WRITE_TOOL_NAMES)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id() -> str:
    return f"cap_{uuid.uuid4().hex[:16]}"


def _slug(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)


class CapabilityService:
    """能力域用例入口；HTTP 适配器只做参数解析与错误翻译。"""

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

    # ── 存储 ─────────────────────────────────────────────────────
    @contextmanager
    def _db(self) -> Iterator[Any]:
        with repository.connect(self.db_path) as conn:
            repository.init_db(conn)
            yield conn

    def _require_enabled(self) -> None:
        if not self.policy.enabled:
            raise CapabilityError("capability_not_found", "能力中心未启用")

    def _get(self, conn: Any, capability_id: str) -> Capability:
        row = repository.get_capability(conn, capability_id)
        if row is None or row["deleted_at"]:
            raise CapabilityError("capability_not_found", "能力不存在或已删除")
        return self._hydrate(conn, row)

    def _hydrate(self, conn: Any, row: dict[str, Any]) -> Capability:
        capability = _to_capability(row)
        capability.tools = [
            CapabilityTool(
                name=item["tool_name"],
                description=item["description"],
                input_schema=item["input_schema"],
                read_only=item["read_only"],
                exposed=_exposed_name(capability.name, item["tool_name"]),
            )
            for item in repository.list_mcp_tools(conn, capability.id)
        ]
        capability.bindings = repository.list_bindings(conn, capability.id)
        return capability

    def _audit(
        self,
        conn: Any,
        capability_id: str,
        action: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        repository.add_audit(conn, capability_id, action, detail or {}, _now(), self.actor)

    # ── 查询 ─────────────────────────────────────────────────────
    def list_capabilities(
        self,
        *,
        kind: str | None = None,
        query: str = "",
        session_id: str = "",
    ) -> dict[str, Any]:
        """列表：合并工具数、绑定与当前会话的生效状态。"""
        self._require_enabled()
        needle = query.strip().lower()
        with self._db() as conn:
            items = [
                self._hydrate(conn, row) for row in repository.list_capabilities(conn, kind=kind)
            ]
        if needle:
            items = [
                item
                for item in items
                if needle in item.name.lower() or needle in item.description.lower()
            ]
        return {
            "items": [
                {**item.to_dict(), "effective": self._binding_on(item, session_id)}
                for item in items
            ]
        }

    def get(self, capability_id: str, *, audit_limit: int = 10) -> dict[str, Any]:
        """详情：能力、工具、绑定与最近审计。"""
        self._require_enabled()
        with self._db() as conn:
            capability = self._get(conn, capability_id)
            audit = repository.list_audit(conn, capability_id, audit_limit)
        return {**capability.to_dict(), "audit": audit}

    def health(self) -> dict[str, Any]:
        """`/health.capabilities` 的数据源。"""
        with self._db() as conn:
            rows = repository.list_capabilities(conn)
        enabled = [row for row in rows if row["enabled"]]
        return {
            "total": len(rows),
            "enabled": len(enabled),
            "ready": sum(1 for row in enabled if row["health"] == "ready"),
            "unhealthy": sum(1 for row in enabled if row["health"] != "ready"),
            "by_placement": {
                placement: sum(1 for row in enabled if row["placement"] == placement)
                for placement in sorted({str(row["placement"]) for row in enabled})
            },
        }

    def audit(self, capability_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """审计列表；能力不存在时 404。"""
        with self._db() as conn:
            self._get(conn, capability_id)
            return repository.list_audit(conn, capability_id, limit)

    # ── 写入 ─────────────────────────────────────────────────────
    async def create_mcp(self, payload: dict[str, Any]) -> dict[str, Any]:
        """新增 MCP：先落库（关闭态），再探测；失败仍返回 201 + failed。"""
        self._require_enabled()
        capability_id = _new_id()
        now = _now()
        name = str(payload.get("name") or "").strip()
        if not _NAME_RE.fullmatch(name):
            raise CapabilityError("capability_invalid", "名称只允许小写字母、数字与 -")
        transport = str(payload.get("transport") or "stdio")
        if transport not in _TRANSPORTS:
            raise CapabilityError("capability_invalid", "未知传输类型")
        placement = str(payload.get("placement") or "local")
        if placement not in _PLACEMENTS:
            raise CapabilityError("capability_invalid", "未知执行位置")
        if transport in {"http", "sse"}:
            placement = "remote"
        spec = _mcp_spec_payload(payload, transport)
        with self._db() as conn:
            if repository.find_capability_by_name(conn, name) is not None:
                raise CapabilityError("capability_name_conflict", "名称已存在")
            count = len(repository.list_capabilities(conn, kind="mcp"))
            if count >= self.policy.max_servers:
                raise CapabilityError("capability_limit_exceeded", "MCP 数量超过上限")
            self._check_local_exec(transport, placement)
            repository.insert_capability(
                conn,
                {
                    "id": capability_id,
                    "kind": "mcp",
                    "name": name,
                    "description": str(payload.get("description") or ""),
                    "transport": transport,
                    "placement": placement,
                    "spec": spec,
                    "created_at": now,
                    "updated_at": now,
                },
            )
            self._audit(conn, capability_id, "create", {"transport": transport})
        try:
            await self.probe(capability_id)
        except CapabilityError:
            return self.get(capability_id)
        return self.get(capability_id)

    async def update_mcp(self, capability_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """编辑：名称唯一、传输/位置校验；已启用项保存后重新探测。"""
        self._require_enabled()
        with self._db() as conn:
            current = self._get(conn, capability_id)
            name = str(payload.get("name") or current.name).strip()
            if not _NAME_RE.fullmatch(name):
                raise CapabilityError("capability_invalid", "名称只允许小写字母、数字与 -")
            other = repository.find_capability_by_name(conn, name)
            if other is not None and other["id"] != capability_id:
                raise CapabilityError("capability_name_conflict", "名称已存在")
            transport = str(payload.get("transport") or current.transport or "stdio")
            placement = str(payload.get("placement") or current.placement)
            if transport in {"http", "sse"}:
                placement = "remote"
            self._check_local_exec(transport, placement)
            spec = _mcp_spec_payload(payload, transport, base=current.spec)
            repository.update_capability(
                conn,
                capability_id,
                {
                    "name": name,
                    "description": str(payload.get("description") or current.description),
                    "transport": transport,
                    "placement": placement,
                    "spec_json": _dump(spec),
                    "health": "unknown",
                    "last_error": "",
                    "updated_at": _now(),
                },
            )
            self._audit(conn, capability_id, "update", {"transport": transport})
        if current.enabled:
            try:
                await self.probe(capability_id)
            except CapabilityError:
                pass
        return self.get(capability_id)

    async def probe(self, capability_id: str) -> list[dict[str, Any]]:
        """同步探测（超时由策略控制）；失败写 failed 并抛 409。"""
        self._require_enabled()
        with self._db() as conn:
            capability = self._get(conn, capability_id)
            if capability.kind == "skill":
                return self._probe_skill(conn, capability)
            spec = self._server_spec(capability)
            tools = await self._probe_mcp(spec)
            self._check_tool_limits(conn, capability_id, tools)
            repository.replace_mcp_tools(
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
                _now(),
            )
            repository.update_capability(
                conn,
                capability_id,
                {
                    "health": "ready",
                    "last_error": "",
                    "last_probe_at": _now(),
                    "updated_at": _now(),
                },
            )
            self._audit(conn, capability_id, "probe", {"tools": len(tools.tools), "ok": True})
            return [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": dict(tool.input_schema),
                    "read_only": tool.read_only,
                }
                for tool in tools.tools
            ]

    async def _probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        """调用 runner 探测并统一把失败翻译成错误码。"""
        runner = self._runner_for(spec.placement)
        if runner is None:
            raise CapabilityError("capability_placement_unavailable", "没有可用的执行 runner")
        result = await runner.probe_mcp(spec)
        if result.ok:
            return result
        code = result.error_code or "capability_probe_failed"
        with self._db() as conn:
            repository.update_capability(
                conn,
                spec.capability_id,
                {
                    "health": "failed",
                    "last_error": result.error[:500],
                    "last_probe_at": _now(),
                    "updated_at": _now(),
                },
            )
            self._audit(conn, spec.capability_id, "probe", {"ok": False, "error": code})
        raise CapabilityError(code, result.error)

    def _probe_skill(self, conn: Any, capability: Capability) -> list[dict[str, Any]]:
        """技能探测：required_tools 必须都在内置工具集里。"""
        required = [str(item) for item in capability.spec.get("required_tools") or []]
        missing = [name for name in required if name not in _BUILTIN_TOOLS]
        if missing:
            message = f"缺少依赖工具: {', '.join(missing)}"
            repository.update_capability(
                conn,
                capability.id,
                {
                    "health": "unhealthy",
                    "last_error": message,
                    "last_probe_at": _now(),
                    "updated_at": _now(),
                },
            )
            self._audit(conn, capability.id, "probe", {"ok": False, "missing": missing})
            raise CapabilityError("capability_probe_failed", message)
        repository.update_capability(
            conn,
            capability.id,
            {"health": "ready", "last_error": "", "last_probe_at": _now(), "updated_at": _now()},
        )
        self._audit(conn, capability.id, "probe", {"ok": True})
        return []

    async def enable(
        self,
        capability_id: str,
        *,
        scope: str = "global",
        scope_id: str = "",
    ) -> dict[str, Any]:
        """启用：探测成功才写 enabled=1，并落下对应范围的绑定。"""
        self._require_enabled()
        await self.probe(capability_id)
        with self._db() as conn:
            self._get(conn, capability_id)
            self._validate_scope(scope, scope_id)
            if scope == "global":
                repository.update_capability(
                    conn,
                    capability_id,
                    {"enabled": 1, "health": "ready", "last_error": "", "updated_at": _now()},
                )
            repository.upsert_binding(conn, capability_id, scope, scope_id, True, _now())
            self._audit(conn, capability_id, "enable", {"scope": scope, "scope_id": scope_id})
        return self.get(capability_id)

    async def disable(
        self,
        capability_id: str,
        *,
        scope: str = "global",
        scope_id: str = "",
    ) -> dict[str, Any]:
        """停用：幂等；只动指定范围，全局停用同时清掉 global 绑定。"""
        self._require_enabled()
        self._validate_scope(scope, scope_id)
        with self._db() as conn:
            self._get(conn, capability_id)
            if scope == "global":
                repository.update_capability(
                    conn,
                    capability_id,
                    {"enabled": 0, "updated_at": _now()},
                )
                repository.delete_binding(conn, capability_id, scope, scope_id)
            else:
                # 会话停用必须落一条 explicit false；删掉绑定会回落到全局开启。
                repository.upsert_binding(conn, capability_id, scope, scope_id, False, _now())
            self._audit(conn, capability_id, "disable", {"scope": scope, "scope_id": scope_id})
        return self.get(capability_id)

    async def set_binding(
        self,
        capability_id: str,
        *,
        scope: str,
        scope_id: str,
        enabled: bool,
    ) -> dict[str, Any]:
        """会话/工作区级覆盖：只影响该范围，不改全局意图。"""
        self._require_enabled()
        if scope == "global":
            raise CapabilityError("capability_invalid", "global 绑定请走启用/停用接口")
        self._validate_scope(scope, scope_id)
        with self._db() as conn:
            self._get(conn, capability_id)
            repository.upsert_binding(conn, capability_id, scope, scope_id, enabled, _now())
            self._audit(
                conn,
                capability_id,
                "enable" if enabled else "disable",
                {"scope": scope, "scope_id": scope_id},
            )
        return self.get(capability_id)

    def delete(self, capability_id: str) -> None:
        """软删除；仍有绑定返回 409，要求先解绑。"""
        self._require_enabled()
        with self._db() as conn:
            self._get(conn, capability_id)
            if repository.count_bindings(conn, capability_id) > 0:
                raise CapabilityError("capability_binding_conflict", "仍有绑定，先解绑再删除")
            repository.soft_delete_capability(conn, capability_id, _now())
            self._audit(conn, capability_id, "delete")

    async def import_skill(
        self,
        payload: skill_io.SkillPayload,
        *,
        placement: str = "local",
    ) -> dict[str, Any]:
        """落盘 + 登记技能；不自动启用。"""
        self._require_enabled()
        if placement not in _PLACEMENTS:
            raise CapabilityError("capability_invalid", "未知执行位置")
        if placement == "opensandbox" and self.sandbox_runner is None:
            raise CapabilityError("capability_placement_unavailable", "没有可用的沙箱执行面")
        with self._db() as conn:
            if repository.find_capability_by_name(conn, payload.name) is not None:
                raise CapabilityError("capability_name_conflict", "名称已存在")
            count = len(repository.list_capabilities(conn, kind="skill"))
            if count >= self.policy.max_skills:
                raise CapabilityError("capability_limit_exceeded", "技能数量超过上限")
        capability_id = _new_id()
        target = skill_io.write_skill(payload, skill_io.skill_root(self._db_path()))
        spec = payload.to_spec(str(target))
        missing = [name for name in payload.required_tools if name not in _BUILTIN_TOOLS]
        health = "unhealthy" if missing else "ready"
        last_error = f"缺少依赖工具: {', '.join(missing)}" if missing else ""
        now = _now()
        with self._db() as conn:
            repository.insert_capability(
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
                    "created_at": now,
                    "updated_at": now,
                },
            )
            self._audit(
                conn,
                capability_id,
                "create",
                {"kind": "skill", "files": len(payload.files), "has_scripts": payload.has_scripts},
            )
        if placement == "opensandbox" and self.sandbox_runner is not None:
            await self._materialize(capability_id, payload)
        return self.get(capability_id)

    async def _materialize(self, capability_id: str, payload: skill_io.SkillPayload) -> None:
        """把技能文件写进沙箱；失败置 failed，不回落宿主。"""
        assert self.sandbox_runner is not None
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
        with self._db() as conn:
            if result.ok:
                self._audit(conn, capability_id, "probe", {"sandbox": result.sandbox_id})
                return
            repository.update_capability(
                conn,
                capability_id,
                {"health": "failed", "last_error": result.error[:500], "updated_at": _now()},
            )
            self._audit(conn, capability_id, "probe", {"ok": False, "sandbox_error": result.error})

    # ── 暴露解析 ─────────────────────────────────────────────────
    def effective(self, session_id: str = "", profile: str = "workspace") -> EffectiveCapabilities:
        """三重闸门：绑定开启 ∧ 探测就绪 ∧ 权限允许。

        绑定优先级 session > global（workspace 级绑定留待 P2 接入工作区解析）。
        """
        self._require_enabled()
        with self._db() as conn:
            rows = repository.list_capabilities(conn)
            capabilities = [self._hydrate(conn, row) for row in rows]
        selected: list[Capability] = []
        hidden: list[dict[str, Any]] = []
        for capability in capabilities:
            binding = self._binding_on(capability, session_id)
            if not binding:
                hidden.append({"id": capability.id, "reason": "disabled"})
                continue
            if capability.health != "ready":
                hidden.append({"id": capability.id, "reason": "unhealthy"})
                continue
            if capability.kind == "mcp":
                capability.tools = [
                    tool for tool in capability.tools if _tool_allowed(tool, profile)
                ]
                if not capability.tools:
                    hidden.append({"id": capability.id, "reason": "permission"})
                    continue
            selected.append(capability)
        return EffectiveCapabilities(
            mcp_servers=tuple(item for item in selected if item.kind == "mcp"),
            skills=tuple(item for item in selected if item.kind == "skill"),
            hidden=tuple(hidden),
        )

    def _binding_on(self, capability: Capability, session_id: str) -> bool:
        """解析生效绑定：session 覆盖优先，其次 global（能力自身 enabled）。"""
        if session_id:
            for binding in capability.bindings:
                if binding["scope"] == "session" and binding["scope_id"] == session_id:
                    return bool(binding["enabled"])
        return capability.enabled

    # ── 辅助 ─────────────────────────────────────────────────────
    def _db_path(self) -> Path:
        return self.db_path if self.db_path is not None else repository.default_db_path()

    def _runner_for(self, placement: str) -> CapabilityRunner | None:
        """按放置位置选 runner；显式沙箱但没有沙箱实现时由上层报错。"""
        if placement == "opensandbox":
            return self.sandbox_runner
        return self.runner

    def _server_spec(self, capability: Capability) -> McpServerSpec:
        spec = capability.spec
        return McpServerSpec(
            capability_id=capability.id,
            name=capability.name,
            transport=str(capability.transport or "stdio"),
            placement=capability.placement,
            command=str(spec.get("command") or ""),
            args=tuple(str(item) for item in spec.get("args") or ()),
            env={str(key): str(value) for key, value in (spec.get("env") or {}).items()},
            url=str(spec.get("url") or ""),
            headers={str(key): str(value) for key, value in (spec.get("headers") or {}).items()},
            timeout_seconds=float(self.policy.probe_timeout_seconds),
        )

    def _check_local_exec(self, transport: str, placement: str) -> None:
        """宿主 stdio 需要在部署层打开；沙箱不适用。"""
        if (
            transport == "stdio"
            and placement in {"local", "auto"}
            and not self.policy.allow_local_exec
        ):
            raise CapabilityError(
                "capability_transport_unsupported",
                "宿主 stdio 执行未开启（capability.allow_local_exec=false）",
            )

    def _check_tool_limits(self, conn: Any, capability_id: str, result: ProbeResult) -> None:
        if len(result.tools) > self.policy.max_tools_per_server:
            raise CapabilityError("capability_limit_exceeded", "单服务工具数超过上限")
        total = len(result.tools)
        for row in repository.list_capabilities(conn, kind="mcp"):
            if row["id"] != capability_id:
                total += len(repository.list_mcp_tools(conn, row["id"]))
        if total > self.policy.max_tools_total:
            raise CapabilityError("capability_limit_exceeded", "工具总数超过上限")

    def _validate_scope(self, scope: str, scope_id: str) -> None:
        if scope not in {"global", "workspace", "session"}:
            raise CapabilityError("capability_invalid", "未知绑定范围")
        if scope != "global" and not scope_id:
            raise CapabilityError("capability_invalid", "非全局绑定必须给出 scope_id")

    def _reload(self, capability_id: str) -> Capability:
        with self._db() as conn:
            return self._get(conn, capability_id)


def _to_capability(row: dict[str, Any]) -> Capability:
    import json

    spec = json.loads(row["spec_json"] or "{}")
    return Capability(
        id=row["id"],
        kind=row["kind"],
        name=row["name"],
        description=row["description"],
        transport=row["transport"],
        placement=row["placement"],
        spec=spec if isinstance(spec, dict) else {},
        enabled=bool(row["enabled"]),
        health=row["health"],
        last_error=row["last_error"],
        last_probe_at=row["last_probe_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _public_refs(values: dict[str, Any]) -> dict[str, str]:
    """对外只暴露引用名/掩码，绝不返回值。"""
    refs: dict[str, str] = {}
    for key, value in values.items():
        text = str(value)
        refs[str(key)] = text if text.startswith("vault://") else "***"
    return refs


def _mcp_spec_payload(
    payload: dict[str, Any],
    transport: str,
    *,
    base: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """把请求体收敛成非敏感 spec；env/headers 保留值用于 spawn。"""
    previous = base or {}
    env = payload.get("env", previous.get("env") or {})
    headers = payload.get("headers", previous.get("headers") or {})
    if not isinstance(env, dict) or not isinstance(headers, dict):
        raise CapabilityError("capability_invalid", "env / headers 必须是对象")
    spec: dict[str, Any] = {
        "env": {str(key): str(value) for key, value in env.items()},
        "headers": {str(key): str(value) for key, value in headers.items()},
        "env_refs": _public_refs(env),
        "header_refs": _public_refs(headers),
    }
    if transport == "stdio":
        command = str(payload.get("command") or previous.get("command") or "").strip()
        if not command:
            raise CapabilityError("capability_invalid", "stdio 传输必须提供 command")
        args = payload.get("args", previous.get("args") or [])
        if not isinstance(args, list):
            raise CapabilityError("capability_invalid", "args 必须是数组")
        spec["command"] = command
        spec["args"] = [str(item) for item in args]
    else:
        url = str(payload.get("url") or previous.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            raise CapabilityError("capability_invalid", "远程 MCP 只允许 http/https")
        spec["url"] = url
    return spec


def _dump(value: dict[str, Any]) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _exposed_name(server_name: str, tool_name: str) -> str:
    return f"mcp__{_slug(server_name)}__{_slug(tool_name)}"


def _tool_allowed(tool: CapabilityTool, profile: str) -> bool:
    if profile == "readonly":
        return tool.read_only
    if profile in _PROFILE_WRITE:
        return True
    return tool.read_only


def resolve_effective(
    session_id: str = "",
    profile: str = "workspace",
    *,
    runner: CapabilityRunner | None = None,
    db_path: Path | None = None,
) -> EffectiveCapabilities:
    """装配期用的一次性解析；任何异常都退化为「无能力」，不拖垮对话。"""
    try:
        service = CapabilityService(runner=runner, db_path=db_path)
        return service.effective(session_id, profile)
    except Exception:  # noqa: BLE001 - 能力库损坏只应失去能力，不应失去对话
        return EffectiveCapabilities()
