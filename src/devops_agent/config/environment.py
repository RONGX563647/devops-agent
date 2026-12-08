from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal, overload

Kind = Literal["str", "bool", "int", "float", "list", "pathlist"]
Scope = Literal["bootstrap", "runtime", "cluster", "secret"]


@dataclass(frozen=True, slots=True)
class EnvSpec:
    name: str
    kind: Kind = "str"
    default: str = ""
    secret: bool = False
    scope: Scope = "runtime"

    config_key: str = ""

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


ENV_SPECS: tuple[EnvSpec, ...] = (
    _spec("DEVOPS_AGENT_CONFIG_DIR", scope="bootstrap"),
    _spec("DEVOPS_AGENT_CONFIG_DB", scope="bootstrap"),
    _spec("DEVOPS_AGENT_CONFIG_MODE", default="db", scope="bootstrap", choices=("db", "file")),
    _spec("DEVOPS_AGENT_ENV_FILE", scope="bootstrap"),
    _spec("DEVOPS_AGENT_DB_PATH", scope="bootstrap"),
    _spec("DEVOPS_AGENT_ATTACHMENT_DIR", scope="bootstrap"),
    _spec("DEVOPS_AGENT_WORKDIR", scope="bootstrap"),
    _spec("DEVOPS_AGENT_WORKDIRS", kind="pathlist", scope="bootstrap"),
    _spec("DEVOPS_AGENT_WORKSPACE", scope="bootstrap"),
    _spec("DEVOPS_AGENT_API_KEY", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_BASE_URL", scope="cluster"),
    _spec("DEVOPS_AGENT_DEPLOY_BASE_URL", scope="cluster"),
    _spec("DEVOPS_AGENT_DEPLOY_TEST_AUTO_APPROVE", kind="bool", default="true", scope="cluster"),
    _spec("DEVOPS_AGENT_PROVIDER_KIND", scope="cluster"),
    _spec("DEVOPS_AGENT_DISCOVER", default="models", scope="cluster"),
    _spec("DEVOPS_AGENT_SEARCH_API_KEY", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_SANDBOX_OSB_API_KEY", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_SECRET_KEY", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_SECRET_KEY_FILE", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_GIT_SECRET", secret=True, scope="secret"),
    _spec("DEVOPS_AGENT_KEY_WORKBUDDY", secret=True, scope="secret"),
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


DYNAMIC_PREFIXES: tuple[str, ...] = ("DEVOPS_AGENT_KEY_",)

_TRUTHY = frozenset({"1", "true", "yes", "on"})


class UnknownEnv(RuntimeError):
    pass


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
    raw = _raw(name)
    if raw is None or raw == "":
        return default if default is not None else ""
    return raw


def env_optional(name: str) -> str | None:
    raw = _raw(name)
    if raw is None or raw == "":
        return None
    return raw


def parse_bool(raw: str) -> bool:
    return raw.strip().lower() in _TRUTHY


def parse_int(raw: str) -> int | None:
    try:
        return int(raw.strip())
    except ValueError:
        return None


def parse_float(raw: str) -> float | None:
    try:
        return float(raw.strip())
    except ValueError:
        return None


def parse_list(raw: str, *, sep: str = ",") -> list[str]:
    return [part.strip() for part in raw.split(sep) if part.strip()]


def env_bool(name: str, default: bool | None = None) -> bool:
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
    return env_list(name, sep=os.pathsep)


def env_secret(name: str) -> str:
    return env_str(name, "") or ""


def env_dynamic(name: str, default: str = "") -> str:
    if name in BY_NAME:
        return env_str(name, default)
    raw = os.environ.get(name)
    return default if raw is None or raw == "" else raw


def invalid_values() -> list[dict[str, str]]:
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
    return dict(os.environ)


def env_credentials_hint() -> dict[str, bool]:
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
