from __future__ import annotations

from typing import Any


class WorkspaceError(Exception):
    def __init__(self, code: str, message: str = "", **extra: Any) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.extra = extra


DISABLED = "workspace_disabled"
NOT_FOUND = "workspace_not_found"
NAME_TAKEN = "workspace_name_taken"
PATH_TAKEN = "workspace_path_taken"
LOCAL_DISABLED = "workspace_local_disabled"
GIT_DISABLED = "workspace_git_disabled"
PATH_INVALID = "workspace_path_invalid"
ALREADY_BOUND = "workspace_already_bound"
ARCHIVED = "workspace_archived"
LIMIT = "workspace_limit"
DIRTY = "workspace_dirty"
IN_USE = "workspace_in_use"
GIT_FAILED = "workspace_git_failed"
SOURCE_INVALID = "workspace_source_invalid"

ROOT_MISSING = "workspace_root_missing"


SANDBOX_PROVISIONING = "sandbox_provisioning"
SANDBOX_SYNC_CONFLICT = "sandbox_sync_conflict"
SANDBOX_HISTORY_UNAVAILABLE = "sandbox_history_unavailable"

SANDBOX_WORKTREE_LIMIT = "sandbox_worktree_limit"

SANDBOX_PATCH_NOT_FOUND = "sandbox_patch_not_found"
SANDBOX_PATCH_PARTIAL = "sandbox_patch_partial"
SANDBOX_PATCH_CONFLICT = "sandbox_patch_conflict"
SANDBOX_SEED_TIMEOUT = "sandbox_seed_timeout"
SANDBOX_SEED_CONTAINS_SECRET = "sandbox_seed_contains_secret"

__all__ = [
    "ALREADY_BOUND",
    "ARCHIVED",
    "DIRTY",
    "DISABLED",
    "GIT_DISABLED",
    "GIT_FAILED",
    "IN_USE",
    "LIMIT",
    "LOCAL_DISABLED",
    "NAME_TAKEN",
    "NOT_FOUND",
    "PATH_INVALID",
    "PATH_TAKEN",
    "ROOT_MISSING",
    "SANDBOX_HISTORY_UNAVAILABLE",
    "SANDBOX_PATCH_CONFLICT",
    "SANDBOX_PATCH_NOT_FOUND",
    "SANDBOX_PATCH_PARTIAL",
    "SANDBOX_PROVISIONING",
    "SANDBOX_SEED_CONTAINS_SECRET",
    "SANDBOX_SEED_TIMEOUT",
    "SANDBOX_SYNC_CONFLICT",
    "SANDBOX_WORKTREE_LIMIT",
    "SOURCE_INVALID",
    "WorkspaceError",
]
