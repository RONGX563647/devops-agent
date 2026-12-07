from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from devops_agent.config import LongTermPolicy
from devops_agent.memory.bm25 import BM25Index, Doc, Scored
from devops_agent.memory.summarize import normalize, similar
from devops_agent.storage import repository as repo

_WORDS = re.compile(r"[a-zA-Z0-9_]{2,}")


@dataclass(frozen=True, slots=True)
class Hit:
    id: int
    text: str
    score: float
    raw: float = 0.0
    kind: str = "fact"

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "text": self.text, "score": self.score, "kind": self.kind}


def _tokens(text: str) -> set[str]:
    words = {word.lower() for word in _WORDS.findall(text)}
    cjk = "".join(ch for ch in text if "\u4e00" <= ch <= "\u9fff")
    words.update(cjk[index : index + 2] for index in range(len(cjk) - 1))
    return {word for word in words if word}


def score(query: str, text: str) -> float:
    query_tokens = _tokens(query)
    if not query_tokens:
        return 0.0
    overlap = len(query_tokens & _tokens(text))
    return min(1.0, overlap / math.sqrt(len(query_tokens)))


class LocalLongTerm:
    def __init__(
        self,
        policy: LongTermPolicy,
        scope_id: str,
        db_path: Path | None,
        scope: str | None = None,
    ) -> None:
        self._policy = policy
        self._scope_id = scope_id

        self._scope = scope or policy.scope
        self._db_path = db_path

        self._index: BM25Index | None = None
        self._index_key: tuple[int, int] | None = None

    @property
    def name(self) -> str:
        return "local"

    def _rows(self, conn: Any) -> list[dict[str, Any]]:
        return repo.list_long_term(
            conn,
            scope=self._scope,
            scope_id=self._scope_id,
            all_entries=True,
            max_entries=self._policy.max_entries,
        )

    def _bm25(self, rows: list[dict[str, Any]]) -> BM25Index:
        key = (len(rows), max((int(row["id"]) for row in rows), default=0))
        if self._index is not None and self._index_key == key:
            return self._index
        index = BM25Index()
        index.build(
            [Doc(id=int(row["id"]), text=str(row["text"]), kind=str(row["kind"])) for row in rows]
        )
        self._index, self._index_key = index, key
        return index

    @staticmethod
    def _hit(item: Scored) -> Hit:
        return Hit(
            id=item.doc.id,
            text=item.doc.text,
            score=round(item.score, 4),
            raw=round(item.raw, 4),
            kind=item.doc.kind,
        )

    def _overlap_search(
        self, query: str, rows: list[dict[str, Any]], top_k: int, min_score: float
    ) -> list[Hit]:
        hits = [
            Hit(id=int(row["id"]), text=str(row["text"]), score=score(query, str(row["text"])))
            for row in rows
        ]
        kept = [hit for hit in hits if hit.score >= min_score]
        kept.sort(key=lambda hit: hit.score, reverse=True)
        return kept[:top_k]

    async def search(self, query: str, top_k: int, min_score: float) -> list[Hit]:
        with repo.connect(self._db_path) as conn:
            repo.init_db(conn)
            rows = self._rows(conn)
            if not rows:
                return []
            if self._policy.retrieval == "overlap":
                hits = self._overlap_search(query, rows, top_k, min_score)
            else:
                hits = [
                    self._hit(item) for item in self._bm25(rows).search(query, top_k, min_score)
                ]
            repo.touch_long_term(conn, [hit.id for hit in hits])
        return hits

    async def write(self, text: str, kind: str = "fact") -> dict[str, Any]:
        normalized = normalize(text)
        with repo.connect(self._db_path) as conn:
            repo.init_db(conn)
            match = next((row for row in self._rows(conn) if similar(text, str(row["text"]))), None)
            if match is not None:
                keep = text if len(text) >= len(str(match["text"])) else str(match["text"])
                result = repo.merge_long_term(
                    conn,
                    int(match["id"]),
                    text=keep,
                    norm_text=normalize(keep),
                    kind=kind,
                )
            else:
                result = repo.save_long_term(
                    conn,
                    scope=self._scope,
                    scope_id=self._scope_id,
                    kind=kind,
                    text=text,
                    ttl_days=self._policy.ttl_days,
                    max_entries=self._policy.max_entries,
                    norm_text=normalized,
                )

            self._index, self._index_key = None, None
            return result


class OffLongTerm:
    def __init__(self, reason: str) -> None:
        self._reason = reason

    @property
    def name(self) -> str:
        return "off"

    @property
    def reason(self) -> str:
        return self._reason

    async def search(self, query: str, top_k: int, min_score: float) -> list[Hit]:
        return []

    async def write(self, text: str, kind: str = "fact") -> dict[str, Any]:
        return {"stored": False, "deduped": False, "id": None}


LongTermBackend = LocalLongTerm | OffLongTerm


_IMPLEMENTED = ("local",)


@dataclass(frozen=True, slots=True)
class BackendChoice:
    backend: LongTermBackend
    requested: str
    effective: str
    reason: str = ""


def build_long_term(
    policy: LongTermPolicy,
    scope_id: str,
    db_path: Path | None,
    scope: str | None = None,
) -> BackendChoice:
    requested = str(policy.backend)
    if not policy.enabled:
        return BackendChoice(OffLongTerm("长期记忆未启用"), requested, "off", "长期记忆未启用")
    if requested == "off":
        return BackendChoice(OffLongTerm("长期记忆已关闭"), requested, "off", "长期记忆已关闭")
    local = LocalLongTerm(policy, scope_id, db_path, scope)
    if requested in _IMPLEMENTED or requested == "auto":
        return BackendChoice(local, requested, "local")
    return BackendChoice(local, requested, "local", f"{requested} 未接入，已降级为 local")
