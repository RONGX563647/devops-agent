from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from devops_agent.config import env_str
from devops_agent.contract import GITOPS_TOOL_NAMES, READONLY_TOOL_NAMES, WRITE_TOOL_NAMES
from devops_agent.permission import paths

READONLY_TOOLS: tuple[str, ...] = READONLY_TOOL_NAMES

WRITE_TOOLS: tuple[str, ...] = WRITE_TOOL_NAMES

GITOPS_TOOLS: tuple[str, ...] = GITOPS_TOOL_NAMES


@dataclass(frozen=True, slots=True)
class PermissionProfile:
    key: str
    label: str

    mode: str
    tools: tuple[str, ...]

    fallback: str
    note: str

    scope: str = "workspace"

    net: bool | None = None

    @property
    def can_write(self) -> bool:
        return bool(set(self.tools) & set(WRITE_TOOLS))


PROFILES: dict[str, PermissionProfile] = {
    "readonly": PermissionProfile(
        key="readonly",
        label="只读",
        mode="explore",
        tools=READONLY_TOOLS,
        fallback="deny",
        note="只能读工作区内的文件、跑只读命令；被拦的调用直接拒绝，不打断你。",
        scope="readonly",
    ),
    "workspace": PermissionProfile(
        key="workspace",
        label="工作区可写",
        mode="accept_edits",
        tools=READONLY_TOOLS + WRITE_TOOLS + GITOPS_TOOLS,
        fallback="ask",
        note="可在工作区内建/删/改文件，也能推送功能分支、创建 PR（每次都会先问你）；"
        "越界操作会先弹卡片问你。",
    ),
    "execute": PermissionProfile(
        key="execute",
        label="可执行",
        mode="accept_edits",
        tools=READONLY_TOOLS + WRITE_TOOLS + GITOPS_TOOLS,
        fallback="ask",
        note="工作区权限 + 白名单命令（pytest / npm run 等）与推送 / 建 PR；越界仍会先问。",
    ),
    "unrestricted": PermissionProfile(
        key="unrestricted",
        label="全放开",
        mode="bypass",
        tools=READONLY_TOOLS + WRITE_TOOLS + GITOPS_TOOLS,
        fallback="hard_deny",
        note="不再逐次询问，只剩 deny_rules 兜底：挡不住脚本级破坏，别在生产用。",
        scope="container",
    ),
    "auto": PermissionProfile(
        key="auto",
        label="无人值守",
        mode="dont_ask",
        tools=READONLY_TOOLS + WRITE_TOOLS,
        fallback="deny",
        note="给定时任务用：工作区内可读写，越界一律拒绝且不弹确认（因为没人在）。",
        net=False,
    ),
}


DEFAULT_PROFILE_KEY = "workspace"


DEFAULT_AVAILABLE: tuple[str, ...] = (
    "readonly",
    "workspace",
    "execute",
    "auto",
    "unrestricted",
)


SAFETY_ORDER: tuple[str, ...] = ("readonly", "workspace", "execute", "auto", "unrestricted")


SCOPE_ORDER: dict[str, int] = {"readonly": 0, "workspace": 1, "container": 2}


ALLOW_PREFIXES: dict[str, tuple[str, ...]] = {
    "execute": (
        "pytest:*",
        "python -m pytest:*",
        "python -m ruff:*",
        "python -m mypy:*",
        "npm run:*",
        "npm test:*",
        "npm ci:*",
        "npm install:*",
        "cargo:*",
        "go test:*",
        "go build:*",
    ),
}


@dataclass(frozen=True, slots=True)
class Rule:
    tool: str
    pattern: str | None
    behavior: str = "deny"
    source: str = "builtin"
    scope: str = "readonly"


INTERPRETER_FLAGS: tuple[str, ...] = (
    "python -c",
    "python3 -c",
    "py -c",
    "bash -c",
    "sh -c",
    "node -e",
    "perl -e",
    "ruby -e",
    "pwsh -c",
    "powershell -c",
)


DANGER_COMMANDS: tuple[str, ...] = (
    "rm -rf",
    "rm -fr",
    "mkfs",
    "dd if=",
    ":(){",
    "shutdown",
    "reboot",
    "chmod -R 777",
    "chmod -R 0777",
    "> /dev/sd",
)


_FILE_TOOLS: tuple[str, ...] = ("Read", "Write", "Edit")

_DIR_TOOLS: tuple[str, ...] = ("Read", "Write", "Edit", "Glob", "Grep")

_WRITE_DIR_TOOLS: tuple[str, ...] = ("Write", "Edit")


def _file_rules(name: str) -> list[Rule]:
    return [Rule(tool=tool, pattern=p) for p in paths.file_patterns(name) for tool in _FILE_TOOLS]


def _dir_rules(name: str, tools: tuple[str, ...]) -> list[Rule]:
    return [Rule(tool=tool, pattern=p) for p in paths.dir_glob_patterns(name) for tool in tools]


def _deny_rules() -> tuple[Rule, ...]:
    rules: list[Rule] = []
    for name in sorted(paths.SENSITIVE_FILES):
        rules.extend(_file_rules(name))
    for name in sorted(paths.SENSITIVE_DIRS):
        rules.extend(_dir_rules(name, _DIR_TOOLS))

    for name in sorted(paths.WRITE_ONLY_DIRS):
        rules.extend(_dir_rules(name, _WRITE_DIR_TOOLS))
    rules.extend(
        Rule(tool="Bash", pattern=pattern, scope="container")
        for pattern in DANGER_COMMANDS + INTERPRETER_FLAGS
    )
    return tuple(rules)


BUILTIN_DENY: tuple[Rule, ...] = _deny_rules()

AVAILABLE_ENV = "DEVOPS_AGENT_PERMISSION_PROFILES"
DEFAULT_ENV = "DEVOPS_AGENT_DEFAULT_PROFILE"


class UnknownProfile(ValueError):
    pass


def _split(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@lru_cache(maxsize=8)
def _keys_from(raw: str | None) -> tuple[str, ...]:
    names = _split(raw) if raw else list(DEFAULT_AVAILABLE)
    return tuple(name for name in names if name in PROFILES)


def available_keys() -> tuple[str, ...]:
    return _keys_from(env_str(AVAILABLE_ENV))


def available() -> list[PermissionProfile]:
    return [PROFILES[key] for key in available_keys()]


def default_profile() -> PermissionProfile:
    name = env_str(DEFAULT_ENV) or DEFAULT_PROFILE_KEY
    allowed = available_keys()
    if name in allowed:
        return PROFILES[name]
    for key in SAFETY_ORDER:
        if key in allowed:
            return PROFILES[key]
    return PROFILES["readonly"]


def resolve(name: str | None) -> PermissionProfile:
    if not name:
        return default_profile()
    if name not in available_keys():
        raise UnknownProfile(name)
    return PROFILES[name]
