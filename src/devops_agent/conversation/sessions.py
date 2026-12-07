from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devops_agent.config import (
    DEFAULT_AGENT_KEY,
    GatewayPolicy,
    GatewayStreamPolicy,
    env_str,
    load_gateway,
)
from devops_agent.conversation.ports import (
    AgentRuntime,
    ModelTunable,
    ProfileSwitchable,
    SearchAware,
    Snapshotable,
)
from devops_agent.conversation.session_store import SessionStore
from devops_agent.model import settings as model_settings

logger = logging.getLogger(__name__)


RuntimeFactory = Callable[..., AgentRuntime]


def _now() -> datetime:
    return datetime.now(UTC)


def _effective_search(runtime: AgentRuntime, requested: bool | None) -> bool:
    if isinstance(runtime, SearchAware):
        return runtime.web_search
    return bool(requested)


@dataclass
class SessionEntry:
    session_id: str
    runtime: AgentRuntime
    profile: str

    web_search: bool
    last_used: float

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    model_overrides: dict[str, Any] = field(default_factory=dict)

    state_version: int = 0

    workspace_id: str = ""
    workspace_ref: Any | None = None

    execution_host: str = ""

    pending_model: bool = False

    agent_key: str = ""


def _agent_key_or_default(agent_key: str | None) -> str:
    return agent_key or DEFAULT_AGENT_KEY


class SessionRegistry:
    def __init__(
        self,
        factory: RuntimeFactory,
        *,
        db_path: Path | None = None,
        max_entries: int = 16,
    ) -> None:
        self._factory = factory
        self._store = SessionStore(db_path)
        self._max = max(1, max_entries)
        self._entries: OrderedDict[str, SessionEntry] = OrderedDict()

    def _evict(self) -> None:
        while len(self._entries) > self._max:
            victim = next(
                (key for key, entry in self._entries.items() if not entry.lock.locked()),
                None,
            )
            if victim is None:
                return
            self._entries.pop(victim, None)
            logger.debug("会话实例被回收: %s", victim)

    def _build(
        self,
        session_id: str,
        profile: Any,
        web_search: bool | None,
        workspace: Any | None = None,
        execution: Any | None = None,
        agent_key: str = "",
    ) -> SessionEntry:
        state_json, state_version = self._store.load_state(session_id)
        overrides = self._store.load_model_config(session_id)
        extra: dict[str, Any] = {}
        resolved_key = _agent_key_or_default(agent_key)

        if workspace is not None:
            extra["workspace"] = workspace
        if execution is not None:
            extra["execution"] = execution
        extra["agent_key"] = resolved_key
        runtime = self._factory(
            session_id, profile, state_json, web_search, model_config=overrides, **extra
        )
        entry = SessionEntry(
            session_id=session_id,
            runtime=runtime,
            profile=str(getattr(profile, "key", "")),
            web_search=_effective_search(runtime, web_search),
            last_used=_now().timestamp(),
            model_overrides=overrides,
            state_version=state_version,
            workspace_id=str(getattr(workspace, "id", "") or "") if workspace is not None else "",
            workspace_ref=workspace,
            execution_host=str(getattr(execution, "host_workdir", "") or ""),
            agent_key=resolved_key,
        )
        return entry

    def acquire(
        self,
        session_id: str,
        profile: Any,
        web_search: bool | None = None,
        *,
        workspace: Any | None = None,
        execution: Any | None = None,
        agent_key: str = "",
    ) -> SessionEntry:
        entry = self._entries.get(session_id)
        key = str(getattr(profile, "key", ""))
        requested_id = str(getattr(workspace, "id", "") or "") if workspace is not None else None
        host = str(getattr(execution, "host_workdir", "") or "")
        resolved_key = _agent_key_or_default(agent_key)
        if entry is not None and self._reusable(
            entry, key, web_search, requested_id, host, resolved_key
        ):
            entry.last_used = _now().timestamp()
            self._entries.move_to_end(session_id)
            return entry
        target = workspace if workspace is not None else self._existing_ref(entry)
        if entry is not None:
            self.save(session_id)
            self._entries.pop(session_id, None)
        fresh = self._build(session_id, profile, web_search, target, execution, resolved_key)
        self._entries[session_id] = fresh
        self._evict()
        return fresh

    @staticmethod
    def _reusable(
        entry: SessionEntry,
        key: str,
        web_search: bool | None,
        requested_id: str | None,
        execution_host: str = "",
        agent_key: str = "",
    ) -> bool:
        if entry.profile != key:
            return False
        if entry.agent_key != agent_key:
            return False
        if requested_id is not None and entry.workspace_id != requested_id:
            return False
        if execution_host and entry.execution_host != execution_host:
            return False
        return web_search is None or entry.web_search == web_search

    @staticmethod
    def _existing_ref(entry: SessionEntry | None) -> Any | None:
        return entry.workspace_ref if entry is not None else None

    def peek(self, session_id: str) -> SessionEntry | None:
        entry = self._entries.get(session_id)
        if entry is not None:
            entry.last_used = _now().timestamp()
            self._entries.move_to_end(session_id)
        return entry

    def switch(
        self,
        session_id: str,
        profile: Any,
        web_search: bool | None = None,
        *,
        workspace: Any | None = None,
        execution: Any | None = None,
        agent_key: str = "",
    ) -> tuple[SessionEntry, bool]:
        entry = self.peek(session_id)
        if entry is None:
            return self._rebuild(session_id, profile, web_search, workspace, execution, agent_key)
        target = workspace if workspace is not None else entry.workspace_ref
        if not isinstance(entry.runtime, ProfileSwitchable):
            return self._rebuild(
                session_id, profile, web_search, target, execution, agent_key or entry.agent_key
            )
        requested_key = _agent_key_or_default(agent_key) if agent_key else entry.agent_key
        if entry.agent_key != requested_key:
            return self._rebuild(session_id, profile, web_search, target, execution, requested_key)
        entry.runtime.apply_profile(profile, web_search=web_search)
        entry.profile = str(getattr(profile, "key", ""))
        if web_search is not None:
            entry.web_search = web_search

        self.save(session_id)
        self._evict()
        return entry, True

    def _rebuild(
        self,
        session_id: str,
        profile: Any,
        web_search: bool | None,
        workspace: Any | None,
        execution: Any | None,
        agent_key: str,
    ) -> tuple[SessionEntry, bool]:
        self._entries.pop(session_id, None)
        entry = self.acquire(
            session_id,
            profile,
            web_search,
            workspace=workspace,
            execution=execution,
            agent_key=agent_key,
        )
        return entry, False

    def _apply_entry(self, entry: SessionEntry) -> bool:
        if not isinstance(entry.runtime, ModelTunable):
            return False
        entry.runtime.apply_model_params(
            model_settings.effective_params(session=entry.model_overrides)
        )
        return True

    def apply_model_params(self, session_id: str, overrides: dict[str, Any]) -> bool:
        entry = self.peek(session_id)
        if entry is None:
            return False
        entry.model_overrides = dict(overrides)
        return self._apply_entry(entry)

    def broadcast_model_defaults(self) -> dict[str, int]:
        counts = {"applied": 0, "deferred": 0}
        for entry in self._entries.values():
            if entry.lock.locked():
                entry.pending_model = True
                counts["deferred"] += 1
            elif self._apply_entry(entry):
                counts["applied"] += 1
            else:
                counts["deferred"] += 1
        return counts

    def flush_pending(self, session_id: str) -> bool:
        entry = self._entries.get(session_id)
        if entry is None or not entry.pending_model or entry.lock.locked():
            return False

        if not self._apply_entry(entry):
            logger.warning("会话 %s 的挂起参数应用失败，下轮再试", session_id)
            return False
        entry.pending_model = False
        return True

    def save(self, session_id: str) -> None:
        entry = self._entries.get(session_id)
        if entry is None:
            return
        if not isinstance(entry.runtime, Snapshotable):
            return
        try:
            payload = entry.runtime.snapshot()
        except Exception:  # noqa: BLE001 - 序列化失败不该让请求失败
            logger.warning("序列化会话状态失败: %s", session_id, exc_info=True)
            return
        try:
            new_version = self._store.save_state(
                session_id,
                state_json=payload,
                permission=entry.profile,
                updated_at=_now().isoformat(),
                expected_version=entry.state_version,
            )
        except Exception:  # noqa: BLE001
            logger.warning("写入会话快照失败: %s", session_id, exc_info=True)
            return
        if new_version is None:
            logger.warning(
                "会话快照版本冲突，放弃本次写入（session=%s, version=%s）",
                session_id,
                entry.state_version,
            )
            return
        entry.state_version = new_version

    def drop(self, session_id: str) -> None:
        self._entries.pop(session_id, None)

    @property
    def sessions(self) -> list[str]:
        return list(self._entries)


ENV_API_KEY = "DEVOPS_AGENT_API_KEY"
ENV_MODEL = "DEVOPS_AGENT_MODEL"
ENV_DOMAIN = "DEVOPS_AGENT_DOMAIN"
DEFAULT_DOMAIN = "debug"


@dataclass(frozen=True, slots=True)
class Settings:
    policy: GatewayPolicy = field(default_factory=GatewayPolicy)

    @classmethod
    def load(cls) -> Settings:
        return cls(policy=load_gateway())

    @property
    def stream(self) -> GatewayStreamPolicy:
        return self.policy.stream

    def domain(self) -> str:
        return env_str(ENV_DOMAIN) or DEFAULT_DOMAIN

    def model(self) -> str:
        return env_str(ENV_MODEL, "")

    def has_credentials(self) -> bool:
        if env_str(ENV_API_KEY):
            return True
        return any(bool(item.api_key) for item in getattr(self.policy, "providers", ()))
