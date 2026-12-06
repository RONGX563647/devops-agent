"""能力中心仓储（SPEC-0024）—— 四张表的唯一读写入口。

与其余仓储一致：只用 stdlib sqlite3，返回普通 dict，不 import 领域对象。
业务规则（探测、绑定优先级、权限交叉）在 `devops_agent.capability.service`。
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

# 可更新的列白名单：列名只来自这里，绝不拼接外部输入。
_UPDATABLE = (
    "name",
    "description",
    "transport",
    "placement",
    "spec_json",
    "enabled",
    "health",
    "last_error",
    "last_probe_at",
    "updated_at",
    "deleted_at",
)


def _capability_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "kind": str(row["kind"]),
        "name": str(row["name"]),
        "description": str(row["description"]),
        "transport": row["transport"],
        "placement": str(row["placement"]),
        "spec_json": str(row["spec_json"]),
        "enabled": bool(row["enabled"]),
        "health": str(row["health"]),
        "last_error": str(row["last_error"]),
        "last_probe_at": row["last_probe_at"],
        "deleted_at": row["deleted_at"],
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _tool_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "capability_id": str(row["capability_id"]),
        "tool_name": str(row["tool_name"]),
        "description": str(row["description"]),
        "input_schema": json.loads(row["input_schema"] or "{}"),
        "read_only": bool(row["read_only"]),
        "discovered_at": str(row["discovered_at"]),
    }


def list_capabilities(
    conn: sqlite3.Connection,
    *,
    kind: str | None = None,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """列出能力；默认只返回未删除的行。"""
    sql = "SELECT * FROM capabilities"
    clauses: list[str] = []
    params: list[Any] = []
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    if not include_deleted:
        clauses.append("deleted_at IS NULL")
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY created_at, id"
    return [_capability_row(row) for row in conn.execute(sql, params)]


def get_capability(conn: sqlite3.Connection, capability_id: str) -> dict[str, Any] | None:
    """按 id 取一条；已软删除的也返回，由服务层决定是否当不存在。"""
    row = conn.execute("SELECT * FROM capabilities WHERE id = ?", (capability_id,)).fetchone()
    return _capability_row(row) if row is not None else None


def find_capability_by_name(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    """按名称找未删除的能力（唯一索引保证至多一条）。"""
    row = conn.execute(
        "SELECT * FROM capabilities WHERE name = ? AND deleted_at IS NULL",
        (name,),
    ).fetchone()
    return _capability_row(row) if row is not None else None


def insert_capability(conn: sqlite3.Connection, capability: dict[str, Any]) -> None:
    """插入一条能力；字段名固定，调用方必须给全。"""
    conn.execute(
        """INSERT INTO capabilities
           (id, kind, name, description, transport, placement, spec_json,
            enabled, health, last_error, last_probe_at, deleted_at, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            capability["id"],
            capability["kind"],
            capability["name"],
            capability.get("description", ""),
            capability.get("transport"),
            capability["placement"],
            json.dumps(capability.get("spec", {}), ensure_ascii=False, sort_keys=True),
            1 if capability.get("enabled") else 0,
            capability.get("health", "unknown"),
            capability.get("last_error", ""),
            capability.get("last_probe_at"),
            capability.get("deleted_at"),
            capability["created_at"],
            capability["updated_at"],
        ),
    )


def update_capability(
    conn: sqlite3.Connection,
    capability_id: str,
    fields: dict[str, Any],
) -> None:
    """更新白名单内的列；未知键直接报错，避免静默丢改动。"""
    unknown = set(fields) - set(_UPDATABLE)
    if unknown:
        raise ValueError(f"不可更新的能力列: {', '.join(sorted(unknown))}")
    if not fields:
        return
    assignments = ", ".join(f"{name} = ?" for name in fields)
    values = [int(value) if isinstance(value, bool) else value for value in fields.values()]
    conn.execute(
        f"UPDATE capabilities SET {assignments} WHERE id = ?",
        (*values, capability_id),
    )


def soft_delete_capability(conn: sqlite3.Connection, capability_id: str, now: str) -> None:
    """软删除：保留审计与外键，名称索引随 deleted_at 释放。"""
    conn.execute(
        "UPDATE capabilities SET deleted_at = ?, updated_at = ? WHERE id = ?",
        (now, now, capability_id),
    )


def replace_mcp_tools(
    conn: sqlite3.Connection,
    capability_id: str,
    tools: list[dict[str, Any]],
    now: str,
) -> None:
    """用一次探测结果替换工具表（探测成功才调用）。"""
    conn.execute("DELETE FROM mcp_tools WHERE capability_id = ?", (capability_id,))
    for tool in tools:
        conn.execute(
            """INSERT INTO mcp_tools
               (capability_id, tool_name, description, input_schema, read_only, discovered_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                capability_id,
                tool["tool_name"],
                tool.get("description", ""),
                json.dumps(tool.get("input_schema", {}), ensure_ascii=False),
                1 if tool.get("read_only") else 0,
                now,
            ),
        )


def list_mcp_tools(conn: sqlite3.Connection, capability_id: str) -> list[dict[str, Any]]:
    """已发现工具（按名字排序，输出稳定便于测试与 diff）。"""
    rows = conn.execute(
        "SELECT * FROM mcp_tools WHERE capability_id = ? ORDER BY tool_name",
        (capability_id,),
    )
    return [_tool_row(row) for row in rows]


def upsert_binding(
    conn: sqlite3.Connection,
    capability_id: str,
    scope: str,
    scope_id: str,
    enabled: bool,
    now: str,
) -> None:
    """写入或覆盖一个范围的绑定。"""
    conn.execute(
        """INSERT INTO capability_bindings
           (scope, scope_id, capability_id, enabled, updated_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(scope, scope_id, capability_id)
           DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at""",
        (scope, scope_id, capability_id, 1 if enabled else 0, now),
    )


def delete_binding(
    conn: sqlite3.Connection,
    capability_id: str,
    scope: str,
    scope_id: str,
) -> None:
    """删除某个范围的覆盖（回到上一层绑定）。"""
    conn.execute(
        "DELETE FROM capability_bindings WHERE scope = ? AND scope_id = ? AND capability_id = ?",
        (scope, scope_id, capability_id),
    )


def get_binding(
    conn: sqlite3.Connection,
    capability_id: str,
    scope: str,
    scope_id: str,
) -> bool | None:
    """取指定范围的绑定值；没有该行时返回 None（调用方继续向上找）。"""
    row = conn.execute(
        """SELECT enabled FROM capability_bindings
           WHERE scope = ? AND scope_id = ? AND capability_id = ?""",
        (scope, scope_id, capability_id),
    ).fetchone()
    return bool(row["enabled"]) if row is not None else None


def list_bindings(conn: sqlite3.Connection, capability_id: str) -> list[dict[str, Any]]:
    """列出某能力的全部绑定。"""
    rows = conn.execute(
        "SELECT * FROM capability_bindings WHERE capability_id = ? ORDER BY scope, scope_id",
        (capability_id,),
    )
    return [
        {
            "scope": str(row["scope"]),
            "scope_id": str(row["scope_id"]),
            "enabled": bool(row["enabled"]),
            "updated_at": str(row["updated_at"]),
        }
        for row in rows
    ]


def count_bindings(
    conn: sqlite3.Connection, capability_id: str, *, active_only: bool = False
) -> int:
    """绑定数；`active_only` 只数 `enabled=1`（删除前检查「是否还在用」）。"""
    sql = "SELECT COUNT(*) AS n FROM capability_bindings WHERE capability_id = ?"
    if active_only:
        sql += " AND enabled = 1"
    row = conn.execute(sql, (capability_id,)).fetchone()
    return int(row["n"]) if row is not None else 0


def purge_bindings(conn: sqlite3.Connection, capability_id: str) -> None:
    """清掉全部绑定行；只用于删除已停用能力前的收尾。

    显式关闭（`enabled=0`）留下的行不改变暴露面，但会永久挡住删除——
    `set_binding(False)` 只 upsert 不删行，用户没有任何接口能把它清掉。
    """
    conn.execute("DELETE FROM capability_bindings WHERE capability_id = ?", (capability_id,))


def add_audit(
    conn: sqlite3.Connection,
    capability_id: str,
    action: str,
    detail: dict[str, Any],
    now: str,
    actor: str = "local",
) -> None:
    """写一条审计；detail 只允许非敏感信息（调用方负责脱敏）。"""
    conn.execute(
        """INSERT INTO capability_audit (capability_id, action, actor, detail_json, at)
           VALUES (?, ?, ?, ?, ?)""",
        (capability_id, action, actor, json.dumps(detail, ensure_ascii=False), now),
    )


def list_audit(
    conn: sqlite3.Connection,
    capability_id: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """最近审计（新到旧）。"""
    rows = conn.execute(
        "SELECT * FROM capability_audit WHERE capability_id = ? ORDER BY id DESC LIMIT ?",
        (capability_id, max(1, limit)),
    )
    return [
        {
            "id": int(row["id"]),
            "capability_id": str(row["capability_id"]),
            "action": str(row["action"]),
            "actor": str(row["actor"]),
            "detail": json.loads(row["detail_json"] or "{}"),
            "at": str(row["at"]),
        }
        for row in rows
    ]
