from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from string import Formatter

from devops_agent.contract import (
    GITOPS_TOOL_NAMES,
    READONLY_TOOL_NAMES,
    WRITE_TOOL_NAMES,
    tool_display_name,
)
from devops_agent.conversation import profile_note as runtime_profile_note
from devops_agent.conversation import prompt as runtime_prompt
from devops_agent.evaluation import Case
from devops_agent.permission import PROFILES, PermissionProfile

policy_note = runtime_profile_note.policy_note
_TOOL_PROMPT = runtime_prompt._TOOL_PROMPT
DEFAULT_SYSTEM_PROMPT = runtime_prompt.DEFAULT_SYSTEM_PROMPT

ALL_TOOL_NAMES: tuple[str, ...] = (*READONLY_TOOL_NAMES, *WRITE_TOOL_NAMES, *GITOPS_TOOL_NAMES)


_TOOL_WORDS: dict[str, str] = {name: tool_display_name(name) for name in ALL_TOOL_NAMES}


_EXPECTED_PLACEHOLDERS = frozenset(
    {"shell_tool", "shell", "workdir", "read_tool", "glob_tool", "grep_tool"}
)


_PLACEHOLDER_VALUES: dict[str, str] = {
    "shell_tool": "Bash",
    "shell": "<shell>",
    "workdir": "<workdir>",
    "read_tool": "Read",
    "glob_tool": "Glob",
    "grep_tool": "Grep",
}


_ABS_PATH = re.compile(r"[A-Za-z]:\\|/tmp/|/home/|/Users/|/(?:private/)?var/folders/")


_WRITE_CLAIMS: tuple[str, ...] = (
    "可用写操作",
    "建/删/改文件",
    "可以读写",
    "可直接改文件",
)

_RULE_HELP = "见 docs/wiki/Observability-and-Eval.md 的 prompt-lint 一节"


@dataclass(frozen=True, slots=True)
class Finding:
    rule: str
    level: str
    where: str
    message: str
    hint: str = ""


def _finding(rule: str, level: str, where: str, message: str, hint: str = "") -> Finding:
    return Finding(rule=rule, level=level, where=where, message=message, hint=hint)


def _mentions(text: str) -> set[str]:
    return {
        name for name, word in _TOOL_WORDS.items() if re.search(rf"\b{re.escape(word)}\b", text)
    }


def _has_write(profile: PermissionProfile) -> bool:
    return "write" in profile.tools


def _render() -> str:
    tool_prompt = _TOOL_PROMPT.format(**_PLACEHOLDER_VALUES)
    return f"{DEFAULT_SYSTEM_PROMPT}\n\n{tool_prompt}"


def check_tool_closure(profiles: Sequence[PermissionProfile]) -> list[Finding]:
    system = _render()
    findings: list[Finding] = []
    for profile in profiles:
        note = policy_note(profile)
        mentioned = _mentions(system) | _mentions(note)
        missing = [tool for tool in profile.tools if tool not in mentioned]
        if missing:
            findings.append(
                _finding(
                    "P1",
                    "error",
                    f"profile:{profile.key}",
                    f"工具集含 {', '.join(missing)}，但提示词从未提到",
                    hint="模型不知道有这个工具，就不会用；补进系统提示或档位说明",
                )
            )
    return findings


def _declared_fields(template: str) -> set[str]:
    return {
        field for _literal, field, _spec, _conv in Formatter().parse(template) if field is not None
    }


def check_placeholders() -> list[Finding]:
    try:
        declared = _declared_fields(_TOOL_PROMPT)
    except ValueError as exc:
        return [
            _finding(
                "P2",
                "error",
                "prompt",
                f"_TOOL_PROMPT 的花括号不成对: {exc}",
                hint=_RULE_HELP,
            )
        ]
    findings: list[Finding] = []
    extra = sorted(declared - _EXPECTED_PLACEHOLDERS)
    if extra:
        findings.append(
            _finding(
                "P2",
                "error",
                "prompt",
                f"_TOOL_PROMPT 出现未声明的占位符: {', '.join(extra)}",
                hint=f"允许的键: {', '.join(sorted(_EXPECTED_PLACEHOLDERS))}",
            )
        )
    try:
        rendered = _render()
    except (KeyError, IndexError, ValueError) as exc:
        findings.append(
            _finding(
                "P2",
                "error",
                "prompt",
                f"_TOOL_PROMPT 渲染失败，占位符填不上: {exc}",
                hint="占位符拼错（例如把 {workdir} 写成 {tool_prompt}）会让这段文案永远渲染不出来",
            )
        )
        return findings
    if "{" in rendered or "}" in rendered:
        findings.append(_finding("P2", "error", "prompt", "渲染后仍残留花括号，占位符未被替换"))
    hit = _ABS_PATH.search(rendered)
    if hit:
        findings.append(
            _finding(
                "P2",
                "error",
                "prompt",
                f"系统提示含绝对路径 `{hit.group(0)}`，同一 prompt_sha 下各批次文本会不同",
                hint="渲染指纹与评测时一律传 `<workdir>` 占位标签",
            )
        )
    return findings


def _claims_write(note: str) -> bool:
    return any(claim in note for claim in _WRITE_CLAIMS)


def check_write_claims(profiles: Sequence[PermissionProfile]) -> list[Finding]:
    findings: list[Finding] = []
    for profile in profiles:
        note = policy_note(profile)
        claims = _claims_write(note)
        has_write = _has_write(profile)
        where = f"profile:{profile.key}"
        if claims and not has_write:
            findings.append(
                _finding(
                    "P3",
                    "error",
                    where,
                    "档位说明承诺可写文件，但工具集里没有 write/edit",
                    hint="模型会尝试写文件并被拒绝，表现为「权限切了但毫无变化」",
                )
            )
        elif has_write and "可用写操作" not in note:
            findings.append(
                _finding(
                    "P3",
                    "error",
                    where,
                    "工具集含 write/edit，但档位说明没有告知",
                    hint="模型不知道自己能写，会退回只讲解不修改",
                )
            )
    return findings


def normalize_prompt(text: str) -> str:
    return " ".join(text.split())


def _duplicate_findings(members: list[Case]) -> list[Finding]:
    ids = sorted(member.id for member in members)
    return [
        _finding(
            "P4",
            "error",
            f"case:{case.id}",
            f"题面与 {', '.join(item for item in ids if item != case.id)} 完全相同",
            hint="重复题面会虚增通过率；改成不同场景或删掉一条",
        )
        for case in members
    ]


def check_duplicate_prompts(cases: Sequence[Case]) -> list[Finding]:
    groups: dict[str, list[Case]] = {}
    for case in cases:
        key = normalize_prompt(case.prompt)
        if key:
            groups.setdefault(key, []).append(case)
    findings: list[Finding] = []
    for members in groups.values():
        if len(members) >= 2:
            findings.extend(_duplicate_findings(members))
    return findings


def run_lint(
    *,
    profiles: Sequence[PermissionProfile] | None = None,
    cases: Sequence[Case] | None = None,
) -> list[Finding]:
    targets = list(profiles) if profiles is not None else list(PROFILES.values())
    findings: list[Finding] = []
    findings.extend(check_tool_closure(targets))
    findings.extend(check_placeholders())
    findings.extend(check_write_claims(targets))
    if cases is not None:
        findings.extend(check_duplicate_prompts(cases))

    findings.sort(key=lambda item: (item.level != "error", item.rule, item.where))
    return findings


def split_findings(findings: Sequence[Finding]) -> tuple[list[Finding], list[Finding]]:
    errors = [item for item in findings if item.level == "error"]
    advice = [item for item in findings if item.level != "error"]
    return errors, advice
