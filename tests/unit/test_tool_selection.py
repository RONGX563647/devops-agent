"""工具可用性清单：装配注册名单与尾部说明的唯一事实来源。

清单错一处会出现两种相反的症状：
- 注册了不可用的工具 → 模型反复撞 exit 127 / 「不支持子进程」；
- 清单漏报实际注册的工具 → 模型以为手里没有，改用正文描述调用。
"""

from __future__ import annotations

from devops_agent.contract import SEARCH_TOOL_NAME
from devops_agent.tooling import resolve_inventory
from devops_agent.tooling.selection import ToolInventory


def test_inventory_keeps_profile_order() -> None:
    """注册顺序沿用档位里的 tuple：前缀指纹依赖这份顺序。"""
    inventory = resolve_inventory(["bash", "read", "glob"], missing=[])
    assert inventory.registered == ("bash", "read", "glob")
    assert inventory.unavailable == {}


def test_missing_external_dependency_drops_tool() -> None:
    """缺 `rg` 时 Grep 不再注册：注册了也只会得到 exit 127。"""
    inventory = resolve_inventory(["bash", "read", "glob", "grep"], missing=["grep"])
    assert inventory.registered == ("bash", "read", "glob")
    assert inventory.unavailable["grep"] == "缺少 rg"


def test_exec_unavailable_drops_subprocess_tools() -> None:
    """循环不支持子进程且兼容层没装上时，三个依赖子进程的工具一起排除。"""
    inventory = resolve_inventory(
        ["bash", "read", "glob", "grep", "write"], exec_available=False, missing=[]
    )
    assert inventory.registered == ("read", "write")
    assert set(inventory.unavailable) == {"bash", "glob", "grep"}


def test_search_tool_appended_last() -> None:
    """联网工具由独立 net 维度授予，不在档位 tools 里，追加在末尾。"""
    inventory = resolve_inventory(["bash", "read"], search=True, missing=[])
    assert inventory.registered == ("bash", "read", SEARCH_TOOL_NAME)


def test_unavailable_only_lists_requested_tools() -> None:
    """档位没要的工具不该出现在「不可用」里，否则清单会凭空多出噪音。"""
    inventory = resolve_inventory(["read"], missing=["grep"], exec_available=False)
    assert inventory.registered == ("read",)
    assert inventory.unavailable == {}


def test_note_reports_count_names_and_reasons() -> None:
    note = ToolInventory(
        registered=("bash", "read", "glob"),
        unavailable={"grep": "缺少 rg"},
    ).note()
    assert "共 3 个" in note
    assert "Bash" in note and "Read" in note
    assert "Grep（缺少 rg）" in note
    assert "不要调用不可用的工具" in note


def test_note_without_unavailable_is_one_sentence() -> None:
    note = ToolInventory(registered=("bash",)).note()
    assert "共 1 个" in note
    assert "不可用" not in note
