from __future__ import annotations

import json
import sqlite3
from typing import Any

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
    row = conn.execute("SELECT * FROM capabilities WHERE id = ?", (capability_id,)).fetchone()
    return _capability_row(row) if row is not None else None


def find_capability_by_name(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM capabilities WHERE name = ? AND deleted_at IS NULL",
        (name,),
    ).fetchone()
    return _capability_row(row) if row is not None else None


def insert_capability(conn: sqlite3.Connection, capability: dict[str, Any]) -> None:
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
    row = conn.execute(
        """SELECT enabled FROM capability_bindings
           WHERE scope = ? AND scope_id = ? AND capability_id = ?""",
        (scope, scope_id, capability_id),
    ).fetchone()
    return bool(row["enabled"]) if row is not None else None


def list_bindings(conn: sqlite3.Connection, capability_id: str) -> list[dict[str, Any]]:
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
    sql = "SELECT COUNT(*) AS n FROM capability_bindings WHERE capability_id = ?"
    if active_only:
        sql += " AND enabled = 1"
    row = conn.execute(sql, (capability_id,)).fetchone()
    return int(row["n"]) if row is not None else 0


def purge_bindings(conn: sqlite3.Connection, capability_id: str) -> None:
    conn.execute("DELETE FROM capability_bindings WHERE capability_id = ?", (capability_id,))


def add_audit(
    conn: sqlite3.Connection,
    capability_id: str,
    action: str,
    detail: dict[str, Any],
    now: str,
    actor: str = "local",
) -> None:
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
