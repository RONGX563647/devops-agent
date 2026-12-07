from __future__ import annotations

from pydantic import BaseModel, Field


class RunRequest(BaseModel):
    session_id: str
    user_input: str

    attachments: list[str] = Field(default_factory=list)

    permission: str | None = None

    web_search: bool | None = None

    workspace_id: str | None = None

    agent_id: str | None = None

    workflow_run_id: str | None = None


class ConfirmItem(BaseModel):
    tool_call_id: str
    confirmed: bool

    scope: str = "once"


class ConfirmRequest(BaseModel):
    session_id: str
    results: list[ConfirmItem] = Field(default_factory=list)

    permission: str | None = None


class SessionPermissionRequest(BaseModel):
    session_id: str
    permission: str
    web_search: bool | None = None
