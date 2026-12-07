from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from devops_agent.config import RulePolicy, load_policy
from devops_agent.permission import shell
from devops_agent.permission.risk import classify, command_of

_FALLBACK_SCOPES: Final = ("once", "exact", "prefix")


@dataclass(frozen=True, slots=True)
class ConfirmDecision:
    tool_call_id: str
    confirmed: bool
    scope: str = "once"


def _policy() -> RulePolicy:
    return load_policy().confirm.rules


def rule_scopes() -> tuple[str, ...]:
    scopes = tuple(_policy().scopes) or _FALLBACK_SCOPES
    return scopes


def _python_prefix(program: str, argv: list[str], python_programs: list[str]) -> str | None:
    if program not in python_programs:
        return program
    if len(argv) < 2:
        return program
    if argv[1] == "-c":
        return None
    if argv[1] == "-m" and len(argv) > 2:
        return f"{program} -m {argv[2]}"
    return program


def _prefix_of_program(program: str, argv: list[str], policy: RulePolicy) -> str | None:
    if program in policy.python_programs:
        return _python_prefix(program, argv, policy.python_programs)
    if program in policy.subcommand_programs:
        rest = [arg for arg in argv[1:] if not arg.startswith("-")]
        return f"{program} {rest[0]}" if rest else program
    return program


def prefix_for(command: str) -> str | None:
    policy = _policy()
    if not command or shell.is_compound(command, policy.separators):
        return None
    argv = shell.split_argv(command)
    if argv is None:
        return None
    argv = shell.strip_wrappers(argv, policy.wrappers)
    if not argv:
        return None
    program = shell.basename(argv[0])
    if program in policy.never_persist or program in policy.never_persist_interpreters:
        return None
    return _prefix_of_program(program, argv, policy)


def rule_content_for(scope: str, name: str, raw_input: str) -> str | None:
    command = command_of(name, raw_input).strip()
    if scope == "exact":
        return command or None
    if scope == "prefix":
        prefix = prefix_for(command)
        return f"{prefix}:*" if prefix else None
    return None


def parse_decisions(payload: list[dict[str, Any]]) -> list[ConfirmDecision]:
    allowed = set(rule_scopes())
    decisions: list[ConfirmDecision] = []
    for item in payload:
        call_id = str(item.get("tool_call_id", "")).strip()
        if not call_id:
            continue
        scope = str(item.get("scope", "once"))
        decisions.append(
            ConfirmDecision(
                tool_call_id=call_id,
                confirmed=bool(item.get("confirmed", False)),
                scope=scope if scope in allowed else "once",
            )
        )
    return decisions


def effective_scope(name: str, raw_input: str, scope: str) -> str:
    if classify(name, raw_input) == "danger":
        return "once"
    return scope if scope in set(rule_scopes()) else "once"
