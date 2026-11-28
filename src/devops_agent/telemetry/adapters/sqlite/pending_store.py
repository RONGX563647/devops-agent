"""挂起态 SQLite 适配器 —— 实现 `ports.PendingRunStore`。

为什么放在 telemetry 适配器：挂起态存在 `runs` 表（telemetry 拥有的表），
读写都经由 telemetry 的 repository；conversation 只认端口，不再 import SQL。

不变式：数据库列名只在本文件出现，对外是 `ports.PendingRun`；所有状态迁移都是
条件 UPDATE，影响 0 行即「已被别人改过」（见 `resolve`）。

并发：每次调用都开短连接。挂起发生在一次 SSE 请求、确认发生在另一次请求 /
线程，复用长连接会触发 sqlite3 的线程归属错误；短连接把这个坑关在门内。
"""

from __future__ import annotations

from devops_agent.contract import PendingPayload
from devops_agent.ports import PendingRun
from devops_agent.telemetry.adapters.sqlite import repository as repo


def _as_text(value: object) -> str | None:
    """把列值收敛成「字符串或 None」：老库可能存 NULL，JSON 解析侧只认这两种。"""
    return None if value is None else str(value)


class PendingStore:
    """挂起态读写（当前落 SQLite；conversation 只依赖 `ports.PendingRunStore`）。"""

    def load(self, run_id: int) -> PendingRun | None:
        """读挂起记录；不存在返回 None（由调用方映射成 404）。"""
        with repo.connect() as conn:
            repo.init_db(conn)
            row = repo.get_pending(conn, run_id)
        if row is None:
            return None
        return PendingRun(
            run_id=int(str(row["run_id"])),
            session_id=str(row["session_id"]),
            parked=bool(row["parked"]),
            expires_at=str(row["expires_at"] or ""),
            permission=str(row["permission"] or ""),
            payload=PendingPayload.from_json(_as_text(row["pending_json"])),
        )

    def resolve(self, run_id: int, *, now: str) -> bool:
        """解除挂起（幂等）：只有把 parked 从 1 翻成 0 的请求拿到 True。

        过期判定与状态迁移在同一条 SQL 里，避免「先查再改」的竞态窗口。
        """
        with repo.connect() as conn:
            repo.init_db(conn)
            return repo.unpark_run(conn, run_id, now=now)

    def bump_asks(self, run_id: int | None) -> int | None:
        """本 run 的打扰次数 +1；`None` 表示不可得 —— 怎么处理是策略。"""
        if run_id is None:
            return None
        with repo.connect() as conn:
            repo.init_db(conn)
            return repo.bump_asks(conn, run_id)


__all__ = ["PendingStore"]
