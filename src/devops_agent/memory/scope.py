from __future__ import annotations

from typing import Any


def effective_scope(policy: Any, workspace_id: str | None) -> str:
    if workspace_id:
        return "workspace"
    return str(policy.long_term.scope)


def resolve_scope_id(
    policy: Any,
    session_id: str,
    workspace_id: str | None = None,
    *,
    scope: str | None = None,
) -> str:
    effective = "workspace" if workspace_id else str(scope or policy.long_term.scope)
    if effective == "workspace":
        return f"workspace:{workspace_id}"
    if effective == "user" and policy.user_id:
        return str(policy.user_id)
    return f"session:{session_id}"


__all__ = ["effective_scope", "resolve_scope_id"]
