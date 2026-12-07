from __future__ import annotations

import os
import re
import shlex
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

from agentscope.message import TextBlock, ToolResultState
from agentscope.tool import ToolChunk, ToolMiddlewareBase

from devops_agent.permission import ALLOW, DENY, LAYER_GUARD, Decision, DecisionBuffer, paths

_PATH_PARAM: dict[str, str] = {
    "Read": "file_path",
    "Write": "file_path",
    "Edit": "file_path",
    "Glob": "path",
    "Grep": "path",
}
_WRITE_TOOLS = frozenset({"Write", "Edit"})

_DENIED = (
    "权限策略拒绝：{reason}。这是策略性拦截，不要重试同一调用——"
    "换一个路径或方案，并如实说明被拦的原因。"
)


def _with_grep_exclusions(input_kwargs: dict[str, Any]) -> dict[str, Any]:
    merged = dict(input_kwargs)
    merged["glob"] = " ".join(
        part for part in (merged.get("glob") or "", *paths.GREP_EXCLUSIONS) if part
    )
    return merged


class SensitivePathGuard(ToolMiddlewareBase):
    def __init__(
        self,
        *,
        workdir: str | Path,
        scope: str = "workspace",
        sink: DecisionBuffer | None = None,
        container: bool = False,
    ) -> None:

        self._real = not container
        self._workdir = Path(str(workdir)) if container else Path(os.path.realpath(str(workdir)))
        self._policy = paths.build_policy([self._workdir], real=self._real)

        self._within_root = scope == "readonly"

        self._sink = sink

    def _record_denied(self, tool_name: str, reason: str) -> None:
        if self._sink is None:
            return
        self._sink.record(Decision(behavior=DENY, layer=LAYER_GUARD, tool=tool_name, reason=reason))

    async def on_tool_call(  # type: ignore[override]
        self,
        tool: Any,
        input_kwargs: dict[str, Any],
        next_handler: Callable[..., AsyncGenerator[ToolChunk, None]],
    ) -> AsyncGenerator[ToolChunk, None]:
        verdict = self.verdict(tool.name, input_kwargs)
        if verdict.denied:
            self._record_denied(tool.name, verdict.reason)
            yield ToolChunk(
                content=[TextBlock(text=_DENIED.format(reason=verdict.reason))],
                state=ToolResultState.DENIED,
            )
            return
        if tool.name == "Grep":
            input_kwargs = _with_grep_exclusions(input_kwargs)
        async for chunk in next_handler(**input_kwargs):
            yield chunk

    def decision(self, tool_name: str, input_kwargs: dict[str, Any]) -> Decision:
        verdict = self.verdict(tool_name, input_kwargs)
        return Decision(
            behavior=DENY if verdict.denied else ALLOW,
            layer=LAYER_GUARD,
            tool=tool_name,
            reason=verdict.reason,
        )

    def verdict(self, tool_name: str, input_kwargs: dict[str, Any]) -> paths.Verdict:
        if tool_name == "Bash":
            return self._bash_verdict(str(input_kwargs.get("command") or ""))
        param = _PATH_PARAM.get(tool_name)
        if param is None:
            return paths.ALLOW
        raw = str(input_kwargs.get(param) or ".")
        return paths.check(
            raw,
            base=self._workdir,
            policy=self._policy,
            write=tool_name in _WRITE_TOOLS,
            within_root=self._within_root,
            real=self._real,
        )

    def _bash_verdict(self, command: str) -> paths.Verdict:
        check = (
            _conservative_find_tokens(command) if _destructive_find(command) else tokens(command)
        )
        for token in check:
            verdict = paths.check(
                token,
                base=self._workdir,
                policy=self._policy,
                write=False,
                real=self._real,
            )
            if verdict.denied:
                return verdict
        return paths.ALLOW


_SHELL_SEPARATORS = frozenset({";", "&&", "||", "|", "&", "\n"})

_OPERATOR_OPTIONS = frozenset({"-not", "-o", "-a", "!"})

_PATTERN_COMMANDS = frozenset({"grep", "egrep", "fgrep", "rg", "sed", "awk"})

_TEXT_COMMANDS = frozenset({"echo", "printf"})

_VALUE_OPTIONS = frozenset(
    {
        "-g",
        "--glob",
        "--iglob",
        "--exclude",
        "--exclude-dir",
        "--include",
        "-A",
        "-B",
        "-C",
        "--context",
        "-m",
        "--max-count",
        "-t",
        "--type",
        "-name",
        "-iname",
        "-regex",
        "-iregex",
        "-lname",
        "-ilname",
        "-size",
        "-type",
        "-xtype",
        "-maxdepth",
        "-mindepth",
        "-mtime",
        "-mmin",
        "-user",
        "-group",
        "-perm",
        "-links",
    }
)

_PATTERN_OPTIONS = frozenset({"-e", "--regexp", "--expression"})

_FILE_PATTERN_OPTIONS = frozenset({"-f", "--file"})

_GLOB_PATH_OPTIONS = frozenset({"-path", "-ipath", "-wholename"})

_FILE_VALUE_OPTIONS = frozenset({"-newer", "-anewer", "-cnewer"})
_REDIRECT_OPS = frozenset({">", ">>", "1>", "1>>", "2>", "2>>", "&>", "&>>", "<"})
_REDIRECT_RE = re.compile(r"^&?\d*(?:>>?|<)(.+)$")


def tokens(command: str) -> list[str]:
    parts = _split(command)
    out: list[str] = []
    current = ""
    pattern_seen = False
    redirect_next = False
    index = 0
    while index < len(parts):
        token = parts[index]
        if token in _SHELL_SEPARATORS:
            current, pattern_seen, redirect_next = "", False, False
            index += 1
            continue
        if not current:
            current = _command_name(token)
            index += 1
            continue
        handled, index, redirect_next = _redirect_step(
            token, parts, index, out, redirect_next=redirect_next
        )
        if handled:
            continue
        handled, index, pattern_seen = _option_step(
            token, current, parts, index, out, pattern_seen=pattern_seen
        )
        if handled:
            continue
        index, pattern_seen = _argument_step(token, current, index, out, pattern_seen=pattern_seen)
    return out


def _redirect_step(
    token: str,
    parts: list[str],
    index: int,
    out: list[str],
    *,
    redirect_next: bool,
) -> tuple[bool, int, bool]:
    if redirect_next:
        out.append(token)
        return True, index + 1, False

    if token in {"1>", "2>", "2>>"} and index + 1 < len(parts) and parts[index + 1] == "&":
        return True, index + 3, False
    if token in _REDIRECT_OPS:
        return True, index + 1, True
    target = _redirect_target(token)
    if target is None:
        return False, index, False
    if target:
        out.append(target)
    return True, index + 1, False


def _option_step(
    token: str,
    current: str,
    parts: list[str],
    index: int,
    out: list[str],
    *,
    pattern_seen: bool,
) -> tuple[bool, int, bool]:
    handled, new_index, supplied = _consume_option(token, current, parts, index, out)
    return handled, new_index, pattern_seen or supplied


def _argument_step(
    token: str,
    current: str,
    index: int,
    out: list[str],
    *,
    pattern_seen: bool,
) -> tuple[int, bool]:
    if current in _TEXT_COMMANDS:
        return index + 1, pattern_seen
    if current in _PATTERN_COMMANDS and not pattern_seen:
        return index + 1, True
    out.append(token)
    return index + 1, pattern_seen


_DESTRUCTIVE_FIND_ACTIONS = frozenset({"-delete", "-exec", "-execdir", "-ok", "-okdir"})


def _destructive_find(command: str) -> bool:
    parts = _split(command)
    return "find" in parts and any(item in _DESTRUCTIVE_FIND_ACTIONS for item in parts)


def _conservative_find_tokens(command: str) -> list[str]:
    return [item for item in _split(command) if item and not item.startswith("-")]


def _split(command: str) -> list[str]:
    lexer = shlex.shlex(command, posix=False, punctuation_chars=";&|")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return [_unquote(item) for item in lexer]
    except ValueError:
        return command.split()


def _unquote(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in "'\"":
        return token[1:-1]
    return token


def _command_name(token: str) -> str:
    return token.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _redirect_target(token: str) -> str | None:
    if token in _REDIRECT_OPS:
        return None
    match = _REDIRECT_RE.match(token)
    if match is None:
        return None
    target = match.group(1)
    return "" if target.startswith("&") else target


def _is_glob(value: str) -> bool:
    return any(char in value for char in "*?[")


_AWK_VALUE_OPTIONS = frozenset({"-F", "--field-separator", "-v", "--assign"})


def _consume_option(
    token: str, current: str, parts: list[str], index: int, out: list[str]
) -> tuple[bool, int, bool]:
    if not token.startswith("-") or token == "-":
        return False, index, False
    if token in _OPERATOR_OPTIONS:
        return True, index + 1, False
    if current == "awk" and token in _AWK_VALUE_OPTIONS:
        return True, index + 2, False
    name, sep, attached = token.partition("=")
    if sep:
        return _consume_attached(name, attached, index, out)
    value = parts[index + 1] if index + 1 < len(parts) else ""
    return _consume_separated(token, value, index, out)


def _consume_attached(
    name: str, attached: str, index: int, out: list[str]
) -> tuple[bool, int, bool]:
    supplied = name in _PATTERN_OPTIONS or name in _FILE_PATTERN_OPTIONS
    if attached and _option_value_is_path(name, attached):
        out.append(attached)
    return True, index + 1, supplied


def _consume_separated(
    token: str, value: str, index: int, out: list[str]
) -> tuple[bool, int, bool]:
    if token in _PATTERN_OPTIONS:
        return True, index + 2, True
    if token in _FILE_PATTERN_OPTIONS:
        return _append_value(value, index, out, supplied=True)
    if token in _GLOB_PATH_OPTIONS:
        if value and not _is_glob(value):
            out.append(value)
        return True, index + 2, False
    if token in _FILE_VALUE_OPTIONS:
        return _append_value(value, index, out, supplied=False)
    if token in _VALUE_OPTIONS:
        return True, index + 2, False
    return True, index + 1, False


def _append_value(
    value: str, index: int, out: list[str], *, supplied: bool
) -> tuple[bool, int, bool]:
    if value:
        out.append(value)
    return True, index + 2, supplied


def _option_value_is_path(name: str, value: str) -> bool:
    if name in _FILE_PATTERN_OPTIONS or name in _FILE_VALUE_OPTIONS:
        return True
    return name in _GLOB_PATH_OPTIONS and not _is_glob(value)


def build_guard(
    workdir: str | Path,
    scope: str,
    sink: DecisionBuffer | None = None,
    *,
    container: bool = False,
) -> SensitivePathGuard:
    return SensitivePathGuard(workdir=workdir, scope=scope, sink=sink, container=container)
