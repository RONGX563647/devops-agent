from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from devops_agent.contract import SEARCH_TOOL_NAME
from devops_agent.tooling.preflight import dependency_of, missing_tools

_DISPLAY_NAMES: dict[str, str] = {
    "bash": "Bash",
    "read": "Read",
    "glob": "Glob",
    "grep": "Grep",
    "write": "Write",
    "edit": "Edit",
    "git_push": "GitPush",
    "gh_pr_create": "PRCreate",
    SEARCH_TOOL_NAME: SEARCH_TOOL_NAME,
}


_SUBPROCESS_TOOLS: tuple[str, ...] = ("bash", "glob", "grep")


def display_name(tool: str) -> str:
    return _DISPLAY_NAMES.get(tool, tool)


@dataclass(frozen=True, slots=True)
class ToolInventory:
    registered: tuple[str, ...]
    unavailable: dict[str, str] = field(default_factory=dict)

    def note(self) -> str:
        names = "、".join(display_name(name) for name in self.registered) or "无"
        text = f"本会话可用工具（共 {len(self.registered)} 个）：{names}。"
        if self.unavailable:
            reasons = "；".join(
                f"{display_name(tool)}（{reason}）" for tool, reason in self.unavailable.items()
            )
            text += f"不可用：{reasons}。不要调用不可用的工具，改用已注册的同类工具。"
        return text


def _subprocess_reasons(exec_available: bool) -> dict[str, str]:
    if exec_available:
        return {}
    return {tool: "当前事件循环不支持子进程" for tool in _SUBPROCESS_TOOLS}


def _missing_reasons(missing: Iterable[str] | None) -> dict[str, str]:
    reasons: dict[str, str] = {}
    for tool in missing_tools() if missing is None else missing:
        binary = dependency_of(tool)
        reasons[tool] = f"缺少 {binary}" if binary else "外部依赖缺失"
    return reasons


def resolve_inventory(
    tools: Sequence[str],
    *,
    search: bool = False,
    exec_available: bool = True,
    missing: Iterable[str] | None = None,
) -> ToolInventory:
    wanted = list(tools)
    if search:
        wanted.append(SEARCH_TOOL_NAME)
    requested = set(wanted)
    reasons = {**_subprocess_reasons(exec_available), **_missing_reasons(missing)}
    unavailable = {tool: reason for tool, reason in reasons.items() if tool in requested}
    registered = tuple(tool for tool in wanted if tool not in unavailable)
    return ToolInventory(registered=registered, unavailable=unavailable)
