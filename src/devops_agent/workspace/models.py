from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_id() -> str:
    raw = base64.b32encode(secrets.token_bytes(8)).decode("ascii").lower().rstrip("=")
    return f"ws_{raw[:12]}"


@dataclass(frozen=True, slots=True)
class Workspace:
    id: str
    name: str
    owner: str
    root_path: str
    default_profile: str
    status: str
    created_at: str
    updated_at: str
    archived_at: str | None = None


@dataclass(frozen=True, slots=True)
class Repository:
    workspace_id: str
    source: str
    managed: bool
    remote_url: str = ""
    branch: str = ""
    base_commit: str = ""
    credential_ref: str = ""
    detected_git: bool = False
    created_at: str = ""


@dataclass(frozen=True, slots=True)
class WorkspaceSession:
    session_id: str
    workspace_id: str
    bound_at: str
    bound_by: str = ""


@dataclass(frozen=True, slots=True)
class WorkspaceSandbox:
    workspace_id: str
    sandbox_id: str = ""
    bind_key: str = ""
    state: str = "none"
    image: str = ""
    epoch: int = 0
    seed_digest: str = ""
    seeded_at: str | None = None
    last_sync_at: str | None = None
    error_code: str = ""
    updated_at: str = ""

    @property
    def bounded(self) -> bool:
        return self.state not in ("", "none")


@dataclass(frozen=True, slots=True)
class WorkspaceWorktree:
    session_id: str
    workspace_id: str
    path: str
    branch: str = ""
    base_commit: str = ""
    created_at: str = ""
    last_used_at: str = ""
    removed_at: str | None = None


@dataclass(frozen=True, slots=True)
class WorkspaceRef:
    id: str
    root_path: str
    name: str = ""
    source: str = ""
    remote_url: str = ""
    branch: str = ""

    sandbox_state: str = ""
    sandbox_id: str = ""
    repo_path: str = ""

    sandbox_error: str = ""


@dataclass(frozen=True, slots=True)
class RepoInfo:
    detected_git: bool = False
    branch: str = ""
    commit: str = ""


@dataclass(frozen=True, slots=True)
class WorkspaceDetail:
    workspace: Workspace
    repository: Repository
    session_count: int = 0
    long_term_count: int = 0
    extra: dict[str, object] = field(default_factory=dict)


__all__ = [
    "RepoInfo",
    "Repository",
    "Workspace",
    "WorkspaceDetail",
    "WorkspaceRef",
    "WorkspaceSandbox",
    "WorkspaceSession",
    "WorkspaceWorktree",
    "new_id",
    "now_iso",
]
