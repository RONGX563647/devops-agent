"""错误码与状态码的唯一映射。

改这里等于改前端契约：`ErrorCode` 的值就是 `detail`，`STATUS_OF` 决定重试语义。
口径固定为 —— 400 请求自相矛盾 / 403 越权或未开放 / 404 不存在 / 409 当前状态不允许。
「每码一状态、值不重复」由 `tests/unit/test_gateway_contract.py` 的表驱动用例钉住。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final

from fastapi import HTTPException


class ErrorCode(StrEnum):
    """网关对外返回的 detail 取值（同时也是前端的分支键）。"""

    # --- 权限档位 -------------------------------------------------------
    # 档位不存在或本部署未开放；不静默降级到默认档
    PERMISSION_NOT_AVAILABLE = "permission_not_available"

    # --- 会话并发 -------------------------------------------------------
    # 同一会话已有 run 在跑（SSE 流整段持有锁）
    SESSION_BUSY = "session_busy"
    # 资源不属于请求声称的会话（越权读别人待执行的命令）
    SESSION_MISMATCH = "session_mismatch"
    # 请求自相矛盾：路径里的 session_id 与 body 里的不一致
    REQUEST_MISMATCH = "request_mismatch"

    # --- 挂起态 ---------------------------------------------------------
    RUN_NOT_FOUND = "run_not_found"
    # 已被别的请求（双击、另一个标签页）确认过，或本来就不是挂起态
    ALREADY_RESOLVED = "already_resolved"
    EXPIRED = "expired"
    EMPTY_RESULTS = "empty_results"
    # 运行时没有续跑能力（只实现了 stream 的替身）
    RUNTIME_NOT_RESUMABLE = "runtime_not_resumable"

    # --- 工作区（SPEC-0021）---------------------------------------------
    WORKSPACE_DISABLED = "workspace_disabled"
    WORKSPACE_NOT_FOUND = "workspace_not_found"
    WORKSPACE_NAME_TAKEN = "workspace_name_taken"
    WORKSPACE_PATH_TAKEN = "workspace_path_taken"
    WORKSPACE_LOCAL_DISABLED = "workspace_local_disabled"
    WORKSPACE_GIT_DISABLED = "workspace_git_disabled"
    WORKSPACE_PATH_INVALID = "workspace_path_invalid"
    WORKSPACE_ALREADY_BOUND = "workspace_already_bound"
    WORKSPACE_ARCHIVED = "workspace_archived"
    WORKSPACE_LIMIT = "workspace_limit"
    WORKSPACE_DIRTY = "workspace_dirty"
    WORKSPACE_IN_USE = "workspace_in_use"
    WORKSPACE_GIT_FAILED = "workspace_git_failed"
    WORKSPACE_SOURCE_INVALID = "workspace_source_invalid"
    # 登记还在、目录没了：409 而不是 400——请求没错，是工作区的状态坏了
    WORKSPACE_ROOT_MISSING = "workspace_root_missing"
    # 工作区已绑定沙箱但拿不到沙箱：503 且**不允许**回落宿主（SPEC-0026 §9.2）
    WORKSPACE_SANDBOX_REQUIRED = "workspace_sandbox_required"
    # seed 触发密钥闸：bundle 会把已提交的密钥送进远端沙箱，先处理文件再重试
    SANDBOX_SEED_CONTAINS_SECRET = "sandbox_seed_contains_secret"
    SANDBOX_SEED_TOO_LARGE = "sandbox_seed_too_large"
    SANDBOX_SEED_FAILED = "sandbox_seed_failed"
    SANDBOX_SEED_TIMEOUT = "sandbox_seed_timeout"
    # 另一个进程正在收敛同一工作区：可重试，不是客户端错误
    SANDBOX_PROVISIONING = "sandbox_provisioning"
    # 删除前回灌失败：409，宿主目录保持不动
    SANDBOX_SYNC_CONFLICT = "sandbox_sync_conflict"
    SANDBOX_LOST = "sandbox_lost"
    # 非 git 工作区只能单向快照，没有 diff 可导出
    SANDBOX_HISTORY_UNAVAILABLE = "sandbox_history_unavailable"
    # 会话工作树达到上限，且没有可安全回收的空闲树
    SANDBOX_WORKTREE_LIMIT = "sandbox_worktree_limit"
    # 回灌 patch 的取用闭环
    SANDBOX_PATCH_NOT_FOUND = "sandbox_patch_not_found"
    SANDBOX_PATCH_PARTIAL = "sandbox_patch_partial"
    SANDBOX_PATCH_CONFLICT = "sandbox_patch_conflict"

    # --- 执行面 ---------------------------------------------------------
    # required=true 时 Docker 执行面不可用：拒绝服务，不悄悄在宿主执行
    SANDBOX_UNAVAILABLE = "sandbox_unavailable"
    # 来源与执行环境不兼容：本地目录配远端沙箱时文件语义不成立
    SANDBOX_INCOMPATIBLE = "sandbox_incompatible"


# 一条码恰好一个状态码；口径见模块 docstring
STATUS_OF: Final[dict[ErrorCode, int]] = {
    ErrorCode.PERMISSION_NOT_AVAILABLE: 403,
    ErrorCode.SESSION_BUSY: 409,
    ErrorCode.SESSION_MISMATCH: 403,
    ErrorCode.REQUEST_MISMATCH: 400,
    ErrorCode.RUN_NOT_FOUND: 404,
    ErrorCode.ALREADY_RESOLVED: 409,
    ErrorCode.EXPIRED: 409,
    ErrorCode.EMPTY_RESULTS: 400,
    ErrorCode.RUNTIME_NOT_RESUMABLE: 400,
    ErrorCode.SANDBOX_UNAVAILABLE: 503,
    ErrorCode.SANDBOX_INCOMPATIBLE: 422,
    ErrorCode.WORKSPACE_DISABLED: 404,
    ErrorCode.WORKSPACE_NOT_FOUND: 404,
    ErrorCode.WORKSPACE_NAME_TAKEN: 409,
    ErrorCode.WORKSPACE_PATH_TAKEN: 409,
    ErrorCode.WORKSPACE_LOCAL_DISABLED: 403,
    ErrorCode.WORKSPACE_GIT_DISABLED: 403,
    ErrorCode.WORKSPACE_PATH_INVALID: 400,
    ErrorCode.WORKSPACE_ALREADY_BOUND: 409,
    ErrorCode.WORKSPACE_ARCHIVED: 409,
    ErrorCode.WORKSPACE_LIMIT: 429,
    ErrorCode.WORKSPACE_DIRTY: 409,
    ErrorCode.WORKSPACE_IN_USE: 409,
    ErrorCode.WORKSPACE_GIT_FAILED: 400,
    ErrorCode.WORKSPACE_SOURCE_INVALID: 400,
    ErrorCode.WORKSPACE_ROOT_MISSING: 409,
    ErrorCode.WORKSPACE_SANDBOX_REQUIRED: 503,
    ErrorCode.SANDBOX_SEED_CONTAINS_SECRET: 400,
    ErrorCode.SANDBOX_SEED_TOO_LARGE: 400,
    ErrorCode.SANDBOX_SEED_FAILED: 503,
    ErrorCode.SANDBOX_SEED_TIMEOUT: 503,
    ErrorCode.SANDBOX_PROVISIONING: 503,
    ErrorCode.SANDBOX_SYNC_CONFLICT: 409,
    ErrorCode.SANDBOX_LOST: 503,
    ErrorCode.SANDBOX_HISTORY_UNAVAILABLE: 400,
    ErrorCode.SANDBOX_WORKTREE_LIMIT: 429,
    ErrorCode.SANDBOX_PATCH_NOT_FOUND: 404,
    ErrorCode.SANDBOX_PATCH_PARTIAL: 409,
    ErrorCode.SANDBOX_PATCH_CONFLICT: 409,
}


def http_error(code: ErrorCode) -> HTTPException:
    """按错误码构造 HTTPException（业务代码不再出现裸数字状态码）。"""
    return HTTPException(status_code=STATUS_OF[code], detail=code.value)


def status_for(code: str) -> int | None:
    """查询错误码对应的状态码；未登记的码返回 None，由调用方决定兜底语义。

    用于「错误从领域层冒到 HTTP 层」的翻译点：那里拿到的只是字符串，
    但 400 / 409 / 503 的区别决定前端是「改配置」「别删」还是「等一下重试」。
    """
    try:
        return STATUS_OF[ErrorCode(code)]
    except (ValueError, KeyError):
        return None


def workspace_http(code: str) -> HTTPException:
    """把工作区领域错误码翻译成 HTTPException；未知码按 400 处理。

    领域层不 import FastAPI，翻译只在这里发生，保证错误码与状态码的映射唯一。
    """
    try:
        member = ErrorCode(code)
    except ValueError:
        return HTTPException(status_code=400, detail=code)
    return HTTPException(status_code=STATUS_OF[member], detail=member.value)
