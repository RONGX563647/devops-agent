"""工作区仓储（SPEC-0021）—— 三张表的唯一读写入口。

与其余仓储同一约束：只用 stdlib sqlite3，返回普通 dict，上层（`devops_agent.workspace`）
负责把它变成领域对象。反向依赖不存在：observability 不知道 workspace 包的存在。
"""

from __future__ import annotations

import sqlite3
from typing import Any

# 可被 PATCH 的字段白名单：列名来自这里，绝不拼接外部输入
_UPDATABLE = ("name", "default_profile", "status", "archived_at", "updated_at")


# 沙箱绑定可被 UPDATE 的字段白名单（同样绝不拼接外部输入）
_SANDBOX_UPDATABLE = (
    "sandbox_id",
    "bind_key",
    "state",
    "image",
    "epoch",
    "seed_digest",
    "seeded_at",
    "last_sync_at",
    "error_code",
    "updated_at",
)


def _workspace_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "owner": str(row["owner"]),
        "root_path": str(row["root_path"]),
        "default_profile": str(row["default_profile"]),
        "status": str(row["status"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "archived_at": row["archived_at"],
    }


def _repository_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "workspace_id": str(row["workspace_id"]),
        "source": str(row["source"]),
        "managed": bool(row["managed"]),
        "remote_url": str(row["remote_url"]),
        "branch": str(row["branch"]),
        "base_commit": str(row["base_commit"]),
        "credential_ref": str(row["credential_ref"]),
        "detected_git": bool(row["detected_git"]),
        "created_at": str(row["created_at"]),
    }


def insert_workspace(
    conn: sqlite3.Connection,
    workspace: dict[str, Any],
    repository: dict[str, Any],
) -> None:
    """在同一事务里写工作区与它的仓库来源（1:1，任何一半失败都整体回滚）。"""
    conn.execute(
        """INSERT INTO workspaces
           (id, name, owner, root_path, default_profile, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            workspace["id"],
            workspace["name"],
            workspace["owner"],
            workspace["root_path"],
            workspace["default_profile"],
            workspace["status"],
            workspace["created_at"],
            workspace["updated_at"],
        ),
    )
    conn.execute(
        """INSERT INTO workspace_repositories
           (workspace_id, source, managed, remote_url, branch, base_commit,
            credential_ref, detected_git, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            repository["workspace_id"],
            repository["source"],
            1 if repository["managed"] else 0,
            repository["remote_url"],
            repository["branch"],
            repository["base_commit"],
            repository["credential_ref"],
            1 if repository["detected_git"] else 0,
            repository["created_at"],
        ),
    )


def list_workspaces(conn: sqlite3.Connection, *, status: str | None = None) -> list[dict[str, Any]]:
    """按创建时间倒序列出工作区；`status` 省略表示全部。"""
    if status:
        rows = conn.execute(
            "SELECT * FROM workspaces WHERE status=? ORDER BY created_at DESC, id DESC",
            (status,),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM workspaces ORDER BY created_at DESC, id DESC").fetchall()
    return [_workspace_row(row) for row in rows]


def get_workspace(conn: sqlite3.Connection, workspace_id: str) -> dict[str, Any] | None:
    """按 id 取工作区，不存在返回 None。"""
    row = conn.execute("SELECT * FROM workspaces WHERE id=?", (workspace_id,)).fetchone()
    return _workspace_row(row) if row is not None else None


def get_repository(conn: sqlite3.Connection, workspace_id: str) -> dict[str, Any] | None:
    """取工作区的仓库来源（1:1），不存在返回 None。"""
    row = conn.execute(
        "SELECT * FROM workspace_repositories WHERE workspace_id=?", (workspace_id,)
    ).fetchone()
    return _repository_row(row) if row is not None else None


def find_active_by_name(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    """按名字查 active 工作区（唯一索引的软校验，给 409 用）。"""
    row = conn.execute(
        "SELECT * FROM workspaces WHERE name=? AND status='active'", (name,)
    ).fetchone()
    return _workspace_row(row) if row is not None else None


def find_active_by_root(conn: sqlite3.Connection, root_path: str) -> dict[str, Any] | None:
    """按 realpath 查 active 工作区：同一目录不能被两个工作区同时改写。"""
    row = conn.execute(
        "SELECT * FROM workspaces WHERE root_path=? AND status='active'", (root_path,)
    ).fetchone()
    return _workspace_row(row) if row is not None else None


def count_workspaces(conn: sqlite3.Connection, *, status: str | None = None) -> int:
    """统计工作区数；用于 `max_workspaces` 限额。"""
    if status:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM workspaces WHERE status=?", (status,)
        ).fetchone()
    else:
        row = conn.execute("SELECT COUNT(*) AS n FROM workspaces").fetchone()
    return int(row["n"])


def update_workspace(conn: sqlite3.Connection, workspace_id: str, **fields: Any) -> None:
    """按白名单列更新工作区字段；空更新是 no-op。"""
    clean = {key: value for key, value in fields.items() if key in _UPDATABLE}
    if not clean:
        return
    assignments = ", ".join(f"{key}=?" for key in clean)
    conn.execute(
        f"UPDATE workspaces SET {assignments} WHERE id=?",  # noqa: S608 - 列名来自白名单
        (*clean.values(), workspace_id),
    )


def delete_workspace(conn: sqlite3.Connection, workspace_id: str) -> bool:
    """删除工作区登记；外键级联清理仓库来源与绑定。"""
    cur = conn.execute("DELETE FROM workspaces WHERE id=?", (workspace_id,))
    return cur.rowcount > 0


def _sandbox_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "workspace_id": str(row["workspace_id"]),
        "sandbox_id": str(row["sandbox_id"]),
        "bind_key": str(row["bind_key"]),
        "state": str(row["state"]),
        "image": str(row["image"]),
        "epoch": int(row["epoch"]),
        "seed_digest": str(row["seed_digest"]),
        "seeded_at": row["seeded_at"],
        "last_sync_at": row["last_sync_at"],
        "error_code": str(row["error_code"]),
        "updated_at": str(row["updated_at"]),
    }


def get_workspace_sandbox(conn: sqlite3.Connection, workspace_id: str) -> dict[str, Any] | None:
    """取工作区的沙箱绑定；没有绑定行返回 None（惰性创建，不是错误）。"""
    row = conn.execute(
        "SELECT * FROM workspace_sandboxes WHERE workspace_id=?", (workspace_id,)
    ).fetchone()
    return _sandbox_row(row) if row is not None else None


def insert_workspace_sandbox(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    """插入绑定行；主键冲突即「同一工作区第二行」，由 1:1 约束挡住。"""
    conn.execute(
        """INSERT INTO workspace_sandboxes
           (workspace_id, sandbox_id, bind_key, state, image, epoch,
            seed_digest, seeded_at, last_sync_at, error_code, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            row["workspace_id"],
            row.get("sandbox_id", ""),
            row.get("bind_key", ""),
            row.get("state", "none"),
            row.get("image", ""),
            int(row.get("epoch", 0)),
            row.get("seed_digest", ""),
            row.get("seeded_at"),
            row.get("last_sync_at"),
            row.get("error_code", ""),
            row["updated_at"],
        ),
    )


def update_workspace_sandbox(conn: sqlite3.Connection, workspace_id: str, **fields: Any) -> None:
    """按白名单列更新绑定行；空更新是 no-op。"""
    clean = {key: value for key, value in fields.items() if key in _SANDBOX_UPDATABLE}
    if not clean:
        return
    assignments = ", ".join(f"{key}=?" for key in clean)
    conn.execute(
        f"UPDATE workspace_sandboxes SET {assignments} WHERE workspace_id=?",  # noqa: S608
        (*clean.values(), workspace_id),
    )


def claim_workspace_sandbox(
    conn: sqlite3.Connection,
    workspace_id: str,
    *,
    owner: str,
    until: str,
    now: str,
) -> bool:
    """抢占收敛租约；同一 owner 可续租，租约过期后别人可抢。

    条件 UPDATE 是唯一的原子点：读-判断-写分三步做，多 worker 下两个进程
    都会以为自己抢到了。
    """
    cur = conn.execute(
        """UPDATE workspace_sandboxes
           SET lease_owner=?, lease_until=?, updated_at=?
           WHERE workspace_id=?
             AND (lease_until='' OR lease_until < ? OR lease_owner=?)""",
        (owner, until, now, workspace_id, now, owner),
    )
    return cur.rowcount > 0


def release_workspace_sandbox(
    conn: sqlite3.Connection, workspace_id: str, *, owner: str, now: str
) -> None:
    """释放租约；只清自己持有的那把，避免误放别人的锁。"""
    conn.execute(
        """UPDATE workspace_sandboxes
           SET lease_owner='', lease_until='', updated_at=?
           WHERE workspace_id=? AND lease_owner=?""",
        (now, workspace_id, owner),
    )


def get_worktree(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM workspace_worktrees WHERE session_id=?", (session_id,)
    ).fetchone()
    return dict(row) if row is not None else None


def upsert_worktree(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    """登记/刷新一棵会话工作树；重新登记会把 `removed_at` 清空。"""
    conn.execute(
        """INSERT INTO workspace_worktrees
           (session_id, workspace_id, path, branch, base_commit,
            created_at, last_used_at, removed_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(session_id) DO UPDATE SET
             workspace_id=excluded.workspace_id,
             path=excluded.path,
             branch=excluded.branch,
             base_commit=excluded.base_commit,
             last_used_at=excluded.last_used_at,
             removed_at=NULL""",
        (
            row["session_id"],
            row["workspace_id"],
            row["path"],
            row.get("branch", ""),
            row.get("base_commit", ""),
            row["created_at"],
            row["last_used_at"],
            row.get("removed_at"),
        ),
    )


def touch_worktree(conn: sqlite3.Connection, session_id: str, *, now: str) -> None:
    conn.execute(
        "UPDATE workspace_worktrees SET last_used_at=?, removed_at=NULL WHERE session_id=?",
        (now, session_id),
    )


def list_worktrees(
    conn: sqlite3.Connection, workspace_id: str, *, active_only: bool = True
) -> list[dict[str, Any]]:
    clause = " AND removed_at IS NULL" if active_only else ""
    rows = conn.execute(
        f"SELECT * FROM workspace_worktrees WHERE workspace_id=?{clause} "  # noqa: S608
        "ORDER BY last_used_at ASC",
        (workspace_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def mark_worktree_removed(conn: sqlite3.Connection, session_id: str, *, now: str) -> None:
    conn.execute(
        "UPDATE workspace_worktrees SET removed_at=? WHERE session_id=? AND removed_at IS NULL",
        (now, session_id),
    )


def mark_worktrees_removed(conn: sqlite3.Connection, workspace_id: str, *, now: str) -> None:
    """沙箱被回收/重建：旧工作树随旧实例消失，全部标记移除。"""
    conn.execute(
        "UPDATE workspace_worktrees SET removed_at=? WHERE workspace_id=? AND removed_at IS NULL",
        (now, workspace_id),
    )


def list_workspace_sandboxes(
    conn: sqlite3.Connection, *, states: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    """按状态列绑定行；`states` 为空表示全部。供孤儿收敛与 `/health` 计数使用。"""
    if states:
        marks = ", ".join("?" for _ in states)
        rows = conn.execute(
            f"SELECT * FROM workspace_sandboxes WHERE state IN ({marks})",  # noqa: S608
            states,
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM workspace_sandboxes").fetchall()
    return [_sandbox_row(row) for row in rows]


def record_sandbox_orphan(
    conn: sqlite3.Connection,
    *,
    sandbox_id: str,
    workspace_id: str,
    image: str,
    epoch: int,
    reason: str,
    now: str,
) -> None:
    """记一条未确认销毁的沙箱；同一 id 再次失败时刷新原因并重新打开。

    这张表**没有外键**：它的唯一用途就是在工作区行被删掉之后仍然留下线索。
    """
    conn.execute(
        """INSERT INTO sandbox_orphans
           (sandbox_id, workspace_id, image, epoch, reason, created_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(sandbox_id) DO UPDATE SET
             workspace_id=excluded.workspace_id,
             image=excluded.image,
             epoch=excluded.epoch,
             reason=excluded.reason,
             created_at=excluded.created_at,
             resolved_at=NULL""",
        (sandbox_id, workspace_id, image, int(epoch), reason, now),
    )


def resolve_sandbox_orphan(conn: sqlite3.Connection, sandbox_id: str, *, now: str) -> None:
    """确认销毁成功：只标记 resolved_at，保留审计痕迹。"""
    conn.execute(
        """UPDATE sandbox_orphans SET resolved_at=?
           WHERE sandbox_id=? AND resolved_at IS NULL""",
        (now, sandbox_id),
    )


def count_sandbox_orphans(conn: sqlite3.Connection) -> int:
    """仍未确认销毁的沙箱数；`/health.sandbox.orphan_risk` 的判据之一。"""
    row = conn.execute("SELECT COUNT(*) FROM sandbox_orphans WHERE resolved_at IS NULL").fetchone()
    return int(row[0]) if row is not None else 0


def count_leased_sandboxes(conn: sqlite3.Connection, *, now: str) -> int:
    """当前仍被持有的收敛租约数；过期租约不算（进程崩溃后会自动归零）。"""
    row = conn.execute(
        "SELECT COUNT(*) FROM workspace_sandboxes WHERE lease_until <> '' AND lease_until >= ?",
        (now,),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def count_active_worktrees(conn: sqlite3.Connection) -> int:
    """所有工作区里仍在使用的工作树总数。"""
    row = conn.execute(
        "SELECT COUNT(*) FROM workspace_worktrees WHERE removed_at IS NULL"
    ).fetchone()
    return int(row[0]) if row is not None else 0


def bind_session(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    workspace_id: str,
    bound_at: str,
    bound_by: str,
) -> None:
    """写入会话归属；同一会话只允许一条（PK），重复绑定由服务层先判 409。"""
    conn.execute(
        """INSERT INTO workspace_sessions (session_id, workspace_id, bound_at, bound_by)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(session_id) DO UPDATE SET
             workspace_id=excluded.workspace_id,
             bound_at=excluded.bound_at,
             bound_by=excluded.bound_by""",
        (session_id, workspace_id, bound_at, bound_by),
    )


def get_session_binding(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    """取会话的工作区归属，没有返回 None。"""
    row = conn.execute(
        "SELECT * FROM workspace_sessions WHERE session_id=?", (session_id,)
    ).fetchone()
    if row is None:
        return None
    return {
        "session_id": str(row["session_id"]),
        "workspace_id": str(row["workspace_id"]),
        "bound_at": str(row["bound_at"]),
        "bound_by": str(row["bound_by"]),
    }


def list_workspace_sessions(conn: sqlite3.Connection, workspace_id: str) -> list[dict[str, Any]]:
    """列出归属某工作区的会话。"""
    rows = conn.execute(
        "SELECT * FROM workspace_sessions WHERE workspace_id=? ORDER BY bound_at",
        (workspace_id,),
    ).fetchall()
    return [
        {
            "session_id": str(row["session_id"]),
            "workspace_id": str(row["workspace_id"]),
            "bound_at": str(row["bound_at"]),
            "bound_by": str(row["bound_by"]),
        }
        for row in rows
    ]


def count_workspace_sessions(
    conn: sqlite3.Connection, workspace_id: str, *, include_archived: bool = False
) -> int:
    """统计归属某工作区的会话数；默认不把归档会话算进「在用的会话」。"""
    sql = "SELECT COUNT(*) AS n FROM workspace_sessions WHERE workspace_id=?"
    params: list[Any] = [workspace_id]
    if not include_archived:
        sql += " AND archived_at IS NULL"
    row = conn.execute(sql, params).fetchone()
    return int(row["n"])


# 左栏只显示一行标题，把整段输入搬进列表纯属浪费带宽：统一在 SQL 里截断。
_TITLE_CHARS = 80

# 标题口径：用户改过名就用改后的（绑定行上的 title），否则取该会话最早一条输入。
# 取最新会让一句「继续」把会话主题覆盖成「继续」；改名后则不能被后续输入覆盖。
_TITLE_SQL = """COALESCE(
               NULLIF({alias}.title, ''),
               (SELECT substr(t.input, 1, {chars})
                  FROM runs AS t
                 WHERE t.session_id = {source}
                 ORDER BY t.started_at ASC, t.id ASC
                 LIMIT 1),
               '')"""

# 「会话 + 运行聚合」是同一条 SQL 的两种口径（限定工作区 / 未归属），
# 只有 WHERE 与分组来源不同，所以共用这段 SELECT 与 ORDER BY。
_SESSION_STATS_SQL = """
    SELECT {source} AS session_id,
           {bound_at} AS bound_at,
           {bound_by} AS bound_by,
           {archived_at} AS archived_at,
           COUNT(r.id) AS run_count,
           COALESCE(SUM(CASE WHEN r.status='failed' THEN 1 ELSE 0 END), 0) AS failed_count,
           MAX(r.started_at) AS last_run_at,
           {title} AS title
      FROM {frm}
      {where}
     GROUP BY {source}
"""


def _session_rows(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [
        {
            "session_id": str(row["session_id"]),
            "bound_at": str(row["bound_at"] or ""),
            "bound_by": str(row["bound_by"] or ""),
            "title": str(row["title"] or ""),
            "archived_at": str(row["archived_at"] or ""),
            "run_count": int(row["run_count"] or 0),
            "failed_count": int(row["failed_count"] or 0),
            "last_run_at": str(row["last_run_at"] or ""),
        }
        for row in rows
    ]


def list_workspace_session_stats(
    conn: sqlite3.Connection,
    workspace_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    """某工作区下的会话及其运行聚合；标题取最早一条输入，时间取最近一次运行。

    绑定表是归属的唯一真相，所以从左表出发：刚绑定还没跑过的会话也要出现
    （`run_count=0`，排序回落到 `bound_at`）。归档会话默认不返回，但可以显式要，
    排序时压在同组末尾——它们的「最近运行」再新也不该盖过在用的会话。
    """
    sql = (
        _SESSION_STATS_SQL.format(
            source="ws.session_id",
            bound_at="ws.bound_at",
            bound_by="ws.bound_by",
            archived_at="ws.archived_at",
            title=_TITLE_SQL.format(alias="ws", source="ws.session_id", chars=_TITLE_CHARS),
            frm="workspace_sessions ws LEFT JOIN runs r ON r.session_id = ws.session_id",
            where="WHERE ws.workspace_id = ?"
            + ("" if include_archived else " AND ws.archived_at IS NULL"),
        )
        + " ORDER BY (ws.archived_at IS NOT NULL),"
        " COALESCE(MAX(r.started_at), ws.bound_at) DESC, ws.session_id DESC"
        " LIMIT ? OFFSET ?"
    )
    rows = conn.execute(sql, (workspace_id, limit, offset)).fetchall()
    return _session_rows(rows)


def list_unbound_session_stats(
    conn: sqlite3.Connection, *, limit: int = 50
) -> list[dict[str, Any]]:
    """还没归属任何工作区的会话（老会话保持可见，不因新模型上线而消失）。

    没有绑定行就没有改名与归档：这里保持只读，排在与 `list_workspace_session_stats`
    相同的口径上，前端不必为两类会话写两套渲染。
    """
    sql = (
        _SESSION_STATS_SQL.format(
            source="r.session_id",
            bound_at="NULL",
            bound_by="NULL",
            archived_at="NULL",
            title=_TITLE_SQL.format(alias="ws", source="r.session_id", chars=_TITLE_CHARS),
            frm="runs r LEFT JOIN workspace_sessions ws ON ws.session_id = r.session_id",
            where=(
                "WHERE NOT EXISTS (SELECT 1 FROM workspace_sessions ws2"
                " WHERE ws2.session_id = r.session_id)"
            ),
        )
        + " ORDER BY COALESCE(MAX(r.started_at), '') DESC, r.session_id DESC"
        " LIMIT ?"
    )
    rows = conn.execute(sql, (limit,)).fetchall()
    return _session_rows(rows)


def unbound_session_stat(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    """未归属会话的单条聚合；有绑定行时返回 None（那种走 `session_stat`）。

    没有它，`session_detail` 只能对老会话答 404 —— 而「这条会话没有工作区」
    恰恰是最该告诉用户的事。
    """
    sql = _SESSION_STATS_SQL.format(
        source="r.session_id",
        bound_at="NULL",
        bound_by="NULL",
        archived_at="NULL",
        title=_TITLE_SQL.format(alias="ws", source="r.session_id", chars=_TITLE_CHARS),
        frm="runs r LEFT JOIN workspace_sessions ws ON ws.session_id = r.session_id",
        where=(
            "WHERE r.session_id = ? AND NOT EXISTS (SELECT 1 FROM workspace_sessions ws2"
            " WHERE ws2.session_id = r.session_id)"
        ),
    )
    row = conn.execute(sql, (session_id,)).fetchone()
    return _session_rows([row])[0] if row is not None else None


def session_stat(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    """单条会话的运行聚合（标题 / 最近时间 / 次数），给「改完名立刻刷新标题」用。"""
    sql = _SESSION_STATS_SQL.format(
        source="ws.session_id",
        bound_at="ws.bound_at",
        bound_by="ws.bound_by",
        archived_at="ws.archived_at",
        title=_TITLE_SQL.format(alias="ws", source="ws.session_id", chars=_TITLE_CHARS),
        frm="workspace_sessions ws LEFT JOIN runs r ON r.session_id = ws.session_id",
        where="WHERE ws.session_id = ?",
    )
    row = conn.execute(sql, (session_id,)).fetchone()
    return _session_rows([row])[0] if row is not None else None


def get_workspace_session(conn: sqlite3.Connection, session_id: str) -> dict[str, Any] | None:
    """取一条会话的绑定行（改名 / 归档前确认它确实归属某个工作区）。"""
    row = conn.execute(
        "SELECT * FROM workspace_sessions WHERE session_id=?", (session_id,)
    ).fetchone()
    if row is None:
        return None
    return {
        "session_id": str(row["session_id"]),
        "workspace_id": str(row["workspace_id"]),
        "bound_at": str(row["bound_at"]),
        "bound_by": str(row["bound_by"]),
        "title": str(row["title"] or ""),
        "archived_at": str(row["archived_at"] or ""),
    }


def set_session_title(conn: sqlite3.Connection, session_id: str, title: str) -> bool:
    """改会话标题；空串表示恢复「最早一条输入」的默认口径。"""
    cur = conn.execute(
        "UPDATE workspace_sessions SET title=? WHERE session_id=?", (title, session_id)
    )
    return cur.rowcount > 0


def set_session_archived(
    conn: sqlite3.Connection, session_id: str, archived_at: str | None
) -> bool:
    """归档 / 恢复一条会话：只动归档时间，不删绑定也不删 run。"""
    cur = conn.execute(
        "UPDATE workspace_sessions SET archived_at=? WHERE session_id=?",
        (archived_at, session_id),
    )
    return cur.rowcount > 0


def set_session_workspace(conn: sqlite3.Connection, session_id: str, workspace_id: str) -> None:
    """把绑定写进会话快照的审计列；快照不存在时不动（绑定表才是唯一真相）。"""
    conn.execute(
        "UPDATE session_states SET workspace_id=? WHERE session_id=?",
        (workspace_id, session_id),
    )


__all__ = [
    "bind_session",
    "count_workspace_sessions",
    "count_workspaces",
    "delete_workspace",
    "find_active_by_name",
    "find_active_by_root",
    "get_repository",
    "get_session_binding",
    "get_workspace",
    "get_workspace_sandbox",
    "get_workspace_session",
    "insert_workspace",
    "insert_workspace_sandbox",
    "list_unbound_session_stats",
    "list_workspace_sandboxes",
    "list_workspace_session_stats",
    "list_workspace_sessions",
    "list_workspaces",
    "session_stat",
    "set_session_archived",
    "set_session_title",
    "set_session_workspace",
    "update_workspace",
    "update_workspace_sandbox",
]
