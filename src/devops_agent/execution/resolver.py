from __future__ import annotations

import time
from collections.abc import Callable
from typing import Literal, cast

from devops_agent.config import SandboxPolicy
from devops_agent.execution.failures import (
    FailureCode,
    SandboxUnavailable,
    code_of,
    detail_of,
)
from devops_agent.execution.probes import docker_available, opensandbox_available

Mode = Literal["local", "docker", "opensandbox"]

_NEGATIVE_TTL_S = 30.0


class ModeResolver:
    def __init__(
        self,
        policy: SandboxPolicy,
        *,
        probe: Callable[[], tuple[bool, str]] | None = None,
        opensandbox_probe: Callable[[], tuple[bool, str]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        negative_ttl: float = _NEGATIVE_TTL_S,
    ) -> None:
        self.policy = policy
        self._probe = probe or docker_available
        self._probe_osb = opensandbox_probe or (lambda: opensandbox_available(policy))
        self._clock = clock
        self._negative_ttl = negative_ttl
        self._resolution: dict[str, tuple[float, Mode, str]] = {}

    async def resolve(self, *, bound: bool = False) -> tuple[Mode, str]:
        requested = self.policy.mode
        if requested == "local":
            if bound:
                raise SandboxUnavailable(
                    FailureCode.WORKSPACE_SANDBOX_REQUIRED, "工作区已绑定沙箱，但配置为 local"
                )
            return "local", ""
        cached = self._cached(requested)
        if cached is not None:
            return self._apply_required(requested, cached[0], cached[1], bound=bound)
        mode, reason = self._resolve_uncached(requested)
        self._resolution[requested] = (self._clock() + self._negative_ttl, mode, reason)
        return self._apply_required(requested, mode, reason, bound=bound)

    def forget(self) -> None:
        self._resolution.clear()

    def _cached(self, requested: str) -> tuple[Mode, str] | None:
        cached = self._resolution.get(requested)
        if cached is None or cached[0] <= self._clock():
            return None
        return cached[1], cached[2]

    def _resolve_uncached(self, requested: str) -> tuple[Mode, str]:
        if requested == "auto":
            return self._resolve_auto()
        ok, why = self._probe_for(requested)
        if ok:
            return cast(Mode, requested), ""
        return "local", why

    def _apply_required(
        self, requested: str, mode: Mode, reason: str, *, bound: bool = False
    ) -> tuple[Mode, str]:
        if mode == "local" and bound:
            raise SandboxUnavailable(
                FailureCode.WORKSPACE_SANDBOX_REQUIRED,
                detail_of(reason) or "沙箱不可用，且该工作区已绑定沙箱",
            )
        if requested == "auto" or mode != "local" or not reason:
            return mode, reason
        if self.policy.required:
            raise SandboxUnavailable(self._required_code(requested, reason), detail_of(reason))
        return mode, reason

    def _resolve_auto(self) -> tuple[Mode, str]:
        ok, why_osb = self._probe_osb()
        if ok:
            return "opensandbox", ""
        ok, why_docker = self._probe()
        if ok:
            return "docker", ""
        return "local", "; ".join(part for part in (why_osb, why_docker) if part)

    def _probe_for(self, mode: str) -> tuple[bool, str]:
        return self._probe_osb() if mode == "opensandbox" else self._probe()

    @staticmethod
    def _required_code(requested: str, reason: str) -> str:
        return code_of(reason) if requested == "opensandbox" else FailureCode.UNAVAILABLE


__all__ = [
    "Mode",
    "ModeResolver",
]
