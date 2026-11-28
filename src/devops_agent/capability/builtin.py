"""内置能力清单（SPEC-0025）—— 随仓库发布、默认开启、不可删除。

内置技能直接指向 `skills/.seed/<name>`：AgentScope 的技能分区以 `.seed`
为模板根，指向这里不会被运行期搬移；用户停用后只改数据库，不回写仓库。
找不到目录时返回 `None`，由服务层跳过登记而不是写一条坏路径。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_MANAGER_ID = "cap_builtin_capability_manager"


@dataclass(frozen=True, slots=True)
class BuiltinSkill:
    """一条随仓库发布的内置技能。"""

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
    """仓库内的内置技能目录；安装包缺文件时返回 None。"""
    root = Path(__file__).resolve().parents[3]
    target = root / "skills" / ".seed" / name
    return target if (target / "SKILL.md").is_file() else None
