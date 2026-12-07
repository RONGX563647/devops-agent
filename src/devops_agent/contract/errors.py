from __future__ import annotations

from enum import StrEnum
from typing import Final

from fastapi import HTTPException


class ErrorCode(StrEnum):
    PERMISSION_NOT_AVAILABLE = "permission_not_available"

    SESSION_BUSY = "session_busy"

    SESSION_MISMATCH = "session_mismatch"

    REQUEST_MISMATCH = "request_mismatch"

    RUN_NOT_FOUND = "run_not_found"

    ALREADY_RESOLVED = "already_resolved"
    EXPIRED = "expired"
    EMPTY_RESULTS = "empty_results"

    RUNTIME_NOT_RESUMABLE = "runtime_not_resumable"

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

    WORKSPACE_ROOT_MISSING = "workspace_root_missing"

    WORKSPACE_SANDBOX_REQUIRED = "workspace_sandbox_required"

    SANDBOX_SEED_CONTAINS_SECRET = "sandbox_seed_contains_secret"
    SANDBOX_SEED_TOO_LARGE = "sandbox_seed_too_large"
    SANDBOX_SEED_FAILED = "sandbox_seed_failed"
    SANDBOX_SEED_TIMEOUT = "sandbox_seed_timeout"

    SANDBOX_PROVISIONING = "sandbox_provisioning"

    SANDBOX_SYNC_CONFLICT = "sandbox_sync_conflict"
    SANDBOX_LOST = "sandbox_lost"

    SANDBOX_HISTORY_UNAVAILABLE = "sandbox_history_unavailable"

    SANDBOX_WORKTREE_LIMIT = "sandbox_worktree_limit"

    SANDBOX_PATCH_NOT_FOUND = "sandbox_patch_not_found"
    SANDBOX_PATCH_PARTIAL = "sandbox_patch_partial"
    SANDBOX_PATCH_CONFLICT = "sandbox_patch_conflict"

    SANDBOX_UNAVAILABLE = "sandbox_unavailable"

    SANDBOX_INCOMPATIBLE = "sandbox_incompatible"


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
    return HTTPException(status_code=STATUS_OF[code], detail=code.value)


def status_for(code: str) -> int | None:
    try:
        return STATUS_OF[ErrorCode(code)]
    except (ValueError, KeyError):
        return None


def workspace_http(code: str) -> HTTPException:
    try:
        member = ErrorCode(code)
    except ValueError:
        return HTTPException(status_code=400, detail=code)
    return HTTPException(status_code=STATUS_OF[member], detail=member.value)
