from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from agentscope.agent import Agent
from agentscope.pipeline import GoalPipeline, TeamPipeline

from devops_agent.config import DEFAULT_AGENT_KEY
from devops_agent.conversation.application.lease import claim_entry
from devops_agent.conversation.http.payloads import RunRequest
from devops_agent.conversation.runtime.assembly import build_agent, build_agentscope_runtime
from devops_agent.conversation.runtime.confirm_bridge import ConfirmBridge
from devops_agent.conversation.runtime.supervisor import (
    PipelineSpec,
    as_member,
    build_pipeline,
)
from devops_agent.conversation.sessions import SessionRegistry
from devops_agent.permission.model import PROFILES


def _agent(name: str) -> Agent:
    return build_agent(name=name, system_prompt="sys", model=SimpleNamespace())


def test_build_pipeline_single_returns_agent() -> None:
    agent = _agent("devops")
    assert build_pipeline(PipelineSpec(kind="single", leader=agent)) is agent


def test_build_pipeline_team_builds_team() -> None:
    leader = _agent("lead")
    spec = PipelineSpec(
        kind="team",
        leader=leader,
        members=(as_member(_agent("dev"), "开发"), as_member(_agent("review"), "评审")),
    )
    assert isinstance(build_pipeline(spec), TeamPipeline)


def test_build_pipeline_goal_builds_goal() -> None:
    spec = PipelineSpec(kind="goal", executor=_agent("dev"), verifier=_agent("review"))
    assert isinstance(build_pipeline(spec), GoalPipeline)


def test_build_pipeline_missing_participant_raises() -> None:
    with pytest.raises(ValueError):
        build_pipeline(PipelineSpec(kind="team"))
    with pytest.raises(ValueError):
        build_pipeline(PipelineSpec(kind="goal"))
    with pytest.raises(ValueError):
        build_pipeline(PipelineSpec(kind="single"))


def test_run_request_defaults_agent_id() -> None:
    assert RunRequest(session_id="s", user_input="hi").agent_id is None
    assert RunRequest(session_id="s", user_input="hi", agent_id="test").agent_id == "test"


def test_run_request_workflow_run_id_defaults_to_none() -> None:
    assert RunRequest(session_id="s", user_input="hi").workflow_run_id is None
    assert RunRequest(session_id="s", user_input="hi", workflow_run_id="w1").workflow_run_id == "w1"


class _FakeRuntime:
    def __init__(self, agent_key: str) -> None:
        self.agent_key = agent_key


def _registry(tmp_path: Path, built: list[str]) -> SessionRegistry:
    def factory(
        session_id: str,
        profile: Any,
        state_json: str | None,
        web_search: bool | None = None,
        model_config: dict[str, Any] | None = None,
        agent_key: str = "",
    ) -> _FakeRuntime:
        built.append(agent_key)
        return _FakeRuntime(agent_key)

    return SessionRegistry(factory, db_path=tmp_path / "obs.db", max_entries=4)


def test_registry_reuses_session_for_same_agent(tmp_path: Path) -> None:
    built: list[str] = []
    registry = _registry(tmp_path, built)
    first = registry.acquire("s1", PROFILES["workspace"], agent_key="test")
    again = registry.acquire("s1", PROFILES["workspace"], agent_key="test")
    assert first is again
    assert built == ["test"]


def test_registry_rebuilds_when_agent_key_changes(tmp_path: Path) -> None:
    built: list[str] = []
    registry = _registry(tmp_path, built)
    registry.acquire("s1", PROFILES["workspace"], agent_key="product")
    switched = registry.acquire("s1", PROFILES["workspace"], agent_key="review")
    assert switched.agent_key == "review"
    assert built == ["product", "review"]


def test_registry_defaults_missing_agent_key(tmp_path: Path) -> None:
    built: list[str] = []
    registry = _registry(tmp_path, built)
    entry = registry.acquire("s1", PROFILES["workspace"])
    assert entry.agent_key == DEFAULT_AGENT_KEY
    assert built == [DEFAULT_AGENT_KEY]
    assert registry.acquire("s1", PROFILES["workspace"]) is entry


def test_claim_entry_forwards_agent_key(tmp_path: Path) -> None:
    built: list[str] = []
    registry = _registry(tmp_path, built)
    entry = claim_entry(registry, PROFILES["workspace"], "s1", agent_key="ops")
    assert entry.agent_key == "ops"
    assert built == ["ops"]


def test_switch_preserves_agent_key_without_live_entry(tmp_path: Path) -> None:
    built: list[str] = []
    registry = _registry(tmp_path, built)
    entry, applied = registry.switch("s1", PROFILES["workspace"], agent_key="product")
    assert applied is False
    assert entry.agent_key == "product"
    assert built == ["product"]


def test_resume_routes_each_confirm_event(tmp_path: Path) -> None:
    from devops_agent.conversation.runtime.scope_runtime import AgentScopeRuntime

    seen: list[Any] = []

    class Driver:
        async def reply_stream(self, event: Any) -> Any:
            seen.append(event)
            yield event

    class Confirm:
        def events(self, decisions: Any) -> list[str]:
            return ["e1", "e2"]

    runtime = AgentScopeRuntime(_agent("devops"), driver=Driver(), agent_key="dev")
    runtime._confirm = Confirm()  # type: ignore[assignment]

    async def collect() -> list[dict[str, Any]]:
        return [frame async for frame in runtime.resume([])]

    asyncio.run(collect())
    assert seen == ["e1", "e2"]
    assert runtime.agent_key == "dev"


class _AwaitingState:
    def __init__(self, reply_id: str, blocks: list[Any]) -> None:
        self.reply_id = reply_id
        self._blocks = blocks

    def get_awaiting_tool_calls(self, name: str) -> list[Any]:
        return list(self._blocks)

    def has_awaiting_tool_calls(self, name: str) -> bool:
        return bool(self._blocks)


def _participant(name: str, reply_id: str, block_id: str) -> Agent:
    from agentscope.message import ToolCallBlock

    agent = _agent(name)
    block = ToolCallBlock(id=block_id, name="Bash", input='{"command": "ls"}', created_at="")
    agent.state = _AwaitingState(reply_id, [block])  # type: ignore[assignment]
    return agent


def test_confirm_bridge_groups_events_by_reply_id() -> None:
    dev = _participant("dev", "r-dev", "c1")
    review = _participant("review", "r-review", "c2")
    bridge = ConfirmBridge([dev, review])

    events = bridge.events(
        [
            _decision("c1", True),
            _decision("c2", False),
        ]
    )

    assert len(events) == 2
    by_reply = {event.reply_id: event for event in events}
    assert set(by_reply) == {"r-dev", "r-review"}
    assert [result.tool_call.id for result in by_reply["r-dev"].confirm_results] == ["c1"]
    assert by_reply["r-review"].confirm_results[0].confirmed is False


def test_confirm_bridge_merges_same_reply_id() -> None:
    dev = _participant("dev", "r-dev", "c1")
    bridge = ConfirmBridge([dev])
    events = bridge.events([_decision("c1", True)])
    assert len(events) == 1
    assert events[0].reply_id == "r-dev"


def test_confirm_bridge_unknown_decision_raises() -> None:
    bridge = ConfirmBridge([_participant("dev", "r-dev", "c1")])
    with pytest.raises(ValueError):
        bridge.events([_decision("missing", True)])


def test_confirm_bridge_aggregates_pending_calls() -> None:
    bridge = ConfirmBridge(
        [_participant("dev", "r-dev", "c1"), _participant("review", "r-review", "c2")]
    )
    calls = bridge.pending_calls()
    assert {call["tool_call_id"] for call in calls} == {"c1", "c2"}


def test_confirm_bridge_interrupts_each_parked_agent() -> None:
    bridge = ConfirmBridge(
        [_participant("dev", "r-dev", "c1"), _participant("review", "r-review", "c2")]
    )
    events = bridge.interrupt_events()
    assert [event.reply_id for event in events] == ["r-dev", "r-review"]


def test_confirm_bridge_interrupt_without_parked_agents() -> None:
    idle = _agent("devops")
    idle.state = _AwaitingState("r-idle", [])  # type: ignore[assignment]
    assert ConfirmBridge([idle]).interrupt_events() == []


def test_runtime_interrupt_feeds_each_event_to_driver() -> None:
    from devops_agent.conversation.runtime.scope_runtime import AgentScopeRuntime

    seen: list[Any] = []

    class Driver:
        async def reply_stream(self, event: Any) -> Any:
            seen.append(event)
            yield event

    class Confirm:
        def interrupt_events(self) -> list[Any]:
            from agentscope.event import UserInterruptEvent

            return [UserInterruptEvent(reply_id="r1"), UserInterruptEvent(reply_id="r2")]

    runtime = AgentScopeRuntime(_agent("devops"), driver=Driver(), agent_key="dev")
    runtime._confirm = Confirm()  # type: ignore[assignment]

    async def collect() -> list[dict[str, Any]]:
        return [frame async for frame in runtime.interrupt()]

    asyncio.run(collect())
    assert [event.reply_id for event in seen] == ["r1", "r2"]


def _decision(tool_call_id: str, confirmed: bool) -> Any:
    from devops_agent.permission import ConfirmDecision

    return ConfirmDecision(tool_call_id=tool_call_id, confirmed=confirmed, scope="once")


def test_runtime_builds_team_pipeline_driver(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.setenv("DEVOPS_AGENT_ENABLE_SEARCH", "0")

    runtime = build_agentscope_runtime(
        workdir=tmp_path,
        pipeline=PipelineSpec(kind="team"),
        agent_key="dev",
    )
    assert isinstance(runtime._driver, TeamPipeline)
    assert runtime._driver.leader is runtime._agent
    assert runtime.agent is runtime._agent


def test_runtime_without_pipeline_keeps_single_agent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.setenv("DEVOPS_AGENT_ENABLE_SEARCH", "0")

    runtime = build_agentscope_runtime(workdir=tmp_path)
    assert runtime._driver is runtime._agent
    assert runtime.agent_key == DEFAULT_AGENT_KEY


def test_runtime_agent_key_selects_definition(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.setenv("DEVOPS_AGENT_ENABLE_SEARCH", "0")

    runtime = build_agentscope_runtime(workdir=tmp_path, agent_key="review")
    assert runtime.agent_key == "review"
    assert runtime._agent.name == "review"
    schemas = asyncio.run(runtime._agent.toolkit.get_tool_schemas())
    names = {schema["function"]["name"] for schema in schemas}
    assert "Write" not in names and "Bash" not in names


def test_runtime_orchestrator_builds_without_tools(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.setenv("DEVOPS_AGENT_ENABLE_SEARCH", "0")

    runtime = build_agentscope_runtime(workdir=tmp_path, agent_key="orchestrator")
    assert runtime._agent.name == "orchestrator"
    assert runtime._agent.react_config.max_iters == 8
    schemas = asyncio.run(runtime._agent.toolkit.get_tool_schemas())
    assert {schema["function"]["name"] for schema in schemas}.isdisjoint(
        {"Bash", "Read", "Glob", "Grep", "Write", "Edit"}
    )


class _Captured(Exception):
    def __init__(self, kwargs: dict[str, Any]) -> None:
        super().__init__("captured")
        self.kwargs = kwargs


def test_stream_route_rejects_unknown_agent_id() -> None:
    from fastapi.testclient import TestClient

    from devops_agent.app import app

    resp = TestClient(app).post(
        "/run/stream",
        json={"session_id": "s-agent", "user_input": "hi", "agent_id": "no-such"},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "agent_not_found"


def test_stream_route_forwards_agent_id(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from devops_agent.app import app
    from devops_agent.conversation.http import stream as stream_mod

    captured: dict[str, Any] = {}

    async def fake_open_lease(*_args: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)
        raise _Captured(kwargs)

    monkeypatch.setattr(stream_mod, "open_lease", fake_open_lease)
    client = TestClient(app, raise_server_exceptions=False)
    client.post(
        "/run/stream",
        json={"session_id": "s-agent", "user_input": "hi", "agent_id": "test"},
    )
    assert captured["agent_key"] == "test"


def test_stream_route_forwards_default_agent_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from devops_agent.app import app
    from devops_agent.conversation.http import stream as stream_mod

    captured: dict[str, Any] = {}

    async def fake_open_lease(*_args: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)
        raise _Captured(kwargs)

    monkeypatch.setattr(stream_mod, "open_lease", fake_open_lease)
    client = TestClient(app, raise_server_exceptions=False)
    client.post("/run/stream", json={"session_id": "s-agent2", "user_input": "hi"})
    assert captured["agent_key"] == DEFAULT_AGENT_KEY
