"""能力中心 HTTP 面（SPEC-0024 §6.6）—— 只做契约映射，业务在 CapabilityService。

`capability_service_factory` 由组合根注入：适配器不构造 runner，也不 import
execution / agentscope。未注入时返回 503，而不是假装能力中心可用。
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from devops_agent.capability import CapabilityError, CapabilityService, CapabilityServiceFactory
from devops_agent.capability import load_skill_dir as load_skill_dir
from devops_agent.capability import load_skill_zip as load_skill_zip
from devops_agent.ports import ServiceMissing, container_of

router = APIRouter(prefix="/api", tags=["capabilities"])

_BASE = "/capabilities"


class McpBody(BaseModel):
    """新增 / 编辑 MCP 的请求体；未给出的字段在编辑时沿用旧值。"""

    name: str = ""
    description: str = ""
    transport: Literal["stdio", "http", "sse"] = "stdio"
    placement: Literal["local", "opensandbox", "auto", "remote"] = "local"
    command: str = ""
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str = ""
    headers: dict[str, str] = Field(default_factory=dict)


class ScopeBody(BaseModel):
    """启停 / 绑定范围；global 不需要 scope_id。"""

    scope: Literal["global", "workspace", "session"] = "global"
    scope_id: str = ""


class BindingBody(BaseModel):
    """会话 / 工作区级覆盖。"""

    scope: Literal["workspace", "session"]
    scope_id: str
    enabled: bool


class LinkBody(BaseModel):
    """从 HTTPS 链接一键安装技能或 MCP 配置。"""

    link: str = Field(min_length=1, max_length=4096)
    placement: Literal["auto", "local", "opensandbox"] = "auto"
    enable: bool = True
    scope: Literal["global", "session"] = "global"
    session_id: str = ""


def _service(request: Request) -> CapabilityService:
    try:
        factory: CapabilityServiceFactory = container_of(request).resolve(CapabilityServiceFactory)
    except ServiceMissing:
        raise HTTPException(status_code=503, detail="capability_unavailable") from None
    service: CapabilityService = factory()
    return service


def _fail(exc: CapabilityError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
    )


@router.get(_BASE)
def list_capabilities(
    request: Request,
    kind: str | None = None,
    q: str = "",
    session_id: str = "",
) -> dict[str, Any]:
    """列表：合并工具数、绑定与当前会话的生效状态。"""
    try:
        return _service(request).list_capabilities(kind=kind, query=q, session_id=session_id)
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.get(_BASE + "/effective")
def effective_capabilities(
    request: Request,
    session_id: str = "",
    profile: str = "workspace",
) -> dict[str, Any]:
    """本轮真正暴露的工具 / 技能 + 被隐藏原因。"""
    try:
        return _service(request).effective(session_id, profile).to_dict()
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.get(_BASE + "/health")
def capability_health(request: Request) -> dict[str, Any]:
    """`/health.capabilities` 的数据源。"""
    try:
        return _service(request).health()
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.post(_BASE, status_code=201)
async def create_capability(request: Request, body: McpBody) -> dict[str, Any]:
    """新增 MCP；探测失败仍 201，响应里的 health 为 failed。"""
    try:
        return await _service(request).create_mcp(body.model_dump())
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.post(_BASE + "/skills/import", status_code=201)
async def import_skill(
    request: Request,
    source: str = Form("upload"),
    placement: Literal["local", "opensandbox", "auto"] = Form("local"),
    path: str = Form(""),
    file: Annotated[UploadFile | None, File()] = None,
) -> dict[str, Any]:
    """导入技能：zip 上传或服务器本地路径（受白名单与开关限制）。"""
    service = _service(request)
    try:
        if source == "path":
            payload = _path_payload(service, path)
        else:
            data = await file.read() if file is not None else b""
            payload = load_skill_zip(data, max_bytes=service.policy.max_skill_bytes)
        return await service.import_skill(payload, placement=placement)
    except CapabilityError as exc:
        raise _fail(exc) from None


def _path_payload(service: CapabilityService, raw: str) -> Any:
    """路径导入的两道闸：部署开关 + 白名单根目录。"""
    if not service.policy.allow_path_import:
        raise CapabilityError("capability_skill_invalid", "路径导入未开启")
    target = Path(raw).expanduser().resolve()
    roots = [Path(root).expanduser().resolve() for root in service.policy.skill_roots]
    if not roots or not any(target.is_relative_to(root) for root in roots):
        raise CapabilityError("capability_skill_invalid", "路径不在 skill_roots 白名单内")
    return load_skill_dir(target, max_bytes=service.policy.max_skill_bytes)


@router.post(_BASE + "/links/import", status_code=201)
async def import_link(request: Request, body: LinkBody) -> dict[str, Any]:
    """一键安装：`skill+https://…zip` 或 `mcp+https://…json`。"""
    try:
        return await _service(request).install_link(
            body.link,
            placement=body.placement,
            enable=body.enable,
            scope=body.scope,
            session_id=body.session_id,
        )
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.get(_BASE + "/{capability_id}")
def get_capability(
    request: Request, capability_id: str, audit: int = Query(10, ge=1, le=100)
) -> dict[str, Any]:
    """详情：能力、工具入参、绑定、磁盘上的真实内容与最近审计。"""
    try:
        return _service(request).describe(capability_id, audit_limit=audit)
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.put(_BASE + "/{capability_id}")
async def update_capability(request: Request, capability_id: str, body: McpBody) -> dict[str, Any]:
    """编辑 MCP；已启用项保存后自动重新探测。"""
    try:
        return await _service(request).update_mcp(capability_id, body.model_dump())
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.delete(_BASE + "/{capability_id}", status_code=204)
def delete_capability(request: Request, capability_id: str) -> None:
    """软删除；仍在启用（全局或某会话覆盖开着）返回 409，先停用再删。"""
    try:
        _service(request).delete(capability_id)
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.post(_BASE + "/{capability_id}/probe")
async def probe_capability(request: Request, capability_id: str) -> dict[str, Any]:
    """同步探测并返回工具清单。"""
    try:
        tools = await _service(request).probe(capability_id)
        return {"tools": tools}
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.post(_BASE + "/{capability_id}/enable")
async def enable_capability(
    request: Request, capability_id: str, body: ScopeBody
) -> dict[str, Any]:
    """启用：探测成功才落 enabled=1。"""
    try:
        return await _service(request).enable(
            capability_id, scope=body.scope, scope_id=body.scope_id
        )
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.post(_BASE + "/{capability_id}/disable")
async def disable_capability(
    request: Request, capability_id: str, body: ScopeBody | None = None
) -> dict[str, Any]:
    """停用：幂等；只影响指定范围。"""
    scope = body.scope if body is not None else "global"
    scope_id = body.scope_id if body is not None else ""
    try:
        return await _service(request).disable(capability_id, scope=scope, scope_id=scope_id)
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.put(_BASE + "/{capability_id}/binding")
async def set_binding(request: Request, capability_id: str, body: BindingBody) -> dict[str, Any]:
    """会话 / 工作区级覆盖；下一轮生效。"""
    try:
        return await _service(request).set_binding(
            capability_id,
            scope=body.scope,
            scope_id=body.scope_id,
            enabled=body.enabled,
        )
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.delete(_BASE + "/{capability_id}/binding")
def clear_binding(
    request: Request,
    capability_id: str,
    scope: Literal["workspace", "session"] = Query(...),
    scope_id: str = Query(..., min_length=1),
) -> dict[str, Any]:
    """撤销会话 / 工作区级覆盖，回到全局意图（幂等）。"""
    try:
        return _service(request).clear_binding(capability_id, scope=scope, scope_id=scope_id)
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.get(_BASE + "/{capability_id}/tools")
def list_tools(request: Request, capability_id: str) -> dict[str, Any]:
    """已发现工具（含读写标注）。"""
    try:
        detail = _service(request).get(capability_id)
        return {"items": detail.get("tools", []), "tool_count": detail.get("tool_count", 0)}
    except CapabilityError as exc:
        raise _fail(exc) from None


@router.get(_BASE + "/{capability_id}/audit")
def list_audit(
    request: Request, capability_id: str, limit: int = Query(20, ge=1, le=100)
) -> dict[str, Any]:
    """审计（新到旧）。"""
    try:
        return {"items": _service(request).audit(capability_id, limit)}
    except CapabilityError as exc:
        raise _fail(exc) from None
