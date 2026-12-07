from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from agentscope.agent import Agent
from agentscope.message import Msg
from agentscope.middleware import MiddlewareBase

from devops_agent.contract import GITOPS_TOOL_NAMES
from devops_agent.memory import injected_note
from devops_agent.permission import ALLOW_PREFIXES, PermissionProfile
from devops_agent.tooling import ToolInventory, search_mode

_WRITE_RULES: dict[str, str] = {
    "readonly": "本会话是只读档：没有写权限，不要尝试 Edit/Write 类操作。",
    "workspace": "本会话可在工作区内建/删/改文件；工作区外的操作会被拦下并要求确认。",
    "execute": (
        "本会话可在工作区内建/删/改文件，并可执行白名单内的构建/测试命令（{allow}）；"
        "越界操作会要求确认。"
    ),
    "auto": (
        "本会话是无人值守档：工作区内可以读写文件。"
        "Bash 只放行本来就无需确认的命令（ls / cat / grep / find / git status 一类）；"
        "pytest / make / npm / 输出重定向这类需要确认的命令在本档直接拒绝，因为没人在。"
        "被拒后不要换写法重试，改用 Read / Grep 或直接据现有信息作答。"
    ),
    "unrestricted": "本会话可直接改文件；但 .git/ 与 .env 类路径被硬性拒绝，不要绕过。",
}

_WRITE_TOOL_LINE = (
    "可用写操作：{write_tool} / {edit_tool}（在工作区内新建文件、按片段替换已有内容）。"
)

_PUBLISH_TOOL_LINE = (
    "可用发布操作：{push_tool} 推送功能分支、{pr_tool} 创建 PR；"
    "两者都不能推送 main/master，也不能 force push。"
)


_RETRY_RULE = "被拒绝后不要重试同一条命令或同一种写法。"


_POLICY_TAIL = (
    "本会话权限：{profile_label}。{write_tool_line}{publish_tool_line}{write_rule} {retry_rule}"
)


def _allow_summary() -> str:
    commands: list[str] = []
    for pattern in ALLOW_PREFIXES.get("execute", ()):
        command = pattern.removesuffix(":*")
        if command not in commands:
            commands.append(command)
    return " / ".join(commands)


def policy_note(profile: PermissionProfile) -> str:
    writes = "write" in profile.tools
    publishes = bool(set(profile.tools) & set(GITOPS_TOOL_NAMES))
    rule = _WRITE_RULES.get(profile.key, _WRITE_RULES["workspace"])
    if "{allow}" in rule:
        rule = rule.format(allow=_allow_summary())
    return _POLICY_TAIL.format(
        profile_label=profile.label,
        write_tool_line=(
            _WRITE_TOOL_LINE.format(write_tool="Write", edit_tool="Edit") if writes else ""
        ),
        publish_tool_line=(
            _PUBLISH_TOOL_LINE.format(push_tool="GitPush", pr_tool="PRCreate") if publishes else ""
        ),
        write_rule=rule,
        retry_rule=_RETRY_RULE,
    )


_SEARCH_ON_NOTE = (
    "本轮已开启联网检索（这是本会话本就有的能力，不需要你再用工具去抓网页）。"
    "若检索结果存在，它会以带来源的引用块出现在本次上下文里："
    "看到就优先依据它回答并写明来源；没看到就直说没有检索到，不要声称检索过、"
    "也不要假设结果存在。抓取网页在本环境可能因网络策略失败，同一地址失败两次就停止尝试，"
    "改用已有信息回答并说明缺了什么。"
)


def search_note(web_search: bool) -> str:
    if not web_search or search_mode() != "provider":
        return ""
    return _SEARCH_ON_NOTE


class ProfileNoteMiddleware(MiddlewareBase):
    def __init__(
        self,
        profile: PermissionProfile,
        web_search: bool = False,
        inventory: ToolInventory | None = None,
    ) -> None:
        self._profile = profile
        self._web_search = web_search

        self._inventory = inventory

    def set_profile(self, profile: PermissionProfile) -> None:
        self._profile = profile

    def set_web_search(self, web_search: bool) -> None:
        self._web_search = web_search

    def set_inventory(self, inventory: ToolInventory | None) -> None:
        self._inventory = inventory

    async def on_model_call(
        self,
        agent: Agent,
        input_kwargs: dict[str, Any],
        next_handler: Callable[..., Awaitable[Any]],
    ) -> Any:
        messages: list[Msg] = list(input_kwargs.get("messages") or [])
        text = policy_note(self._profile)
        if self._inventory is not None:
            text = f"{text}\n{self._inventory.note()}"
        messages.append(injected_note(text, kind="profile"))
        note = search_note(self._web_search)
        if note:
            messages.append(injected_note(note, kind="web_search"))
        return await next_handler(messages=messages)
