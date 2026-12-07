from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from devops_agent.contract import PendingPayload
from devops_agent.ports.capability_runner import CapabilityRunner as CapabilityRunner
from devops_agent.ports.capability_runner import DiscoveredTool as DiscoveredTool
from devops_agent.ports.capability_runner import MaterializeResult as MaterializeResult
from devops_agent.ports.capability_runner import McpServerSpec as McpServerSpec
from devops_agent.ports.capability_runner import ProbeResult as ProbeResult
from devops_agent.ports.capability_runner import SkillFiles as SkillFiles
from devops_agent.ports.container import AppStatus as AppStatus
from devops_agent.ports.container import CapabilityHealth as CapabilityHealth
from devops_agent.ports.container import Container as Container
from devops_agent.ports.container import QualitySamples as QualitySamples
from devops_agent.ports.container import Readiness as Readiness
from devops_agent.ports.container import SandboxRecovery as SandboxRecovery
from devops_agent.ports.container import ServiceMissing as ServiceMissing
from devops_agent.ports.container import container_of as container_of


class RunTracker(Protocol):
    @property
    def run_id(self) -> int | None: ...

    @property
    def final_text(self) -> str: ...

    @property
    def token_usage(self) -> tuple[int, int]: ...

    @property
    def cache_usage(self) -> tuple[int, int]: ...

    def start(self, session_id: str, user_input: str) -> int: ...

    def attach(self, run_id: int, session_id: str) -> int: ...

    def consume(self, event: dict[str, object]) -> None: ...

    def finish(self, status: str | None = None, error: str | None = None) -> int: ...

    def park(self, pending_json: str, expires_at: str) -> bool: ...

    def note_web_access(self, **fields: object) -> None: ...


class RunTrackerFactory(Protocol):
    def __call__(
        self,
        db_path: Path | None = None,
        *,
        domain: str = ...,
        model: str = ...,
        request_id: str = ...,
        permission: str = ...,
        model_params: Mapping[str, object] | None = ...,
        workspace_id: str = ...,
    ) -> RunTracker: ...


@dataclass(frozen=True, slots=True)
class PendingRun:
    run_id: int
    session_id: str
    parked: bool
    expires_at: str
    permission: str
    payload: PendingPayload

    def owned_by(self, session_id: str) -> bool:
        return self.session_id == session_id

    def is_expired(self, now: str) -> bool:
        return bool(self.expires_at) and self.expires_at <= now

    @property
    def tool_calls(self) -> list[dict[str, object]]:
        return self.payload.tool_calls


class PendingRunStore(Protocol):
    def load(self, run_id: int) -> PendingRun | None: ...

    def resolve(self, run_id: int, *, now: str) -> bool: ...

    def bump_asks(self, run_id: int | None) -> int | None: ...


class EventBus(Protocol):
    def publish(self, event: object) -> None: ...


class Clock(Protocol):
    def now_iso(self) -> str: ...


class IdGenerator(Protocol):
    def new_id(self) -> str: ...


__all__ = [
    "AppStatus",
    "CapabilityHealth",
    "CapabilityRunner",
    "Clock",
    "Container",
    "DiscoveredTool",
    "EventBus",
    "MaterializeResult",
    "McpServerSpec",
    "ProbeResult",
    "QualitySamples",
    "Readiness",
    "SandboxRecovery",
    "ServiceMissing",
    "SkillFiles",
    "IdGenerator",
    "PendingRun",
    "PendingRunStore",
    "RunTracker",
    "RunTrackerFactory",
    "container_of",
]
