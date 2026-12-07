from __future__ import annotations

import os
import posixpath
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from agentscope.permission import (
    AdditionalWorkingDirectory,
    PermissionBehavior,
    PermissionContext,
    PermissionEngine,
    PermissionMode,
    PermissionRule,
)

from devops_agent.config import env_str
from devops_agent.permission.model import (
    ALLOW_PREFIXES,
    BUILTIN_DENY,
    SCOPE_ORDER,
    PermissionProfile,
    Rule,
)

WORKDIRS_ENV = "DEVOPS_AGENT_WORKDIRS"


def _to_rule_map(rules: Iterable[Rule]) -> dict[str, list[PermissionRule]]:
    buckets: dict[str, list[PermissionRule]] = {}
    for rule in rules:
        buckets.setdefault(rule.tool, []).append(
            PermissionRule(
                tool_name=rule.tool,
                rule_content=rule.pattern,
                behavior=PermissionBehavior(rule.behavior),
                source=rule.source,
            )
        )
    return buckets


def _merge_deny_rules(
    builtin: dict[str, list[PermissionRule]],
    caller: Mapping[str, Sequence[PermissionRule]] | None,
) -> dict[str, list[PermissionRule]]:
    if not caller:
        return builtin
    merged = {tool: list(rules) for tool, rules in builtin.items()}
    for tool, rules in caller.items():
        overridden = {(rule.tool_name, rule.rule_content, rule.behavior) for rule in rules}
        kept = [
            rule
            for rule in merged.get(tool, [])
            if (rule.tool_name, rule.rule_content, rule.behavior) not in overridden
        ]
        merged[tool] = kept + list(rules)
    return merged


def _active_rules(profile: PermissionProfile) -> tuple[Rule, ...]:
    ceiling = SCOPE_ORDER[profile.scope]
    return tuple(rule for rule in BUILTIN_DENY if SCOPE_ORDER[rule.scope] <= ceiling)


def _allow_rules(profile: PermissionProfile) -> tuple[Rule, ...]:
    return tuple(
        Rule(tool="Bash", pattern=prefix, behavior="allow", source="profile")
        for prefix in ALLOW_PREFIXES.get(profile.key, ())
    )


def _container_path(raw: str) -> str | None:
    if not raw.startswith("/") or raw.startswith("//"):
        return None
    if Path(raw).is_absolute():
        return None
    return posixpath.normpath(raw)


def _registered(raw: str, source: str) -> tuple[str, AdditionalWorkingDirectory]:
    text = raw.strip()
    path = _container_path(text)
    if path is None:
        path = str(Path(text).expanduser().resolve())
    return path, AdditionalWorkingDirectory(path=path, source=source)


def _working_dirs(workdir: str | Path | None) -> dict[str, AdditionalWorkingDirectory]:
    dirs: dict[str, AdditionalWorkingDirectory] = {}
    for raw in env_str(WORKDIRS_ENV, "").split(os.pathsep):
        if not raw.strip():
            continue
        path, entry = _registered(raw, "env")
        dirs[path] = entry
    if workdir is not None:
        path, entry = _registered(str(workdir), "workdir")
        dirs.setdefault(path, entry)
    return dirs


def compile_context(
    profile: PermissionProfile,
    *,
    workdir: str | Path | None = None,
    extra_deny: Mapping[str, Sequence[PermissionRule]] | None = None,
) -> PermissionContext:
    return PermissionContext(
        mode=PermissionMode(profile.mode),
        working_directories=_working_dirs(workdir),
        allow_rules=_to_rule_map(_allow_rules(profile)),
        deny_rules=_merge_deny_rules(_to_rule_map(_active_rules(profile)), extra_deny),
        ask_rules={},
    )


def build_engine(
    profile: PermissionProfile, *, workdir: str | Path | None = None
) -> PermissionEngine:
    return PermissionEngine(compile_context(profile, workdir=workdir))
