from __future__ import annotations

import asyncio
import importlib.util
import logging
import shutil
import subprocess
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, cast

from agentscope.workspace import WorkspaceBase

from devops_agent.config import SandboxPolicy
from devops_agent.execution.boundary import (
    build_docker_workspace,
    build_local_workspace,
    build_opensandbox_workspace,
    opensandbox_workspace_id,
)
from devops_agent.execution.target import ExecutionTarget, build_target, isolation_of

logger = logging.getLogger(__name__)

Mode = Literal["local", "docker", "opensandbox"]


_PROBE_TIMEOUT_S = 5.0


_NEGATIVE_TTL_S = 30.0


_REAP_INTERVAL_S = 60.0


CODE_UNAVAILABLE = "sandbox_unavailable"
CODE_IMAGE_BUILD_FAILED = "sandbox_image_build_failed"
CODE_START_FAILED = "sandbox_start_failed"
CODE_TIMEOUT = "sandbox_timeout"
CODE_PACKAGE_MISSING = "sandbox_package_missing"
CODE_ENDPOINT_MISSING = "sandbox_endpoint_missing"
CODE_AUTH_FAILED = "sandbox_auth_failed"
CODE_IMAGE_UNAVAILABLE = "sandbox_image_unavailable"
CODE_BOOTSTRAP_FAILED = "sandbox_bootstrap_failed"
CODE_INITIALIZING = "sandbox_initializing"


CODE_ENDPOINT_UNREACHABLE = "sandbox_endpoint_unreachable"
CODE_ENDPOINT_CONFLICT = "sandbox_endpoint_conflict"

CODE_WORKSPACE_SANDBOX_REQUIRED = "workspace_sandbox_required"


_FAILURE_HINTS: dict[str, tuple[str, bool]] = {
    "docker_unavailable": ("安装 Docker 或启动 Docker Desktop 后重试", True),
    CODE_UNAVAILABLE: ("安装 Docker 或启动 Docker Desktop 后重试", True),
    CODE_IMAGE_BUILD_FAILED: ("更换 sandbox.docker.base_image 或检查镜像仓库凭据", True),
    CODE_START_FAILED: ("检查端口占用、内存与镜像入口", True),
    CODE_TIMEOUT: ("提高超时时间或检查网络", True),
    CODE_PACKAGE_MISSING: ("pip install -e '.[opensandbox]'", False),
    CODE_ENDPOINT_MISSING: ("设置 sandbox.opensandbox.domain", False),
    CODE_AUTH_FAILED: ("设置 DEVOPS_AGENT_SANDBOX_OSB_API_KEY", False),
    CODE_IMAGE_UNAVAILABLE: ("更换 sandbox.opensandbox.image", True),
    CODE_BOOTSTRAP_FAILED: ("使用黄金镜像或检查 bootstrap 脚本", True),
    CODE_ENDPOINT_UNREACHABLE: (
        "OpenSandbox 服务端不可达：确认它已启动，且 sandbox.opensandbox.domain 指向它",
        True,
    ),
    CODE_ENDPOINT_CONFLICT: (
        "domain 指向的端口不是 OpenSandbox 服务（返回了网页）："
        "端口可能被别的服务占用，换一个端口或改 sandbox.opensandbox.domain",
        True,
    ),
    CODE_INITIALIZING: ("执行环境正在初始化，请稍后重试", True),
    CODE_WORKSPACE_SANDBOX_REQUIRED: (
        "工作区已绑定沙箱，沙箱不可用时不会回落到宿主目录；恢复沙箱后重试",
        True,
    ),
}


_BOOTSTRAP_SLOW_MS = 30_000


class SandboxUnavailable(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}" if message else code)


@dataclass(slots=True)
class _Entry:
    target: ExecutionTarget
    last_used: float
    reapable: bool


def describe_failure(code: str, detail: str = "") -> dict[str, object]:
    hint, retryable = _FAILURE_HINTS.get(code, ("", True))
    return {
        "code": code,
        "message": detail or hint or code,
        "hint": hint,
        "retryable": retryable,
    }


def docker_available() -> tuple[bool, str]:
    if shutil.which("docker") is None:
        return False, "docker_unavailable: 未找到 docker 命令"
    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=_PROBE_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"docker_unavailable: {type(exc).__name__}: {exc}"
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "").strip().splitlines()
        detail = tail[-1] if tail else f"exit {result.returncode}"
        return False, f"docker_unavailable: {detail}"
    return True, ""


def opensandbox_available(policy: SandboxPolicy) -> tuple[bool, str]:
    if importlib.util.find_spec("opensandbox") is None:
        return False, (
            f"{CODE_PACKAGE_MISSING}: 未安装 opensandbox（pip install -e '.[opensandbox]'）"
        )
    if not policy.opensandbox.domain:
        return False, f"{CODE_ENDPOINT_MISSING}: 未配置 sandbox.opensandbox.domain"
    return True, ""


def _classify(exc: BaseException, mode: Mode) -> str:
    text = f"{type(exc).__name__}: {exc}".lower()
    if "timeout" in text or "timed out" in text:
        return CODE_TIMEOUT
    if mode == "opensandbox":
        return _classify_opensandbox(text)
    if "image" in text or "build" in text:
        return CODE_IMAGE_BUILD_FAILED
    return CODE_START_FAILED


_OPENSANDBOX_MARKERS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        (
            "all connection attempts failed",
            "network connectivity error",
            "connection refused",
            "failed to establish a new connection",
            "winerror 10061",
            "actively refused",
            "积极拒绝",
        ),
        CODE_ENDPOINT_UNREACHABLE,
    ),
    (("<html", "<!doctype html", "<head>"), CODE_ENDPOINT_CONFLICT),
    (("bootstrap",), CODE_BOOTSTRAP_FAILED),
    (("401", "403", "auth", "unauthorized", "permission"), CODE_AUTH_FAILED),
    (("image", "manifest"), CODE_IMAGE_UNAVAILABLE),
)


def _classify_opensandbox(text: str) -> str:
    for markers, code in _OPENSANDBOX_MARKERS:
        if any(marker in text for marker in markers):
            return code
    return CODE_START_FAILED


WorkspaceFactory = Callable[..., WorkspaceBase]


def _default_factory(
    mode: Mode, host_workdir: Path, policy: SandboxPolicy, bind_key: str = ""
) -> WorkspaceBase:
    if mode == "docker":
        docker = policy.docker
        return build_docker_workspace(
            base_image=docker.base_image,
            host_workdir=str(host_workdir),
            env=dict(docker.env),
            extra_pip=docker.extra_pip,
            gateway_port=docker.gateway_port,
        )
    if mode == "opensandbox":
        osb = policy.opensandbox
        return build_opensandbox_workspace(
            workspace_id=bind_key or opensandbox_workspace_id(str(host_workdir)),
            image=osb.image,
            domain=osb.domain,
            protocol=osb.protocol,
            request_timeout_seconds=osb.request_timeout_seconds,
            timeout_seconds=osb.timeout_seconds,
            gateway_port=osb.gateway_port,
            env=dict(osb.env),
            extra_pip=osb.extra_pip,
            resource=dict(osb.resource),
            network_policy=dict(osb.network_policy),
            entrypoint=osb.entrypoint,
        )
    return build_local_workspace(str(host_workdir))


class SandboxManager:
    def __init__(
        self,
        policy: SandboxPolicy,
        *,
        workspace_factory: WorkspaceFactory | None = None,
        probe: Callable[[], tuple[bool, str]] | None = None,
        opensandbox_probe: Callable[[], tuple[bool, str]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        negative_ttl: float = _NEGATIVE_TTL_S,
    ) -> None:
        self.policy = policy
        self._factory = workspace_factory or _default_factory
        self._probe = probe or docker_available
        self._probe_osb = opensandbox_probe or (lambda: opensandbox_available(policy))
        self._clock = clock
        self._negative_ttl = negative_ttl
        self._entries: dict[tuple[str, str, str], _Entry] = {}
        self._locks: dict[tuple[str, str, str], asyncio.Lock] = {}

        self._resolution: dict[str, tuple[float, Mode, str]] = {}

        self._failures: dict[str, SandboxUnavailable] = {}
        self._failed_hosts: set[str] = set()
        self._primary_host: str | None = None
        self._progress: dict[str, str] = {"stage": "unknown"}
        self._progress_since = self._clock()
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
        self._stage("probing")
        try:
            mode, reason = await self._resolve_mode(bound=required)
        except SandboxUnavailable as exc:
            self._record_failure(host, exc)
            raise
        return await self._cached_or_create(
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
        return await self._cached_or_create("local", host, "", reapable=reapable)

    def _record_failure(self, host: Path, exc: SandboxUnavailable) -> None:
        self._failures[str(host)] = exc
        self._failed_hosts.add(str(host))
        self._stage("failed")

    async def _cached_or_create(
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
        key = self._key(mode, host, bind_key=bind_key)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            entry = self._entries.get(key)
            if entry is not None and entry.target.host_workdir == host:
                entry.last_used = self._clock()
                entry.reapable = entry.reapable and reapable
                self._clear_failure(host)
                self._stage("ready")
                return entry.target
            self._stage("initializing")
            try:
                target = await self._create(
                    mode,
                    host,
                    reason,
                    bind_key=bind_key,
                    tool_workdir=tool_workdir,
                    bound=bound,
                )
            except SandboxUnavailable as exc:
                self._record_failure(host, exc)
                raise
            self._entries[key] = _Entry(target, self._clock(), reapable)
            self._clear_failure(host)
            self._stage("ready")
            return target

    async def _resolve_mode(self, *, bound: bool = False) -> tuple[Mode, str]:
        requested = self.policy.mode
        if requested == "local":
            if bound:
                raise SandboxUnavailable(
                    CODE_WORKSPACE_SANDBOX_REQUIRED, "工作区已绑定沙箱，但配置为 local"
                )
            return "local", ""
        now = self._clock()
        cached = self._resolution.get(requested)
        if cached is not None and cached[0] > now:
            return self._apply_required(requested, cached[1], cached[2], bound=bound)
        mode, reason = self._resolve_uncached(requested)

        self._resolution[requested] = (now + self._negative_ttl, mode, reason)
        return self._apply_required(requested, mode, reason, bound=bound)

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
                CODE_WORKSPACE_SANDBOX_REQUIRED,
                _detail_of(reason) or "沙箱不可用，且该工作区已绑定沙箱",
            )
        if requested == "auto" or mode != "local" or not reason:
            return mode, reason
        if self.policy.required:
            raise SandboxUnavailable(self._required_code(requested, reason), _detail_of(reason))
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
        return _code_of(reason) if requested == "opensandbox" else CODE_UNAVAILABLE

    async def _create(
        self,
        mode: Mode,
        host: Path,
        reason: str,
        *,
        bind_key: str = "",
        tool_workdir: str = "",
        bound: bool = False,
    ) -> ExecutionTarget:

        extra = {"bind_key": bind_key} if bind_key else {}
        workspace = self._factory(mode, host, self.policy, **extra)
        started = time.perf_counter()
        try:
            await workspace.initialize()
        except Exception as exc:  # noqa: BLE001 - 失败语义由配置决定
            await self._safe_close(workspace)
            if mode == "local":
                raise
            if bound:
                raise SandboxUnavailable(
                    CODE_WORKSPACE_SANDBOX_REQUIRED,
                    f"沙箱启动失败，且该工作区已绑定沙箱（不许回落本机）：{exc}",
                ) from exc
            code = _classify(exc, mode)
            message = f"{code}: {exc}"
            if self.policy.required:
                raise SandboxUnavailable(code, str(exc)) from exc
            logger.warning("%s 执行面初始化失败，回落本机（%s）", mode, message)
            return await self._create("local", host, message)
        init_ms = int((time.perf_counter() - started) * 1000)
        return build_target(
            workspace,
            host,
            degraded_reason=reason,
            init_ms=init_ms,
            tool_workdir=tool_workdir,
        )

    def _key(self, mode: Mode, host: Path, *, bind_key: str = "") -> tuple[str, str, str]:
        if mode == "docker":
            image = self.policy.docker.base_image
        elif mode == "opensandbox":
            image = self.policy.opensandbox.image
        else:
            image = ""
        identity = bind_key if mode == "opensandbox" and bind_key else str(host)
        return mode, identity, image

    @staticmethod
    async def _safe_close(workspace: WorkspaceBase | None) -> None:
        if workspace is None:
            return
        try:
            await workspace.close()
        except Exception:  # noqa: BLE001 - 关闭失败不应掩盖真正的错误
            logger.warning("关闭执行面失败，容器可能残留", exc_info=True)

    async def close(self, host_workdir: str | Path) -> None:
        host = str(Path(host_workdir).expanduser().resolve())
        keys = [
            key for key, entry in self._entries.items() if str(entry.target.host_workdir) == host
        ]
        for key in keys:
            entry = self._entries.pop(key)
            await self._safe_close(entry.target.workspace)

    async def close_all(self) -> None:
        entries = list(self._entries.values())
        self._entries.clear()
        for entry in entries:
            await self._safe_close(entry.target.workspace)

    async def reap_idle(self) -> int:
        deadline = self._clock() - self.policy.ttl_seconds
        stale = [
            key
            for key, entry in self._entries.items()
            if entry.reapable and entry.last_used < deadline
        ]
        for key in stale:
            entry = self._entries.pop(key)
            await self._safe_close(entry.target.workspace)
        return len(stale)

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
            self._resolution.clear()
            self._failures.clear()
            self._stage("probing")
            hosts = {str(entry.target.host_workdir) for entry in self._entries.values()}
            hosts.update(self._failed_hosts)
            for host in sorted(hosts):
                await self._drop_degraded(host)
                try:
                    await self.ensure(host)
                except SandboxUnavailable as exc:
                    self._failures[host] = exc
                    self._failed_hosts.add(host)
            return self.status()

    @asynccontextmanager
    async def workspace(self, host_workdir: str | Path) -> AsyncIterator[ExecutionTarget]:
        target = await self.ensure(host_workdir, reapable=True)
        try:
            yield target
        finally:
            await self.close(host_workdir)

    def set_primary(self, host_workdir: str | Path | None) -> None:
        self._primary_host = (
            str(Path(host_workdir).expanduser().resolve()) if host_workdir is not None else None
        )

    def status(self, host_workdir: str | Path | None = None) -> dict[str, object]:
        if host_workdir is not None:
            return self._status_of(host_workdir)
        entries = list(self._entries.values())
        primary = self._primary_entry(entries)
        payload = self._base_status(primary, len(entries))
        payload["workspaces"] = [self._entry_payload(entry) for entry in entries]
        return payload

    def _status_of(self, host_workdir: str | Path) -> dict[str, object]:
        host = str(Path(host_workdir).expanduser().resolve())
        entry = self._entry_for(host)
        payload = self._base_status(entry, len(self._entries))
        failure = self._failures.get(host)
        if entry is None and failure is not None:
            payload.update(self._failure_status(failure.code, failure.message))
            payload["state"] = "failed"
            payload["degraded"] = True
        elif entry is None:
            payload["state"] = "unknown"
        if entry is not None:
            payload["workspaces"] = [self._entry_payload(entry)]
        else:
            payload["workspaces"] = []
        return payload

    def _base_status(self, primary: _Entry | None, count: int) -> dict[str, object]:
        target = primary.target if primary is not None else None
        effective = self._effective_mode(target, count)
        reason = target.degraded_reason if target is not None else ""
        state = self._aggregate_state()
        code, message, hint, retryable = self._failure_fields(reason)
        init_ms = target.init_ms if target is not None else 0
        payload: dict[str, object] = {
            "requested": self.policy.mode,
            "mode": self.policy.mode,
            "effective": effective,
            "provider": effective,
            "isolation": self._isolation_for(effective),
            "state": state,
            "required": self.policy.required,
            "degraded": bool(reason) or state == "failed",
            "reason": reason,
            "code": code,
            "message": message,
            "hint": hint,
            "retryable": retryable,
            "checked_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "image": self._image_for(effective),
            "containers": count,
            "reused": None,
            "progress": self._progress_payload(),
            "workspaces": [],
        }
        payload.update(self._target_scalars(target))
        payload["bootstrap_skipped"] = self._bootstrap_skipped(effective, init_ms)
        return payload

    @staticmethod
    def _effective_mode(target: ExecutionTarget | None, count: int) -> str:
        if target is not None:
            return target.mode
        return "local" if count == 0 else "mixed"

    @staticmethod
    def _isolation_for(effective: str) -> str:
        return "none" if effective == "mixed" else isolation_of(effective)

    def _failure_fields(self, reason: str) -> tuple[str, str, str, bool]:
        if reason:
            code = _code_of(reason)
            message = _detail_of(reason)
        else:
            failure = self._first_failure()
            code = failure.code if failure else ""
            message = failure.message if failure else ""
        hint, retryable = _FAILURE_HINTS.get(code, ("", True))
        return code, message, hint, retryable

    @staticmethod
    def _target_scalars(target: ExecutionTarget | None) -> dict[str, object]:
        if target is None:
            return {
                "workspace_id": "",
                "sandbox_id": "",
                "host_workdir": "",
                "tool_workdir": "",
                "init_ms": 0,
            }
        return {
            "workspace_id": getattr(target.workspace, "workspace_id", ""),
            "sandbox_id": target.sandbox_id,
            "host_workdir": str(target.host_workdir),
            "tool_workdir": target.tool_workdir,
            "init_ms": target.init_ms,
        }

    def _failure_status(self, code: str, message: str) -> dict[str, object]:
        hint, retryable = _FAILURE_HINTS.get(code, ("", True))
        return {
            "code": code,
            "message": message,
            "hint": hint,
            "retryable": retryable,
            "effective": "local",
            "provider": "local",
            "isolation": "none",
            "degraded": True,
            "reason": f"{code}: {message}" if message else code,
        }

    def _entry_payload(self, entry: _Entry) -> dict[str, object]:
        target = entry.target
        reason = target.degraded_reason
        code = _code_of(reason) if reason else ""
        hint, retryable = _FAILURE_HINTS.get(code, ("", True))
        return {
            "host_workdir": str(target.host_workdir),
            "effective": target.mode,
            "isolation": isolation_of(target.mode),
            "state": "degraded" if reason else "ready",
            "degraded": bool(reason),
            "code": code,
            "message": _detail_of(reason),
            "hint": hint,
            "retryable": retryable,
            "init_ms": target.init_ms,
            "sandbox_id": target.sandbox_id,
        }

    def _primary_entry(self, entries: list[_Entry]) -> _Entry | None:
        if self._primary_host is not None:
            for entry in entries:
                if str(entry.target.host_workdir) == self._primary_host:
                    return entry
        return entries[0] if len(entries) == 1 else None

    def _entry_for(self, host: str) -> _Entry | None:
        for entry in self._entries.values():
            if str(entry.target.host_workdir) == host:
                return entry
        return None

    def _first_failure(self) -> SandboxUnavailable | None:
        return next(iter(self._failures.values()), None)

    def _aggregate_state(self) -> str:
        if self._failures:
            return "failed"
        if any(entry.target.degraded_reason for entry in self._entries.values()):
            return "degraded"
        if self._entries:
            return "ready"
        if self._progress.get("stage") in ("probing", "initializing"):
            return "checking"
        return "unknown"

    async def _drop_degraded(self, host: str) -> None:
        stale = [
            key
            for key, entry in self._entries.items()
            if str(entry.target.host_workdir) == host and entry.target.degraded_reason
        ]
        for key in stale:
            await self._safe_close(self._entries.pop(key).target.workspace)

    def _clear_failure(self, host: Path) -> None:
        self._failures.pop(str(host), None)
        self._failed_hosts.discard(str(host))

    def _stage(self, stage: str) -> None:
        self._progress = {"stage": stage}
        self._progress_since = self._clock()

    def _progress_payload(self) -> dict[str, object]:
        stage = self._progress.get("stage", "unknown")
        elapsed = int((self._clock() - self._progress_since) * 1000)
        return {"stage": stage, "elapsed_ms": elapsed}

    def _image_for(self, effective: str) -> str:
        if effective == "docker":
            return self.policy.docker.base_image
        if effective == "opensandbox":
            return self.policy.opensandbox.image
        return ""

    @staticmethod
    def _bootstrap_skipped(effective: str, init_ms: int) -> bool | None:
        if effective != "opensandbox" or init_ms <= 0:
            return None
        return init_ms < _BOOTSTRAP_SLOW_MS


def _code_of(reason: str) -> str:
    code = reason.split(":", 1)[0].strip()
    return code or CODE_UNAVAILABLE


def _detail_of(reason: str) -> str:
    return reason.split(":", 1)[1].strip() if ":" in reason else ""


__all__ = [
    "CODE_AUTH_FAILED",
    "CODE_BOOTSTRAP_FAILED",
    "CODE_ENDPOINT_MISSING",
    "CODE_IMAGE_BUILD_FAILED",
    "CODE_IMAGE_UNAVAILABLE",
    "CODE_INITIALIZING",
    "CODE_PACKAGE_MISSING",
    "CODE_START_FAILED",
    "CODE_TIMEOUT",
    "CODE_UNAVAILABLE",
    "CODE_WORKSPACE_SANDBOX_REQUIRED",
    "SandboxManager",
    "SandboxUnavailable",
    "describe_failure",
    "docker_available",
    "opensandbox_available",
]
