"""模型参数配置端点 —— 部署默认 / 会话覆盖 / 只读凭据（SPEC-0001）。

为什么单独一个模块而不是塞进网关：网关已经承担 SSE 收尾、挂起恢复、
权限切档三件事，再把十几个参数校验放进去，任何一处改动都要重读整个文件。

三条硬约定：

1. **服务端是唯一裁判**。前端的禁用/提示只是提前告知，越界一律 400，
   附 `{field, reason, bounds}` 让界面能高亮具体那一行。
2. **`null` 表示重置为下层默认**，不是「把值设成 null」。否则「温度改回默认」
   和「温度设为 0」在界面上无法区分。
3. **不谎报生效范围**。没有活跃实例、或运行时不支持热替换时返回 `applied=false`，
   `effective_from` 说「下一轮」——沿用切档端点已经建立的约定。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from devops_agent import model_settings
from devops_agent.model_catalog import ProviderError, get_catalog
from devops_agent.model_catalog_view import capability_of, catalog_block, soft_warnings
from devops_agent.model_settings import InvalidConfig
from devops_agent.runtime import sessions as session_registry
from devops_agent.storage import repository as repo
from devops_agent.telemetry import utc_now

logger = logging.getLogger(__name__)

router = APIRouter()

# 缺省域：前端传 domain 时以它为准（max_iters 按域取值）
DEFAULT_DOMAIN = "devops"


class PatchRequest(BaseModel):
    """部署默认的增量修改。`version` 省略表示不校验并发（脚本/首次写入）。"""

    patch: dict[str, Any] = Field(default_factory=dict)
    version: int | None = None


class ResetRequest(BaseModel):
    """恢复部署默认：给 keys 只清这几项，all=true 清全部。"""

    keys: list[str] = Field(default_factory=list)
    all: bool = False


class SessionModelRequest(BaseModel):
    """会话级覆盖（合并语义，不是替换）。"""

    overrides: dict[str, Any] = Field(default_factory=dict)
    session_id: str | None = None


class PreviewRequest(BaseModel):
    """草稿预览：算「如果保存会怎样」，不落库、不改会话。"""

    patch: dict[str, Any] = Field(default_factory=dict)
    session: str | None = None
    domain: str = DEFAULT_DOMAIN


# --- 内部：读写与校验 ---------------------------------------------------


def _db_now() -> tuple[dict[str, Any], int]:
    """直接从库里读一份新的 DB 值（不吃 TTL 缓存）：写入前必须看到别人改过的值。"""
    with repo.connect() as conn:
        repo.init_db(conn)
        saved = repo.load_setting(conn, model_settings.SETTING_KEY)
    return saved if saved is not None else ({}, 0)


def _migrate_to_file(db: dict[str, Any]) -> None:
    """老部署只有 DB 值：第一次读配置时把它落盘，界面上的「已保存」才成立。

    失败只记日志：迁移是尽力而为，读路径仍能从 DB 拿到值。
    """
    if not db or model_settings.local_path().exists():
        return
    try:
        with model_settings.file_guard():
            if not model_settings.local_path().exists():
                model_settings.save_local(db)
    except OSError:
        logger.warning("历史部署默认无法写入配置文件，继续以 DB 值为准", exc_info=True)


def _stored_now() -> tuple[dict[str, Any], int]:
    """全局默认的合并视图（文件优先于 DB）+ 版本号。

    版本号仍记在 DB：文件提供不了「读过之后没人改过」的原子凭证，而
    `settings.version` 已经是现成的乐观锁。
    """
    db, version = _db_now()
    _migrate_to_file(db)
    return {**db, **model_settings.load_local()}, version


def _invalid(exc: InvalidConfig, *, remedy: str | None = None) -> HTTPException:
    """把校验失败翻译成前端可高亮的 400。`remedy` 附在 reason 后给出自救动作。"""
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
    """乐观并发失败：带回当前版本与现值，前端让用户选「覆盖」还是「放弃」。"""
    return HTTPException(
        status_code=409,
        detail={"code": "config_version_conflict", **model_settings.payload(resolved, version)},
    )


def _check_provider(values: dict[str, Any]) -> None:
    """`provider` 的合法性在运行期用注册表判（BOUNDS 里写死 id 会随 yaml 失效）。"""
    provider = values.get("provider")
    if not provider:
        return
    try:
        get_catalog().registry.get(str(provider))
    except ProviderError as exc:
        raise _invalid(InvalidConfig("provider", exc.reason)) from None


def _ensure_model_in_provider(values: dict[str, Any]) -> None:
    """`(provider, model)` 是一个键：只换网关时，模型名必须在新家存在。

    现在的两级下拉允许「换了网关、模型名还指向旧家」，实际表现是请求发到一个
    不认识的模型名（404/400），用户看不出是配置错了。`available` 让前端直接把
    候选列出来让他改。已知列表为空表示「还没取过」，不据此拒绝。
    """
    provider = str(values.get("provider") or "")
    model = str(values.get("model") or "")
    if not provider or not model:
        return
    try:
        known = get_catalog().known_models(provider)
    except ProviderError:
        return  # 注册表坏了由 _check_provider 报，这里不重复报同一件事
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
    """字段级错误：服务端仍是唯一裁判，预览只负责指出是哪一行。"""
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
    """解析 + 校验，返回完整参数值；非法时抛 400。

    校验顺序：`BOUNDS` → 联动约束 → 能力卡 schema。schema 只能收紧，
    不会放宽 BOUNDS（`validate` 里两段是串联，不是替代）。
    """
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
    """GET / PATCH / reset 共用的响应体。"""
    resolved = model_settings.resolve(
        session_layer, stored_layer, domain=domain, capability=get_catalog()
    )
    values = model_settings.values_of(resolved)
    body = model_settings.payload(resolved, version)
    body["catalog"] = catalog_block(values)
    body["warnings"] = [*body["warnings"], *soft_warnings(values)]
    return body


def _db_save(values: dict[str, Any], *, expected: int) -> int | None:
    """写 DB 账本；版本不匹配返回 None（由调用方回滚文件并报 409）。"""
    with repo.connect() as conn:
        repo.init_db(conn)
        return repo.save_setting(
            conn,
            model_settings.SETTING_KEY,
            values,
            expected_version=expected,
            updated_at=utc_now(),
        )


def _not_persisted(exc: OSError) -> HTTPException:
    """落盘失败要显式报错：静默降级正是「以为保存了其实没有」的来源。"""
    return HTTPException(
        status_code=500,
        detail={
            "code": "model_config_not_persisted",
            "reason": f"无法写入 {model_settings.local_path()}：{exc}",
        },
    )


def _save_stored(merged: dict[str, Any], *, expected: int, previous: dict[str, Any]) -> int:
    """写文件 + 写 DB 账本，返回新版本号。

    顺序是「先文件后 DB」：文件优先于 DB，所以 DB 冲突时必须把文件回滚，
    否则一次 409 会伴随一份已经生效的新配置。整个读改写持有文件锁，
    两个并发的 PATCH 不会互相覆盖。
    """
    try:
        with model_settings.file_guard():
            model_settings.save_local(merged)
            saved = _db_save(merged, expected=expected)
            if saved is None:
                model_settings.save_local(previous)
    except OSError as exc:
        raise _not_persisted(exc) from exc
    if saved is None:
        current, version = _stored_now()
        # 冲突说明本进程缓存里的版本已过时（别的进程写过）。必须先失效再返回 409，
        # 否则前端拿新版本重试时，本进程仍读旧缓存，可能陷入反复冲突直到 TTL 过期。
        model_settings.invalidate()
        raise _conflict(version, model_settings.resolve(stored=current))
    model_settings.invalidate()
    return saved


# --- 部署默认 -----------------------------------------------------------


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
        # patch 里有未知键：连解析都不必做，直接把字段打回去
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
        # 与 _save_stored 的冲突分支同理：版本对不上说明本进程缓存已过时，
        # 不失效的话紧接着的重试仍会读到旧版本。
        model_settings.invalidate()
        raise _conflict(version, model_settings.resolve(stored=stored))
    try:
        merged = model_settings.apply_patch(stored, req.patch)
    except InvalidConfig as exc:
        raise _invalid(exc) from None
    values = _checked_values(merged)
    if "provider" in req.patch and "model" not in req.patch:
        _ensure_model_in_provider(values)
    new_version = _save_stored(merged, expected=version, previous=stored)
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
    # reset 也是写路径：库里若被手工写入非法值（运维改库 / 旧版本遗留），
    # 删掉别的键后原样返回给前端就等于绕过校验。服务端是唯一裁判，非法照样 400。
    _checked_values(merged, remedy='可用 {"all": true} 清空全部覆盖项以恢复默认')
    new_version = _save_stored(merged, expected=version, previous=stored)
    affected = session_registry.registry_for(request).broadcast_model_defaults()
    return {**_body_payload(merged, new_version), "affected": affected}


# --- 会话覆盖 -----------------------------------------------------------


def _session_overrides(session_id: str) -> dict[str, Any]:
    with repo.connect() as conn:
        repo.init_db(conn)
        return repo.load_session_model_config(conn, session_id)


def _save_overrides(session_id: str, overrides: dict[str, Any]) -> None:
    with repo.connect() as conn:
        repo.init_db(conn)
        repo.save_session_model_config(conn, session_id, overrides, updated_at=utc_now())


def _check_session(session_id: str, body_id: str | None) -> None:
    """路径与 body 的会话 id 必须一致：对齐切档端点的约定，防止改错会话。"""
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
