from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from devops_agent.config import (
    ConfigConflict,
    ConfigUnavailable,
    raw_version,
    replace_managed,
)
from devops_agent.conversation.http import request_context as session_registry
from devops_agent.conversation.session_store import SessionStore
from devops_agent.model import (
    InvalidConfig,
    ProviderError,
    capability_of,
    catalog_block,
    get_catalog,
    soft_warnings,
)
from devops_agent.model import settings as model_settings
from devops_agent.telemetry import utc_now

logger = logging.getLogger(__name__)

router = APIRouter()


DEFAULT_DOMAIN = "devops"


class PatchRequest(BaseModel):
    patch: dict[str, Any] = Field(default_factory=dict)
    version: int | None = None


class ResetRequest(BaseModel):
    keys: list[str] = Field(default_factory=list)
    all: bool = False


class SessionModelRequest(BaseModel):
    overrides: dict[str, Any] = Field(default_factory=dict)
    session_id: str | None = None


class PreviewRequest(BaseModel):
    patch: dict[str, Any] = Field(default_factory=dict)
    session: str | None = None
    domain: str = DEFAULT_DOMAIN


def _stored_now() -> tuple[dict[str, Any], int]:
    return model_settings.stored_defaults(), model_settings.stored_version()


def _invalid(exc: InvalidConfig, *, remedy: str | None = None) -> HTTPException:
    reason = exc.reason if remedy is None else f"{exc.reason}；{remedy}"
    return HTTPException(
        status_code=400,
        detail={
            "code": "invalid_model_config",
            "field": exc.field,
            "reason": reason,
            "bounds": model_settings.bound_payload(exc.field),
        },
    )


def _conflict(version: int, resolved: dict[str, Any]) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={"code": "config_version_conflict", **model_settings.payload(resolved, version)},
    )


def _check_provider(values: dict[str, Any]) -> None:
    provider = values.get("provider")
    if not provider:
        return
    try:
        get_catalog().registry.get(str(provider))
    except ProviderError as exc:
        raise _invalid(InvalidConfig("provider", exc.reason)) from None


def _ensure_model_in_provider(values: dict[str, Any]) -> None:
    provider = str(values.get("provider") or "")
    model = str(values.get("model") or "")
    if not provider or not model:
        return
    try:
        known = get_catalog().known_models(provider)
    except ProviderError:
        return
    if known and model not in known:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "model_not_in_provider",
                "provider": provider,
                "model": model,
                "available": known[:20],
            },
        )


def _preview_errors(values: dict[str, Any]) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    try:
        _check_provider(values)
    except HTTPException as exc:
        detail: dict[str, Any] = exc.detail if isinstance(exc.detail, dict) else {}
        errors.append(
            {
                "field": str(detail.get("field") or "provider"),
                "reason": str(detail.get("reason") or exc.detail),
            }
        )
    cap = capability_of(values)
    try:
        model_settings.validate(values, schema=cap.parameter_schema if cap else None)
    except InvalidConfig as exc:
        errors.append({"field": exc.field, "reason": exc.reason})
    return errors


def _checked_values(
    stored_layer: dict[str, Any],
    session_layer: dict[str, Any] | None = None,
    *,
    domain: str = DEFAULT_DOMAIN,
    remedy: str | None = None,
) -> dict[str, Any]:
    resolved = model_settings.resolve(
        session_layer, stored_layer, domain=domain, capability=get_catalog()
    )
    values = model_settings.values_of(resolved)
    _check_provider(values)
    cap = capability_of(values)
    try:
        model_settings.validate(values, schema=cap.parameter_schema if cap else None)
    except InvalidConfig as exc:
        raise _invalid(exc, remedy=remedy) from None
    return values


def _body_payload(
    stored_layer: dict[str, Any],
    version: int,
    session_layer: dict[str, Any] | None = None,
    *,
    domain: str = DEFAULT_DOMAIN,
) -> dict[str, Any]:
    resolved = model_settings.resolve(
        session_layer, stored_layer, domain=domain, capability=get_catalog()
    )
    values = model_settings.values_of(resolved)
    body = model_settings.payload(resolved, version)
    body["catalog"] = catalog_block(values)
    body["warnings"] = [*body["warnings"], *soft_warnings(values)]
    return body


def _not_persisted(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={
            "code": "model_config_not_persisted",
            "reason": f"无法写入 config.db 的 model 域：{exc}",
        },
    )


def _save_stored(merged: dict[str, Any], *, expected: int) -> int:
    try:
        replace_managed(
            "model", model_settings.to_store_values(merged), expected=expected, by="model"
        )
    except ConfigConflict as exc:
        model_settings.invalidate()
        current, version = _stored_now()
        raise _conflict(exc.version, model_settings.resolve(stored=current)) from exc
    except ConfigUnavailable as exc:
        raise _not_persisted(exc) from exc
    except InvalidConfig as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_model_config", "field": "", "reason": str(exc)},
        ) from exc
    model_settings.invalidate()
    return raw_version("model")


@router.get("/api/model-config")
def read_model_config(session: str | None = None, domain: str = DEFAULT_DOMAIN) -> dict[str, Any]:
    """当前生效参数 + 逐项来源 + 边界 + 派生值。

    `session` 给了就把该会话的覆盖一起算进来（前端面板打开时用）。
    """
    stored, version = _stored_now()
    overrides = _session_overrides(session) if session else {}
    body = _body_payload(stored, version, overrides, domain=domain)
    if session:
        body["overrides"] = overrides
    return body


@router.post("/api/model-config/preview")
def preview_model_config(req: PreviewRequest) -> dict[str, Any]:
    """草稿预览：不落库、不改会话，回「如果保存会生效什么」。

    存在的理由只有一个：右栏的「改了会怎样」必须是**具体数字**，而口径只能
    在后端（前端重算 `worst_case_attempts` 就是第二个真相）。顺带把「保存才知
    道 400」提前成字段级提示。
    """
    stored, version = _stored_now()
    overrides = _session_overrides(req.session) if req.session else None
    try:
        draft = model_settings.apply_patch(stored, req.patch)
    except InvalidConfig as exc:
        return {"version": version, "errors": [{"field": exc.field, "reason": exc.reason}]}
    resolved = model_settings.resolve(overrides, draft, domain=req.domain, capability=get_catalog())
    values = model_settings.values_of(resolved)
    body = model_settings.payload(resolved, version)
    body["catalog"] = catalog_block(values)
    body["errors"] = _preview_errors(values)
    return body


@router.patch("/api/model-config")
def patch_model_config(req: PatchRequest, request: Request) -> dict[str, Any]:
    """改部署默认：写 DB → 让活跃会话热替换（跑着的记 deferred）。"""
    stored, version = _stored_now()
    if req.version is not None and req.version != version:
        model_settings.invalidate()
        raise _conflict(version, model_settings.resolve(stored=stored))
    try:
        merged = model_settings.apply_patch(stored, req.patch)
    except InvalidConfig as exc:
        raise _invalid(exc) from None
    values = _checked_values(merged)
    if "provider" in req.patch and "model" not in req.patch:
        _ensure_model_in_provider(values)
    new_version = _save_stored(merged, expected=version)
    affected = session_registry.registry_for(request).broadcast_model_defaults()
    return {**_body_payload(merged, new_version), "affected": affected}


@router.get("/api/model-config/layers")
def read_model_layers(session: str | None = None, domain: str = DEFAULT_DOMAIN) -> dict[str, Any]:
    """四层原始值：前端用它画「这个值到底从哪来」，并给出文件路径。

    与 GET /api/model-config 的区别：那个给「生效值 + 单一来源」，这个给
    「每一层各自写了什么」，界面才能显示完整链路而不是一个孤零零的徽标。
    """
    stored, version = _stored_now()
    overrides = _session_overrides(session) if session else {}
    resolved = model_settings.resolve(overrides, stored, domain=domain, capability=get_catalog())
    return {
        "version": version,
        "file_path": str(model_settings.local_path()),
        "layers": model_settings.layers(overrides, domain=domain),
        "effective": model_settings.values_of(resolved),
        "sources": model_settings.sources_of(resolved),
    }


@router.post("/api/model-config/reset")
def reset_model_config(req: ResetRequest, request: Request) -> dict[str, Any]:
    """清除部署默认里的覆盖项，回落到 yaml / env / 框架默认。"""
    stored, version = _stored_now()
    merged = {} if req.all else {k: v for k, v in stored.items() if k not in set(req.keys)}

    _checked_values(merged, remedy='可用 {"all": true} 清空全部覆盖项以恢复默认')
    new_version = _save_stored(merged, expected=version)
    affected = session_registry.registry_for(request).broadcast_model_defaults()
    return {**_body_payload(merged, new_version), "affected": affected}


def _session_overrides(session_id: str) -> dict[str, Any]:
    return SessionStore().load_model_config(session_id)


def _save_overrides(session_id: str, overrides: dict[str, Any]) -> None:
    SessionStore().save_model_config(session_id, overrides, updated_at=utc_now())


def _check_session(session_id: str, body_id: str | None) -> None:
    if body_id is not None and body_id != session_id:
        raise HTTPException(status_code=400, detail="session_mismatch")


@router.get("/api/session/{session_id}/model-config")
def read_session_model_config(session_id: str) -> dict[str, Any]:
    """该会话的生效参数：会话覆盖 > 部署默认 > yaml > env。"""
    stored, version = _stored_now()
    overrides = _session_overrides(session_id)
    return {**_body_payload(stored, version, overrides), "overrides": overrides}


@router.patch("/api/session/{session_id}/model-config")
def patch_session_model_config(
    session_id: str, req: SessionModelRequest, request: Request
) -> dict[str, Any]:
    """改会话级覆盖（合并语义）。运行中也能改：原地热替换，不打断当前流。"""
    _check_session(session_id, req.session_id)
    stored, version = _stored_now()
    overrides = _session_overrides(session_id)
    try:
        merged = model_settings.apply_patch(overrides, req.overrides)
    except InvalidConfig as exc:
        raise _invalid(exc) from None
    values = _checked_values(stored, merged)
    if "provider" in req.overrides and "model" not in req.overrides:
        _ensure_model_in_provider(values)
    _save_overrides(session_id, merged)
    applied = session_registry.registry_for(request).apply_model_params(session_id, merged)
    return {
        **_body_payload(stored, version, merged),
        "overrides": merged,
        "applied": applied,
        "effective_from": "下一次模型调用" if applied else "下一轮（当前没有活跃会话）",
    }


@router.delete("/api/session/{session_id}/model-config")
def clear_session_model_config(session_id: str, request: Request) -> dict[str, Any]:
    """清空该会话的全部覆盖，回到部署默认。"""
    stored, version = _stored_now()
    _save_overrides(session_id, {})
    applied = session_registry.registry_for(request).apply_model_params(session_id, {})
    return {
        **_body_payload(stored, version),
        "overrides": {},
        "cleared": True,
        "applied": applied,
        "effective_from": "下一次模型调用" if applied else "下一轮（当前没有活跃会话）",
    }
