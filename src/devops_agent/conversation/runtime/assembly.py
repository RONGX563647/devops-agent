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

from devops_agent.config import (
    DEFAULT_AGENT_KEY,
    AgentDefinition,
    env_str,
    load_agent,
    load_memory,
    load_model,
)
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
from devops_agent.conversation.runtime.supervisor import (
    PipelineSpec,
    build_pipeline,
    pipeline_root,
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
from devops_agent.permission import (
    DecisionBuffer,
    PermissionProfile,
    default_profile,
)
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
    profile: PermissionProfile
    workdir: Path
    params: ModelParams
    web_search: bool
    system_prompt: str
    state: AgentState

    tool_workdir: str = ""
    shell: str | None = None

    backend_factory: BackendFactory | None = None
    execution: ExecutionTarget | None = None
    note_mw: ProfileNoteMiddleware | None = None

    workspace_brief: str = ""
    workspace_mw: WorkspaceNoteMiddleware | None = None

    inventory: ToolInventory | None = None

    search_tool: WebSearchTool | None = None
    toolkit_mws: list[ToolMiddlewareBase] = field(default_factory=list)

    decision_sink: DecisionBuffer = field(default_factory=DecisionBuffer)

    capability_tools: list[ToolBase] = field(default_factory=list)
    skill_paths: list[str] = field(default_factory=list)
    compression_sink: CompressionSink | None = None

    memory: MemoryRuntime | None = None
    agent: Agent | None = None

    agent_key: str = DEFAULT_AGENT_KEY
    tools: tuple[str, ...] | None = None


def _execution_paths(
    workdir: str | os.PathLike[str] | None,
    execution: ExecutionTarget | None,
) -> tuple[Path, str, str | None, BackendFactory | None]:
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
    resolved = profile if profile is not None else default_profile()
    base, tool_workdir, shell, backend_factory = _execution_paths(workdir, execution)
    if web_search is not None:
        effective_search = web_search
    elif resolved.net is not None:
        effective_search = resolved.net
    else:
        effective_search = env_str("DEVOPS_AGENT_ENABLE_SEARCH") == "1"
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
    policy = memory_policy if memory_policy is not None else load_memory()
    memory = (
        MemoryRuntime(session_id, policy, workspace_id=workspace_id or None)
        if session_id and policy.enabled
        else None
    )

    inventory = resolve_inventory(
        parts.profile.tools,
        search=parts.search_tool is not None,
        exec_available=bool(subprocess_report().get("exec_available")),
    )
    agent_inventory = (
        resolve_inventory(
            parts.tools,
            search=parts.search_tool is not None,
            exec_available=bool(subprocess_report().get("exec_available")),
        )
        if parts.tools is not None
        else inventory
    )
    return replace(
        parts,
        note_mw=ProfileNoteMiddleware(
            parts.profile, web_search=parts.web_search, inventory=agent_inventory
        ),
        workspace_mw=WorkspaceNoteMiddleware(parts.workspace_brief),
        toolkit_mws=[security_middleware.build_secret_middleware()],
        compression_sink=CompressionSink(),
        decision_sink=DecisionBuffer(session_id),
        memory=memory,
        inventory=agent_inventory,
    )


def _build_capabilities(parts: RuntimeParts, session_id: str) -> RuntimeParts:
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


def _extra_tools(parts: RuntimeParts) -> dict[str, ToolBase]:
    extra: dict[str, ToolBase] = {}
    if parts.search_tool is not None:
        extra[SEARCH_TOOL_NAME] = parts.search_tool.as_function()
    for tool in parts.capability_tools:
        extra[tool.name] = tool
    return extra


def _agent_middlewares(parts: RuntimeParts) -> list[Any]:
    assert parts.note_mw is not None and parts.compression_sink is not None
    workspace = [parts.workspace_mw] if parts.workspace_mw is not None else []
    memory = [MemoryMiddleware(parts.memory)] if parts.memory is not None else []
    return [
        parts.note_mw,
        *workspace,
        *memory,
        CompressionMiddleware(parts.compression_sink, parts.memory),
    ]


def _agent_toolkit(
    parts: RuntimeParts, extra: dict[str, ToolBase], tools: tuple[str, ...] | None = None
) -> Toolkit:
    assert parts.inventory is not None
    if tools is None:
        names = parts.inventory.registered
    else:
        available = set(parts.inventory.registered)
        names = tuple(tool for tool in tools if tool in available)
    return build_toolkit_for(
        names,
        parts.workdir,
        middlewares=parts.toolkit_mws,
        scope=parts.profile.scope,
        extra=extra or None,
        backend_factory=parts.backend_factory,
        tool_cwd=parts.tool_workdir or None,
        skills=parts.skill_paths or None,
        decision_sink=parts.decision_sink,
    )


def _definition_prompt(definition: AgentDefinition, base: str) -> str:
    if not definition.system_prompt:
        return base
    return f"{definition.system_prompt}\n\n{base}"


def _effective_tools(definition: AgentDefinition, profile: PermissionProfile) -> tuple[str, ...]:
    if definition.tools is None:
        return profile.tools
    allowed = set(profile.tools)
    return tuple(tool for tool in definition.tools if tool in allowed)


def _apply_definition(parts: RuntimeParts, agent_key: str) -> RuntimeParts:
    definition = load_agent(agent_key)
    tools = _effective_tools(definition, parts.profile)
    return replace(
        parts,
        agent_key=definition.key,
        tools=tools,
        system_prompt=_definition_prompt(definition, parts.system_prompt),
    )


def _build_agent(parts: RuntimeParts) -> RuntimeParts:
    definition = load_agent(parts.agent_key)
    plan = ModelPlan.from_params(parts.params)
    agent = build_agent(
        name=definition.name,
        system_prompt=parts.system_prompt,
        model=build_chat_model(enable_search=parts.web_search, params=parts.params),
        toolkit=_agent_toolkit(parts, _extra_tools(parts), parts.tools),
        middlewares=_agent_middlewares(parts),
        context_config=plan.context_config,
        max_iters=definition.max_iters if definition.max_iters is not None else plan.max_iters,
        max_retries=plan.max_retries,
        state=parts.state,
    )
    return replace(parts, agent=agent)


def _wrap_runtime(parts: RuntimeParts, driver: Any | None = None) -> AgentScopeRuntime:
    agent = parts.agent
    assert agent is not None
    return AgentScopeRuntime(
        agent,
        driver=driver,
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
        agent_key=parts.agent_key,
    )


def resolved_model_values(domain: str) -> dict[str, object]:
    values = values_of(resolve(stored=stored_defaults(), domain=domain))
    return dict(values)


def _driver_for(parts: RuntimeParts, pipeline: PipelineSpec | None) -> Any:
    if pipeline is None:
        return parts.agent
    agent = parts.agent
    assert agent is not None
    if pipeline.kind in ("single", "team") and pipeline.leader is None:
        pipeline = replace(pipeline, leader=agent)
    if pipeline.kind == "goal" and pipeline.executor is None and pipeline.leader is None:
        pipeline = replace(pipeline, executor=agent)
    return build_pipeline(pipeline)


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
    pipeline: PipelineSpec | None = None,
    agent_key: str = DEFAULT_AGENT_KEY,
) -> AgentScopeRuntime:

    parts = _resolve_runtime_inputs(
        system_prompt, workdir, profile, state, web_search, params, execution
    )

    if workspace_brief:
        parts = replace(parts, workspace_brief=workspace_brief)

    parts = _apply_definition(parts, agent_key)

    parts = _build_search_tool(parts)

    parts = _build_middlewares(parts, session_id, memory_policy, workspace_id)

    parts = _build_capabilities(parts, session_id)

    parts = _build_agent(parts)

    driver = _driver_for(parts, pipeline)
    if driver is not parts.agent:
        parts = replace(parts, agent=pipeline_root(driver))

    return _wrap_runtime(parts, driver)


def session_runtime_factory(base: object) -> Callable[..., Any]:

    def make(
        session_id: str,
        profile: Any,
        state_json: str | None,
        web_search: bool | None = None,
        model_config: dict[str, Any] | None = None,
        workspace: Any | None = None,
        execution: Any | None = None,
        agent_key: str = "",
    ) -> Any:
        if not isinstance(base, AgentScopeRuntime):
            return base
        state = _restore_state(session_id, state_json)

        workdir = getattr(workspace, "root_path", None) if workspace is not None else None
        workspace_id = str(getattr(workspace, "id", "") or "") if workspace is not None else ""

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
            agent_key=agent_key or base.agent_key,
        )

    return make


def _restore_state(session_id: str, state_json: str | None) -> AgentState | None:
    if not state_json:
        return None
    try:
        return AgentState.model_validate_json(state_json)
    except Exception as exc:  # noqa: BLE001 - 坏快照只能按新会话处理
        record_restore_failure(session_id, exc)
        return None
