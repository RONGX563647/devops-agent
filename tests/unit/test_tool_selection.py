from __future__ import annotations

from devops_agent.contract import SEARCH_TOOL_NAME
from devops_agent.tooling import resolve_inventory
from devops_agent.tooling.selection import ToolInventory


def test_inventory_keeps_profile_order() -> None:
    inventory = resolve_inventory(["bash", "read", "glob"], missing=[])
    assert inventory.registered == ("bash", "read", "glob")
    assert inventory.unavailable == {}


def test_missing_external_dependency_drops_tool() -> None:
    inventory = resolve_inventory(["bash", "read", "glob", "grep"], missing=["grep"])
    assert inventory.registered == ("bash", "read", "glob")
    assert inventory.unavailable["grep"] == "缺少 rg"


def test_exec_unavailable_drops_subprocess_tools() -> None:
    inventory = resolve_inventory(
        ["bash", "read", "glob", "grep", "write"], exec_available=False, missing=[]
    )
    assert inventory.registered == ("read", "write")
    assert set(inventory.unavailable) == {"bash", "glob", "grep"}


def test_search_tool_appended_last() -> None:
    inventory = resolve_inventory(["bash", "read"], search=True, missing=[])
    assert inventory.registered == ("bash", "read", SEARCH_TOOL_NAME)


def test_unavailable_only_lists_requested_tools() -> None:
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
