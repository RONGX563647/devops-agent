from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from agentscope.agent import Agent
from agentscope.message import Msg
from agentscope.middleware import MiddlewareBase

from devops_agent.memory import injected_note

_SOURCE_LABEL = {
    "git": "远端克隆",
    "worktree": "本地仓库的工作树",
    "local": "本地目录（原地引用）",
}


_STATE_NOTES = {
    "workspace_dirty": "宿主工作树有未提交改动，沙箱里只有已提交内容；"
    "回答代码状态时不要假设这些改动已经在沙箱里。",
    "sandbox_seed_behind": "沙箱没有追上宿主的新提交（有未回灌改动）；"
    "以沙箱当前内容为准，并提醒用户先同步。",
}

_UNBOUND = (
    "本轮没有绑定工作区，执行目录是部署默认目录 {workdir}。"
    "用户问「你在哪个工作区」时按这个事实回答：没有工作区绑定，"
    "目录里的内容就是这个目录的全部内容，不要假设别处还有一份副本。"
)

_BOUND = """本轮工作区：{name}（{source_label}）。
执行目录：{root}
{branch_line}{remote_line}shell 的工作目录与文件工具的路径基准都是这个目录；相对路径都基于它。
回答「你在哪 / 代码放在哪」时直接用上面的路径，不要凭印象换成别的目录，也不要说自己没有工作区。"""


_SANDBOX = """本轮工作区：{name}（{source_label}，远端沙箱）。
仓库位置（沙箱内）：{repo}
{tree_line}{state_line}{branch_line}{remote_line}宿主副本（你看不到，只在同步时用）：{root}
你的 shell 工作目录与文件工具路径基准是{exec_line}；相对于它的路径都基于它。
这是远端沙箱里的副本：宿主那份不在你的可写范围内，改动要经过一次回灌才出现在宿主。
沙箱内 git 的 origin 是本地 seed bundle，不是真实远端；不要尝试 push，改动通过回灌 patch 交付。
回答「你在哪 / 代码放在哪」时区分这两者，不要拿宿主路径当成自己的工作目录。"""


def _text(workspace: Any, name: str) -> str:
    return str(getattr(workspace, name, "") or "")


def _line(label: str, value: str) -> str:
    if not value:
        return ""
    return f"{label}：{value}\n"


def _label(workspace: Any) -> str:
    source = _text(workspace, "source")
    return _SOURCE_LABEL.get(source) or source or "未登记来源"


def _name(workspace: Any) -> str:
    return _text(workspace, "name") or _text(workspace, "id")


def _root(workspace: Any, workdir: str) -> str:
    return _text(workspace, "root_path") or workdir or "未知"


def _sandbox_cwd(execution: Any | None, workdir: str) -> str:
    tool_workdir = _text(execution, "tool_workdir") if execution is not None else ""
    return tool_workdir or workdir


def _state_line(workspace: Any) -> str:
    note = _STATE_NOTES.get(_text(workspace, "sandbox_error"), "")
    return f"注意：{note}\n" if note else ""


def workspace_brief(workspace: Any | None, workdir: str = "", execution: Any | None = None) -> str:
    if workspace is None:
        return _UNBOUND.format(workdir=workdir or "未知") if workdir else ""
    if _in_sandbox(workspace, execution):
        return _sandbox_brief(workspace, workdir, execution, _label(workspace))
    return _BOUND.format(
        name=_name(workspace),
        source_label=_label(workspace),
        root=_root(workspace, workdir),
        branch_line=_line("分支", _text(workspace, "branch")),
        remote_line=_line("远端", _text(workspace, "remote_url")),
    )


def _in_sandbox(workspace: Any, execution: Any | None) -> bool:
    if not _text(workspace, "repo_path"):
        return False
    if _text(workspace, "sandbox_state") in ("", "none"):
        return False
    return str(getattr(execution, "mode", "") or "") in ("", "opensandbox")


def _sandbox_brief(workspace: Any, workdir: str, execution: Any | None, label: str) -> str:
    repo = _text(workspace, "repo_path")
    cwd = _sandbox_cwd(execution, workdir)
    tree = cwd if cwd and cwd != repo else ""
    return _SANDBOX.format(
        name=_name(workspace),
        source_label=label,
        repo=repo,
        tree_line=_line("本会话工作树", tree),
        state_line=_state_line(workspace),
        branch_line=_line("分支", _text(workspace, "branch")),
        remote_line=_line("远端", _text(workspace, "remote_url")),
        root=_root(workspace, ""),
        exec_line=cwd or repo,
    )


class WorkspaceNoteMiddleware(MiddlewareBase):
    def __init__(self, brief: str = "") -> None:
        self._brief = brief

    def set_brief(self, brief: str) -> None:
        self._brief = brief

    async def on_model_call(
        self,
        agent: Agent,
        input_kwargs: dict[str, Any],
        next_handler: Callable[..., Awaitable[Any]],
    ) -> Any:
        if not self._brief:
            return await next_handler(**input_kwargs)
        messages: list[Msg] = list(input_kwargs.get("messages") or [])
        messages.append(injected_note(self._brief, kind="workspace"))
        return await next_handler(messages=messages)


__all__ = ["WorkspaceNoteMiddleware", "workspace_brief"]
