from __future__ import annotations

from typing import Any

from agentscope.message import Msg, UserMsg

INJECTED_METADATA_KEY = "injected"


_LEGACY_INJECTED_NAMES = frozenset({"system", "user"})


def injected_note(text: str, *, kind: str) -> Msg:
    return UserMsg(name="system", content=text, metadata={INJECTED_METADATA_KEY: kind})


def attach_note(messages: list[Msg], text: str, *, kind: str) -> list[Msg]:
    note = injected_note(text, kind=kind)
    for index in range(len(messages) - 1, -1, -1):
        if is_user_turn(messages[index]):
            return [*messages[:index], note, *messages[index:]]
    return [*messages, note]


def is_injected(msg: Any) -> bool:
    metadata = getattr(msg, "metadata", None)
    if isinstance(metadata, dict) and metadata.get(INJECTED_METADATA_KEY):
        return True
    return getattr(msg, "name", "") in _LEGACY_INJECTED_NAMES


def is_user_turn(msg: Any) -> bool:
    return getattr(msg, "role", "") == "user" and not is_injected(msg)


__all__ = [
    "INJECTED_METADATA_KEY",
    "attach_note",
    "injected_note",
    "is_injected",
    "is_user_turn",
]
