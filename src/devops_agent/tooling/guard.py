"""敏感路径守卫 —— 权限引擎判不到的那一半（工具中间件，命令式）。

为什么需要这一层（实测见 docs/specs/0010）：permission 引擎拿到的是「一串
`rule_content` + 工具自己实现的 `match_rule`」，语义被钉死成子串或 fnmatch：
`.git/config` 的相对形式所有 glob 候选都漏、`.ENV` 因大小写全漏。中间件拿到的是
**结构化入参 + 真实文件系统**，是唯一能做 realpath 归一化的位置。

两层分工：

- 文件工具（Read/Write/Edit/Glob/Grep）：声明式 glob 规则 + 本中间件共同防御；
  缺任一层的具体漏洞见 docs/specs/0010。
- Bash：**声明式层不生成敏感路径规则**。字符串/glob 匹配无法区分「路径参数」与
  「grep 模式 / find 排除模式」，会把 `grep -e '.env'`、`find -not -path
  '*/.git/*'` 整条拒绝；因此 Bash 的路径语义统一由这里的分词判定负责。
  危险命令（`rm -rf` / `python -c` 等）仍由声明式层负责。

挂载点固定在 `tools/catalog.build_toolkit_for`：漏挂一次就有一条绕过路径，
「安全默认」必须是默认，而不是调用方记得传。

分工边界：Bash 的 AST 级危险命令分析仍由框架的 `Bash.check_permissions` 负责
（它返回 ASK，dont_ask 档会转 DENY）；这里只做「命令里出现敏感路径 token」的拦截。
"""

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

# 各工具里承载路径的参数名；Bash 走命令分词，不在这里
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


class SensitivePathGuard(ToolMiddlewareBase):
    """在工具执行前做一次路径归一化判定，命中即返回 DENIED 且不调用工具。"""

    def __init__(
        self,
        *,
        workdir: str | Path,
        scope: str = "workspace",
        sink: DecisionBuffer | None = None,
        container: bool = False,
    ) -> None:
        # 容器路径在宿主上不存在：`realpath("/workspace/repo")` 在 Windows 上会
        # 变成 `\workspace\repo`，之后任何「在工作区内」的比较都对不上。
        self._real = not container
        self._workdir = Path(str(workdir)) if container else Path(os.path.realpath(str(workdir)))
        self._policy = paths.build_policy([self._workdir], real=self._real)
        # 只有只读档把「工作区内」当成硬边界；其余档位的边界由 permission 的
        # working_directories + 兜底动作表达（ask / deny），不必在这里重复。
        self._within_root = scope == "readonly"
        # 拦截决策的统一出口：运行时 drain 成 PERMISSION_DECISION 事件。
        self._sink = sink

    async def on_tool_call(  # type: ignore[override]
        self,
        tool: Any,
        input_kwargs: dict[str, Any],
        next_handler: Callable[..., AsyncGenerator[ToolChunk, None]],
    ) -> AsyncGenerator[ToolChunk, None]:
        """判定 → 放行（Grep 顺带注入排除）或直接返回 DENIED。"""
        verdict = self.verdict(tool.name, input_kwargs)
        if verdict.denied and self._sink is not None:
            self._sink.record(
                Decision(
                    behavior=DENY,
                    layer=LAYER_GUARD,
                    tool=tool.name,
                    reason=verdict.reason,
                )
            )
        if verdict.denied:
            yield ToolChunk(
                content=[TextBlock(text=_DENIED.format(reason=verdict.reason))],
                state=ToolResultState.DENIED,
            )
            return
        if tool.name == "Grep":
            # 不拒绝整个搜索，只排除敏感文件：拒绝对「搜一个关键词」来说太粗，
            # 而结果里带出 .env 内容才是真正要防的。
            input_kwargs = dict(input_kwargs)
            input_kwargs["glob"] = " ".join(
                part for part in (input_kwargs.get("glob") or "", *paths.GREP_EXCLUSIONS) if part
            )
        async for chunk in next_handler(**input_kwargs):
            yield chunk

    def decision(self, tool_name: str, input_kwargs: dict[str, Any]) -> Decision:
        """把一次判定转成统一决策形状（放行也返回，便于调用方记录/断言）。"""
        verdict = self.verdict(tool_name, input_kwargs)
        return Decision(
            behavior=DENY if verdict.denied else ALLOW,
            layer=LAYER_GUARD,
            tool=tool_name,
            reason=verdict.reason,
        )

    def verdict(self, tool_name: str, input_kwargs: dict[str, Any]) -> paths.Verdict:
        """对一次工具调用做判定（独立成方法，便于不起完整 toolkit 的单测）。"""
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
        """逐 token 判定命令里出现的路径。

        只做敏感路径判定，不做工作区边界：`/bin/sh`、`/usr/bin/env` 这类绝对路径
        是正常执行的一部分，按根边界判会把只读档直接打废。真正的边界靠容器/沙箱，
        这在 `governance/model.py` 的产品定位里已经写清。

        `find ... -delete/-exec` 是破坏性命令：退回「所有非选项 token 都当路径」
        的保守口径。否则 `find . -path '*/.git/*' -delete` 会因为模式参数被跳过
        而漏拦；非破坏性的 `find -name/-path` 仍然只查真实路径。
        """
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
# find 的逻辑运算符不消费下一个 token；`-a` / `-o` 同时也是 grep 的 flag。
_OPERATOR_OPTIONS = frozenset({"-not", "-o", "-a", "!"})
# 第一个位置参数是「模式」而不是路径的命令（sed/awk 的脚本同理）。
_PATTERN_COMMANDS = frozenset({"grep", "egrep", "fgrep", "rg", "sed", "awk"})
# 位置参数是纯文本、不是路径的命令；重定向目标仍单独检查。
_TEXT_COMMANDS = frozenset({"echo", "printf"})
# 选项值不是路径，跳过即可（不改变「模式是否已出现」的状态）。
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
# 选项值本身是「模式」：消费掉它，并标记模式已出现。
_PATTERN_OPTIONS = frozenset({"-e", "--regexp", "--expression"})
# 选项值是一个真实文件路径：既要检查，也要标记模式已出现（grep -f / sed -f）。
_FILE_PATTERN_OPTIONS = frozenset({"-f", "--file"})
# 选项值可能是路径也可能是 glob：没有通配符时才按路径检查。
_GLOB_PATH_OPTIONS = frozenset({"-path", "-ipath", "-wholename"})
# 选项值是真实路径，但不是模式文件（-newer 的参照文件）。
_FILE_VALUE_OPTIONS = frozenset({"-newer", "-anewer", "-cnewer"})
_REDIRECT_OPS = frozenset({">", ">>", "1>", "1>>", "2>", "2>>", "&>", "&>>", "<"})
_REDIRECT_RE = re.compile(r"^&?\d*(?:>>?|<)(.+)$")


def tokens(command: str) -> list[str]:
    """从 shell 命令里挑出**可能被当成路径**的 token。

    旧实现把所有非 `-` token 都当路径，于是：
    - `grep -v '^./.git'` 的**模式** `^./.git` 被判成 `.git` 目录；
    - `find . -not -path '*/.git/*'` 的**排除模式** `*/.git/*` 被判成 `.git` 目录；
    - `find . -name '*.pem'` 的搜索模式也被当成敏感文件。

    这些都是「命令里提到敏感路径」而不是「访问敏感路径」。这里按命令结构跳过
    模式参数、非路径选项值、echo/printf 的文本参数，只保留真正的路径位置；
    重定向目标仍然检查（`echo x > .env` 不能漏）。AST 级分析仍由框架负责。
    """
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
    """处理重定向；返回 `(是否消费, 新下标, 下一个 token 是否是重定向目标)`。"""
    if redirect_next:
        out.append(token)
        return True, index + 1, False
    # `2>&1` 被 punctuation_chars 拆成 `2>` `&` `1`：不是文件重定向。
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
    """处理选项；返回 `(是否消费, 新下标, 模式是否已出现)`。"""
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
    """处理位置参数；只保留真正的路径，跳过文本/模式参数。"""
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
    """破坏性 find：所有非选项 token 都按路径检查，宁可误杀不可漏拦。"""
    return [item for item in _split(command) if item and not item.startswith("-")]


def _split(command: str) -> list[str]:
    """按 shell 元字符切词，保留 Windows 反斜杠路径。

    `posix=True` 会把 `C:\\repo\\.env` 的 `\\` 当转义吃掉，Windows 路径就永远
    匹配不到 `.env`；改用 `posix=False` 再剥掉包裹 token 的引号。反斜杠在
    `paths.normalize` 里本来就会统一成 `/`，所以 Windows 路径语义不受影响。
    """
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
    """`2>/dev/null` → `/dev/null`；纯 fd 复制（`&` 开头）不返回目标。"""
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
    """处理选项 token；返回 `(是否消费, 新下标, 是否已提供模式)`。"""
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
    """`--opt=value`：value 已跟在选项里，不需要消费下一个 token。"""
    supplied = name in _PATTERN_OPTIONS or name in _FILE_PATTERN_OPTIONS
    if attached and _option_value_is_path(name, attached):
        out.append(attached)
    return True, index + 1, supplied


def _consume_separated(
    token: str, value: str, index: int, out: list[str]
) -> tuple[bool, int, bool]:
    """`--opt value`：按选项类型决定是否把 value 当路径检查。"""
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
    """`--opt=value` 里的 value 是否应当按路径检查。"""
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
    """装配入口：`build_toolkit_for` 与档案装配共用同一份构造参数。

    `container=True` 表示 `workdir` 是容器/沙箱内路径（`/workspace`、
    `/workspace/repo`），不做 realpath —— 见 `SensitivePathGuard.__init__`。
    """
    return SensitivePathGuard(workdir=workdir, scope=scope, sink=sink, container=container)
