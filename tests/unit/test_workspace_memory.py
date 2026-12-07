from __future__ import annotations

import asyncio
from pathlib import Path

from devops_agent.config import HealthPolicy
from devops_agent.config.memory_policy import MemoryPolicy
from devops_agent.memory.long_term import LocalLongTerm
from devops_agent.memory.scope import effective_scope, resolve_scope_id
from devops_agent.records import RunRecord
from devops_agent.storage import repository as repo


def test_scope_resolution_prefers_workspace() -> None:
    policy = MemoryPolicy()
    assert effective_scope(policy, "ws_1") == "workspace"
    assert resolve_scope_id(policy, "s1", "ws_1") == "workspace:ws_1"
    assert effective_scope(policy, None) == "session"
    assert resolve_scope_id(policy, "s1", None) == "session:s1"


def test_same_workspace_shares_long_term(tmp_path: Path) -> None:
    db = tmp_path / "obs.db"
    policy = MemoryPolicy()
    writer = LocalLongTerm(policy.long_term, "workspace:ws_1", db, scope="workspace")
    reader = LocalLongTerm(policy.long_term, "workspace:ws_1", db, scope="workspace")
    asyncio.run(writer.write("部署脚本必须使用 uv lock 安装依赖"))
    hits = asyncio.run(reader.search("uv lock 安装", 5, 0.0))
    assert hits and "uv lock" in hits[0].text


def test_cross_workspace_long_term_is_zero(tmp_path: Path) -> None:
    db = tmp_path / "obs.db"
    policy = MemoryPolicy()
    alpha = LocalLongTerm(policy.long_term, "workspace:ws_a", db, scope="workspace")
    beta = LocalLongTerm(policy.long_term, "workspace:ws_b", db, scope="workspace")
    asyncio.run(alpha.write("alpha 仓库使用 pnpm"))
    assert asyncio.run(beta.search("pnpm", 10, 0.0)) == []
    assert len(asyncio.run(alpha.search("pnpm", 10, 0.0))) == 1


def test_session_memories_never_cross_sessions(tmp_path: Path) -> None:
    db = tmp_path / "obs.db"
    with repo.connect(db) as conn:
        repo.init_db(conn)
        repo.save_memory_version(
            conn,
            session_id="s1",
            version=1,
            trigger="context_threshold",
            text="会话一的中期摘要",
            artifacts=[],
            pending=[],
            errors=[],
            tokens_before=100,
            tokens_after=40,
            budget=80,
            source_run_ids=[],
            ttl_days=30,
            max_versions=10,
        )
        assert repo.active_memory(conn, "s1") is not None
        assert repo.active_memory(conn, "s2") is None


def test_runs_carry_workspace_id_and_filter(tmp_path: Path) -> None:
    db = tmp_path / "obs.db"
    with repo.connect(db) as conn:
        repo.init_db(conn)
        created = repo.create_run(
            conn,
            RunRecord(
                id=None,
                session_id="s1",
                domain="debug",
                status="running",
                input="hi",
                output="",
                started_at="2026-01-01T00:00:00+00:00",
                ended_at=None,
                duration_ms=None,
                model="m",
                total_tokens=0,
                health_score=None,
                workspace_id="ws_1",
            ),
        )
        other = repo.create_run(
            conn,
            RunRecord(
                id=None,
                session_id="s2",
                domain="debug",
                status="running",
                input="hi",
                output="",
                started_at="2026-01-01T00:00:01+00:00",
                ended_at=None,
                duration_ms=None,
                model="m",
                total_tokens=0,
                health_score=None,
                workspace_id="ws_2",
            ),
        )
        rows = repo.query_runs(conn, workspace_id="ws_1")
        assert [row.id for row in rows] == [created]
        assert repo.count_runs(conn, workspace_id="ws_1") == 1
        assert repo.get_run(conn, other).workspace_id == "ws_2"


def test_health_policy_unaffected() -> None:
    assert HealthPolicy().weights.execution > 0
