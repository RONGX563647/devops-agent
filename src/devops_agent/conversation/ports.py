from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from devops_agent.model import ModelParams
    from devops_agent.permission import ConfirmDecision, PermissionProfile


class AgentRuntime(Protocol):
    def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]: ...


@runtime_checkable
class Resumable(Protocol):
    def resume(self, decisions: Sequence[ConfirmDecision]) -> AsyncIterator[dict[str, Any]]: ...


@runtime_checkable
class PendingCalls(Protocol):
    def pending_calls(self) -> list[dict[str, Any]]: ...


@runtime_checkable
class Snapshotable(Protocol):
    def snapshot(self) -> str: ...


@runtime_checkable
class ModelTunable(Protocol):
    def apply_model_params(self, params: ModelParams) -> None: ...


@runtime_checkable
class ParamsRecordable(Protocol):
    def model_params_record(self) -> dict[str, Any]: ...


@runtime_checkable
class ProfileSwitchable(Protocol):
    def apply_profile(
        self, profile: PermissionProfile, *, web_search: bool | None = None
    ) -> None: ...


@runtime_checkable
class SearchAware(Protocol):
    @property
    def web_search(self) -> bool: ...


class EchoRuntime:
    async def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "REPLY_START", "session_id": session_id}
        yield {"type": "TEXT_BLOCK_DELTA", "delta": f"[{session_id}] {user_input}"}
        yield {"type": "REPLY_END", "finished_reason": "completed"}


__all__ = [
    "AgentRuntime",
    "EchoRuntime",
    "ModelTunable",
    "ParamsRecordable",
    "PendingCalls",
    "ProfileSwitchable",
    "Resumable",
    "SearchAware",
    "Snapshotable",
]
