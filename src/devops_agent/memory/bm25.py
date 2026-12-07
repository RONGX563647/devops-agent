from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Final

_SPLIT = re.compile(r"[\\/.:|;,&=(){}\[\]'\"<>]+")
_RUN = re.compile(r"[A-Za-z0-9_]+")
_CJK = re.compile(r"[\u4e00-\u9fff]+")
_CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z][a-z]+|\d+|[a-z]+")


K1: Final = 1.2
B: Final = 0.75

KIND_WEIGHT: Final = {"decision": 1.2, "procedure": 1.1, "fact": 1.0}


_QUERY_STOP: Final = frozenset(
    {
        "什么",
        "怎么",
        "如何",
        "为什",
        "多少",
        "是否",
        "哪些",
        "哪个",
        "哪里",
        "在哪",
        "你能",
        "我能",
        "能不",
        "可以",
        "这个",
        "那个",
        "这些",
        "那些",
        "我们",
        "你们",
        "他们",
    }
)


@dataclass(frozen=True, slots=True)
class Doc:
    id: int
    text: str
    kind: str = "fact"


@dataclass(frozen=True, slots=True)
class Scored:
    doc: Doc
    score: float
    raw: float


def _subwords(run: str) -> list[str]:
    parts = [item for item in run.split("_") if item]
    if len(parts) > 1:
        return [item.lower() for item in parts]
    camel = _CAMEL.findall(run)
    return [item.lower() for item in camel] if len(camel) > 1 else []


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for chunk in _SPLIT.split(text):
        for run in _RUN.findall(chunk):
            tokens.append(run.lower())
            tokens.extend(_subwords(run))
        for cjk_run in _CJK.findall(chunk):
            if len(cjk_run) == 1:
                tokens.append(cjk_run)
            else:
                tokens.extend(cjk_run[index : index + 2] for index in range(len(cjk_run) - 1))
    return tokens


def _query_terms(query: str) -> list[str]:
    terms = sorted(set(tokenize(query)))
    content = [term for term in terms if term not in _QUERY_STOP]
    return content or terms


class BM25Index:
    def __init__(self, k1: float = K1, b: float = B) -> None:
        self._k1 = k1
        self._b = b
        self._docs: list[Doc] = []
        self._tf: dict[str, dict[int, int]] = {}
        self._lengths: list[int] = []
        self._avgdl = 0.0

    def __len__(self) -> int:
        return len(self._docs)

    def build(self, docs: list[Doc]) -> None:
        self._docs = list(docs)
        self._tf = {}
        self._lengths = []
        for index, doc in enumerate(self._docs):
            tokens = tokenize(doc.text)
            self._lengths.append(len(tokens) or 1)
            counts: dict[str, int] = {}
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
            for token, count in counts.items():
                self._tf.setdefault(token, {})[index] = count
        self._avgdl = (sum(self._lengths) / len(self._lengths)) if self._lengths else 0.0

    def _idf(self, term: str) -> float:
        total = len(self._docs)
        df = len(self._tf.get(term, {}))
        return math.log(1 + (total - df + 0.5) / (df + 0.5))

    def _score(self, index: int, terms: list[str]) -> float:
        dl = self._lengths[index]
        denom_base = self._k1 * (1 - self._b + self._b * dl / (self._avgdl or 1.0))
        total = 0.0
        for term in terms:
            tf = self._tf.get(term, {}).get(index)
            if not tf:
                continue
            total += self._idf(term) * (tf * (self._k1 + 1)) / (tf + denom_base)
        return total

    def _ideal(self, terms: list[str]) -> float:
        return sum(self._idf(term) for term in terms if term in self._tf)

    def _hit(
        self, index: int, doc: Doc, terms: list[str], ideal: float, min_score: float
    ) -> Scored | None:
        matched = sum(1 for term in terms if self._tf.get(term, {}).get(index))
        if not matched:
            return None
        raw = self._score(index, terms) * KIND_WEIGHT.get(doc.kind, 1.0)
        if raw <= 0:
            return None
        score = min(1.0, raw / ideal) * (matched / len(terms))
        if score < min_score:
            return None
        return Scored(doc=doc, score=score, raw=raw)

    def search(self, query: str, top_k: int, min_score: float) -> list[Scored]:
        if not self._docs:
            return []
        terms = [term for term in _query_terms(query) if term in self._tf]
        if not terms:
            return []
        ideal = self._ideal(terms)
        if ideal <= 0:
            return []
        scored: list[Scored] = []
        for index, doc in enumerate(self._docs):
            hit = self._hit(index, doc, terms, ideal, min_score)
            if hit is not None:
                scored.append(hit)
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[: max(0, top_k)]
