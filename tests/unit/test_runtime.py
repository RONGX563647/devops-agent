import asyncio
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from agentscope.agent import Agent
from agentscope.pipeline import GoalPipeline, TeamMember, TeamPipeline

from devops_agent.conversation.runtime.assembly import (
    _state_for,
    build_agent,
    build_agentscope_runtime,
)
from devops_agent.conversation.runtime.chat_model import (
    SEARCH_MODE_ENV,
    build_chat_model,
)
from devops_agent.conversation.runtime.prompt import (
    WORKDIR_ENV,
    build_system_prompt,
    prompt_fingerprint,
    resolve_workdir,
)
from devops_agent.conversation.runtime.scope_runtime import PROFILE_KEY
from devops_agent.conversation.runtime.supervisor import (
    as_member,
    build_goal_pipeline,
    build_team_pipeline,
)
from devops_agent.model.settings import effective_params
from devops_agent.permission.model import PROFILES, default_profile
from devops_agent.tooling import search_mode


def _agent(name: str) -> Agent:
    return build_agent(name=name, system_prompt="sys", model=MagicMock())


def _model_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.delenv("DEVOPS_AGENT_ENABLE_SEARCH", raising=False)
    monkeypatch.setenv(SEARCH_MODE_ENV, "off")


def test_build_agent_wires_config() -> None:
    a = _agent("a")
    assert isinstance(a, Agent)
    assert a.name == "a"


def test_build_agent_middlewares_and_limits() -> None:
    a = build_agent(
        name="b",
        system_prompt="sys",
        model=MagicMock(),
        middlewares=[],
        max_iters=3,
        max_retries=5,
    )
    assert isinstance(a, Agent)


def test_as_member() -> None:
    m = as_member(_agent("b"), "项目排期")
    assert isinstance(m, TeamMember)


def test_build_team_pipeline() -> None:
    leader = _agent("leader")
    members = [as_member(_agent("delivery"), "可持续交付"), as_member(_agent("debug"), "Bug 定位")]
    team = build_team_pipeline(leader, members)
    assert isinstance(team, TeamPipeline)


def test_build_goal_pipeline() -> None:
    gp = build_goal_pipeline(_agent("exec"), _agent("verify"), max_iters=4, max_retries=2)
    assert isinstance(gp, GoalPipeline)


def test_build_chat_model_missing_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("DEVOPS_AGENT_API_KEY", "DEVOPS_AGENT_BASE_URL", "DEVOPS_AGENT_MODEL"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(RuntimeError, match="缺少环境变量"):
        build_chat_model()


def test_build_chat_model_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    from agentscope.model import OpenAIChatModel

    assert isinstance(build_chat_model(), OpenAIChatModel)


def test_build_chat_model_search_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.delenv("DEVOPS_AGENT_ENABLE_SEARCH", raising=False)
    assert build_chat_model().extra_body is None


def test_build_chat_model_search_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.setenv("DEVOPS_AGENT_ENABLE_SEARCH", "1")
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")
    assert build_chat_model().extra_body == {
        "enable_search": True,
        "search_options": {"forced_search": True, "search_strategy": "standard"},
    }


def test_tool_mode_does_not_send_search_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.delenv(SEARCH_MODE_ENV, raising=False)
    assert build_chat_model(enable_search=True).extra_body is None


def test_search_mode_auto_drops_forced_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.setenv(SEARCH_MODE_ENV, "auto")
    assert build_chat_model(enable_search=True).extra_body == {"enable_search": True}


def test_search_mode_typo_falls_back_to_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SEARCH_MODE_ENV, "forceed")
    assert search_mode() == "tool"


def test_build_chat_model_request_flag_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.setenv("DEVOPS_AGENT_ENABLE_SEARCH", "1")
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")

    assert build_chat_model(enable_search=False).extra_body is None
    assert build_chat_model(enable_search=True).extra_body is not None


def test_build_agent_reads_config_defaults() -> None:
    general = build_agent("schedule", "sys", MagicMock())
    delivery = build_agent("delivery", "sys", MagicMock())
    assert general.react_config.max_iters == 12
    assert delivery.react_config.max_iters == 16
    assert general.model_config.max_retries == 3


def test_build_agent_explicit_limits_override_config() -> None:
    agent = build_agent("schedule", "sys", MagicMock(), max_iters=2, max_retries=1)
    assert agent.react_config.max_iters == 2
    assert agent.model_config.max_retries == 1


def test_build_agent_injects_permission_state() -> None:
    from agentscope.permission import PermissionContext, PermissionMode
    from agentscope.state import AgentState

    agent = build_agent(
        "devops",
        "sys",
        MagicMock(),
        state=AgentState(permission_context=PermissionContext(mode=PermissionMode.DONT_ASK)),
    )
    assert agent.state.permission_context.mode == PermissionMode.DONT_ASK


def test_build_system_prompt_declares_tools(tmp_path: Path) -> None:
    prompt = build_system_prompt(tmp_path)
    for token in ("Bash", "Read", "Glob", "Grep", str(tmp_path.resolve())):
        assert token in prompt
    assert "必须真的发起工具调用" in prompt


def test_system_prompt_tells_agent_when_to_stop_retrying(tmp_path: Path) -> None:
    prompt = build_system_prompt(tmp_path)
    assert "换过两种手段仍然失败就停止尝试" in prompt
    assert "本轮未能取到的材料" in prompt


def test_system_prompt_adds_cmd_syntax_when_shell_is_windows(tmp_path: Path) -> None:
    prompt = build_system_prompt(tmp_path, shell="cmd.exe (Windows)")
    assert "cmd.exe" in prompt
    assert "findstr" in prompt
    assert "不要用 ls / cat / grep" in prompt


def test_system_prompt_has_no_windows_guidance_on_posix(tmp_path: Path) -> None:
    assert "findstr" not in build_system_prompt(tmp_path, shell="/bin/sh")


def test_tail_note_lists_registered_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from devops_agent.tooling import preflight

    monkeypatch.setattr(preflight, "check_binary", lambda name: f"/usr/bin/{name}")
    _model_env(monkeypatch)

    runtime = build_agentscope_runtime(workdir=tmp_path)
    tail = _tail_messages(runtime._note_middleware, [])[-1]
    assert "本会话可用工具（共 8 个）" in tail
    assert "Bash" in tail and "Write" in tail
    assert "GitPush" in tail and "PRCreate" in tail
    assert "不可用" not in tail


def test_tail_note_drops_grep_when_rg_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from devops_agent.tooling import preflight

    monkeypatch.setattr(preflight, "check_binary", lambda name: None)
    _model_env(monkeypatch)

    runtime = build_agentscope_runtime(workdir=tmp_path)
    names = {
        schema["function"]["name"]
        for schema in asyncio.run(runtime._agent.toolkit.get_tool_schemas())
    }
    assert "Grep" not in names
    tail = _tail_messages(runtime._note_middleware, [])[-1]
    assert "共 5 个" in tail
    assert "Grep（缺少 rg）" in tail
    assert "GitPush（缺少 git）" in tail
    assert "PRCreate（缺少 gh）" in tail


def test_prompt_fingerprint_ignores_workdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline = prompt_fingerprint()
    monkeypatch.setenv(WORKDIR_ENV, str(tmp_path))
    assert prompt_fingerprint() == baseline
    assert len(baseline) == 64


def test_system_prompt_is_profile_independent(tmp_path: Path) -> None:
    from devops_agent.conversation.runtime.profile_note import policy_note
    from devops_agent.permission.model import resolve

    prompt = build_system_prompt(tmp_path)

    assert "本会话权限" not in prompt
    assert "Write" not in prompt

    readonly_note = policy_note(resolve("readonly"))
    workspace_note = policy_note(resolve("workspace"))
    assert readonly_note != workspace_note
    assert "只读" in readonly_note


def test_profile_note_middleware_appends_trailing_message(tmp_path: Path) -> None:
    import asyncio

    from agentscope.message import UserMsg

    from devops_agent.conversation.runtime.profile_note import ProfileNoteMiddleware
    from devops_agent.permission.model import resolve

    mw = ProfileNoteMiddleware(resolve("readonly"))
    history = [UserMsg(name="user", content="第一问"), UserMsg(name="assistant", content="第一答")]
    seen: dict[str, object] = {}

    async def nxt(**kwargs: object) -> str:
        seen.update(kwargs)
        return "ok"

    asyncio.run(mw.on_model_call(agent=None, input_kwargs={"messages": history}, next_handler=nxt))  # type: ignore[arg-type]
    sent = seen["messages"]
    assert isinstance(sent, list)
    assert len(sent) == len(history) + 1
    assert "本会话权限" in str(sent[-1].get_text_content())

    assert len(history) == 2


def test_resolve_workdir_prefers_argument(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(WORKDIR_ENV, str(tmp_path / "from-env"))
    assert resolve_workdir(tmp_path) == tmp_path.resolve()


def test_resolve_workdir_reads_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(WORKDIR_ENV, str(tmp_path))
    assert resolve_workdir() == tmp_path.resolve()


def test_build_agentscope_runtime_wires_profile_toolkit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")

    runtime = build_agentscope_runtime(workdir=tmp_path)
    agent = runtime._agent
    names = {schema["function"]["name"] for schema in asyncio.run(agent.toolkit.get_tool_schemas())}

    assert {"Bash", "Read", "Glob"} <= names
    assert {"Write", "Edit"} <= names
    assert agent.state.permission_context.mode.value == default_profile().mode


def test_apply_profile_hot_swaps_context_toolkit_and_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.delenv("DEVOPS_AGENT_ENABLE_SEARCH", raising=False)

    runtime = build_agentscope_runtime(workdir=tmp_path, profile=PROFILES["readonly"])
    agent = runtime._agent
    context = agent.state.permission_context
    assert agent._engine.context is context
    before = asyncio.run(agent.toolkit.get_tool_schemas())
    assert all(schema["function"]["name"] not in {"Write", "Edit"} for schema in before)

    context.allow_rules["Bash"] = []
    runtime.apply_profile(PROFILES["workspace"])

    assert agent.state.permission_context is context
    assert agent._engine.context is context
    assert context.mode.value == "accept_edits"
    assert context.allow_rules == {}
    assert runtime.profile.key == "workspace"
    assert agent.state.middle_context[PROFILE_KEY] == "workspace"
    names = {schema["function"]["name"] for schema in asyncio.run(agent.toolkit.get_tool_schemas())}
    assert {"Write", "Edit"} <= names

    seen: dict[str, object] = {}

    async def nxt(**kwargs: object) -> str:
        seen.update(kwargs)
        return "ok"

    asyncio.run(runtime._note_middleware.on_model_call(agent, {"messages": []}, nxt))  # type: ignore[arg-type]
    tail = seen["messages"][-1].get_text_content()  # type: ignore[index]
    assert "工作区可写" in tail


def test_apply_profile_can_hot_swap_web_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.delenv("DEVOPS_AGENT_ENABLE_SEARCH", raising=False)
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")

    runtime = build_agentscope_runtime(workdir=tmp_path)
    assert runtime._agent.model.extra_body is None
    runtime.apply_profile(PROFILES["execute"], web_search=True)
    body = runtime._agent.model.extra_body
    assert body is not None and body["search_options"]["forced_search"] is True
    runtime.apply_profile(PROFILES["execute"], web_search=False)
    assert runtime._agent.model.extra_body is None


def test_web_search_toggle_keeps_session_model_params(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.delenv("DEVOPS_AGENT_ENABLE_SEARCH", raising=False)

    runtime = build_agentscope_runtime(workdir=tmp_path)
    custom = replace(effective_params(stored={}), temperature=0.13, context_size=32768)
    runtime.apply_model_params(custom)
    runtime.apply_profile(PROFILES["execute"], web_search=True)

    assert runtime._agent.model.parameters.temperature == 0.13
    assert runtime._agent.model.context_size == 32768


def _tail_messages(mw: object, history: list[object]) -> list[str]:
    seen: dict[str, object] = {}

    async def nxt(**kwargs: object) -> str:
        seen.update(kwargs)
        return "ok"

    asyncio.run(mw.on_model_call(None, {"messages": history}, nxt))  # type: ignore[attr-defined,arg-type]
    return [m.get_text_content() for m in seen["messages"]]  # type: ignore[union-attr]


def test_search_note_only_appended_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")
    from agentscope.message import UserMsg

    from devops_agent.conversation.runtime.profile_note import (
        ProfileNoteMiddleware,
        search_note,
    )
    from devops_agent.permission.model import resolve

    assert search_note(False) == ""
    history = [UserMsg(name="user", content="今天北京天气怎么样？")]

    off = _tail_messages(ProfileNoteMiddleware(resolve("readonly")), history)
    assert len(off) == 2
    assert "联网" not in off[-1]

    on = _tail_messages(ProfileNoteMiddleware(resolve("readonly"), web_search=True), history)
    assert len(on) == 3
    assert "已开启联网检索" in on[-1]


def test_search_note_does_not_assert_results_arrived(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")
    from devops_agent.conversation.runtime.profile_note import search_note

    note = search_note(True)
    assert "若检索结果存在" in note
    assert "没看到就直说" in note
    assert "已附带搜索结果" not in note

    assert "不需要你再用工具去抓网页" in note
    assert "失败两次就停止" in note


def test_search_note_hot_swaps_with_toggle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")
    from agentscope.message import UserMsg

    from devops_agent.conversation.runtime.profile_note import ProfileNoteMiddleware
    from devops_agent.permission.model import resolve

    mw = ProfileNoteMiddleware(resolve("readonly"))
    history = [UserMsg(name="user", content="hi")]
    assert not any("已开启联网检索" in text for text in _tail_messages(mw, history))

    mw.set_web_search(True)
    assert "已开启联网检索" in _tail_messages(mw, history)[-1]

    mw.set_web_search(False)
    assert not any("已开启联网检索" in text for text in _tail_messages(mw, history))


def test_search_note_absent_in_tool_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SEARCH_MODE_ENV, raising=False)
    from devops_agent.conversation.runtime.profile_note import search_note

    assert search_note(True) == ""


def test_runtime_keeps_request_body_and_note_in_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.delenv("DEVOPS_AGENT_ENABLE_SEARCH", raising=False)
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")

    on = build_agentscope_runtime(workdir=tmp_path, web_search=True)
    assert on._agent.model.extra_body is not None
    assert "已开启联网检索" in _tail_messages(on._note_middleware, [])[-1]

    off = build_agentscope_runtime(workdir=tmp_path, web_search=False)
    assert off._agent.model.extra_body is None
    assert not any("已开启联网检索" in text for text in _tail_messages(off._note_middleware, []))


def test_state_rebuilds_on_profile_switch_even_with_same_mode() -> None:
    state = _state_for(PROFILES["workspace"], None)
    assert state.middle_context[PROFILE_KEY] == "workspace"
    assert state.permission_context.allow_rules == {}

    switched = _state_for(PROFILES["execute"], state)
    assert switched is state
    assert switched.middle_context[PROFILE_KEY] == "execute"
    prefixes = [rule.rule_content for rule in switched.permission_context.allow_rules["Bash"]]
    assert "pytest:*" in prefixes

    back = _state_for(PROFILES["workspace"], switched)
    assert back.permission_context.allow_rules == {}


def test_same_profile_keeps_session_allow_rules() -> None:
    state = _state_for(PROFILES["workspace"], None)
    before = state.permission_context
    again = _state_for(PROFILES["workspace"], state)
    assert again.permission_context is before
