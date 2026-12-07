from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from devops_agent.conversation.ports import EchoRuntime
from devops_agent.conversation.sessions import SessionRegistry
from devops_agent.permission.model import PROFILES
from devops_agent.storage import repository as repo


class FakeRuntime:
    def __init__(self, state: str = "") -> None:
        self.state = state
        self.profiles: list[str] = []

    def apply_profile(self, profile: Any, *, web_search: bool | None = None) -> None:
        self.profiles.append(profile.key)

    async def run(self, session_id: str, user_input: str) -> str:
        return user_input

    def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:
        async def gen() -> AsyncIterator[dict[str, Any]]:
            self.state += user_input
            yield {"type": "TEXT_BLOCK_DELTA", "delta": user_input}

        return gen()

    def snapshot(self) -> str:
        return json.dumps({"state": self.state})


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "sessions.db"
    monkeypatch.setenv("DEVOPS_AGENT_DB_PATH", str(path))
    return path


def _registry(calls: list[tuple[str, str, str | None]], **kwargs: Any) -> SessionRegistry:
    def factory(
        session_id: str,
        profile: Any,
        state_json: str | None,
        web_search: bool = False,
        model_config: dict[str, Any] | None = None,
        agent_key: str = "",
    ) -> FakeRuntime:
        calls.append((session_id, profile.key, state_json))
        saved = json.loads(state_json)["state"] if state_json else ""
        return FakeRuntime(saved)

    return SessionRegistry(factory, **kwargs)


def test_same_session_reuses_instance_but_sessions_do_not_share(db: Path) -> None:
    calls: list[tuple[str, str, str | None]] = []
    registry = _registry(calls)

    first = registry.acquire("s1", PROFILES["workspace"])
    again = registry.acquire("s1", PROFILES["workspace"])
    other = registry.acquire("s2", PROFILES["workspace"])

    assert first is again
    assert first.runtime is not other.runtime
    assert len(calls) == 2


def test_switching_profile_rebuilds_and_persists_state(db: Path) -> None:
    calls: list[tuple[str, str, str | None]] = []
    registry = _registry(calls)
    entry = registry.acquire("s1", PROFILES["workspace"])
    entry.runtime.state = "前半段"

    switched = registry.acquire("s1", PROFILES["unrestricted"])

    assert switched is not entry
    assert switched.profile == "unrestricted"

    assert calls[-1][1] == "unrestricted"
    assert json.loads(str(calls[-1][2]))["state"] == "前半段"


def test_switching_web_search_rebuilds_but_confirm_reuses(db: Path) -> None:
    seen: list[bool] = []

    def factory(
        session_id: str,
        profile: Any,
        state_json: str | None,
        web_search: bool = False,
        model_config: dict[str, Any] | None = None,
        agent_key: str = "",
    ) -> FakeRuntime:
        seen.append(web_search)
        return FakeRuntime("")

    registry = SessionRegistry(factory, db_path=db)
    off = registry.acquire("s1", PROFILES["workspace"], False)
    assert registry.acquire("s1", PROFILES["workspace"], False) is off

    on = registry.acquire("s1", PROFILES["workspace"], True)
    assert on is not off
    assert seen == [False, True]

    assert registry.acquire("s1", PROFILES["workspace"]) is on


def test_omitted_web_search_follows_deployment_default(db: Path) -> None:
    built: list[bool | None] = []

    class EnvDefaultRuntime(FakeRuntime):
        def __init__(self, requested: bool | None) -> None:
            super().__init__("")
            self.web_search = True if requested is None else requested

    def factory(
        session_id: str,
        profile: Any,
        state_json: str | None,
        web_search: bool | None = None,
        model_config: dict[str, Any] | None = None,
        agent_key: str = "",
    ) -> FakeRuntime:
        built.append(web_search)
        return EnvDefaultRuntime(web_search)

    registry = SessionRegistry(factory, db_path=db)
    entry = registry.acquire("s1", PROFILES["workspace"])

    assert built == [None]
    assert entry.web_search is True

    assert registry.acquire("s1", PROFILES["workspace"]) is entry

    assert registry.acquire("s1", PROFILES["workspace"], False) is not entry


def test_acquire_restores_snapshot_from_db(db: Path) -> None:
    with repo.connect(db) as conn:
        repo.init_db(conn)
        repo.save_session_state(
            conn,
            "s1",
            state_json='{"state": "上次的对话"}',
            permission="workspace",
            updated_at="now",
        )
    calls: list[tuple[str, str, str | None]] = []
    _registry(calls).acquire("s1", PROFILES["workspace"])

    assert calls[0][2] == '{"state": "上次的对话"}'


def test_switch_hot_replaces_without_rebuilding(db: Path) -> None:
    calls: list[tuple[str, str, str | None]] = []
    registry = _registry(calls)
    entry = registry.acquire("s1", PROFILES["readonly"])

    switched, applied = registry.switch("s1", PROFILES["execute"])

    assert applied is True
    assert switched is entry
    assert registry.peek("s1") is entry
    assert len(calls) == 1
    assert entry.profile == "execute"
    assert entry.runtime.profiles == ["execute"]

    with repo.connect(db) as conn:
        saved = repo.load_session_state(conn, "s1")
    assert saved is not None and saved[1] == "execute"


def test_switch_without_live_entry_falls_back_to_build(db: Path) -> None:
    calls: list[tuple[str, str, str | None]] = []
    registry = _registry(calls)
    entry, applied = registry.switch("s1", PROFILES["unrestricted"])

    assert applied is False
    assert entry.profile == "unrestricted"
    assert calls[0][1] == "unrestricted"


def test_save_writes_snapshot_with_permission(db: Path) -> None:
    registry = _registry([])
    entry = registry.acquire("s1", PROFILES["execute"])
    entry.runtime.state = "落库"
    registry.save("s1")

    with repo.connect(db) as conn:
        saved = repo.load_session_state(conn, "s1")
    assert saved is not None
    assert json.loads(saved[0])["state"] == "落库"
    assert saved[1] == "execute"


def test_save_advances_state_version(db: Path) -> None:
    registry = _registry([])
    entry = registry.acquire("s1", PROFILES["workspace"])
    entry.runtime.state = "v1"
    registry.save("s1")
    assert entry.state_version == 1
    entry.runtime.state = "v2"
    registry.save("s1")
    assert entry.state_version == 2


def test_save_refuses_stale_snapshot(db: Path) -> None:
    registry = _registry([])
    entry = registry.acquire("s1", PROFILES["workspace"])
    with repo.connect(db) as conn:
        repo.init_db(conn)
        repo.save_session_state(
            conn,
            "s1",
            state_json='{"state": "另一个进程"}',
            permission="workspace",
            updated_at="now",
            expected_version=0,
        )
    entry.runtime.state = "本地"

    registry.save("s1")

    assert entry.state_version == 0
    with repo.connect(db) as conn:
        saved = repo.load_session_state(conn, "s1")
    assert saved is not None
    assert json.loads(saved[0])["state"] == "另一个进程"


def test_save_skips_runtime_without_snapshot(db: Path) -> None:
    registry = SessionRegistry(lambda *_args, **_kw: EchoRuntime(), db_path=db)
    registry.acquire("s1", PROFILES["workspace"])
    registry.save("s1")
    with repo.connect(db) as conn:
        assert repo.load_session_state(conn, "s1") is None


def test_lru_evicts_idle_session(db: Path) -> None:
    registry = _registry([], max_entries=2)
    registry.acquire("s1", PROFILES["workspace"])
    registry.acquire("s2", PROFILES["workspace"])
    registry.acquire("s3", PROFILES["workspace"])
    assert "s1" not in registry.sessions
    assert len(registry.sessions) == 2


def test_lru_never_evicts_running_session(db: Path) -> None:
    registry = _registry([], max_entries=1)
    busy = registry.acquire("s1", PROFILES["workspace"])

    async def hold() -> None:
        async with busy.lock:
            registry.acquire("s2", PROFILES["workspace"])
            registry.acquire("s3", PROFILES["workspace"])
            assert "s1" in registry.sessions

    asyncio.run(hold())


def test_flush_pending_retries_after_apply_failure(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = _registry([])
    entry = registry.acquire("s1", PROFILES["workspace"])
    entry.pending_model = True

    monkeypatch.setattr(registry, "_apply_entry", lambda _entry: False)
    assert registry.flush_pending("s1") is False
    assert entry.pending_model is True

    monkeypatch.setattr(registry, "_apply_entry", lambda _entry: True)
    assert registry.flush_pending("s1") is True
    assert entry.pending_model is False
