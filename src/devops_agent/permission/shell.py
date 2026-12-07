from __future__ import annotations

import re
import shlex
from collections.abc import Callable, Collection, Sequence


def basename(program: str) -> str:
    return program.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def _is_substitution(command: str, index: int, quote: str | None) -> bool:
    if quote == "'":
        return False
    return command.startswith("$(", index) or command[index] == "`"


def _breaks_at(command: str, index: int, separators: Collection[str]) -> bool:
    return _is_substitution(command, index, None) or any(
        command.startswith(sep, index) for sep in separators
    )


def _quote_step(command: str, index: int, quote: str) -> tuple[bool, int, str | None]:
    if _is_substitution(command, index, quote):
        return True, index, quote
    return False, index + 1, None if command[index] == quote else quote


def is_compound(command: str, separators: Collection[str]) -> bool:
    quote: str | None = None
    index = 0
    while index < len(command):
        char = command[index]
        if char == "\\":
            index += 2
            continue
        if quote is not None:
            found, index, quote = _quote_step(command, index, quote)
            if found:
                return True
            continue
        if char in ("'", '"'):
            quote = char
            index += 1
            continue
        if _breaks_at(command, index, separators):
            return True
        index += 1
    return False


def split_argv(command: str) -> list[str] | None:
    if not command:
        return None
    try:
        return shlex.split(command)
    except ValueError:
        return None


def _drop_leading_flags(args: list[str]) -> list[str]:
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 1
    return args[index:]


_DURATION = re.compile(r"[\d.]+[smhd]?")
_ADJUSTMENT = re.compile(r"-?\d+")

_TIMEOUT_VALUE_FLAGS = ("-s", "--signal", "-k", "--kill-after")


def _strip_timeout(rest: list[str]) -> list[str]:
    while rest and rest[0] in _TIMEOUT_VALUE_FLAGS:
        rest = rest[2:]
    rest = _drop_leading_flags(rest)
    if rest and _DURATION.fullmatch(rest[0]):
        rest = rest[1:]
    return rest


def _strip_nice(rest: list[str]) -> list[str]:
    rest = _drop_leading_flags(rest)
    if rest and _ADJUSTMENT.fullmatch(rest[0]):
        rest = rest[1:]
    return rest


def _strip_env(rest: list[str]) -> list[str]:
    rest = _drop_leading_flags(rest)
    while rest and "=" in rest[0]:
        rest = rest[1:]
    return rest


_STRIPPERS: dict[str, Callable[[list[str]], list[str]]] = {
    "timeout": _strip_timeout,
    "nice": _strip_nice,
    "env": _strip_env,
}


def strip_wrappers(argv: Sequence[str], wrappers: Collection[str]) -> list[str]:
    known = set(wrappers)
    args = list(argv)
    while args and basename(args[0]) in known:
        strip = _STRIPPERS.get(basename(args[0]), _drop_leading_flags)
        args = strip(args[1:])
    return args
