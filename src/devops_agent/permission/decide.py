from __future__ import annotations

import asyncio
from functools import lru_cache
from pathlib import Path

from agentscope.permission import PermissionEngine
from agentscope.tool import Bash

from devops_agent.permission.compile import build_engine
from devops_agent.permission.decision import LAYER_ENGINE, Decision
from devops_agent.permission.model import PermissionProfile


@lru_cache(maxsize=32)
def _engine_for(profile: PermissionProfile, workdir: str) -> PermissionEngine:
    return build_engine(profile, workdir=workdir)


def bash_decision_detail(profile: PermissionProfile, command: str, workdir: str | Path) -> Decision:
    resolved = str(Path(workdir).expanduser().resolve())
    engine = _engine_for(profile, resolved)
    tool = Bash(cwd=resolved)
    verdict = asyncio.run(engine.check_permission(tool, {"command": command}))
    reason = str(getattr(verdict, "reason", "") or getattr(verdict, "message", "") or "")
    return Decision(
        behavior=str(verdict.behavior.value),
        layer=LAYER_ENGINE,
        tool="Bash",
        reason=reason,
    )


def bash_decision(profile: PermissionProfile, command: str, workdir: str | Path) -> str:
    return bash_decision_detail(profile, command, workdir).behavior
