from __future__ import annotations

import sqlite3
from typing import Any


def _workflow_row(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


_PROJECT_FIELDS = ("name", "repo", "branch", "owner", "workspace_id", "updated_at")


_SERVICE_FIELDS = (
    "project_id",
    "name",
    "image",
    "ports",
    "depends_on",
    "health_path",
    "resources",
    "env_json",
    "updated_at",
)


_DEPLOYMENT_FIELDS = (
    "status",
    "version",
    "commit_sha",
    "image",
    "digest",
    "message",
    "operator",
    "rollback_point",
    "rollback_of",
    "config_hash",
    "verify_json",
    "error",
    "run_id",
    "approval_id",
    "started_at",
    "ended_at",
)


def insert_project(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_projects
           (id, name, repo, branch, owner, workspace_id, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["name"],
            record["repo"],
            record["branch"],
            record["owner"],
            record["workspace_id"],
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
    return [
        _workflow_row(row)
        for row in conn.execute("SELECT * FROM workflow_projects ORDER BY created_at, id")
    ]


def update_project(conn: sqlite3.Connection, project_id: str, **fields: Any) -> bool:
    assignments, params = _assignments(fields, _PROJECT_FIELDS)
    if not assignments:
        return get_project(conn, project_id) is not None
    params.append(project_id)
    cursor = conn.execute(
        f"UPDATE workflow_projects SET {', '.join(assignments)} WHERE id = ?", params
    )
    return cursor.rowcount > 0


def insert_service(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_services
           (id, project_id, name, image, ports, depends_on, health_path, resources,
            env_json, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["project_id"],
            record["name"],
            record["image"],
            record["ports"],
            record["depends_on"],
            record["health_path"],
            record["resources"],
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
    return [
        _workflow_row(row)
        for row in conn.execute(
            "SELECT * FROM workflow_services WHERE project_id = ? ORDER BY created_at, name",
            (project_id,),
        )
    ]


def delete_service(conn: sqlite3.Connection, service_id: str) -> bool:
    cursor = conn.execute("DELETE FROM workflow_services WHERE id = ?", (service_id,))
    return cursor.rowcount > 0


def insert_deployment(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """INSERT INTO workflow_deployments
           (id, project_id, env, status, "trigger", version, commit_sha, image, digest,
            message, "operator", rollback_point, rollback_of, config_hash, verify_json,
            error, run_id, approval_id, created_at, started_at, ended_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record["id"],
            record["project_id"],
            record["env"],
            record["status"],
            record["trigger"],
            record["version"],
            record["commit_sha"],
            record["image"],
            record["digest"],
            record["message"],
            record["operator"],
            record["rollback_point"],
            record["rollback_of"],
            record["config_hash"],
            record["verify_json"],
            record["error"],
            record["run_id"],
            record["approval_id"],
            record["created_at"],
            record["started_at"],
            record["ended_at"],
        ),
    )
    return get_deployment(conn, str(record["id"])) or {}


def get_deployment(conn: sqlite3.Connection, deployment_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM workflow_deployments WHERE id = ?", (deployment_id,)
    ).fetchone()
    return _workflow_row(row) if row is not None else None


def list_deployments(
    conn: sqlite3.Connection,
    *,
    project_id: str | None = None,
    env: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if project_id:
        clauses.append("project_id = ?")
        params.append(project_id)
    if env:
        clauses.append("env = ?")
        params.append(env)
    if status:
        clauses.append("status = ?")
        params.append(status)
    sql = "SELECT * FROM workflow_deployments"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY created_at DESC, id"
    return [_workflow_row(row) for row in conn.execute(sql, params)]


def update_deployment(conn: sqlite3.Connection, deployment_id: str, **fields: Any) -> bool:
    assignments, params = _assignments(fields, _DEPLOYMENT_FIELDS)
    if not assignments:
        return get_deployment(conn, deployment_id) is not None
    params.append(deployment_id)
    cursor = conn.execute(
        f"UPDATE workflow_deployments SET {', '.join(assignments)} WHERE id = ?", params
    )
    return cursor.rowcount > 0


def latest_succeeded_deployment(
    conn: sqlite3.Connection, project_id: str, env: str, *, exclude_id: str = ""
) -> dict[str, Any] | None:
    row = conn.execute(
        """SELECT * FROM workflow_deployments
           WHERE project_id = ? AND env = ? AND status = 'succeeded' AND id <> ?
           ORDER BY created_at DESC, id DESC
           LIMIT 1""",
        (project_id, env, exclude_id),
    ).fetchone()
    return _workflow_row(row) if row is not None else None


def _assignments(fields: dict[str, Any], allowed: tuple[str, ...]) -> tuple[list[str], list[Any]]:
    assignments: list[str] = []
    params: list[Any] = []
    for name in allowed:
        if name not in fields:
            continue
        assignments.append(f'"{name}" = ?')
        params.append(fields[name])
    return assignments, params
