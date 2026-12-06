"""Agent 与运行时装配：本包唯一的框架装配入口。

build_agent / build_agentscope_runtime / session_runtime_factory 都从这里出，
调用方（网关、会话注册表、评测）不直接触碰框架类。
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from agentscope.agent import Agent, ContextConfig, ModelConfig, ReActConfig
from agentscope.middleware import MiddlewareBase
from agentscope.model import ChatModelBase
from agentscope.state import AgentState
from agentscope.tool import ToolBase, Toolkit, ToolMiddlewareBase

from devops_agent.config import load_memory, load_model
from devops_agent.contract import SEARCH_TOOL_NAME
from devops_agent.conversation.runtime.chat_model import ModelPlan, build_chat_model
from devops_agent.conversation.runtime.compression import (
    CompressionMiddleware,
    CompressionSink,
)
from devops_agent.conversation.runtime.profile_note import ProfileNoteMiddleware
from devops_agent.conversation.runtime.prompt import (
    build_system_prompt,
    resolve_workdir,
)
from devops_agent.conversation.runtime.scope_runtime import (
    PROFILE_KEY,
    AgentScopeRuntime,
)
from devops_agent.conversation.runtime.workspace_note import (
    WorkspaceNoteMiddleware,
    workspace_brief,
)
from devops_agent.execution import ExecutionTarget, LocalCapabilityRunner
from devops_agent.execution import report as subprocess_report
from devops_agent.memory import MemoryMiddleware, MemoryRuntime, record_restore_failure
from devops_agent.model import (
    ModelParams,
    effective_params,
    resolve,
    stored_defaults,
    values_of,
)
from devops_agent.permission import DecisionBuffer, PermissionProfile, default_profile
from devops_agent.permission import compile as permission_compile
from devops_agent.security import middleware as security_middleware
from devops_agent.tooling import (
    BackendFactory,
    ToolInventory,
    WebSearchTool,
    build_backend,
    build_capability_manager_tools,
    build_mcp_tools,
    build_toolkit_for,
    open_service,
    resolve_effective,
    resolve_inventory,
    search_mode,
)


def build_agent(
    name: str,
    system_prompt: str,
    model: ChatModelBase,
    toolkit: Toolkit | None = None,
    middlewares: Sequence[MiddlewareBase] | None = None,
    max_iters: int | None = None,
    max_retries: int | None = None,
    context_config: ContextConfig | None = None,
    state: AgentState | None = None,
) -> Agent:
    """按域装配一个 Agent（交付 / 排期 / 定位共用此工厂）。

    max_iters / max_retries 省略时读 `config/model.yaml`；
    max_iters 按域取 `max_iters.<name>`，未命中回退 `default`。
    state 用于注入权限上下文等跨轮状态（省略则 Agent 自建默认状态）。
    """
    settings = load_model()
    return Agent(
        name=name,
        system_prompt=system_prompt,
        model=model,
        toolkit=toolkit,
        middlewares=list(middlewares) if middlewares else None,
        state=state,
        context_config=context_config,
        react_config=ReActConfig(
            max_iters=max_iters if max_iters is not None else settings.max_iters_for(name)
        ),
        model_config=ModelConfig(
            max_retries=(max_retries if max_retries is not None else settings.agent_max_retries),
        ),
    )


def _state_for(
    profile: PermissionProfile,
    state: AgentState | None,
    workdir: str | Path | None = None,
) -> AgentState:
    """准备跨轮状态：没有就新建；有但档位变了就重建权限上下文。

    档位切换必须丢弃旧的 allow_rules —— 那些规则是在另一个信任级别下点
    「本会话允许」攒的，跨档继续生效等于绕过用户这次的选择。

    判据是 `profile.key` 而不是 `permission_context.mode`：workspace 与
    execute 的 mode 都是 `accept_edits`，比 mode 会得出「没换档」的结论，
    execute 档的白名单从不装配、旧档的 allow_rules 也一并留了下来。

    老快照没有这个键：视为档位不同，重建一次。只换 `permission_context`，
    `context`（对话历史）不动，用户无感。

    `workdir` 收字符串而不是 `Path`：docker 模式的工具路径是容器里的
    `/workspace`，Windows 上 `str(Path("/workspace"))` 会变成 `\\workspace`
    （丢掉前导斜杠、还带上「当前盘符」的语义），权限层就再也认不出它是容器路径。
    """
    if state is None:
        fresh = AgentState(
            permission_context=permission_compile.compile_context(profile=profile, workdir=workdir)
        )
        fresh.middle_context[PROFILE_KEY] = profile.key
        return fresh
    if state.middle_context.get(PROFILE_KEY) != profile.key:
        state.permission_context = permission_compile.compile_context(
            profile=profile, workdir=workdir
        )
        state.middle_context[PROFILE_KEY] = profile.key
    return state


@dataclass(frozen=True)
class RuntimeParts:
    """装配期的分步产物：每步只补齐自己负责的字段，最后一次性交给运行时。

    `note_mw` / `toolkit_mws` / `compression_sink` / `agent` 由后续步骤填充，
    因此先留空 —— 这样「解析输入 → 建中间件 → 建 Agent」才能各成一步。
    """

    profile: PermissionProfile
    workdir: Path
    params: ModelParams
    web_search: bool
    system_prompt: str
    state: AgentState
    # 工具路径与 shell：local 模式等于宿主路径/平台 shell；docker 模式为
    # /workspace 与 /bin/sh。工具与提示词都只认这一层。
    tool_workdir: str = ""
    shell: str | None = None
    # docker / opensandbox 注入共享 backend；local 模式为 None（沿用 _WorkdirBackend）
    backend_factory: BackendFactory | None = None
    execution: ExecutionTarget | None = None
    note_mw: ProfileNoteMiddleware | None = None
    # 工作区说明（名称/来源/分支/执行目录）：追加在消息末尾，不进系统提示
    workspace_brief: str = ""
    workspace_mw: WorkspaceNoteMiddleware | None = None
    # 本轮实际注册的工具清单（含不可用工具与原因）：装配与尾部说明共用同一份
    inventory: ToolInventory | None = None
    # 联网检索工具实例：预算要跨轮 reset，所以必须由运行时与 toolkit 共用同一个对象。
    search_tool: WebSearchTool | None = None
    toolkit_mws: list[ToolMiddlewareBase] = field(default_factory=list)
    # 拦截决策队列：守卫写入，运行时在流里 drain 成 PERMISSION_DECISION 帧。
    decision_sink: DecisionBuffer = field(default_factory=DecisionBuffer)
    # 能力域解析后的 MCP 工具与技能目录：未开启的能力不会出现在这里
    capability_tools: list[ToolBase] = field(default_factory=list)
    skill_paths: list[str] = field(default_factory=list)
    compression_sink: CompressionSink | None = None
    # 三层记忆：只给真实运行时装配；Echo / 测试替身保持无记忆
    memory: MemoryRuntime | None = None
    agent: Agent | None = None


def _execution_paths(
    workdir: str | os.PathLike[str] | None,
    execution: ExecutionTarget | None,
) -> tuple[Path, str, str | None, BackendFactory | None]:
    """解析宿主目录、工具路径、shell 与 backend 工厂（执行面优先）。"""
    if execution is None:
        base = resolve_workdir(workdir)
        return base, str(base), None, None
    backend = execution.backend_factory if execution.uses_shared_backend else None
    return execution.host_workdir, execution.tool_workdir, execution.shell, backend


def _resolve_runtime_inputs(
    system_prompt: str | None,
    workdir: str | os.PathLike[str] | None,
    profile: PermissionProfile | None,
    state: AgentState | None,
    web_search: bool | None,
    params: ModelParams | None,
    execution: ExecutionTarget | None = None,
) -> RuntimeParts:
    """解析装配输入：系统提示、工作目录、档位、跨轮状态、参数与联网开关。

    联网开关在这里定为最终值（而不是建模型时再读 env）：模型请求体与末尾
    档位说明必须同源，否则会出现「请求里带了检索结果、提示词却说没联网」。
    优先级：请求里的逐轮开关 > 档位声明 `net` > 部署默认 env。
    `params` 省略时按「会话覆盖 > 部署默认 > yaml > env」解析。

    `execution` 非空时以它为准：提示词、工具 cwd、权限目录都使用
    `tool_workdir`（docker 为 `/workspace`），宿主路径只留在审计与挂载层。
    """
    resolved = profile if profile is not None else default_profile()
    base, tool_workdir, shell, backend_factory = _execution_paths(workdir, execution)
    if web_search is not None:
        effective_search = web_search
    elif resolved.net is not None:
        effective_search = resolved.net
    else:
        effective_search = os.environ.get("DEVOPS_AGENT_ENABLE_SEARCH") == "1"
    return RuntimeParts(
        profile=resolved,
        workdir=base,
        params=params if params is not None else effective_params(),
        web_search=effective_search,
        system_prompt=(
            system_prompt
            if system_prompt is not None
            else build_system_prompt(tool_workdir, shell=shell)
        ),
        state=_state_for(resolved, state, tool_workdir),
        tool_workdir=tool_workdir,
        shell=shell,
        backend_factory=backend_factory,
        execution=execution,
    )


def _build_search_tool(parts: RuntimeParts) -> RuntimeParts:
    """按需建检索工具：只有「本轮要联网 + tool 模式 + 后端可用」三者同时成立才建。

    任一不成立就不注册工具 —— 前端据此把按钮置灰并说明原因，而不是给一个
    点了没反应的按钮。`provider` 模式下检索走请求体，也不建工具。
    """
    if not parts.web_search or search_mode() != "tool":
        return parts
    backend, _reason = build_backend()
    if backend is None:
        return parts
    return replace(parts, search_tool=WebSearchTool(backend))


def _build_middlewares(
    parts: RuntimeParts,
    session_id: str = "",
    memory_policy: Any | None = None,
    workspace_id: str = "",
) -> RuntimeParts:
    """建工具中间件、档位说明、压缩 sink 与记忆运行时（随会话快照重建）。

    `memory_policy` 是评测变体的入口：省略时读全局 `load_memory()`，
    这样线上行为不变，只有评测传入 off/short/full 等变体。
    `workspace_id` 非空时长期记忆切到工作区作用域（SPEC-0021 §7）。
    """
    policy = memory_policy if memory_policy is not None else load_memory()
    memory = (
        MemoryRuntime(session_id, policy, workspace_id=workspace_id or None)
        if session_id and policy.enabled
        else None
    )
    # 工具清单在这里定稿：装配（注册哪些）与尾部说明（告诉模型哪些可用）必须同源。
    # 缺 `rg` 时不再注册 Grep —— 注册了也只会得到 exit 127，模型却会一直换 pattern 重试。
    inventory = resolve_inventory(
        parts.profile.tools,
        search=parts.search_tool is not None,
        exec_available=bool(subprocess_report().get("exec_available")),
    )
    return replace(
        parts,
        note_mw=ProfileNoteMiddleware(
            parts.profile, web_search=parts.web_search, inventory=inventory
        ),
        workspace_mw=WorkspaceNoteMiddleware(parts.workspace_brief),
        toolkit_mws=[security_middleware.build_secret_middleware()],
        compression_sink=CompressionSink(),
        decision_sink=DecisionBuffer(session_id),
        memory=memory,
        inventory=inventory,
    )


def _build_capabilities(parts: RuntimeParts, session_id: str) -> RuntimeParts:
    """解析本轮暴露的 MCP 工具与技能目录（关闭的能力下一轮自然消失）。

    解析失败退化为「无额外能力」：能力库损坏只该失去 MCP/Skill，
    不该让对话起不来。沙箱放置的 stdio MCP 由 runner 显式报不支持。
    """
    runner = LocalCapabilityRunner()
    service = open_service(runner=runner)
    try:
        effective = service.effective(session_id, parts.profile.key)
    except Exception:  # noqa: BLE001 - 能力库损坏只应失去能力，不应失去对话
        effective = resolve_effective(session_id, parts.profile.key, runner=runner)
    tools = build_mcp_tools(effective.mcp_servers, runner)
    if any(skill.name == "capability-manager" for skill in effective.skills):
        tools.extend(build_capability_manager_tools(service, session_id, parts.profile.key))
    return replace(
        parts,
        capability_tools=tools,
        skill_paths=list(effective.skill_paths),
    )


def _build_agent(parts: RuntimeParts) -> RuntimeParts:
    """按档位建 Agent：工具、密钥中间件、档位说明与压缩钩子一并挂上。"""
    note_mw = parts.note_mw
    sink = parts.compression_sink
    assert note_mw is not None and sink is not None
    # 工作区说明排在档位说明之后：请求尾部顺序是「档位 → 工作区 → 中期 → 长期」
    workspace_mws = [parts.workspace_mw] if parts.workspace_mw is not None else []
    # 记忆中间件放在档位说明之后：请求尾部顺序才是「档位 → 中期 → 长期」
    memory_mws = [MemoryMiddleware(parts.memory)] if parts.memory is not None else []
    # 注册名单以清单为准：联网工具由独立 net 维度授予、缺依赖的工具已被排除，
    # 两者都只在这里体现一次，不另拼一份 names。
    assert parts.inventory is not None
    names = parts.inventory.registered
    extra: dict[str, ToolBase] = {}
    if parts.search_tool is not None:
        extra[SEARCH_TOOL_NAME] = parts.search_tool.as_function()
    for tool in parts.capability_tools:
        extra[tool.name] = tool
    # 参数、压缩比例与迭代/重试上限必须同源；一次派生，避免三处各取一次。
    plan = ModelPlan.from_params(parts.params)
    agent = build_agent(
        name="devops",
        system_prompt=parts.system_prompt,
        model=build_chat_model(enable_search=parts.web_search, params=parts.params),
        toolkit=build_toolkit_for(
            names,
            parts.workdir,
            middlewares=parts.toolkit_mws,
            scope=parts.profile.scope,
            extra=extra or None,
            backend_factory=parts.backend_factory,
            tool_cwd=parts.tool_workdir or None,
            skills=parts.skill_paths or None,
            decision_sink=parts.decision_sink,
            glob_helper_path=(
                parts.execution.glob_helper_path if parts.execution is not None else ""
            ),
        ),
        middlewares=[
            note_mw,
            *workspace_mws,
            *memory_mws,
            CompressionMiddleware(sink, parts.memory),
        ],
        context_config=plan.context_config,
        max_iters=plan.max_iters,
        max_retries=plan.max_retries,
        state=parts.state,
    )
    return replace(parts, agent=agent)


def _wrap_runtime(parts: RuntimeParts) -> AgentScopeRuntime:
    """把分步产物收口成对外的运行时对象（中间件与参数由运行时持有）。"""
    agent = parts.agent
    assert agent is not None
    return AgentScopeRuntime(
        agent,
        profile=parts.profile,
        workdir=parts.workdir,
        note_middleware=parts.note_mw,
        toolkit_middlewares=parts.toolkit_mws,
        compression_sink=parts.compression_sink,
        decision_sink=parts.decision_sink,
        memory=parts.memory,
        web_search=parts.web_search,
        search_tool=parts.search_tool,
        params=parts.params,
        execution=parts.execution,
    )


def resolved_model_values(domain: str) -> dict[str, object]:
    """当前生效的模型参数值 —— 供 `/health` 自述真实模型，而不是只读环境变量。

    放在装配层：模型解析属于运行时知识，网关只负责把结果渲染成自述字段。
    """
    values = values_of(resolve(stored=stored_defaults(), domain=domain))
    return dict(values)


def build_agentscope_runtime(
    system_prompt: str | None = None,
    workdir: str | os.PathLike[str] | None = None,
    profile: PermissionProfile | None = None,
    state: AgentState | None = None,
    web_search: bool | None = None,
    params: ModelParams | None = None,
    session_id: str = "",
    memory_policy: Any | None = None,
    execution: ExecutionTarget | None = None,
    workspace_id: str = "",
    workspace_brief: str = "",
) -> AgentScopeRuntime:
    """装配真实运行时（env 提供模型凭据）。

    - 工具：按档位装配（只读档四件套，放开档追加 Write/Edit）；
    - 密钥：挂 SecretInjectionMiddleware —— 占位符在工具边界换成真值，
      返回里的真值再抹回占位符，模型全程看不到明文；
    - 权限：注入档位对应的权限上下文（mode + 白名单 + deny_rules）。
    - 上下文压缩：挂 CompressionMiddleware，把「检查 / 触发 / 前后 token」
      变成 SSE 帧 —— 框架的 on_compress_context 钩子没有事件通道。
    - 模型参数：`params` 省略时按「会话覆盖 > 部署默认 > yaml > env」解析。
      `context_config` 与 `context_size` 必须与之一致，否则会出现
      「窗口是新的、压缩阈值还是旧的」。
    """
    # 1) 解析输入：提示词、目录、档位、跨轮状态、参数、联网开关与执行目标
    parts = _resolve_runtime_inputs(
        system_prompt, workdir, profile, state, web_search, params, execution
    )
    # 工作区说明随本轮工作区走：它决定模型怎么回答「你在哪」，与执行目录同源
    if workspace_brief:
        parts = replace(parts, workspace_brief=workspace_brief)
    # 2) 联网工具：只有 tool 模式且后端可用才建，预算实例要交给运行时持有
    parts = _build_search_tool(parts)
    # 3) 建中间件、压缩 sink 与记忆运行时（无 session_id 时不装配记忆）
    parts = _build_middlewares(parts, session_id, memory_policy, workspace_id)
    # 3.5) 能力中心：只装配已开启且就绪的 MCP 工具与技能
    parts = _build_capabilities(parts, session_id)
    # 4) 建 Agent：工具按档位装配，模型参数与上下文窗口同源
    parts = _build_agent(parts)
    # 5) 包成运行时：中间件、sink 与当前参数交给运行时持有
    return _wrap_runtime(parts)


def session_runtime_factory(base: object) -> Callable[..., Any]:
    """会话工厂：真实运行时按档位重建，Echo / 测试替身直接复用同一实例。

    Echo 是无状态的，复用没有副作用；真实运行时则必须每会话一份，
    否则消息历史与权限规则会在会话之间互相污染。

    `model_config` 是该会话的参数覆盖（来自 DB，`None` 表示没有）：
    装配时按「覆盖 > 部署默认 > yaml > env」解析，重建后仍是同一份参数。
    """

    def make(
        session_id: str,
        profile: Any,
        state_json: str | None,
        web_search: bool | None = None,
        model_config: dict[str, Any] | None = None,
        workspace: Any | None = None,
        execution: Any | None = None,
    ) -> Any:
        if not isinstance(base, AgentScopeRuntime):
            return base
        state = _restore_state(session_id, state_json)
        # 工作区（SPEC-0021）：root_path 作为本会话执行目录，id 决定长期记忆作用域。
        # 未绑定（None）时 workdir 传 None，回落到 DEVOPS_AGENT_WORKDIR —— 旧行为不变。
        workdir = getattr(workspace, "root_path", None) if workspace is not None else None
        workspace_id = str(getattr(workspace, "id", "") or "") if workspace is not None else ""
        # 执行面按目录缓存：工作区必须带自己的那份进来。只传 workdir 是不够的 ——
        # `_execution_paths` 一旦看到 execution 就整体以它为准，workdir 会被丢掉，
        # 表现为「绑了工作区还是在启动期的目录里跑」。
        target = execution if execution is not None else getattr(base, "execution", None)
        return build_agentscope_runtime(
            profile=profile,
            state=state,
            workdir=workdir,
            web_search=web_search,
            params=effective_params(session=model_config or {}),
            session_id=session_id,
            workspace_id=workspace_id,
            execution=target,
            workspace_brief=workspace_brief(workspace, str(workdir or ""), target),
        )

    return make


def _restore_state(session_id: str, state_json: str | None) -> AgentState | None:
    """解析会话快照；坏快照退回新会话，但必须留痕。

    直接抛会让整个会话建不起来（用户看到 500）；静默吞掉则会「历史莫名清空」，
    排障时连一句日志都没有。折中是记 warning + 计数，`/health` 能看到
    `memory.restores.failed` 在涨（SPEC-0013 §18.2 M5）。
    """
    if not state_json:
        return None
    try:
        return AgentState.model_validate_json(state_json)
    except Exception as exc:  # noqa: BLE001 - 坏快照只能按新会话处理
        record_restore_failure(session_id, exc)
        return None
