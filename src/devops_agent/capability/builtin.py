from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_MANAGER_ID = "cap_builtin_capability_manager"


@dataclass(frozen=True, slots=True)
class BuiltinSkill:
    id: str
    name: str
    description: str


BUILTIN_SKILLS: tuple[BuiltinSkill, ...] = (
    BuiltinSkill(
        id=_MANAGER_ID,
        name="capability-manager",
        description="查看、启停当前会话的 MCP 与技能，并从 HTTPS 链接一键安装。",
    ),
)


def builtin_skill_path(name: str) -> Path | None:
    for root in Path(__file__).resolve().parents:
        target = root / "skills" / ".seed" / name
        if (target / "SKILL.md").is_file():
            return target
    return None
