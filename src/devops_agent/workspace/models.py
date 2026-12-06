"""工作区领域模型 —— 纯数据，不 import agentscope / fastapi。

一个工作区 = 一个代码库（1:1 仓库来源）+ 一组归属会话（1:N）。
长期记忆是工作区级（`scope='workspace'`），短期/中期仍是会话级，见 SPEC-0021 §7。
"""

from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime


def now_iso() -> str:
    """统一秒级 UTC 时间戳；登记、绑定与投影都读它，避免各层格式漂移。"""
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_id() -> str:
    """生成 `ws_` + 12 位小写 base32；不可变、不复用。"""
    raw = base64.b32encode(secrets.token_bytes(8)).decode("ascii").lower().rstrip("=")
    return f"ws_{raw[:12]}"


@dataclass(frozen=True, slots=True)
class Workspace:
    """工作区登记。`root_path` 是 realpath，也是绑定会话的执行目录。"""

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
    """工作区的仓库来源；`managed` 决定删除语义（见 I5）。"""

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
    """`session_id → workspace_id` 的归属；一经建立不可静默改投（I2）。"""

    session_id: str
    workspace_id: str
    bound_at: str
    bound_by: str = ""


@dataclass(frozen=True, slots=True)
class WorkspaceSandbox:
    """工作区与远端沙箱的 1:1 绑定（SPEC-0026 §4.1）。

    与 `Workspace` 分开是刻意的：工作区是长期资产，沙箱是随时会被平台回收的执行
    副本。「绑定」本身有独立状态机，混进工作区登记会让删除语义再次分叉。
    """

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
        """是否已经建立过沙箱（`none` = 从未创建，宿主就是唯一副本）。"""
        return self.state not in ("", "none")


@dataclass(frozen=True, slots=True)
class WorkspaceWorktree:
    """沙箱里一棵会话工作树的登记（SPEC-0026 §8.1 / O-4）。

    `base_commit` 是创建时的仓库 HEAD：只有「无未提交改动且没有新提交」的
    工作树才允许被上限回收，否则宁可拒绝新会话，也不静默丢改动。
    """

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
    """运行期最小投影：执行目录 + 让模型知道自己「在哪个工作区」的身份字段。

    身份字段（name/source/remote_url/branch）不是给执行面用的，而是写进每次请求
    末尾的工作区说明 —— 否则模型只能从一句路径猜自己在哪，回答「我没有 clone 过
    仓库」时用户会以为是功能没生效。
    """

    id: str
    root_path: str
    name: str = ""
    source: str = ""
    remote_url: str = ""
    branch: str = ""
    # 沙箱投影（SPEC-0026）：空串表示未绑定沙箱（local / docker 或功能关闭）。
    # `repo_path` 是沙箱内的仓库根 —— 提示词说的是模型真正看得见的那条路径。
    sandbox_state: str = ""
    sandbox_id: str = ""
    repo_path: str = ""
    # 最近一次收敛留下的原因码（`workspace_dirty` / `sandbox_seed_behind`）。
    # 提示词据此告诉模型「沙箱里的代码不是宿主当前状态」。
    sandbox_error: str = ""


@dataclass(frozen=True, slots=True)
class RepoInfo:
    """一次仓库探测的结果；非 git 目录时 `detected=False`。"""

    detected_git: bool = False
    branch: str = ""
    commit: str = ""


@dataclass(frozen=True, slots=True)
class WorkspaceDetail:
    """详情接口的领域投影（会话数与长期条数由服务层补齐）。"""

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
