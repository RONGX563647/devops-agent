"""执行面生命周期 —— 选择、初始化、复用、关闭（薄层，不复制容器逻辑）。

职责只有五件：

1. `ensure()`：按 `(mode, host_workdir, image)` 缓存已初始化的执行目标，同 key
   并发只创建一次；失败不写缓存，但探测失败进「负缓存」，避免每个新工作区都重探；
2. `status()`：按宿主目录给出真实生效模式、隔离级别、状态机与失败原因（不再取
   第一个缓存项冒充整体状态）；
3. `close()` / `close_all()`：调用 `workspace.close()`（opensandbox 即 pause），
   异常只记录不抛出；
4. `reap_idle()` + `start_reaper()`：按 TTL 回收可回收工作区（评测 case），聊天主
   工作区不回收；
5. `retry()`：清空负缓存与失败标记后重新探测 / 初始化，供诊断面板调用。

为什么不用 `agentscope.app._manager.DockerWorkspaceManager`：它位于私有模块，
隔离键是 `(user_id, agent_id)`，与本仓库「按 workdir 复用 + 评测按 case 销毁」
不一致；直接依赖私有 API 会在小版本升级时断。
"""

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

# Docker 探测超时：daemon 卡死时不要让启动无限等待
_PROBE_TIMEOUT_S = 5.0

# 探测失败负缓存窗口：窗口内同一请求模式不再重复探测（OSB 坏掉时最省时间）
_NEGATIVE_TTL_S = 30.0

# 后台 TTL 回收的默认调度间隔
_REAP_INTERVAL_S = 60.0

# 失败原因码（与 SPEC-0018 §8 / SPEC-0019 §6 的失败语义矩阵一致）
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
# OpenSandbox 服务端本身不可达（连不上 / 健康检查不过）：与「配置缺失」分开，
# 因为修法完全不同 —— 前者要起服务，后者要改配置。
CODE_ENDPOINT_UNREACHABLE = "sandbox_endpoint_unreachable"
# 工作区已绑定沙箱但拿不到沙箱（SPEC-0026 §9.2）：拒绝回落，不制造第二份真相
CODE_WORKSPACE_SANDBOX_REQUIRED = "workspace_sandbox_required"

# 错误码 → (修复建议, 是否可重试)。文案只在这里与前端词典各一份，禁止三处各写。
_FAILURE_HINTS: dict[str, tuple[str, bool]] = {
    # docker_available() 的探测原因用的是这个码，与 required 拒绝码分开登记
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
    CODE_INITIALIZING: ("执行环境正在初始化，请稍后重试", True),
    CODE_WORKSPACE_SANDBOX_REQUIRED: (
        "工作区已绑定沙箱，沙箱不可用时不会回落到宿主目录；恢复沙箱后重试",
        True,
    ),
}

# `init_ms` 超过该阈值即判定走了 bootstrap（spec §10 允许的经验判据，不伪造布尔值）
_BOOTSTRAP_SLOW_MS = 30_000


class SandboxUnavailable(RuntimeError):
    """`required=true` 时初始化失败：调用方必须拒绝服务，不得回落宿主。"""

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}" if message else code)


@dataclass(slots=True)
class _Entry:
    """缓存项：执行目标 + 最近使用时间 + 是否可被 TTL 回收。"""

    target: ExecutionTarget
    last_used: float
    reapable: bool


def describe_failure(code: str, detail: str = "") -> dict[str, object]:
    """把错误码翻译成前端可直接展示的结构化描述（503 / 诊断共用）。"""
    hint, retryable = _FAILURE_HINTS.get(code, ("", True))
    return {
        "code": code,
        "message": detail or hint or code,
        "hint": hint,
        "retryable": retryable,
    }


def docker_available() -> tuple[bool, str]:
    """探测 Docker daemon 是否可用；返回 `(可用, 不可用原因)`。

    先看 CLI 是否在 PATH，再跑 `docker info`：只检查 CLI 会把「装了客户端但
    daemon 没起」误判为可用，随后在容器创建时才失败，错误出现在更难解释的位置。
    """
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
    """探测 OpenSandbox 后端是否可用；返回 `(可用, 不可用原因)`。

    只做两项本地判断，不发网络请求：启动期等待远端会把「服务慢」变成「进程起不来」，
    连通性 / 认证 / 镜像错误一律留给 `initialize()` 走失败矩阵。

    「服务端没起」这件事由两处回答，都不在这个探测里：失败时
    `_classify_opensandbox` 给出 `sandbox_endpoint_unreachable`（连不上）；
    用户主动点诊断时 `doctor` 的 `osb_endpoint` 一项直接探 `/health`。
    """
    if importlib.util.find_spec("opensandbox") is None:
        return False, (
            f"{CODE_PACKAGE_MISSING}: 未安装 opensandbox（pip install -e '.[opensandbox]'）"
        )
    if not policy.opensandbox.domain:
        # 空 domain 时 SDK 是否存在可用默认值不属于本仓库能保证的契约；
        # 当作「未配置 endpoint」显式失败，胜过在 initialize 时给出含糊错误。
        return False, f"{CODE_ENDPOINT_MISSING}: 未配置 sandbox.opensandbox.domain"
    return True, ""


def _classify(exc: BaseException, mode: Mode) -> str:
    """把初始化异常归类成失败原因码（用于 `/health` 与排障）。

    docker 与 opensandbox 的错误文案不同，分开归类；顺序是先超时（最确定），
    再按各后端的关键词匹配，都不中就给通用的启动失败。
    """
    text = f"{type(exc).__name__}: {exc}".lower()
    if "timeout" in text or "timed out" in text:
        return CODE_TIMEOUT
    if mode == "opensandbox":
        return _classify_opensandbox(text)
    if "image" in text or "build" in text:
        return CODE_IMAGE_BUILD_FAILED
    return CODE_START_FAILED


def _classify_opensandbox(text: str) -> str:
    """OpenSandbox 特有错误分类（text 已转小写）。

    连不上服务端的关键词要排在最前面：SDK 把 httpx 的连接错误包成
    「Network connectivity error: All connection attempts failed」，
    不单独识别的话会落进通用的 `sandbox_start_failed`，提示语说「检查端口占用、
    内存与镜像入口」—— 而实际要做的是把 OpenSandbox 服务端起起来。
    """
    if any(
        word in text
        for word in (
            "all connection attempts failed",
            "network connectivity error",
            "connection refused",
            "failed to establish a new connection",
        )
    ):
        return CODE_ENDPOINT_UNREACHABLE
    if "bootstrap" in text:
        return CODE_BOOTSTRAP_FAILED
    if any(word in text for word in ("401", "403", "auth", "unauthorized", "permission")):
        return CODE_AUTH_FAILED
    if "image" in text or "manifest" in text:
        return CODE_IMAGE_UNAVAILABLE
    return CODE_START_FAILED


WorkspaceFactory = Callable[..., WorkspaceBase]


def _default_factory(
    mode: Mode, host_workdir: Path, policy: SandboxPolicy, bind_key: str = ""
) -> WorkspaceBase:
    """按模式构造 workspace（构造不启动容器 / 沙箱）。

    `bind_key` 是 opensandbox 的复用键：绑定过工作区时用 `ws_xxx`，否则回落到
    宿主路径哈希。同一个工作区换宿主目录（搬机器）仍应接回原沙箱，因此键不能
    再是路径本身。
    """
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
    """按 workdir 管理执行面的初始化、复用与关闭。"""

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
        # 负缓存：请求模式 → (过期时刻, 解析出的模式, 失败原因)，只缓存回落/探测失败
        self._resolution: dict[str, tuple[float, Mode, str]] = {}
        # required 失败按目录记录：即使没有缓存项，状态接口也要能说出为什么不可用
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
        """取得（必要时创建）该工作目录的执行目标；同 key 并发只初始化一次。

        1) 解析请求模式，必要时探测后端（失败按 required/auto 决定回落或拒绝）；
        2) 命中缓存直接返回并刷新最近使用时间；
        3) 未命中则在 per-key 锁内创建并初始化，失败不写缓存。

        `binding` 为真表示该目录已绑定沙箱（`sandbox_state` 非 none）：此时
        **不允许回落 local**（SPEC-0026 §9.2）。宿主目录里也有一份代码，回落会让
        Agent 在另一份树上改动，而用户以为改的是沙箱那份 —— 这是数据分叉，
        不是可用性优化。唯一例外是 `state=none`（从未建过沙箱，宿主就是唯一副本）。
        """
        host = Path(host_workdir).expanduser().resolve()
        required = binding and sandbox_state not in ("", "none")
        self._stage("probing")
        try:
            mode, reason = await self._resolve_mode(bound=required)
        except SandboxUnavailable as exc:
            self._failures[str(host)] = exc
            self._failed_hosts.add(str(host))
            self._stage("failed")
            raise
        key = self._key(mode, host, bind_key=bind_key)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            entry = self._entries.get(key)
            # 缓存项还要校验宿主目录：`host_workdir` 仍承担审计与回落来源两个职责，
            # 搬了目录却拿到旧 target 会把审计写成旧路径。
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
                    bound=required,
                )
            except SandboxUnavailable as exc:
                self._failures[str(host)] = exc
                self._failed_hosts.add(str(host))
                self._stage("failed")
                raise
            self._entries[key] = _Entry(target, self._clock(), reapable)
            self._clear_failure(host)
            self._stage("ready")
            return target

    async def ensure_local(
        self, host_workdir: str | Path, *, reapable: bool = False
    ) -> ExecutionTarget:
        """强制本机执行面，不受 `policy.mode` 影响。

        用于「本地目录工作区」与全局沙箱并存的场景：宿主目录里的文件沙箱看不到，
        把它塞进远端只会得到一个空副本。缓存键与 `ensure(mode=local)` 相同，
        因此同一个目录不会同时留下两份本机目标。
        """
        host = Path(host_workdir).expanduser().resolve()
        key = self._key("local", host)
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
                target = await self._create("local", host, "")
            except SandboxUnavailable as exc:
                self._failures[str(host)] = exc
                self._failed_hosts.add(str(host))
                self._stage("failed")
                raise
            self._entries[key] = _Entry(target, self._clock(), reapable)
            self._clear_failure(host)
            self._stage("ready")
            return target

    async def _resolve_mode(self, *, bound: bool = False) -> tuple[Mode, str]:
        """解析实际生效模式：远程后端先探测，失败按 required/auto 回落。

        `auto` 的优先级固定为 opensandbox → docker → local，每级失败原因拼进
        `degraded_reason`，不允许静默降级。回落结果进负缓存，窗口内不再重复探测。

        `bound=True`（已绑定沙箱）时，落到 local 一律拒绝：`required=false`
        也不能覆盖这条 —— 配置允许的是「没有沙箱就别用沙箱」，不是「换一份代码改」。
        """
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
        # 结果在窗口内复用：失败避免反复重探，成功也避免每个新工作区都敲一次 daemon
        self._resolution[requested] = (now + self._negative_ttl, mode, reason)
        return self._apply_required(requested, mode, reason, bound=bound)

    def _resolve_uncached(self, requested: str) -> tuple[Mode, str]:
        """未命中负缓存时真正探测一次；返回 `(模式, 失败原因)`，不在这里抛。"""
        if requested == "auto":
            return self._resolve_auto()
        ok, why = self._probe_for(requested)
        if ok:
            return cast(Mode, requested), ""
        return "local", why

    def _apply_required(
        self, requested: str, mode: Mode, reason: str, *, bound: bool = False
    ) -> tuple[Mode, str]:
        """按 `required` 决定失败语义：required=true 抛，不回落宿主。

        已绑定沙箱的工作区优先于 `required=false`：回落 local 不是降级，
        是把 Agent 换到另一份文件树上改（SPEC-0026 §9.2 的红线）。
        """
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
        """`auto` 的固定优先级：opensandbox → docker → local。"""
        ok, why_osb = self._probe_osb()
        if ok:
            return "opensandbox", ""
        ok, why_docker = self._probe()
        if ok:
            return "docker", ""
        return "local", "; ".join(part for part in (why_osb, why_docker) if part)

    def _probe_for(self, mode: str) -> tuple[bool, str]:
        """按模式选择探测函数。"""
        return self._probe_osb() if mode == "opensandbox" else self._probe()

    @staticmethod
    def _required_code(requested: str, reason: str) -> str:
        """required=true 拒绝服务时的错误码：opensandbox 保留具体原因码。"""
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
        """构造并初始化 workspace；远程后端失败时按配置回落或拒绝。

        已绑定沙箱（`bound=True`）时**不许**回落 local：这里原本是第二个漏点 ——
        `_resolve_mode` 拦住了「模式解析就落到 local」，但「解析成 opensandbox、
        启动却失败」还会从这条回落路径造出第二份代码树。
        """
        # 只有绑定了工作区才多传 `bind_key`：未绑定路径下保持既有工厂的三参签名，
        # 否则所有自定义 factory（测试替身、部署侧注入）会被一个没用到的参数打挂。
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
        """缓存键：模式 + 身份 + 镜像；换镜像必须产生新沙箱。

        opensandbox 的复用由远端 metadata（`bind_key`）决定，宿主路径不再是键的
        一部分：同一工作区换个目录仍应接回原沙箱，反之亦然。键里仍带镜像，
        因为换镜像必须新建实例（`epoch+1`）。
        """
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
        """关闭 workspace；容器 / 沙箱残留只记录，不向调用方抛。"""
        if workspace is None:
            return
        try:
            await workspace.close()
        except Exception:  # noqa: BLE001 - 关闭失败不应掩盖真正的错误
            logger.warning("关闭执行面失败，容器可能残留", exc_info=True)

    async def close(self, host_workdir: str | Path) -> None:
        """关闭该宿主目录对应的所有工作区（评测 case 结束时调用）。"""
        host = str(Path(host_workdir).expanduser().resolve())
        keys = [
            key for key, entry in self._entries.items() if str(entry.target.host_workdir) == host
        ]
        for key in keys:
            entry = self._entries.pop(key)
            await self._safe_close(entry.target.workspace)

    async def close_all(self) -> None:
        """关闭全部工作区；幂等。"""
        entries = list(self._entries.values())
        self._entries.clear()
        for entry in entries:
            await self._safe_close(entry.target.workspace)

    async def reap_idle(self) -> int:
        """回收空闲超过 TTL 的可回收工作区；返回回收数量。"""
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
        """启动后台 TTL 回收；重复调用是空操作（必须在事件循环内调用）。"""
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
        """停止后台 TTL 回收；幂等。"""
        task = self._reaper
        self._reaper = None
        if task is not None:
            task.cancel()

    async def retry(self) -> dict[str, object]:
        """清空负缓存与失败标记后重新探测 / 初始化，返回最新状态。

        并发调用合并为一次：诊断面板连点「重试」不会把同一批探测打多遍。
        """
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
        """按 case 创建/销毁独立工作区（评测路径），退出时立即关闭。"""
        target = await self.ensure(host_workdir, reapable=True)
        try:
            yield target
        finally:
            await self.close(host_workdir)

    def set_primary(self, host_workdir: str | Path | None) -> None:
        """标记聊天主工作区：整体状态以它为准，不再从缓存里随便挑一个。"""
        self._primary_host = (
            str(Path(host_workdir).expanduser().resolve()) if host_workdir is not None else None
        )

    def status(self, host_workdir: str | Path | None = None) -> dict[str, object]:
        """执行面自述：整体状态或指定目录的状态。

        `host_workdir` 为空时返回聚合视图（含 `workspaces` 逐目录明细）；给定时只
        描述该目录。`effective` 一律是真实生效值，`requested` 只表示配置来源。
        """
        if host_workdir is not None:
            return self._status_of(host_workdir)
        entries = list(self._entries.values())
        primary = self._primary_entry(entries)
        payload = self._base_status(primary, len(entries))
        payload["workspaces"] = [self._entry_payload(entry) for entry in entries]
        return payload

    def _status_of(self, host_workdir: str | Path) -> dict[str, object]:
        """单个目录的状态；未初始化时给出 unknown / failed，而不是别人的状态。"""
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
        """整体 / 主工作区的标量字段；多工作区下 `effective` 仅在混合时为 mixed。"""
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
        """主工作区模式；没有主工作区时按「空 / 混合」区分。"""
        if target is not None:
            return target.mode
        return "local" if count == 0 else "mixed"

    @staticmethod
    def _isolation_for(effective: str) -> str:
        """mixed 没有单一隔离级别，按无隔离展示。"""
        return "none" if effective == "mixed" else isolation_of(effective)

    def _failure_fields(self, reason: str) -> tuple[str, str, str, bool]:
        """从降级原因或必填失败里取 (code, message, hint, retryable)。"""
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
        """主工作区相关的标量；没有目标时全部给中性默认值。"""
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
        """失败态的标量字段（与 `_base_status` 同形，只改与失败相关的键）。"""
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
        """单个缓存项的逐目录明细。"""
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
        """聊天主工作区优先；没有标记时只在「唯一缓存项」下退让，不随便挑。"""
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
        """重试前清掉该目录的降级缓存：否则旧的本机 target 会和新 target 并存。"""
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
        """实际生效后端使用的镜像；local 无镜像。"""
        if effective == "docker":
            return self.policy.docker.base_image
        if effective == "opensandbox":
            return self.policy.opensandbox.image
        return ""

    @staticmethod
    def _bootstrap_skipped(effective: str, init_ms: int) -> bool | None:
        """预配置是否生效的经验判断：远程后端且启动未超过慢路径阈值。"""
        if effective != "opensandbox" or init_ms <= 0:
            return None
        return init_ms < _BOOTSTRAP_SLOW_MS


def _code_of(reason: str) -> str:
    """从探测原因里取失败码（`code: detail` 的 code 部分）。"""
    code = reason.split(":", 1)[0].strip()
    return code or CODE_UNAVAILABLE


def _detail_of(reason: str) -> str:
    """从探测原因里取人话部分（`code: detail` 的 detail 部分）。"""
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
