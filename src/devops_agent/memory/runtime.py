from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from agentscope.agent import Agent

from devops_agent.config import EpisodicPolicy, load_model
from devops_agent.input import redact_preview
from devops_agent.memory import events, health
from devops_agent.memory.budget import Budget, compute_budget
from devops_agent.memory.calibration import drift
from devops_agent.memory.candidate import final_prose, is_candidate
from devops_agent.memory.context import build_note, clip
from devops_agent.memory.long_term import Hit, build_long_term
from devops_agent.memory.scope import effective_scope, resolve_scope_id
from devops_agent.memory.short_term import TrimReport, trim_context_for_snapshot
from devops_agent.memory.sink import MemorySink
from devops_agent.memory.snapshot import stamp_snapshot
from devops_agent.memory.store import MemoryStore
from devops_agent.memory.summarize import kind_of, summarize
from devops_agent.memory.tokens import count_prefix
from devops_agent.memory.tokens import default as tokenizer

_MAX_WRITE_CHARS = 1000


def _hit_hash(hits: list[Hit]) -> str:
    body = ",".join(str(hit.id) for hit in hits)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:8]


def _summary_chars(summary: object) -> int:
    if isinstance(summary, str):
        return len(summary)
    if not isinstance(summary, list):
        return 0
    total = 0
    for block in summary:
        text = getattr(block, "text", "")
        if isinstance(text, str):
            total += len(text)
    return total


@dataclass(frozen=True, slots=True)
class RecallResult:
    card: dict[str, Any] | None
    hits: list[Hit]
    degraded: tuple[str, ...] = ()
    reasons: dict[str, str] = field(default_factory=dict)

    errors: dict[str, str] = field(default_factory=dict)

    @property
    def reason(self) -> str:
        return ",".join(self.reasons[layer] for layer in self.degraded if layer in self.reasons)


def resolve_window(agent: Agent | None) -> tuple[int, float, float]:
    settings = load_model()
    config = getattr(agent, "context_config", None)
    trigger = float(getattr(config, "trigger_ratio", settings.trigger_ratio))
    reserve = float(getattr(config, "reserve_ratio", settings.reserve_ratio))
    model = getattr(agent, "model", None)
    size = int(getattr(model, "context_size", settings.context_size) or settings.context_size)
    return size, trigger, reserve


def _model_budget(agent: Agent | None, prefix_tokens: int, policy: Any) -> Budget:
    settings = load_model()
    size, trigger, reserve = resolve_window(agent)
    return compute_budget(
        context_size=size,
        trigger_ratio=trigger,
        reserve_ratio=reserve,
        max_tokens=settings.max_tokens,
        prefix_tokens=prefix_tokens,
        short_term_ratio=policy.budget.short_term_ratio,
        episodic_ratio=policy.budget.episodic_ratio,
        long_term_ratio=policy.budget.long_term_ratio,
        headroom_ratio=policy.budget.headroom_ratio,
        episodic_enabled=policy.episodic.enabled,
        long_term_enabled=policy.long_term.enabled,
        estimate_margin_ratio=policy.budget.estimate_margin_ratio,
    )


@dataclass
class MemoryRuntime:
    session_id: str
    policy: Any
    sink: MemorySink = field(default_factory=MemorySink)
    db_path: Path | None = None

    workspace_id: str | None = None

    scope: str = field(init=False, default="")
    scope_id: str = field(init=False, default="")
    episodic: EpisodicMemory = field(init=False)
    long_term: Any = field(init=False)
    backend_name: str = field(init=False, default="off")
    backend_requested: str = field(init=False, default="")
    backend_reason: str = field(init=False, default="")

    def __post_init__(self) -> None:
        self.episodic = EpisodicMemory(self.policy.episodic, self.db_path)
        scope = effective_scope(self.policy, self.workspace_id)
        scope_id = resolve_scope_id(self.policy, self.session_id, self.workspace_id)
        choice = build_long_term(self.policy.long_term, scope_id, self.db_path, scope)
        self.scope = scope
        self.scope_id = scope_id
        self.long_term = choice.backend

        self.backend_name = choice.effective
        self.backend_requested = choice.requested
        self.backend_reason = choice.reason or str(getattr(choice.backend, "reason", ""))
        self._purge_expired()

    def _purge_expired(self) -> None:
        if not self.policy.enabled:
            return
        try:
            MemoryStore(self.db_path).delete_expired()
        except Exception:  # noqa: BLE001 - 清理失败不该挡住记忆读写，下次创建再试
            pass

    def budget(self, agent: Agent | None, prefix_tokens: int) -> Budget:
        return _model_budget(agent, prefix_tokens, self.policy)

    def note_limit(self, budget: Budget) -> int:
        derived = int(budget.note_limit * tokenizer().cjk_per_token)
        hard = int(self.policy.context.note_max_chars)
        return max(0, min(hard, derived))

    async def recall(self, query: str) -> RecallResult:
        degraded: list[str] = []
        reasons: dict[str, str] = {}
        errors: dict[str, str] = {}
        card: dict[str, Any] | None = None
        try:
            card = self.episodic.active(self.session_id)
        except Exception as exc:  # noqa: BLE001 - 存储故障只影响记忆
            degraded.append("episodic")
            reasons["episodic"] = events.REASON_EPISODIC_UNAVAILABLE
            errors["episodic"] = f"{type(exc).__name__}: {exc}"
            health.note_failure("episodic", reasons["episodic"])
        else:
            health.note_success("episodic")
        hits: list[Hit] = []
        try:
            hits = await self.long_term.search(
                query, self.policy.long_term.top_k, self.policy.long_term.min_score
            )
        except Exception as exc:  # noqa: BLE001
            degraded.append("long_term")
            reasons["long_term"] = events.REASON_LONG_TERM_UNAVAILABLE
            errors["long_term"] = f"{type(exc).__name__}: {exc}"
            health.note_failure("long_term", reasons["long_term"])
        else:
            health.note_success("long_term")
        return RecallResult(card, hits, tuple(degraded), reasons, errors)

    def note(
        self,
        card: dict[str, Any] | None,
        hits: list[Hit],
        *,
        note_max_chars: int | None = None,
    ) -> str:
        return build_note(
            card,
            [hit.as_dict() for hit in hits],
            note_max_chars=(
                self.policy.context.note_max_chars if note_max_chars is None else note_max_chars
            ),
            episodic_ratio=self.policy.context.episodic_note_ratio,
            card_max_chars=self.policy.episodic.max_chars,
            top_k=self.policy.long_term.top_k,
        )

    @staticmethod
    def marker(card: dict[str, Any] | None, hits: list[Hit], turn_key: str) -> dict[str, Any]:
        return {
            "episodic_version": int(card.get("version", 0)) if card else 0,
            "long_term_hash": _hit_hash(hits),
            "turn_key": turn_key,
        }

    def record_compression(
        self,
        summary: str,
        *,
        before: int,
        after: int,
        threshold: int,
        trigger: str = "context_threshold",
        artifacts: list[str] | None = None,
        pending: list[str] | None = None,
        errors: list[str] | None = None,
    ) -> dict[str, Any] | None:
        start = time.perf_counter()
        card: dict[str, Any] | None = None
        try:
            if self.policy.episodic.enabled and summary.strip():
                card = self.episodic.save(
                    self.session_id,
                    text=summary,
                    trigger=trigger,
                    tokens_before=before,
                    tokens_after=after,
                    budget=threshold,
                    artifacts=artifacts,
                    pending=pending,
                    errors=errors,
                )
        except Exception as exc:  # noqa: BLE001 - 压缩失败不阻断对话
            self.sink.emit(
                events.frame(
                    events.MEMORY_COMPRESS_END,
                    layer="episodic",
                    state="error",
                    reason=f"{type(exc).__name__}: {exc}",
                    tokens_before=before,
                    tokens_after=after,
                    budget=threshold,
                    trigger=trigger,
                    latency_ms=int((time.perf_counter() - start) * 1000),
                )
            )
            return None
        latency = int((time.perf_counter() - start) * 1000)
        self.sink.emit(
            events.frame(
                events.MEMORY_COMPRESS_END,
                layer="episodic",
                tokens_before=before,
                tokens_after=after,
                budget=threshold,
                trigger=trigger,
                version=int(card["version"]) if card else 0,
                latency_ms=latency,
            )
        )
        if card:
            self.sink.emit(
                events.frame(
                    events.MEMORY_WRITE_END,
                    layer="episodic",
                    stored=True,
                    deduped=False,
                    version=int(card["version"]),
                    summary_chars=len(summary),
                )
            )
        return card

    async def write_turn(self, user_text: str, assistant_text: str) -> dict[str, Any]:
        if not self.policy.long_term.enabled or self.policy.long_term.write_on != "turn":
            return {"stored": False, "deduped": False, "skipped": True, "reason": "disabled"}

        ok, reason = is_candidate(user_text, assistant_text)

        assistant = final_prose(assistant_text)
        if not ok:
            self.sink.emit(
                events.frame(events.MEMORY_WRITE_END, layer="long", state="skipped", reason=reason)
            )
            return {"stored": False, "deduped": False, "skipped": True, "reason": reason}
        raw = redact_preview(f"{user_text.strip()}\n{assistant.strip()}".strip())
        text, degraded = self._summarize(raw)
        kind = kind_of(text)
        start = time.perf_counter()
        self.sink.emit(events.frame(events.MEMORY_WRITE_START, layer="long", memory_kind=kind))
        try:
            result = await self.long_term.write(text, kind=kind)
        except Exception as exc:  # noqa: BLE001
            health.note_failure("long_term", events.REASON_WRITE_FAILED)
            self.sink.emit(
                events.frame(
                    events.MEMORY_WRITE_END,
                    layer="long",
                    state="error",
                    reason=events.REASON_WRITE_FAILED,
                    exc_type=type(exc).__name__,
                    exc_msg=str(exc)[:200],
                    latency_ms=int((time.perf_counter() - start) * 1000),
                )
            )
            return {"stored": False, "deduped": False, "error": str(exc)}
        health.note_success("long_term")
        self.sink.emit(
            events.frame(
                events.MEMORY_WRITE_END,
                layer="long",
                state="degraded" if degraded else "ok",
                reason=degraded,
                stored=bool(result.get("stored")),
                deduped=bool(result.get("deduped")),
                memory_kind=kind,
                summary_chars=len(text),
                hits=int(result.get("hits", 0) or 0),
                latency_ms=int((time.perf_counter() - start) * 1000),
            )
        )
        return dict(result)

    def _summarize(self, raw: str) -> tuple[str, str]:
        mode = self.policy.long_term.summarize
        if mode == "off":
            return clip(raw, _MAX_WRITE_CHARS), ""
        text, degraded = summarize(raw, max_chars=self.policy.long_term.summary_max_chars)
        if mode == "model":
            return text, events.REASON_SUMMARIZE_MODEL_UNAVAILABLE
        return text, ("" if not degraded else events.REASON_SUMMARY_DEGRADED)

    def cap_snapshot(self, agent: Agent) -> TrimReport:
        stamp_snapshot(agent.state, self.policy.context.snapshot_version)
        context = list(getattr(agent.state, "context", []) or [])
        summary_chars = _summary_chars(getattr(agent.state, "summary", ""))
        limit = max(0, self.policy.context.snapshot_max_chars - summary_chars)
        trimmed, report = trim_context_for_snapshot(context, self.policy.short_term, limit)
        if report.dropped_turns <= 0:
            return report
        agent.state.context = trimmed
        self.sink.emit(
            events.frame(
                events.MEMORY_TRIM,
                layer="short",
                reason="snapshot_cap",
                **cast(dict[str, Any], report.as_dict()),
            )
        )
        return report

    def status(self) -> dict[str, Any]:
        settings = load_model()
        budget = self.budget(None, 0)
        return {
            "enabled": bool(self.policy.enabled),
            "short_term": bool(self.policy.short_term.max_turns > 0),
            "episodic": bool(self.policy.episodic.enabled),
            "long_term": bool(self.policy.long_term.enabled),
            "backend": self.backend_name,
            "requested": self.backend_requested,
            "effective": self.backend_name,
            "reason": self.backend_reason,
            "retrieval": self.policy.long_term.retrieval,
            "summarize": self.policy.long_term.summarize,
            "context": {
                "window": settings.context_size,
                "threshold": int(settings.trigger_ratio * settings.context_size),
                "snapshot_version": self.policy.context.snapshot_version,
            },
            "budget": {
                "ok": budget.ok,
                "overshoot": budget.overshoot,
                "history_limit": budget.history_limit,
                "note_limit": budget.note_limit,
                "note_max_chars": self.note_limit(budget),
            },
            "tokens": {"family": tokenizer().family, "drift": drift()},
            "health": health.snapshot(),
        }


def estimate_prefix_tokens(system_text: str, tools: list[dict[str, Any]]) -> int:
    return count_prefix(system_text, tools)


class EpisodicMemory:
    def __init__(self, policy: EpisodicPolicy, db_path: Path | None) -> None:
        self._policy = policy
        self._store = MemoryStore(db_path)

    def active(self, session_id: str) -> dict[str, Any] | None:
        if not self._policy.enabled:
            return None
        return self._store.active(session_id)

    def save(
        self,
        session_id: str,
        *,
        text: str,
        trigger: str,
        tokens_before: int,
        tokens_after: int,
        budget: int,
        artifacts: list[str] | None = None,
        pending: list[str] | None = None,
        errors: list[str] | None = None,
        source_run_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        if not text.strip():
            raise ValueError("中期卡片 text 不能为空")
        text = clip(text, self._policy.max_chars)
        return self._store.save_version(
            session_id,
            trigger=trigger,
            text=text,
            artifacts=list(artifacts or []),
            pending=list(pending or []),
            errors=list(errors or []),
            tokens_before=tokens_before,
            tokens_after=tokens_after,
            budget=budget,
            source_run_ids=list(source_run_ids or []),
            ttl_days=self._policy.ttl_days,
            max_versions=self._policy.max_versions,
        )

    def versions(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return self._store.versions(session_id, limit)

    def delete(self, memory_id: int) -> bool:
        return self._store.delete_version(memory_id)
