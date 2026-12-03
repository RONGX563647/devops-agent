"""会话状态（session_states）快照的读写。

写入口分两种模式，调用方必须显式选一种：

- `expected_version=None`：整份覆盖写（兼容旧调用 / 测试），成功后返回新版本；
- `expected_version=<旧版本>`：乐观并发写，只有版本匹配才更新，冲突返回 `None`。

第二种是 `SessionRegistry.save` 的默认路径。`session_states` 没有跨进程锁，
整份覆盖写会让「后写者静默赢」；版本号把这件事变成可检测的 0 行更新。
"""

from __future__ import annotations

import sqlite3

_UPSERT = """INSERT INTO session_states
                 (session_id, state_json, permission, updated_at, version)
             VALUES (?, ?, ?, ?, 1)
             ON CONFLICT(session_id) DO UPDATE SET
               state_json=excluded.state_json,
               permission=excluded.permission,
               updated_at=excluded.updated_at,
               version=session_states.version + 1"""

_CONDITIONAL_UPDATE = """UPDATE session_states
                            SET state_json=?, permission=?, updated_at=?, version=version + 1
                          WHERE session_id=? AND version=?"""

_INSERT_IF_ABSENT = """INSERT INTO session_states
                          (session_id, state_json, permission, updated_at, version)
                      VALUES (?, ?, ?, ?, 1)
                      ON CONFLICT(session_id) DO NOTHING"""


def _version_of(conn: sqlite3.Connection, session_id: str) -> int | None:
    row = conn.execute(
        "SELECT version FROM session_states WHERE session_id=?", (session_id,)
    ).fetchone()
    return int(row[0]) if row is not None else None


def save_session_state(
    conn: sqlite3.Connection,
    session_id: str,
    *,
    state_json: str,
    permission: str,
    updated_at: str,
    expected_version: int | None = None,
) -> int | None:
    """写入会话快照，返回新版本号；乐观并发模式下冲突返回 `None`。

    `expected_version=None` 保留旧语义（整份覆盖），供已有调用点与测试使用；
    会话注册表始终传旧版本，把「同一会话被两个进程同时写」暴露成 0 行更新，
    而不是让后写者悄悄覆盖。
    """
    if expected_version is None:
        conn.execute(_UPSERT, (session_id, state_json, permission, updated_at))
        return _version_of(conn, session_id)

    cur = conn.execute(
        _CONDITIONAL_UPDATE,
        (state_json, permission, updated_at, session_id, expected_version),
    )
    if cur.rowcount:
        return expected_version + 1
    # 行根本不存在是「新会话第一次落库」，不是冲突；已存在但版本不同才是冲突。
    cur = conn.execute(_INSERT_IF_ABSENT, (session_id, state_json, permission, updated_at))
    return 1 if cur.rowcount else None


def load_session_state(conn: sqlite3.Connection, session_id: str) -> tuple[str, str] | None:
    """读取会话快照，返回 (state_json, permission)；没有则 None。"""
    row = conn.execute(
        "SELECT state_json, permission FROM session_states WHERE session_id=?", (session_id,)
    ).fetchone()
    if row is None:
        return None
    return str(row["state_json"] or ""), str(row["permission"] or "")


def load_session_state_versioned(
    conn: sqlite3.Connection, session_id: str
) -> tuple[str, str, int] | None:
    """读取快照与版本号，返回 (state_json, permission, version)；没有则 None。

    与 `load_session_state` 分开而不是改签名：既有调用点只关心内容，
    版本是会话注册表的并发控制细节，不该扩散到所有读取方。
    """
    row = conn.execute(
        "SELECT state_json, permission, version FROM session_states WHERE session_id=?",
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    return str(row["state_json"] or ""), str(row["permission"] or ""), int(row["version"] or 0)


def delete_session_state(conn: sqlite3.Connection, session_id: str) -> bool:
    """删除会话快照，返回是否命中。"""
    cur = conn.execute("DELETE FROM session_states WHERE session_id=?", (session_id,))
    return cur.rowcount > 0
