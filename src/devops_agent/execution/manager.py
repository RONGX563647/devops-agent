from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from devops_agent.config import SandboxPolicy
from devops_agent.execution.creation import WorkspaceCreator, WorkspaceFactory, default_factory
from devops_agent.execution.failures import SandboxUnavailable, describe_failure
from devops_agent.execution.pool import SandboxPool
from devops_agent.execution.probes import docker_available, opensandbox_available
from devops_agent.execution.resolver import ModeResolver
from devops_agent.execution.status import StatusReporter
from devops_agent.execution.target import ExecutionTarget

logger = logging.getLogger(__name__)

_REAP_INTERVAL_S = 60.0


class SandboxManager:
    def __init__(
        self,
        policy: SandboxPolicy,
        *,
        workspace_factory: WorkspaceFactory | None = None,
        probe: Callable[[], tuple[bool, str]] | None = None,
        opensandbox_probe: Callable[[], tuple[bool, str]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        negative_ttl: float = 30.0,
    ) -> None:
        self.policy = policy
        creator = WorkspaceCreator(policy, workspace_factory or default_factory)
        self._resolver = ModeResolver(
            policy,
            probe=probe,
            opensandbox_probe=opensandbox_probe,
            clock=clock,
            negative_ttl=negative_ttl,
        )
        self._pool = SandboxPool(policy, creator, clock=clock)
        self._reporter = StatusReporter(self._pool, policy.mode, policy.required)
        self._reaper: asyncio.Task[None] | None = None
        self._retry_lock = asyncio.Lock()

    async def ensure(
        self,
        host_workdir: str | Path,
        *,
        reapable: bool = False,
        bind_key: str = "",
        tool_workdir: str = "",
        sandbox_state: str = "",
        binding: bool = False,
    ) -> ExecutionTarget:
        host = Path(host_workdir).expanduser().resolve()
        required = binding and sandbox_state not in ("", "none")
        self._pool.stage("probing")
        try:
            mode, reason = await self._resolver.resolve(bound=required)
        except SandboxUnavailable as exc:
            self._pool.record_failure(host, exc)
            raise
        return await self._pool.acquire(
            mode,
            host,
            reason,
            reapable=reapable,
            bind_key=bind_key,
            tool_workdir=tool_workdir,
            bound=required,
        )

    async def ensure_local(
        self, host_workdir: str | Path, *, reapable: bool = False
    ) -> ExecutionTarget:
        host = Path(host_workdir).expanduser().resolve()
        return await self._pool.acquire("local", host, "", reapable=reapable)

    async def close(self, host_workdir: str | Path) -> None:
        host = str(Path(host_workdir).expanduser().resolve())
        await self._pool.close(host)

    async def close_all(self) -> None:
        await self._pool.close_all()

    async def reap_idle(self) -> int:
        return await self._pool.reap_idle(self.policy.ttl_seconds)

    def start_reaper(self, interval: float = _REAP_INTERVAL_S) -> None:
        if self._reaper is not None:
            return

        async def _loop() -> None:
            try:
                while True:
                    await asyncio.sleep(interval)
                    reaped = await self.reap_idle()
                    if reaped:
                        logger.info("回收 %d 个空闲执行面", reaped)
            except asyncio.CancelledError:
                return

        self._reaper = asyncio.get_running_loop().create_task(_loop())

    def stop_reaper(self) -> None:
        task = self._reaper
        self._reaper = None
        if task is not None:
            task.cancel()

    async def retry(self) -> dict[str, object]:
        async with self._retry_lock:
            self._resolver.forget()
            hosts = self._pool.hosts()
            self._pool.forget_failures()
            self._pool.stage("probing")
            for host in sorted(hosts):
                await self._pool.drop_degraded(host)
                try:
                    await self.ensure(host)
                except SandboxUnavailable as exc:
                    self._pool.record_failure(host, exc)
            return self.status()

    @asynccontextmanager
    async def workspace(self, host_workdir: str | Path) -> AsyncIterator[ExecutionTarget]:
        target = await self.ensure(host_workdir, reapable=True)
        try:
            yield target
        finally:
            await self.close(host_workdir)

    def set_primary(self, host_workdir: str | Path | None) -> None:
        self._reporter.primary_host = (
            str(Path(host_workdir).expanduser().resolve()) if host_workdir is not None else None
        )

    def status(self, host_workdir: str | Path | None = None) -> dict[str, object]:
        return self._reporter.report(host_workdir)


__all__ = [
    "SandboxManager",
    "SandboxUnavailable",
    "describe_failure",
    "docker_available",
    "opensandbox_available",
]
