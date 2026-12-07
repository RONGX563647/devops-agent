from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from devops_agent.config import load_memory
from devops_agent.memory import events
from devops_agent.memory.runtime import MemoryRuntime
from devops_agent.memory.sink import MemorySink
from devops_agent.memory.summarize import kind_of, similar, summarize
from devops_agent.storage import repository as repo

MAX_CHARS = load_memory().long_term.summary_max_chars

SCOPE_ID = "session:s1"


def _runtime(tmp_path: Path) -> MemoryRuntime:
    return MemoryRuntime("s1", load_memory(), MemorySink(), tmp_path / "obs.db")


def _rows(tmp_path: Path, scope: str = "session") -> list[dict[str, Any]]:
    with repo.connect(tmp_path / "obs.db") as conn:
        repo.init_db(conn)
        return repo.list_long_term(conn, scope=scope, scope_id=SCOPE_ID)


def _write(report: MemoryRuntime, user_text: str, assistant_text: str = "") -> dict[str, Any]:
    return asyncio.run(report.write_turn(user_text, assistant_text))


def test_greeting_is_not_stored(tmp_path: Path) -> None:
    result = _write(_runtime(tmp_path), "你好", "你好，有什么可以帮你？")
    assert result["skipped"] is True
    assert result["reason"] == "courtesy"
    assert _rows(tmp_path) == []


def test_short_sentence_with_path_is_stored(tmp_path: Path) -> None:
    result = _write(_runtime(tmp_path), "入口在哪 scripts/start_pay.sh", "app.py:120，先跑迁移。")
    assert result["stored"] is True
    text = _rows(tmp_path)[0]["text"]
    assert "start_pay.sh" in text or "app.py" in text


def test_long_turn_is_summarized_within_limit(tmp_path: Path) -> None:
    filler = "先看了一下日志，又问了同事，中间还试了几次重启，过程就跳过了。"
    user_text = "服务早上开始内存一直涨。" + filler * 20 + "这个先记一下。"
    answer = (
        filler * 10
        + "结论：OOM 根因是 pandas 一次读全量 CSV，改成 chunksize=10000 后稳定。"
        + filler * 10
    )
    assert len(user_text) + len(answer) >= 1000

    result = _write(_runtime(tmp_path), user_text, answer)
    assert result["stored"] is True
    text = _rows(tmp_path)[0]["text"]
    assert len(text) <= MAX_CHARS
    assert "chunksize" in text


def test_synonym_rewrite_merges_into_one_row(tmp_path: Path) -> None:
    first = "结论：OOM 根因是 pandas 一次读全量 CSV，改成 chunksize=10000 后内存稳定在 800MB。"
    second = first[:-1] + "上下。"
    assert similar(first, second)

    report = _runtime(tmp_path)
    _write(report, first)
    result = _write(report, second)

    rows = _rows(tmp_path)
    assert len(rows) == 1
    assert result["deduped"] is True
    assert rows[0]["hits"] == 2
    assert len(rows[0]["text"]) >= len(first)


def test_summarize_keeps_signal_sentence_and_drops_lead_pronoun(tmp_path: Path) -> None:
    raw = "这个先这样吧。那么该配置在 config/memory.yaml 里，改完重启。另外那个事情后面再说。"
    body, degraded = summarize(raw, max_chars=MAX_CHARS)
    assert degraded is False
    assert "config/memory.yaml" in body
    assert not body.startswith("那么")


def test_summarize_falls_back_on_text_without_sentences() -> None:
    body, degraded = summarize("没有句号的超长描述" * 30, max_chars=40)
    assert degraded is True
    assert len(body) <= 40


def test_kind_of_classifies_by_signal() -> None:
    assert kind_of("日志脱敏默认开启，不许写进长期记忆。") == "decision"
    assert kind_of("1. 先 build 镜像 2. 再 kubectl apply") == "procedure"
    assert kind_of("先 make test 再 ruff check") == "procedure"

    assert kind_of("网关限流阈值 200 QPS。") == "fact"


def test_eviction_prefers_least_recently_used(tmp_path: Path) -> None:
    policy = load_memory().long_term.model_copy(update={"max_entries": 3})
    db_path = tmp_path / "obs.db"
    with repo.connect(db_path) as conn:
        repo.init_db(conn)
        for number, text in enumerate(("最早的条目 AA", "第二条条目 BB", "第三条条目 CC"), start=1):
            repo.save_long_term(
                conn,
                scope=policy.scope,
                scope_id="s1",
                kind="fact",
                text=text,
                ttl_days=policy.ttl_days,
                max_entries=policy.max_entries,
                norm_text=f"seed-{number}",
            )

        oldest = repo.list_long_term(conn, scope=policy.scope, scope_id="s1")[-1]
        assert oldest["text"] == "最早的条目 AA"
        repo.touch_long_term(conn, [int(oldest["id"])])

        repo.save_long_term(
            conn,
            scope=policy.scope,
            scope_id="s1",
            kind="fact",
            text="第四条条目 DD",
            ttl_days=policy.ttl_days,
            max_entries=2,
            norm_text="seed-4",
        )
        kept = {row["text"] for row in repo.list_long_term(conn, scope=policy.scope, scope_id="s1")}

    assert len(kept) == 2
    assert "最早的条目 AA" in kept
    assert "第二条条目 BB" not in kept


def test_eviction_survives_one_clock_tick(tmp_path: Path) -> None:
    """§8.4：系统时钟分辨率不足时，写入时间戳仍须严格单调，淘汰不能退化成 id 序。"""
    policy = load_memory().long_term.model_copy(update={"max_entries": 40})
    db_path = tmp_path / "obs.db"
    with repo.connect(db_path) as conn:
        repo.init_db(conn)
        for number in range(40):
            repo.save_long_term(
                conn,
                scope=policy.scope,
                scope_id="s1",
                kind="fact",
                text=f"条目 {number:02d}",
                ttl_days=policy.ttl_days,
                max_entries=policy.max_entries,
                norm_text=f"seed-{number}",
            )
        rows = repo.list_long_term(
            conn, scope=policy.scope, scope_id="s1", all_entries=True, max_entries=40
        )
        assert all(row["last_hit_at"] is None for row in rows)
        oldest = rows[-1]
        assert oldest["text"] == "条目 00"
        repo.touch_long_term(conn, [int(oldest["id"])])
        for number in range(40, 50):
            repo.save_long_term(
                conn,
                scope=policy.scope,
                scope_id="s1",
                kind="fact",
                text=f"条目 {number:02d}",
                ttl_days=policy.ttl_days,
                max_entries=policy.max_entries,
                norm_text=f"seed-{number}",
            )
        kept = {
            str(row["text"])
            for row in conn.execute(
                "SELECT text FROM long_term_memories WHERE scope=? AND scope_id=?",
                (policy.scope, "s1"),
            )
        }

    assert len(kept) == 40
    assert "条目 00" in kept
    assert "条目 01" not in kept
    assert "条目 10" not in kept
    assert "条目 11" in kept


def test_model_summarize_mode_reports_degraded(tmp_path: Path) -> None:
    policy = load_memory()
    policy = policy.model_copy(
        update={"long_term": policy.long_term.model_copy(update={"summarize": "model"})}
    )
    runtime = MemoryRuntime("s1", policy, MemorySink(), tmp_path / "obs.db")
    _write(runtime, "入口在 scripts/start_pay.sh，先跑迁移再起 gunicorn。")
    frames = runtime.sink.drain()
    ends = [frame for frame in frames if frame["type"] == events.MEMORY_WRITE_END]
    assert ends and ends[-1]["state"] == "degraded"
    assert ends[-1]["reason"] == events.REASON_SUMMARIZE_MODEL_UNAVAILABLE
