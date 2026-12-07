from __future__ import annotations

from devops_agent.conversation.application.orchestrate import _fallback_note


class _Port:
    def __init__(self, granted: bool | None) -> None:
        self._granted = granted

    def web_search(self) -> bool | None:
        return self._granted


def test_no_gap_means_no_note() -> None:
    assert _fallback_note("", _Port(True)) == ""


def test_note_advises_tool_when_granted() -> None:
    note = _fallback_note("1 条引用内容不足", _Port(True))
    assert note.startswith("\n\n[网络获取] 1 条引用内容不足。")
    assert "web_search" in note
    assert "不要重复抓取" in note


def test_note_advises_shell_when_not_granted() -> None:
    note = _fallback_note("1 条引用未取到", _Port(False))
    assert "web_search" not in note
    assert "shell" in note


def test_note_treats_unknown_capability_as_not_granted() -> None:
    note = _fallback_note("1 条引用未取到", _Port(None))
    assert "shell" in note
