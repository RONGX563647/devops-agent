"""同步端口协议 —— 能力模块与适配器之间的稳定契约。

为什么需要这一层：一轮 run 的生命周期必须**同步**拿到 `run_id` 才能发 SSE 帧，
所以存储实现不能是异步事件；但业务模块（conversation）又不该 import telemetry 的
具体适配器。端口把「用例需要什么」与「用 sqlite 怎么实现」分开：

- `RunTracker`：一次运行记录器的必需面（建 run / 接管 / 消费事件 / 收尾 / 挂起）；
- `RunTrackerFactory`：装配根注入的构造器，让用例不必知道具体实现类；
- `PendingRunStore`：挂起态读写（load / resolve / bump_asks）；
- `EventBus` / `Clock` / `IdGenerator`：分析事件与可确定性测试的扩展点。

不变量与边界：

- 本包只依赖 `contract`（`PendingPayload` 是挂起载荷的线协议形状）；
- 端口是 Protocol，不做运行时校验，也不提供默认实现 —— 实现留在各适配器；
- 增加端口的前提是「≥2 个实现或 ≥2 个调用方」，否则直接调用更简单。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from devops_agent.contract import PendingPayload
from devops_agent.ports.capability_runner import CapabilityRunner as CapabilityRunner
from devops_agent.ports.capability_runner import DiscoveredTool as DiscoveredTool
from devops_agent.ports.capability_runner import MaterializeResult as MaterializeResult
from devops_agent.ports.capability_runner import McpServerSpec as McpServerSpec
from devops_agent.ports.capability_runner import ProbeResult as ProbeResult
from devops_agent.ports.capability_runner import SkillFiles as SkillFiles
from devops_agent.ports.container import AppStatus as AppStatus
from devops_agent.ports.container import CapabilityHealth as CapabilityHealth
from devops_agent.ports.container import Container as Container
from devops_agent.ports.container import QualitySamples as QualitySamples
from devops_agent.ports.container import Readiness as Readiness
from devops_agent.ports.container import SandboxRecovery as SandboxRecovery
from devops_agent.ports.container import ServiceMissing as ServiceMissing
from devops_agent.ports.container import container_of as container_of


class RunTracker(Protocol):
    """一次运行记录器的最小面：run 生命周期同步、事件消费尽力而为。"""

    @property
    def run_id(self) -> int | None:
        """当前 run 主键；尚未 `start` 时为 None。"""
        ...

    @property
    def final_text(self) -> str:
        """本轮累积的最终输出正文（收尾帧要用）。"""
        ...

    @property
    def token_usage(self) -> tuple[int, int]:
        """(input_tokens, output_tokens) 全程累加值。"""
        ...

    @property
    def cache_usage(self) -> tuple[int, int]:
        """(cache_input_tokens, cache_creation_input_tokens) 全程累加值。"""
        ...

    def start(self, session_id: str, user_input: str) -> int:
        """建立 run 记录并返回 run_id（幂等）。"""
        ...

    def attach(self, run_id: int, session_id: str) -> int:
        """接管一条已存在的 run（确认续跑），不新开记录。"""
        ...

    def consume(self, event: dict[str, object]) -> None:
        """消费一个事件 dict；未知事件必须静默忽略。"""
        ...

    def finish(self, status: str | None = None, error: str | None = None) -> int:
        """回填终态与汇总并返回 run_id（幂等）。"""
        ...

    def park(self, pending_json: str, expires_at: str) -> bool:
        """把当前 run 标记为等待确认，返回是否写成功。"""
        ...

    def note_web_access(self, **fields: object) -> None:
        """记录一项网络获取决策（可多次调用，收尾时一次落库）。"""
        ...


class RunTrackerFactory(Protocol):
    """按本轮上下文造一个 `RunTracker`；由装配根注入具体适配器。"""

    def __call__(
        self,
        db_path: Path | None = None,
        *,
        domain: str = ...,
        model: str = ...,
        request_id: str = ...,
        permission: str = ...,
        model_params: Mapping[str, object] | None = ...,
        workspace_id: str = ...,
    ) -> RunTracker: ...


@dataclass(frozen=True, slots=True)
class PendingRun:
    """一条挂起中的 run（对外形状，不暴露数据库列名）。"""

    run_id: int
    session_id: str
    parked: bool
    expires_at: str
    permission: str
    payload: PendingPayload

    def owned_by(self, session_id: str) -> bool:
        """归属校验：只凭 run_id 就能读到别人待执行的命令原文。"""
        return self.session_id == session_id

    def is_expired(self, now: str) -> bool:
        """是否已过期；空 expires_at 视为永不过期（兼容老记录）。"""
        return bool(self.expires_at) and self.expires_at <= now

    @property
    def tool_calls(self) -> list[dict[str, object]]:
        """待确认调用（命令原文以服务端这份为权威）。"""
        return self.payload.tool_calls


class PendingRunStore(Protocol):
    """挂起态读写端口：实现可以是 SQLite，也可以是测试替身。"""

    def load(self, run_id: int) -> PendingRun | None:
        """读挂起记录；不存在返回 None。"""
        ...

    def resolve(self, run_id: int, *, now: str) -> bool:
        """解除挂起（幂等）：只有真正把 parked 翻成 0 的调用返回 True。"""
        ...

    def bump_asks(self, run_id: int | None) -> int | None:
        """本 run 的打扰次数 +1；None 表示不可得。"""
        ...


class EventBus(Protocol):
    """领域事件发布端口：尽力而为，消费端按 event_id 幂等。"""

    def publish(self, event: object) -> None: ...


class Clock(Protocol):
    """可注入的时钟，让 domain/application 的用例可确定性测试。"""

    def now_iso(self) -> str: ...


class IdGenerator(Protocol):
    """可注入的 id 生成器（事件 / 幂等键）。"""

    def new_id(self) -> str: ...


__all__ = [
    "AppStatus",
    "CapabilityHealth",
    "CapabilityRunner",
    "Clock",
    "Container",
    "DiscoveredTool",
    "EventBus",
    "MaterializeResult",
    "McpServerSpec",
    "ProbeResult",
    "QualitySamples",
    "Readiness",
    "SandboxRecovery",
    "ServiceMissing",
    "SkillFiles",
    "IdGenerator",
    "PendingRun",
    "PendingRunStore",
    "RunTracker",
    "RunTrackerFactory",
    "container_of",
]
