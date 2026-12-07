from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from typing import Any

_EXTERNAL_BINARIES: dict[str, str] = {
    "grep": "rg",
    "git_push": "git",
    "gh_pr_create": "gh",
}


_INSTALL_HINTS: dict[str, dict[str, str]] = {
    "rg": {
        "nt": "winget install BurntSushi.ripgrep.MSVC",
        "posix": "apt-get install ripgrep（macOS 用 brew install ripgrep）",
    },
    "git": {
        "nt": "winget install Git.Git",
        "posix": "apt-get install git（macOS 用 brew install git）",
    },
    "gh": {
        "nt": "winget install GitHub.cli",
        "posix": "apt-get install gh（macOS 用 brew install gh）",
    },
}


@dataclass(frozen=True, slots=True)
class ToolReadiness:
    tool: str
    binary: str
    available: bool
    path: str | None
    install_hint: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "binary": self.binary,
            "available": self.available,
            "path": self.path,
            "install_hint": self.install_hint,
        }


def _hint_for(binary: str) -> str:
    by_platform = _INSTALL_HINTS.get(binary)
    if not by_platform:
        return f"安装 {binary} 并确保它在 PATH 中"
    return by_platform.get(os.name, f"安装 {binary} 并确保它在 PATH 中")


def check_binary(binary: str) -> str | None:
    return shutil.which(binary)


def dependency_of(tool: str) -> str:
    return _EXTERNAL_BINARIES.get(tool, "")


def tool_readiness() -> list[ToolReadiness]:
    readiness: list[ToolReadiness] = []
    for tool, binary in sorted(_EXTERNAL_BINARIES.items()):
        path = check_binary(binary)
        readiness.append(
            ToolReadiness(
                tool=tool,
                binary=binary,
                available=path is not None,
                path=path,
                install_hint=_hint_for(binary),
            ),
        )
    return readiness


def missing_tools() -> list[str]:
    return [item.tool for item in tool_readiness() if not item.available]


def readiness_payload() -> dict[str, Any]:
    items = tool_readiness()
    missing = [item.tool for item in items if not item.available]
    return {
        "ok": not missing,
        "tools": [item.as_dict() for item in items],
        "missing": missing,
    }


def health_payload() -> dict[str, Any]:
    from devops_agent.input import capabilities

    return {
        "tools": {
            item.tool: {"available": item.available, "binary": item.binary}
            for item in tool_readiness()
        },
        "sanitize": capabilities(),
    }
