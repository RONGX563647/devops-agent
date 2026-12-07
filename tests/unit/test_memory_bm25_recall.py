from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
from typing import Any

import pytest

from devops_agent.config import load_memory
from devops_agent.config.memory_policy import LongTermPolicy
from devops_agent.memory.bm25 import BM25Index, Doc
from devops_agent.memory.long_term import LocalLongTerm
from devops_agent.memory.long_term import score as overlap_score
from devops_agent.storage import repository as repo

FIXTURE = Path(__file__).parents[1] / "fixtures" / "memory_recall.json"
_DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))
DOCS = [Doc(id=item["id"], text=item["text"], kind=item["kind"]) for item in _DATA["corpus"]]
QUERIES: list[dict[str, Any]] = _DATA["queries"]


MIN_SCORE = LongTermPolicy().min_score


def _policy(retrieval: str) -> LongTermPolicy:
    return load_memory().long_term.model_copy(
        update={"retrieval": retrieval, "max_entries": 200, "scope": "session"}
    )


def _index() -> BM25Index:
    index = BM25Index()
    index.build(DOCS)
    return index


def _dcg(gains: list[int]) -> float:
    return sum(gain / math.log2(position + 2) for position, gain in enumerate(gains))


def _ndcg(ranked: list[int], relevant: set[int], k: int = 5) -> float:
    gains = [1 if doc_id in relevant else 0 for doc_id in ranked[:k]]
    ideal = [1] * min(k, len(relevant)) + [0] * max(0, k - len(relevant))
    best = _dcg(ideal)
    return _dcg(gains) / best if best else 0.0


def _overlap_rank(query: str, min_score: float = 0.0) -> list[tuple[float, int]]:
    scored = [(overlap_score(query, doc.text), doc.id) for doc in DOCS]
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [pair for pair in scored if pair[0] >= min_score]


def _precision_at_k(hits: list[tuple[float, int]], relevant: set[int], k: int = 5) -> float:
    top = hits[:k]
    if not top:
        return 0.0
    return sum(1 for _, doc_id in top if doc_id in relevant) / len(top)


def test_ndcg_at_5_is_at_least_08() -> None:
    index = _index()
    bm25_scores: list[float] = []
    overlap_scores: list[float] = []
    for item in QUERIES:
        relevant = set(item["relevant"])
        ranked = [hit.doc.id for hit in index.search(item["query"], len(DOCS), 0.0)]
        bm25_scores.append(_ndcg(ranked, relevant))
        old = [doc_id for _, doc_id in _overlap_rank(item["query"])]
        overlap_scores.append(_ndcg(old, relevant))

    assert min(bm25_scores) >= 0.8
    assert sum(bm25_scores) / len(bm25_scores) >= 0.8
    assert sum(bm25_scores) >= sum(overlap_scores)


def test_threshold_operating_point_beats_overlap() -> None:
    index = _index()
    bm25_hit = bm25_total = overlap_hit = overlap_total = 0
    for item in QUERIES:
        relevant = set(item["relevant"])
        got = [hit.doc.id for hit in index.search(item["query"], 5, MIN_SCORE)]
        bm25_hit += sum(1 for doc_id in got if doc_id in relevant)
        bm25_total += len(got)
        old = [doc_id for _, doc_id in _overlap_rank(item["query"], MIN_SCORE)[:5]]
        overlap_hit += sum(1 for doc_id in old if doc_id in relevant)
        overlap_total += len(old)

    bm25_precision = bm25_hit / bm25_total
    overlap_precision = overlap_hit / overlap_total
    assert bm25_hit == overlap_hit
    assert bm25_precision >= 0.7
    assert bm25_precision > overlap_precision * 1.5


def test_threshold_sweep_keeps_precision_high() -> None:
    index = _index()
    curve: dict[float, tuple[float, float]] = {}
    for threshold in (0.10, 0.20, 0.30, 0.40, 0.45, 0.50, 0.60):
        hit = total = relevant_total = 0
        for item in QUERIES:
            relevant = set(item["relevant"])
            got = [hit_.doc.id for hit_ in index.search(item["query"], len(DOCS), threshold)]
            hit += len([doc_id for doc_id in got if doc_id in relevant])
            total += len(got)
            relevant_total += len(relevant)
        curve[threshold] = (hit / total if total else 0.0, hit / relevant_total)

    precision_at = {threshold: pair[0] for threshold, pair in curve.items()}
    assert curve[MIN_SCORE][0] >= 0.7
    assert curve[MIN_SCORE][1] >= 0.9
    assert curve[0.45][0] >= 0.95
    assert list(precision_at.values()) == sorted(precision_at.values())


def test_query_coverage_discounts_partial_matches() -> None:
    index = BM25Index()
    index.build([Doc(id=1, text="alpha beta gamma delta"), Doc(id=2, text="alpha only")])
    scores = {hit.doc.id: hit.score for hit in index.search("alpha beta gamma delta", 5, 0.0)}
    assert scores[1] > 0.8
    assert scores[2] < 0.5


def test_interrogative_words_do_not_create_hits() -> None:
    index = BM25Index()
    index.build([Doc(id=1, text="你在什么工作区？ ## 工作区：E:\\code\\webpanel")])
    assert index.search("你能干什么", 5, 0.0) == []


def test_first_entry_survives_sixty_writes(tmp_path: Path) -> None:
    policy = _policy("bm25")
    db_path = tmp_path / "obs.db"
    with repo.connect(db_path) as conn:
        repo.init_db(conn)
        for number in range(1, 61):
            repo.save_long_term(
                conn,
                scope=policy.scope,
                scope_id="s1",
                kind="fact",
                text=f"第{number}号条目处理的是 ZQ{number:03d} 这个工单，结论是无需回滚。",
                ttl_days=policy.ttl_days,
                max_entries=policy.max_entries,
                norm_text=f"seed-{number}",
            )
        assert repo.count_long_term(conn, scope=policy.scope, scope_id="s1") == 60

    backend = LocalLongTerm(policy, "s1", db_path)
    first = asyncio.run(backend.search("ZQ001 工单怎么处理的", top_k=5, min_score=MIN_SCORE))
    last = asyncio.run(backend.search("ZQ060 工单怎么处理的", top_k=5, min_score=MIN_SCORE))
    assert any(hit.text.startswith("第1号条目") for hit in first)
    assert any(hit.text.startswith("第60号条目") for hit in last)


def test_overlap_rollback_still_works(tmp_path: Path) -> None:
    policy = _policy("overlap")

    async def scenario() -> Any:
        backend = LocalLongTerm(policy, "s1", tmp_path / "obs.db")
        await backend.write("网关限流阈值默认 200 QPS，配置在 gateway/limiter.py。")
        return await backend.search("网关限流阈值 QPS 配多少", top_k=5, min_score=0.0)

    hits = asyncio.run(scenario())
    assert len(hits) == 1
    assert hits[0].score == pytest.approx(overlap_score("网关限流阈值 QPS 配多少", hits[0].text))
    assert hits[0].raw == 0.0


def test_hits_are_touched_for_eviction_order(tmp_path: Path) -> None:
    policy = _policy("bm25")

    async def scenario() -> int:
        backend = LocalLongTerm(policy, "s1", tmp_path / "obs.db")
        await backend.write("k8s 探针路径 /healthz，超时 3 秒。")
        hits = await backend.search("探针路径是什么", top_k=5, min_score=MIN_SCORE)
        return len(hits)

    assert asyncio.run(scenario()) >= 1
    with repo.connect(tmp_path / "obs.db") as conn:
        repo.init_db(conn)
        rows = repo.list_long_term(conn, scope=policy.scope, scope_id="s1")
    assert rows[0]["hits"] >= 1
    assert rows[0]["last_hit_at"]
