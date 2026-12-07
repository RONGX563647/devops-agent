from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

from agentscope.agent import Agent
from agentscope.event import UserConfirmResultEvent, UserInterruptEvent
from agentscope.message import Msg, TextBlock, ToolCallBlock
from agentscope.permission import PermissionContext
from agentscope.tool import Toolkit, ToolMiddlewareBase

from devops_agent.config import DEFAULT_AGENT_KEY
from devops_agent.contract import SEARCH_TOOL_NAME
from devops_agent.conversation.runtime.chat_model import (
    MODEL_WIRE_KEYS,
    ModelPlan,
    build_chat_model,
)
from devops_agent.conversation.runtime.compression import CompressionSink, context_budget
from devops_agent.conversation.runtime.confirm_bridge import ConfirmBridge
from devops_agent.conversation.runtime.events import event_to_dict
from devops_agent.conversation.runtime.profile_note import ProfileNoteMiddleware
from devops_agent.conversation.runtime.prompt import resolve_workdir
from devops_agent.conversation.runtime.snapshot_codec import SnapshotCodec
from devops_agent.conversation.runtime.supervisor import participants_of, pipeline_root
from devops_agent.execution import ExecutionTarget
from devops_agent.execution import report as subprocess_report
from devops_agent.memory import MemoryRuntime
from devops_agent.model import ModelParams
from devops_agent.permission import (
    ConfirmDecision,
    DecisionBuffer,
    PermissionProfile,
    default_profile,
)
from devops_agent.permission import compile as permission_compile
from devops_agent.tooling import (
    BackendFactory,
    ToolInventory,
    WebSearchTool,
    build_backend,
    build_toolkit_for,
    resolve_inventory,
    search_mode,
)

PROFILE_KEY = "permission_profile"


def _copy_permission_context(target: PermissionContext, fresh: PermissionContext) -> None:
    target.mode = fresh.mode
    target.working_directories = fresh.working_directories
    target.allow_rules = fresh.allow_rules
    target.deny_rules = fresh.deny_rules
    target.ask_rules = fresh.ask_rules


def _driver_of(agent: Agent, driver: Any | None) -> Any:
    return agent if driver is None else driver


class AgentScopeRuntime:
    def __init__(
        self,
        agent: Agent,
        *,
        driver: Any | None = None,
        profile: PermissionProfile | None = None,
        workdir: Path | None = None,
        note_middleware: ProfileNoteMiddleware | None = None,
        toolkit_middlewares: Sequence[ToolMiddlewareBase] | None = None,
        compression_sink: CompressionSink | None = None,
        decision_sink: DecisionBuffer | None = None,
        memory: MemoryRuntime | None = None,
        web_search: bool = False,
        search_tool: WebSearchTool | None = None,
        params: ModelParams | None = None,
        execution: ExecutionTarget | None = None,
        agent_key: str = DEFAULT_AGENT_KEY,
    ) -> None:
        self._agent = agent
        self._driver = _driver_of(agent, driver)
        self._agent_key = agent_key
        self._profile = profile if profile is not None else default_profile()
        self._execution = execution
        self._workdir = workdir if workdir is not None else resolve_workdir()

        self._tool_workdir = execution.tool_workdir if execution is not None else str(self._workdir)
        self._backend_factory: BackendFactory | None = (
            execution.backend_factory
            if execution is not None and execution.uses_shared_backend
            else None
        )

        self._note_middleware = note_middleware
        self._toolkit_middlewares = list(toolkit_middlewares or [])

        self._decision_sink = decision_sink if decision_sink is not None else DecisionBuffer()
        self._frames = FrameDrain(
            compression_sink=compression_sink,
            memory=memory,
            decisions=self._decision_sink,
        )
        self._snapshots = SnapshotCodec(memory)
        self._confirm = ConfirmBridge(participants_of(self._driver))
        self._web_search = web_search

        self._search_tool = search_tool

        self._params = params

    @property
    def profile(self) -> PermissionProfile:
        return self._profile

    @property
    def agent(self) -> Agent:
        return pipeline_root(self._driver)

    @property
    def agent_key(self) -> str:
        return self._agent_key

    @property
    def execution(self) -> ExecutionTarget | None:
        return self._execution

    @property
    def frames(self) -> FrameDrain:
        return self._frames

    @property
    def web_search(self) -> bool:
        return self._web_search

    def apply_profile(
        self,
        profile: PermissionProfile,
        *,
        web_search: bool | None = None,
    ) -> None:

        fresh = permission_compile.compile_context(profile=profile, workdir=self._tool_workdir)
        _copy_permission_context(self._agent.state.permission_context, fresh)

        target_search = self._web_search if web_search is None else web_search
        toolkit, inventory = self._rebuild_toolkit(profile, target_search)
        self._agent.toolkit = toolkit
        if self._note_middleware is not None:
            self._note_middleware.set_profile(profile)
            self._note_middleware.set_inventory(inventory)

        self._maybe_rebuild_model(web_search)

        self._agent.state.middle_context[PROFILE_KEY] = profile.key
        self._profile = profile

    def _ensure_search_tool(self) -> WebSearchTool | None:
        if self._search_tool is not None:
            return self._search_tool
        if search_mode() != "tool":
            return None
        backend, _reason = build_backend()
        if backend is None:
            return None
        self._search_tool = WebSearchTool(backend)
        return self._search_tool

    def _rebuild_toolkit(
        self, profile: PermissionProfile, web_search: bool
    ) -> tuple[Toolkit, ToolInventory]:
        tool = self._ensure_search_tool() if web_search else None
        inventory = resolve_inventory(
            profile.tools,
            search=tool is not None,
            exec_available=bool(subprocess_report().get("exec_available")),
        )
        extra = {SEARCH_TOOL_NAME: tool.as_function()} if tool is not None else None
        toolkit = build_toolkit_for(
            inventory.registered,
            self._workdir,
            middlewares=self._toolkit_middlewares or None,
            scope=profile.scope,
            extra=extra,
            backend_factory=self._backend_factory,
            tool_cwd=self._tool_workdir,
            decision_sink=self._decision_sink,
        )
        return toolkit, inventory

    def _maybe_rebuild_model(self, web_search: bool | None) -> None:
        if web_search is None or web_search == self._web_search:
            return
        self._agent.model = build_chat_model(enable_search=web_search, params=self._params)
        self._web_search = web_search
        if self._note_middleware is not None:
            self._note_middleware.set_web_search(web_search)

    def _model_changed(self, params: ModelParams) -> bool:
        current = self._params
        if current is None:
            return True
        return any(getattr(current, key) != getattr(params, key) for key in MODEL_WIRE_KEYS)

    def apply_model_params(self, params: ModelParams) -> None:
        plan = ModelPlan.from_params(params)
        if self._model_changed(params):
            self._agent.model = build_chat_model(enable_search=self._web_search, params=params)
        self._agent.context_config = self._agent.context_config.model_copy(
            update=plan.context_update
        )
        self._agent.react_config.max_iters = plan.max_iters
        self._agent.model_config.max_retries = plan.max_retries
        self._params = params

    def model_params_record(self) -> dict[str, Any]:
        return self._params.record() if self._params is not None else {}

    @staticmethod
    def _make_msg(session_id: str, user_input: str) -> Msg:
        return Msg(
            name=session_id,
            content=[TextBlock(type="text", text=user_input, id="input", created_at="")],
            role="user",
        )

    def _drain_frames(self) -> list[dict[str, Any]]:
        return self._frames.drain()

    async def stream(self, session_id: str, user_input: str) -> AsyncIterator[dict[str, Any]]:

        if self._search_tool is not None:
            self._search_tool.reset()
        budget = self._frames.budget(self.agent)
        if budget is not None:
            yield budget
        async for event in self._driver.reply_stream(self._make_msg(session_id, user_input)):
            yield event_to_dict(event)
            for frame in self._drain_frames():
                yield frame

        for frame in self._drain_frames():
            yield frame

    def snapshot(self) -> str:
        return self._snapshots.dump(self._agent)

    def awaiting_blocks(self) -> list[ToolCallBlock]:
        return self._confirm.awaiting_blocks()

    def pending_calls(self) -> list[dict[str, Any]]:
        return self._confirm.pending_calls()

    def confirm_event(self, decisions: Sequence[ConfirmDecision]) -> list[UserConfirmResultEvent]:
        return self._confirm.events(decisions)

    def interrupt_events(self) -> list[UserInterruptEvent]:
        return self._confirm.interrupt_events()

    async def resume(self, decisions: Sequence[ConfirmDecision]) -> AsyncIterator[dict[str, Any]]:
        for event in self.confirm_event(decisions):
            async for item in self._driver.reply_stream(event):
                yield event_to_dict(item)
                for frame in self._drain_frames():
                    yield frame
        for frame in self._drain_frames():
            yield frame

    async def interrupt(self) -> AsyncIterator[dict[str, Any]]:
        for event in self.interrupt_events():
            async for item in self._driver.reply_stream(event):
                yield event_to_dict(item)
                for frame in self._drain_frames():
                    yield frame
        for frame in self._drain_frames():
            yield frame


class FrameDrain:
    def __init__(
        self,
        *,
        compression_sink: CompressionSink | None = None,
        memory: MemoryRuntime | None = None,
        decisions: DecisionBuffer | None = None,
    ) -> None:
        self._compression = compression_sink
        self._memory = memory
        self._decisions = decisions if decisions is not None else DecisionBuffer()

    @property
    def compression_sink(self) -> CompressionSink | None:
        return self._compression

    @property
    def memory(self) -> MemoryRuntime | None:
        return self._memory

    def budget(self, agent: Any) -> dict[str, Any] | None:
        return context_budget(agent) if self._compression is not None else None

    def drain(self) -> list[dict[str, Any]]:
        frames: list[dict[str, Any]] = []
        if self._compression is not None:
            frames.extend(self._compression.drain())
        if self._memory is not None:
            frames.extend(self._memory.sink.drain())
        frames.extend(self._decisions.drain())
        return frames
