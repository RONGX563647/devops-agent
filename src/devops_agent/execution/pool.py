from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from devops_agent.config import SandboxPolicy
from devops_agent.execution.creation import WorkspaceCreator, cache_key, safe_close
from devops_agent.execution.failures import SandboxUnavailable
from devops_agent.execution.resolver import Mode
from devops_agent.execution.target import ExecutionTarget


@dataclass(slots=True)
class Entry:
    target: ExecutionTarget
    last_used: float
    reapable: bool


class SandboxPool:
    def __init__(
        self,
        policy: SandboxPolicy,
        creator: WorkspaceCreator,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.policy = policy
        self.creator = creator
        self._clock = clock
        self._entries: dict[tuple[str, str, str], Entry] = {}
        self._locks: dict[tuple[str, str, str], asyncio.Lock] = {}
        self._failures: dict[str, SandboxUnavailable] = {}
        self._failed_hosts: set[str] = set()
        self._progress: dict[str, str] = {"stage": "unknown"}
        self._progress_since = clock()

    def entries(self) -> list[Entry]:
        return list(self._entries.values())

    def failures(self) -> list[SandboxUnavailable]:
        return list(self._failures.values())

    def failure_of(self, host: str) -> SandboxUnavailable | None:
        return self._failures.get(host)

    def entry_for(self, host: str) -> Entry | None:
        for entry in self._entries.values():
            if str(entry.target.host_workdir) == host:
                return entry
        return None

    def hosts(self) -> set[str]:
        hosts = {str(entry.target.host_workdir) for entry in self._entries.values()}
        return hosts | self._failed_hosts

    def stage(self, stage: str) -> None:
        self._progress = {"stage": stage}
        self._progress_since = self._clock()

    def progress(self) -> dict[str, object]:
        stage = self._progress.get("stage", "unknown")
        elapsed = int((self._clock() - self._progress_since) * 1000)
        return {"stage": stage, "elapsed_ms": elapsed}

    def record_failure(self, host: str | Path, exc: SandboxUnavailable) -> None:
        self._failures[str(host)] = exc
        self._failed_hosts.add(str(host))
        self.stage("failed")

    def clear_failure(self, host: str | Path) -> None:
        self._failures.pop(str(host), None)
        self._failed_hosts.discard(str(host))

    def forget_failures(self) -> None:
        self._failures.clear()
        self._failed_hosts.clear()

    async def acquire(
        self,
        mode: Mode,
        host: Path,
        reason: str,
        *,
        reapable: bool = False,
        bind_key: str = "",
        tool_workdir: str = "",
        bound: bool = False,
    ) -> ExecutionTarget:
        key = cache_key(self.policy, mode, host, bind_key=bind_key)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            entry = self._entries.get(key)
            if entry is not None and entry.target.host_workdir == host:
                entry.last_used = self._clock()
                entry.reapable = entry.reapable and reapable
                self.clear_failure(host)
                self.stage("ready")
                return entry.target
            self.stage("initializing")
            try:
                target = await self.creator.create(
                    mode,
                    host,
                    reason,
                    bind_key=bind_key,
                    tool_workdir=tool_workdir,
                    bound=bound,
                )
            except SandboxUnavailable as exc:
                self.record_failure(host, exc)
                raise
            self._entries[key] = Entry(target, self._clock(), reapable)
            self.clear_failure(host)
            self.stage("ready")
            return target

    async def close(self, host: str) -> None:
        keys = [
            key for key, entry in self._entries.items() if str(entry.target.host_workdir) == host
        ]
        for key in keys:
            entry = self._entries.pop(key)
            await safe_close(entry.target.workspace)

    async def close_all(self) -> None:
        entries = list(self._entries.values())
        self._entries.clear()
        for entry in entries:
            await safe_close(entry.target.workspace)

    async def reap_idle(self, ttl_seconds: float) -> int:
        deadline = self._clock() - ttl_seconds
        stale = [
            key
            for key, entry in self._entries.items()
            if entry.reapable and entry.last_used < deadline
        ]
        for key in stale:
            entry = self._entries.pop(key)
            await safe_close(entry.target.workspace)
        return len(stale)

    async def drop_degraded(self, host: str) -> None:
        stale = [
            key
            for key, entry in self._entries.items()
            if str(entry.target.host_workdir) == host and entry.target.degraded_reason
        ]
        for key in stale:
            await safe_close(self._entries.pop(key).target.workspace)
        self.clear_failure(host)


__all__ = [
    "Entry",
    "SandboxPool",
]
