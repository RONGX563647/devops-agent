"""编排层工厂单元测试（用 MagicMock 作为 model，不发真实模型请求）。"""

import asyncio
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from agentscope.agent import Agent
from agentscope.pipeline import GoalPipeline, TeamMember, TeamPipeline

from devops_agent.conversation.adapters.agentscope.assembly import (
    _state_for,
    build_agent,
    build_agentscope_runtime,
)
from devops_agent.conversation.adapters.agentscope.chat_model import (
    SEARCH_MODE_ENV,
    build_chat_model,
)
from devops_agent.conversation.adapters.agentscope.prompt import (
    WORKDIR_ENV,
    build_system_prompt,
    prompt_fingerprint,
    resolve_workdir,
)
from devops_agent.conversation.adapters.agentscope.scope_runtime import PROFILE_KEY
from devops_agent.conversation.adapters.agentscope.supervisor import (
    as_member,
    build_goal_pipeline,
    build_team_pipeline,
)
from devops_agent.model.settings import effective_params
from devops_agent.permission.model import PROFILES
from devops_agent.permission.presets import default_profile
from devops_agent.tooling.search_mode import search_mode


def _agent(name: str) -> Agent:
    return build_agent(name=name, system_prompt="sys", model=MagicMock())


def _model_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """装配真实运行时所需的最小凭据；不联网，避免把检索后端拖进来。"""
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
    """联网搜索默认关闭：不改变既有请求体。"""
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.delenv("DEVOPS_AGENT_ENABLE_SEARCH", raising=False)
    assert build_chat_model().extra_body is None


def test_build_chat_model_search_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """provider 模式下必须连同 forced_search 一起下发。

    只发 enable_search 是不够的：它只是授权模型可以搜，搜不搜由模型裁量。
    实测同一份请求体（含 system prompt 与工具定义）开与不开的 prompt_tokens
    完全一致（3150 vs 3150），补上 forced_search 才变成 4436 —— 也就是说
    少了这一项，「联网」按钮点下去对模型输入毫无影响。
    """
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
    """tool 模式（默认）下请求体不带检索字段。

    两套机制同时开着会变成「供应商强制检索一次 + 模型又调工具搜一次」：
    重复计费，且两批结果可能互相矛盾。
    """
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.delenv(SEARCH_MODE_ENV, raising=False)
    assert build_chat_model(enable_search=True).extra_body is None


def test_search_mode_auto_drops_forced_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """auto 模式把裁量权交回模型，但不吞掉 enable_search 本身。"""
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.setenv(SEARCH_MODE_ENV, "auto")
    assert build_chat_model(enable_search=True).extra_body == {"enable_search": True}


def test_search_mode_typo_falls_back_to_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    """拼错的环境变量回落到默认 tool 模式，而不是让联网静默消失。

    回落成 `off` 才是最难发现的状态：按钮还能点，但服务端什么都不做。
    """
    monkeypatch.setenv(SEARCH_MODE_ENV, "forceed")
    assert search_mode() == "tool"


def test_build_chat_model_request_flag_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """逐请求开关优先于环境变量：前端「联网」按钮不必重启进程。"""
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")
    monkeypatch.setenv("DEVOPS_AGENT_ENABLE_SEARCH", "1")
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")

    # 显式 false 压过环境变量的 1；显式 true 与环境变量同向。
    assert build_chat_model(enable_search=False).extra_body is None
    assert build_chat_model(enable_search=True).extra_body is not None


def test_build_agent_reads_config_defaults() -> None:
    """默认值只有一个来源：config/model.yaml（此前 policy.yaml 与本文件的硬编码各说一套）。"""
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
    """state 必须透传到 Agent：权限上下文只能靠注入生效，Agent 内部会用它建引擎。"""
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
    """系统提示必须写明可用工具与工作目录，否则模型会只在正文里「描述」工具调用。"""
    prompt = build_system_prompt(tmp_path)
    for token in ("Bash", "Read", "Glob", "Grep", str(tmp_path.resolve())):
        assert token in prompt
    assert "必须真的发起工具调用" in prompt


def test_system_prompt_tells_agent_when_to_stop_retrying(tmp_path: Path) -> None:
    """只有「换手段」没有「停下来」时，模型会一直换写法重试同一个失败目标。

    真实会话里它换了 curl / PowerShell / python 脚本 / 代理设置六种才承认失败。
    """
    prompt = build_system_prompt(tmp_path)
    assert "换过两种手段仍然失败就停止尝试" in prompt
    assert "本轮未能取到的材料" in prompt


def test_system_prompt_adds_cmd_syntax_when_shell_is_windows(tmp_path: Path) -> None:
    """Windows 上 shell 是 cmd.exe：不提示语法，模型会拿 ls/cat/grep 硬套。"""
    prompt = build_system_prompt(tmp_path, shell="cmd.exe (Windows)")
    assert "cmd.exe" in prompt
    assert "findstr" in prompt
    assert "不要用 ls / cat / grep" in prompt


def test_system_prompt_has_no_windows_guidance_on_posix(tmp_path: Path) -> None:
    """POSIX 下不追加 cmd 提示：那段只该出现在它成立的环境里。"""
    assert "findstr" not in build_system_prompt(tmp_path, shell="/bin/sh")


def test_tail_note_lists_registered_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """模型必须知道自己手里到底有几个工具：系统提示只列常用工具，完整清单在末尾。"""
    from devops_agent.tooling import preflight

    monkeypatch.setattr(preflight, "check_binary", lambda name: f"/usr/bin/{name}")
    _model_env(monkeypatch)

    runtime = build_agentscope_runtime(workdir=tmp_path)
    tail = _tail_messages(runtime._note_middleware, [])[-1]
    assert "本会话可用工具（共 6 个）" in tail
    assert "Bash" in tail and "Write" in tail
    assert "不可用" not in tail


def test_tail_note_drops_grep_when_rg_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """缺 `rg` 时 Grep 不注册，并在末尾说明原因，而不是让模型反复撞 127。"""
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


def test_prompt_fingerprint_ignores_workdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """评测批次要能跨机器比较，指纹不能把绝对工作目录算进去。"""
    baseline = prompt_fingerprint()
    monkeypatch.setenv(WORKDIR_ENV, str(tmp_path))
    assert prompt_fingerprint() == baseline
    assert len(baseline) == 64


def test_system_prompt_is_profile_independent(tmp_path: Path) -> None:
    """系统提示必须与档位无关：那里改一个字，工具 schema 与整段历史全部缓存失效。"""
    from devops_agent.conversation.adapters.agentscope.profile_note import policy_note
    from devops_agent.permission.presets import resolve

    prompt = build_system_prompt(tmp_path)
    # 档位说明不在系统提示里
    assert "本会话权限" not in prompt
    assert "Write" not in prompt
    # 但两档的注记必须不同，否则切档等于没切
    readonly_note = policy_note(resolve("readonly"))
    workspace_note = policy_note(resolve("workspace"))
    assert readonly_note != workspace_note
    assert "只读" in readonly_note


def test_profile_note_middleware_appends_trailing_message(tmp_path: Path) -> None:
    """档位注记追加在 messages 末尾：前缀全部保留，变的只有尾部。"""
    import asyncio

    from agentscope.message import UserMsg

    from devops_agent.conversation.adapters.agentscope.profile_note import ProfileNoteMiddleware
    from devops_agent.permission.presets import resolve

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
    # 原列表不能被就地改写：那会污染会话历史，下一轮重复累积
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
    """默认档（workspace）必须挂上写工具，且权限 mode 与该档位一致。

    以前这里断言的是「没有 Write」——那正是「工作区可写却写不了文件」的成因：
    说明里承诺能建/删/改，工具集里却只有只读四件套。
    """
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_MODEL", "qwen-test")

    runtime = build_agentscope_runtime(workdir=tmp_path)
    agent = runtime._agent
    names = {schema["function"]["name"] for schema in asyncio.run(agent.toolkit.get_tool_schemas())}
    # Grep 依赖外部 `rg`，机器上没有时按设计不注册；与外部依赖无关的三个必须都在。
    assert {"Bash", "Read", "Glob"} <= names
    assert {"Write", "Edit"} <= names
    assert agent.state.permission_context.mode.value == default_profile().mode


def test_apply_profile_hot_swaps_context_toolkit_and_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """会话中切档必须原地改：引擎持有 context 引用，换对象等于没切。"""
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

    # 模拟旧档攒下的「本会话允许」，切档必须连同信任级别一起丢弃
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

    # 档位说明同步换：否则模型仍按「只读」回答，界面却显示已切到可写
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
    """联网开关在模型请求体里，切档端点也要能原地换模型实例与末尾说明。"""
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
    """切联网开关只能用同一份会话参数重建模型，不能回落到部署默认。

    以前 `apply_profile` 重建模型时没传 params，用户面板里设的 temperature /
    context_size 会被这个开关静默重置，而徽标仍显示「本会话」。
    """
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
    """跑一遍中间件，取出实际发给模型的 messages 文本。"""
    seen: dict[str, object] = {}

    async def nxt(**kwargs: object) -> str:
        seen.update(kwargs)
        return "ok"

    asyncio.run(mw.on_model_call(None, {"messages": history}, nxt))  # type: ignore[attr-defined,arg-type]
    return [m.get_text_content() for m in seen["messages"]]  # type: ignore[union-attr]


def test_search_note_only_appended_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """联网说明必须与开关同源：关了还留着，模型会声称「检索结果已附」并编来源。

    provider 模式才有这句：tool 模式下结果只在模型主动调用后出现，
    「结果会以引用块出现在上下文里」不成立，说了反而是误导。
    """
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")
    from agentscope.message import UserMsg

    from devops_agent.conversation.adapters.agentscope.profile_note import (
        ProfileNoteMiddleware,
        search_note,
    )
    from devops_agent.permission.presets import resolve

    assert search_note(False) == ""
    history = [UserMsg(name="user", content="今天北京天气怎么样？")]

    off = _tail_messages(ProfileNoteMiddleware(resolve("readonly")), history)
    assert len(off) == 2  # 用户消息 + 档位说明，没有第三条
    assert "联网" not in off[-1]

    on = _tail_messages(ProfileNoteMiddleware(resolve("readonly"), web_search=True), history)
    assert len(on) == 3
    assert "已开启联网检索" in on[-1]


def test_search_note_does_not_assert_results_arrived(monkeypatch: pytest.MonkeyPatch) -> None:
    """说明只能写「若存在」，不能断言「已附带」。

    应用侧没有证据：框架不透出 `search_info`，事件流也没有检索 span。
    写死「已附带搜索结果」时，模型会去核对一段无法辨认的内容，进而自己抓网页核实——
    一次真实会话因此跑了 21 步工具调用，最后仍回答「我没收到检索结果」。
    """
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")
    from devops_agent.conversation.adapters.agentscope.profile_note import search_note

    note = search_note(True)
    assert "若检索结果存在" in note
    assert "没看到就直说" in note
    assert "已附带搜索结果" not in note
    # 并且要明确劝阻「自己抓一遍」：本环境抓取常因网络策略失败
    assert "不需要你再用工具去抓网页" in note
    assert "失败两次就停止" in note


def test_search_note_hot_swaps_with_toggle(monkeypatch: pytest.MonkeyPatch) -> None:
    """运行中开关变化：下一轮请求末尾立即跟着变，不必重建中间件（保住前缀缓存）。"""
    monkeypatch.setenv(SEARCH_MODE_ENV, "provider")
    from agentscope.message import UserMsg

    from devops_agent.conversation.adapters.agentscope.profile_note import ProfileNoteMiddleware
    from devops_agent.permission.presets import resolve

    mw = ProfileNoteMiddleware(resolve("readonly"))
    history = [UserMsg(name="user", content="hi")]
    assert not any("已开启联网检索" in text for text in _tail_messages(mw, history))

    mw.set_web_search(True)
    assert "已开启联网检索" in _tail_messages(mw, history)[-1]

    mw.set_web_search(False)
    assert not any("已开启联网检索" in text for text in _tail_messages(mw, history))


def test_search_note_absent_in_tool_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """tool 模式不追加联网说明：工具描述已经把「什么时候调」说清楚了。

    多一条尾部消息只会让每轮请求末尾都不同，前缀缓存只能命中到倒数第二条。
    """
    monkeypatch.delenv(SEARCH_MODE_ENV, raising=False)
    from devops_agent.conversation.adapters.agentscope.profile_note import search_note

    assert search_note(True) == ""


def test_runtime_keeps_request_body_and_note_in_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """装配点必须同源：请求体带了检索结果，末尾就得说「结果已在上下文里」。

    这两处一旦分叉，模型会一边拿着检索结果、一边回答「我没有联网能力」，
    正是修复前用户看到的现象。
    """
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
    """workspace 与 execute 的 mode 都是 accept_edits，切档必须按 key 判定。

    以前比的是 `permission_context.mode`，于是 workspace → execute 被当成
    「没换档」：白名单从不装配，可执行档跟工作区档一模一样。
    """
    state = _state_for(PROFILES["workspace"], None)
    assert state.middle_context[PROFILE_KEY] == "workspace"
    assert state.permission_context.allow_rules == {}  # 工作区档没有命令白名单

    switched = _state_for(PROFILES["execute"], state)
    assert switched is state  # 只换权限上下文，对话历史不动
    assert switched.middle_context[PROFILE_KEY] == "execute"
    prefixes = [rule.rule_content for rule in switched.permission_context.allow_rules["Bash"]]
    assert "pytest:*" in prefixes

    # 切回工作区：白名单要撤掉，不能把上一档的规则带过来
    back = _state_for(PROFILES["workspace"], switched)
    assert back.permission_context.allow_rules == {}


def test_same_profile_keeps_session_allow_rules() -> None:
    """同一档位重复装配不能重建上下文，否则「本会话允许」每轮都被清掉。"""
    state = _state_for(PROFILES["workspace"], None)
    before = state.permission_context
    again = _state_for(PROFILES["workspace"], state)
    assert again.permission_context is before
