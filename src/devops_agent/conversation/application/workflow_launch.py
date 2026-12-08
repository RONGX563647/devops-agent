from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class RunState(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PARKED = "parked"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class RunSeed:
    run_id: str
    pipeline: str
    agent_key: str
    input: str
    stage_id: str
    stage_name: str = ""


@dataclass(frozen=True, slots=True)
class RunOutcome:
    status: RunState
    text: str = ""
    error: str = ""


class RunJournal(Protocol):
    def claim(self, run_id: str) -> RunSeed | None: ...

    def resume(self, run_id: str) -> RunSeed | None: ...

    def settle(self, run_id: str, seed: RunSeed | None, outcome: RunOutcome) -> None: ...

    def settle_stage(self, seed: RunSeed, outcome: RunOutcome) -> bool: ...

    def advance(self, run_id: str, seed: RunSeed) -> RunSeed | None: ...

    def record_health_failure(self, run_id: str, report: str) -> None: ...


class RunExecutor(Protocol):
    def execute(self, run_id: str) -> Coroutine[Any, Any, RunOutcome]: ...


TaskFactory = Callable[[Coroutine[Any, Any, RunOutcome]], asyncio.Task[RunOutcome]]


class WorkflowLauncher:
    def __init__(self, executor: RunExecutor, *, task_factory: TaskFactory | None = None) -> None:
        self._executor = executor
        self._task_factory = task_factory or asyncio.create_task
        self._tasks: dict[str, asyncio.Task[RunOutcome]] = {}

    def launch(self, run_id: str) -> asyncio.Task[RunOutcome]:
        running = self._tasks.get(run_id)
        if running is not None and not running.done():
            return running
        task = self._task_factory(self._executor.execute(run_id))
        self._tasks[run_id] = task
        task.add_done_callback(lambda done: self._forget(run_id, done))
        return task

    def active(self) -> list[str]:
        return [run_id for run_id, task in self._tasks.items() if not task.done()]

    async def drain(self, timeout: float | None = None) -> None:
        pending = [task for task in self._tasks.values() if not task.done()]
        if pending:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait(pending, timeout=timeout)

    def cancel_all(self) -> None:
        for task in list(self._tasks.values()):
            task.cancel()

    def _forget(self, run_id: str, task: asyncio.Task[RunOutcome]) -> None:
        self._tasks.pop(run_id, None)
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            logger.error("离屏运行 %s 失败：%s", run_id, error)


__all__ = [
    "RunExecutor",
    "RunJournal",
    "RunOutcome",
    "RunSeed",
    "RunState",
    "TaskFactory",
    "WorkflowLauncher",
]
