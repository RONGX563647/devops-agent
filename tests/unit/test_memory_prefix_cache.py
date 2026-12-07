from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from agentscope.agent import ContextConfig
from agentscope.message import Msg, SystemMsg, ToolResultBlock, UserMsg

from devops_agent.config import load_memory
from devops_agent.memory import events
from devops_agent.memory.observer import MemoryMiddleware, prefix_fingerprint
from devops_agent.memory.runtime import MemoryRuntime
from devops_agent.memory.sink import MemorySink

TOOLS = [
    {"name": "Bash", "description": "run", "parameters": {"type": "object"}},
    {"name": "Read", "description": "read", "parameters": {"type": "object"}},
]


class _FakeModel:
    def __init__(self, context_size: int = 128000) -> None:
        self.context_size = context_size

    async def count_tokens(self, **_kwargs: Any) -> int:
        return 100


class _FakeState:
    def __init__(self) -> None:
        self.summary = ""
        self.context: list[Any] = []
        self.middle_context: dict[str, Any] = {}
        self.reply_id = "r1"


class _FakeAgent:
    def __init__(self, context_size: int = 128000) -> None:
        self.model = _FakeModel(context_size)
        self.state = _FakeState()
        self.context_config = ContextConfig()

    async def _prepare_model_input(self) -> dict[str, Any]:
        return {"messages": []}


def _runtime(tmp_path: Any) -> MemoryRuntime:
    return MemoryRuntime("s1", load_memory(), MemorySink(), tmp_path / "obs.db")


def _call(
    middleware: MemoryMiddleware,
    agent: _FakeAgent,
    messages: list[Msg],
    tools: list[dict[str, Any]] | None = None,
) -> list[Msg]:
    captured: dict[str, list[Msg]] = {}

    async def handler(**kwargs: Any) -> Any:
        captured["messages"] = kwargs["messages"]
        return SimpleNamespace(usage=None)

    asyncio.run(
        middleware.on_model_call(
            agent, {"messages": messages, "tools": TOOLS if tools is None else tools}, handler
        )
    )
    return captured["messages"]


def _assembled(frames: list[dict[str, Any]]) -> dict[str, Any]:
    items = [frame for frame in frames if frame["type"] == events.CONTEXT_ASSEMBLED]
    assert len(items) == 1
    return dict(items[0]["memory"])


def _tool(name: str, output: str) -> Msg:
    return Msg(
        name="tool",
        role="assistant",
        content=[ToolResultBlock(id=f"id-{name}", name=name, output=output)],
    )


def test_fingerprint_is_stable_under_tool_order() -> None:
    assert prefix_fingerprint("sys", TOOLS) == prefix_fingerprint("sys", list(reversed(TOOLS)))
    assert prefix_fingerprint("sys", TOOLS) != prefix_fingerprint("sys2", TOOLS)
    assert prefix_fingerprint("sys", TOOLS) != prefix_fingerprint("sys", TOOLS[1:])


def test_unchanged_turn_reports_no_history_change(tmp_path: Any) -> None:  # type: ignore[no-untyped-def]
    runtime = _runtime(tmp_path)
    middleware = MemoryMiddleware(runtime)
    agent = _FakeAgent()
    messages = [SystemMsg(name="system", content="sys"), UserMsg(name="s1", content="继续")]

    _call(middleware, agent, messages)
    first = _assembled(runtime.sink.drain())
    agent.state.reply_id = "r2"
    _call(middleware, agent, messages)
    second = _assembled(runtime.sink.drain())

    assert first["cache"]["prefix_reused"] is False
    assert second["cache"]["prefix_reused"] is True
    assert second["cache"]["history_changed_at"] == -1
    assert second["cache"]["history_changed_by"] == "none"
    assert second["cache"]["cached_prefix_tokens"] > 0


def test_new_message_shifts_change_point(tmp_path: Any) -> None:  # type: ignore[no-untyped-def]
    runtime = _runtime(tmp_path)
    middleware = MemoryMiddleware(runtime)
    agent = _FakeAgent()
    base = [SystemMsg(name="system", content="sys"), UserMsg(name="s1", content="继续")]
    _call(middleware, agent, base)
    runtime.sink.drain()

    agent.state.reply_id = "r2"
    grown = base + [UserMsg(name="s2", content="再加一句")]
    _call(middleware, agent, grown)
    cache = _assembled(runtime.sink.drain())["cache"]
    assert cache["history_changed_at"] == len(base)
    assert cache["history_changed_by"] == "none"


def test_system_prompt_change_restarts_cache(tmp_path: Any) -> None:  # type: ignore[no-untyped-def]
    runtime = _runtime(tmp_path)
    middleware = MemoryMiddleware(runtime)
    agent = _FakeAgent()
    _call(
        middleware,
        agent,
        [SystemMsg(name="system", content="sys"), UserMsg(name="u", content="q")],
    )
    runtime.sink.drain()

    agent.state.reply_id = "r2"
    _call(
        middleware,
        agent,
        [SystemMsg(name="system", content="sys-v2"), UserMsg(name="u", content="q")],
    )
    cache = _assembled(runtime.sink.drain())["cache"]
    assert cache["prefix_reused"] is False
    assert cache["history_changed_at"] == 0


def test_note_is_inserted_before_the_last_user_turn(tmp_path: Any) -> None:  # type: ignore[no-untyped-def]
    runtime = _runtime(tmp_path)
    runtime.episodic.save(
        "s1", text="目标：修好登录", trigger="t", tokens_before=10, tokens_after=5, budget=8
    )
    middleware = MemoryMiddleware(runtime)
    agent = _FakeAgent()
    messages = [SystemMsg(name="system", content="sys"), UserMsg(name="s1", content="继续")]
    sent = _call(middleware, agent, messages)

    assert len(sent) == len(messages) + 1
    assert sent[0] == messages[0]
    assert sent[-1] == messages[-1]
    assert getattr(sent[-2], "name", "") == "system"
    assert "会话记忆" in str(getattr(sent[-2], "content", ""))


def test_note_is_reused_within_one_turn(tmp_path: Any) -> None:  # type: ignore[no-untyped-def]
    runtime = _runtime(tmp_path)
    middleware = MemoryMiddleware(runtime)
    agent = _FakeAgent()
    messages = [SystemMsg(name="system", content="sys"), UserMsg(name="s1", content="继续")]
    first = _call(middleware, agent, messages)
    frames = runtime.sink.drain()
    second = _call(middleware, agent, messages)
    assert runtime.sink.drain() == []
    assert [str(item.content) for item in first] == [str(item.content) for item in second]
    assert _assembled(frames)["cache"]["estimated"] is True


def test_over_budget_attributes_the_change(tmp_path: Any) -> None:  # type: ignore[no-untyped-def]
    runtime = _runtime(tmp_path)
    middleware = MemoryMiddleware(runtime)
    agent = _FakeAgent(context_size=20000)
    _call(
        middleware,
        agent,
        [SystemMsg(name="system", content="sys"), UserMsg(name="s1", content="基线")],
    )
    runtime.sink.drain()

    agent.state.reply_id = "r2"
    messages: list[Msg] = [SystemMsg(name="system", content="sys")]
    for index in range(40):
        messages.append(UserMsg(name="u", content=f"q{index}"))
        messages.append(_tool(f"t{index}", f"{index}" * 2000))
    _call(middleware, agent, messages)
    cache = _assembled(runtime.sink.drain())["cache"]
    assert cache["history_changed_by"] in {"trim_tail", "dedup", "trim_mid", "drop_turns"}
    assert cache["history_changed_at"] >= 0
