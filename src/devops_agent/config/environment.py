"""环境变量的唯一读取入口 —— 声明、解析、脱敏都在这里。

为什么需要 Broker：业务模块原先直接 `os.environ.get(...)`，问题不是多写几行，
而是三件事无法回答/无法保证：

1. **有哪些变量**：`DEVOPS_AGENT_*` 有 50+ 个，只有 17 个进了配置库的
   `ENV_OVERLAY`，其余既不会在面板锁定，也不会在 `/health` 出现；
2. **怎么解析**：`== "1"`、`in {"1","true","yes","on"}`、空串当作未设置——
   同一个布尔量在不同模块里语义不同；
3. **能不能读**：密钥变量一旦被随手 `logger.info`，泄漏面就是整份日志。

本模块把这三件事变成声明 `ENV_SPECS` + 一个统一的 `env_*` 读取函数。业务模块
只能通过这里取值；`scripts/check_env_reads.py` 用 AST 禁止其它地方出现
`os.environ`。少数**动态名**（`providers.yaml` 的 `env:NAME` 引用、旧版
`DEVOPS_AGENT_KEY_*`）走 `env_dynamic`：它们不属于固定声明表，但同样只能从
这里读。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal, overload

Kind = Literal["str", "bool", "int", "float", "list", "pathlist"]
Scope = Literal["bootstrap", "runtime", "cluster", "secret"]


@dataclass(frozen=True, slots=True)
class EnvSpec:
    """一个环境变量的声明：形状、默认值、是否密钥、对应哪个配置键。"""

    name: str
    kind: Kind = "str"
    default: str = ""
    secret: bool = False
    scope: Scope = "runtime"
    # 非空表示它覆盖某个配置键（`memory.enabled` 这类点号路径）
    config_key: str = ""
    # 仅用于面板展示的可选值；非法值在 Broker 里表现为「未设置」并记入 invalid
    choices: tuple[str, ...] = ()


def _spec(
    name: str,
    kind: Kind = "str",
    default: str = "",
    *,
    secret: bool = False,
    scope: Scope = "runtime",
    config_key: str = "",
    choices: tuple[str, ...] = (),
) -> EnvSpec:
    return EnvSpec(name, kind, default, secret, scope, config_key, choices)


# 声明表是**唯一**的 env 清单。加变量必须先加这里，否则 `env_str` 直接报错。
ENV_SPECS: tuple[EnvSpec, ...] = (
    # --- 进程引导（必须先于其余配置生效）--------------------------------
    _spec("DEVOPS_AGENT_CONFIG_DIR", scope="bootstrap"),
    _spec("DEVOPS_AGENT_CONFIG_DB", scope="bootstrap"),
    _spec("DEVOPS_AGENT_CONFIG_MODE", default="db", scope="bootstrap", choices=("db", "file")),
    _spec("DEVOPS_AGENT_ENV_FILE", scope="bootstrap"),
    _spec("DEVOPS_AGENT_DB_PATH", scope="bootstrap"),
    _spec("DEVOPS_AGENT_ATTACHMENT_DIR", scope="bootstrap"),
    _spec("DEVOPS_AGENT_WORKDIR", scope="bootstrap"),
    _spec("DEVOPS_AGENT_WORKDIRS", kind="pathlist", scope="bootstrap"),
    _spec("DEVOPS_AGENT_WORKSPACE", scope="bootstrap"),
    # --- 凭据（只读、脱敏）---------------------------------------------
    _spec("DEVOPS_AGENT_API_KEY", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_BASE_URL", scope="cluster"),
    _spec("DEVOPS_AGENT_PROVIDER_KIND", scope="cluster"),
    _spec("DEVOPS_AGENT_DISCOVER", default="models", scope="cluster"),
    _spec("DEVOPS_AGENT_SEARCH_API_KEY", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_SANDBOX_OSB_API_KEY", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_SECRET_KEY", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_SECRET_KEY_FILE", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_GIT_SECRET", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_KEY_WORKBUDDY", secret=True, scope="secret"),
    # --- 运行时开关 -----------------------------------------------------
    _spec("DEVOPS_AGENT_MODEL", config_key="model.name"),
    _spec("DEVOPS_AGENT_DOMAIN", default="debug"),
    _spec("DEVOPS_AGENT_ENABLE_SEARCH", kind="bool", default="0"),
    _spec("DEVOPS_AGENT_SEARCH_MODE"),
    _spec("DEVOPS_AGENT_SEARCH_ENDPOINT"),
    _spec("DEVOPS_AGENT_SEARCH_FORCED", kind="bool", default="0"),
    _spec("DEVOPS_AGENT_ALLOW_REMOTE_FETCH", kind="bool", default="0"),
    _spec("DEVOPS_AGENT_JUDGE_MODEL"),
    _spec("DEVOPS_AGENT_OPENJUDGE_ONLINE", kind="bool", default="0"),
    _spec("DEVOPS_AGENT_OPENJUDGE_OVERLAY"),
    _spec("DEVOPS_AGENT_OPENJUDGE_DB_PATH"),
    _spec("DEVOPS_AGENT_OPENJUDGE_USD_PER_1K", kind="float", default="0"),
    _spec("DEVOPS_AGENT_GIT_TIMEOUT", kind="int", default="120"),
    _spec("DEVOPS_AGENT_PERMISSION_PROFILES", kind="list"),
    _spec("DEVOPS_AGENT_DEFAULT_PROFILE"),
    # --- 配置覆盖（会进 ENV_OVERLAY，见 registry.py）--------------------
    _spec("DEVOPS_AGENT_MEMORY_ENABLED", kind="bool", config_key="memory.enabled"),
    _spec("DEVOPS_AGENT_MEMORY_USER_ID", config_key="memory.user_id"),
    _spec(
        "DEVOPS_AGENT_MEMORY_BACKEND",
        config_key="memory.long_term.backend",
        choices=("auto", "mem0", "agentic", "local", "off"),
    ),
    _spec(
        "DEVOPS_AGENT_MEMORY_SCOPE",
        config_key="memory.long_term.scope",
        choices=("session", "user", "workspace"),
    ),
    _spec("DEVOPS_AGENT_CAPABILITY_ENABLED", kind="bool", config_key="capability.enabled"),
    _spec(
        "DEVOPS_AGENT_CAPABILITY_ALLOW_LOCAL_EXEC",
        kind="bool",
        config_key="capability.allow_local_exec",
    ),
    _spec(
        "DEVOPS_AGENT_CAPABILITY_ALLOW_PATH_IMPORT",
        kind="bool",
        config_key="capability.allow_path_import",
    ),
    _spec(
        "DEVOPS_AGENT_SANDBOX_MODE",
        config_key="sandbox.mode",
        choices=("local", "docker", "opensandbox", "auto"),
    ),
    _spec("DEVOPS_AGENT_SANDBOX_REQUIRED", kind="bool", config_key="sandbox.required"),
    _spec(
        "DEVOPS_AGENT_SANDBOX_OSB_DOMAIN",
        config_key="sandbox.opensandbox.domain",
    ),
    _spec("DEVOPS_AGENT_SANDBOX_OSB_IMAGE", config_key="sandbox.opensandbox.image"),
    _spec(
        "DEVOPS_AGENT_SANDBOX_OSB_PROTOCOL",
        config_key="sandbox.opensandbox.protocol",
        choices=("http", "https"),
    ),
    _spec("DEVOPS_AGENT_WORKSPACES_ENABLED", kind="bool", config_key="workspace.enabled"),
    _spec("DEVOPS_AGENT_WORKSPACE_ROOT", config_key="workspace.root"),
    _spec(
        "DEVOPS_AGENT_WORKSPACE_ALLOW_LOCAL",
        kind="bool",
        config_key="workspace.allow_local_import",
    ),
    _spec(
        "DEVOPS_AGENT_WORKSPACE_LOCAL_ROOTS",
        kind="list",
        config_key="workspace.allowed_local_roots",
    ),
    _spec("DEVOPS_AGENT_WORKSPACE_ALLOW_GIT", kind="bool", config_key="workspace.allow_git_import"),
)

BY_NAME: dict[str, EnvSpec] = {spec.name: spec for spec in ENV_SPECS}

# 动态名：`providers.yaml` 的 `env:NAME` 与旧版 `DEVOPS_AGENT_KEY_*`。
# 它们无法枚举，但仍只能通过 `env_dynamic` 读取（同样受 AST 门禁约束）。
DYNAMIC_PREFIXES: tuple[str, ...] = ("DEVOPS_AGENT_KEY_",)

_TRUTHY = frozenset({"1", "true", "yes", "on"})


class UnknownEnv(RuntimeError):
    """读取了未声明的变量：属于编程错误，不是运行时缺配置。"""


def spec_of(name: str) -> EnvSpec:
    spec = BY_NAME.get(name)
    if spec is None:
        raise UnknownEnv(f"环境变量未声明：{name}（先加到 config/environment.py 的 ENV_SPECS）")
    return spec


def _raw(name: str) -> str | None:
    spec = BY_NAME.get(name)
    if spec is None:
        if any(name.startswith(prefix) for prefix in DYNAMIC_PREFIXES):
            return os.environ.get(name)
        raise UnknownEnv(f"环境变量未声明：{name}")
    return os.environ.get(name)


@overload
def env_str(name: str) -> str: ...


@overload
def env_str(name: str, default: str) -> str: ...


def env_str(name: str, default: str | None = None) -> str:
    """读原始字符串；空串与未设置都按「没给值」处理，返回空串。

    永远返回 `str`（不为 None）：调用点几乎总是在做 `.strip()` 或拼路径，
    让每个调用点写 `or ""` 只会把噪声铺满业务代码。真的需要区分「未设置」时用
    `env_dynamic` 的 None 语义或直接问 `os.environ` 之外的声明表。
    """
    raw = _raw(name)
    if raw is None or raw == "":
        return default if default is not None else ""
    return raw


def env_optional(name: str) -> str | None:
    """读原始字符串，**未设置时返回 None**（与 `os.environ.get` 同形）。

    只在真的要区分「没设」与「设成空串」时用：例如「显式设为 0」与「没设置」
    是两种意图（`DEVOPS_AGENT_SEARCH_FORCED`）。其余场合一律用 `env_str`。
    """
    raw = _raw(name)
    if raw is None or raw == "":
        return None
    return raw


def parse_bool(raw: str) -> bool:
    """把环境变量原文解析成布尔：`1/true/yes/on` 为真。"""
    return raw.strip().lower() in _TRUTHY


def parse_int(raw: str) -> int | None:
    """解析整数；非法返回 None（调用方按「视为未设置」处理）。"""
    try:
        return int(raw.strip())
    except ValueError:
        return None


def parse_float(raw: str) -> float | None:
    """解析浮点；非法返回 None。"""
    try:
        return float(raw.strip())
    except ValueError:
        return None


def parse_list(raw: str, *, sep: str = ",") -> list[str]:
    """按分隔符拆列表；空项丢弃。"""
    return [part.strip() for part in raw.split(sep) if part.strip()]


def env_bool(name: str, default: bool | None = None) -> bool:
    """统一布尔语义：`1/true/yes/on`；空串或非法值返回默认。"""
    raw = _raw(name)
    if raw is None or raw.strip() == "":
        return default if default is not None else spec_of(name).default in _TRUTHY
    return parse_bool(raw)


def env_int(name: str, default: int | None = None) -> int:
    raw = _raw(name)
    if raw is None or raw.strip() == "":
        if default is not None:
            return default
        try:
            return int(spec_of(name).default or 0)
        except ValueError:
            return 0
    parsed = parse_int(raw)
    return parsed if parsed is not None else (default if default is not None else 0)


def env_float(name: str, default: float | None = None) -> float:
    raw = _raw(name)
    if raw is None or raw.strip() == "":
        try:
            return default if default is not None else float(spec_of(name).default or 0)
        except ValueError:
            return 0.0
    parsed = parse_float(raw)
    return parsed if parsed is not None else (default if default is not None else 0.0)


def env_list(name: str, default: tuple[str, ...] = (), *, sep: str = ",") -> list[str]:
    raw = _raw(name)
    if raw is None or raw.strip() == "":
        return list(default)
    return parse_list(raw, sep=sep)


def env_paths(name: str) -> list[str]:
    """按 `os.pathsep` 拆分的路径列表（Windows `;` / POSIX `:`）。"""
    return env_list(name, sep=os.pathsep)


def env_secret(name: str) -> str:
    """读密钥变量；调用方不得把返回值写进日志/异常/响应。"""
    return env_str(name, "") or ""


def env_dynamic(name: str, default: str = "") -> str:
    """动态名（provider 的 `env:NAME`、旧版 `DEVOPS_AGENT_KEY_*`）。

    与 `env_str` 一样永远返回 `str`：未设置时是空串，调用点用 `or None` 表达
    「没有这个值」即可。
    """
    if name in BY_NAME:
        return env_str(name, default)
    raw = os.environ.get(name)
    return default if raw is None or raw == "" else raw


def invalid_values() -> list[dict[str, str]]:
    """类型非法、且不是空串的变量：由 /health.config.env 与 doctor 暴露。"""
    out: list[dict[str, str]] = []
    for spec in ENV_SPECS:
        raw = os.environ.get(spec.name)
        if raw is None or raw.strip() == "":
            continue
        if spec.kind in ("int", "float"):
            try:
                float(raw)
            except ValueError:
                out.append({"name": spec.name, "kind": spec.kind, "value": raw})
        elif spec.choices and raw.strip() not in spec.choices:
            out.append({"name": spec.name, "kind": "choice", "value": raw})
    return out


def snapshot(*, include_values: bool = False) -> list[dict[str, object]]:
    """变量清单：名称、是否设置、是否密钥、作用域；值默认脱敏。"""
    rows: list[dict[str, object]] = []
    for spec in ENV_SPECS:
        raw = os.environ.get(spec.name)
        value: object = ""
        if raw is not None and raw != "":
            value = "******" if spec.secret else raw
            if include_values and not spec.secret:
                value = parse_value(spec)
        rows.append(
            {
                "name": spec.name,
                "config_key": spec.config_key,
                "kind": spec.kind,
                "scope": spec.scope,
                "secret": spec.secret,
                "set": raw is not None and raw != "",
                "value": value,
            }
        )
    return rows


def parse_value(spec: EnvSpec) -> object:
    """按声明把当前值解析成 JSON 友好类型（doctor/面板展示用）。"""
    if spec.kind == "bool":
        return env_bool(spec.name)
    if spec.kind == "int":
        return env_int(spec.name)
    if spec.kind == "float":
        return env_float(spec.name)
    if spec.kind == "list":
        return env_list(spec.name)
    if spec.kind == "pathlist":
        return env_paths(spec.name)
    return env_str(spec.name, "")


def process_env() -> dict[str, str]:
    """整份进程环境的**副本**：只用于交给子进程，不用于读取某个配置键。

    单独开这个口子是为了让 `git` 之类需要继承环境的调用点不必直接写
    `os.environ`；它们不解析、不记录、也不把值带进响应。
    """
    return dict(os.environ)


def env_credentials_hint() -> dict[str, bool]:
    """只回答「配没配」，不返回值：启动期判断是否走真实模型用。"""
    return {spec.name: bool(os.environ.get(spec.name)) for spec in ENV_SPECS if spec.secret}


__all__ = [
    "BY_NAME",
    "DYNAMIC_PREFIXES",
    "ENV_SPECS",
    "EnvSpec",
    "UnknownEnv",
    "env_bool",
    "env_credentials_hint",
    "env_dynamic",
    "env_float",
    "env_int",
    "env_list",
    "env_optional",
    "env_paths",
    "env_secret",
    "env_str",
    "invalid_values",
    "parse_bool",
    "parse_float",
    "parse_int",
    "parse_list",
    "parse_value",
    "process_env",
    "snapshot",
    "spec_of",
]
