from __future__ import annotations

import logging
from dataclasses import dataclass

from devops_agent.contract import ErrorCode, RunStatus, http_error
from devops_agent.conversation.application.ports import RuntimePort
from devops_agent.conversation.sessions import SessionEntry, SessionRegistry, Settings
from devops_agent.permission import PermissionProfile
from devops_agent.ports import RunTracker, RunTrackerFactory

logger = logging.getLogger(__name__)


DISCONNECT_ERROR = "ClientDisconnected: 客户端断开，本轮中止"


@dataclass
class SessionLease:
    entry: SessionEntry
    recorder: RunTracker
    registry: SessionRegistry
    session_id: str

    def close(self) -> None:

        try:
            self.recorder.finish(status=RunStatus.FAILED.value, error=DISCONNECT_ERROR)
        except Exception:  # noqa: BLE001 - 收尾失败也必须放锁，否则会话永久 busy
            logger.warning("断连兜底收尾失败: %s", self.session_id, exc_info=True)

        self.registry.save(self.session_id)

        self.entry.lock.release()

        self.registry.flush_pending(self.session_id)


def claim_entry(
    registry: SessionRegistry,
    profile: PermissionProfile,
    session_id: str,
    web_search: bool | None = None,
    workspace: object | None = None,
    execution: object | None = None,
    agent_key: str = "",
) -> SessionEntry:
    entry = registry.acquire(
        session_id,
        profile,
        web_search,
        workspace=workspace,
        execution=execution,
        agent_key=agent_key,
    )
    if entry.lock.locked():
        raise http_error(ErrorCode.SESSION_BUSY)
    return entry


async def hold(
    registry: SessionRegistry,
    entry: SessionEntry,
    *,
    factory: RunTrackerFactory,
    profile_key: str,
    settings: Settings,
    request_id: str = "",
    attach_run_id: int | None = None,
) -> SessionLease:
    recorder = _build_recorder(
        entry, factory=factory, profile_key=profile_key, settings=settings, request_id=request_id
    )
    if attach_run_id is not None:
        recorder.attach(attach_run_id, entry.session_id)
    await entry.lock.acquire()
    return SessionLease(
        entry=entry,
        recorder=recorder,
        registry=registry,
        session_id=entry.session_id,
    )


async def open_lease(
    registry: SessionRegistry,
    profile: PermissionProfile,
    session_id: str,
    *,
    factory: RunTrackerFactory,
    web_search: bool | None,
    settings: Settings,
    request_id: str = "",
    workspace: object | None = None,
    execution: object | None = None,
    agent_key: str = "",
) -> SessionLease:
    entry = claim_entry(registry, profile, session_id, web_search, workspace, execution, agent_key)
    return await hold(
        registry,
        entry,
        factory=factory,
        profile_key=profile.key,
        settings=settings,
        request_id=request_id,
    )


def _build_recorder(
    entry: SessionEntry,
    *,
    factory: RunTrackerFactory,
    profile_key: str,
    settings: Settings,
    request_id: str = "",
) -> RunTracker:
    port = RuntimePort(entry.runtime)
    recorder = factory(
        domain=settings.domain(),
        model=settings.model(),
        request_id=request_id,
        permission=profile_key,
        model_params=port.params_record(),
        workspace_id=entry.workspace_id,
    )

    recorder.note_web_access(net=port.web_search())
    return recorder
