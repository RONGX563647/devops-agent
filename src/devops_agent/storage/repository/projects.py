from __future__ import annotations

import sqlite3
from typing import Any

from .workflow import _workflow_row


def insert_project(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_projects
           (id, name, repo, branch, owner, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["name"],
            record["repo"],
            record["branch"],
            record["owner"],
            record["created_at"],
            record["updated_at"],
        ),
    )
    return get_project(conn, str(record["id"])) or {}


def get_project(conn: sqlite3.Connection, project_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workflow_projects WHERE id = ?", (project_id,)).fetchone()
    return _workflow_row(row) if row is not None else None


def find_project_by_name(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workflow_projects WHERE name = ?", (name,)).fetchone()
    return _workflow_row(row) if row is not None else None


def list_projects(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM workflow_projects ORDER BY created_at DESC").fetchall()
    return [_workflow_row(row) for row in rows]


def insert_service(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_services
           (id, project_id, name, image, ports, depends_on, health_path,
            env_json, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["project_id"],
            record["name"],
            record["image"],
            record["ports"],
            record["depends_on"],
            record["health_path"],
            record["env_json"],
            record["created_at"],
            record["updated_at"],
        ),
    )
    return get_service(conn, str(record["id"])) or {}


def get_service(conn: sqlite3.Connection, service_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM workflow_services WHERE id = ?", (service_id,)).fetchone()
    return _workflow_row(row) if row is not None else None


def find_service_by_name(
    conn: sqlite3.Connection, project_id: str, name: str
) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM workflow_services WHERE project_id = ? AND name = ?",
        (project_id, name),
    ).fetchone()
    return _workflow_row(row) if row is not None else None


def list_services(conn: sqlite3.Connection, project_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM workflow_services WHERE project_id = ? ORDER BY name ASC",
        (project_id,),
    ).fetchall()
    return [_workflow_row(row) for row in rows]


def delete_service(conn: sqlite3.Connection, service_id: str) -> bool:
    cursor = conn.execute("DELETE FROM workflow_services WHERE id = ?", (service_id,))
    return cursor.rowcount > 0
