from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import Any

from devops_agent.config import env_str
from devops_agent.tooling.catalog import build_readonly_toolkit, build_toolkit_for

WORKDIR_ENV = "DEVOPS_AGENT_WORKDIR"


def schemas_workdir() -> str:
    return env_str(WORKDIR_ENV, ".")


async def tool_schemas(
    names: Sequence[str] | None = None,
    *,
    workdir: str | os.PathLike[str] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    target = workdir if workdir is not None else schemas_workdir()
    toolkit = (
        build_readonly_toolkit(target)
        if names is None
        else build_toolkit_for(names, target, extra=extra)
    )
    return await toolkit.get_tool_schemas()


async def readonly_tool_schemas() -> list[dict[str, Any]]:
    return await tool_schemas()
