from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ShortTermPolicy(BaseModel):
    max_turns: int = Field(default=12, ge=1, le=200)
    tool_output_chars: int = Field(default=1600, ge=80, le=200_000)
    tool_output_head_ratio: float = Field(default=0.7, gt=0, lt=1)
    dedup_reads: bool = True

    recent_exempt_results: int = Field(default=4, ge=0, le=64)

    recent_output_chars: int = Field(default=6000, ge=200, le=200_000)

    trim_on_budget: bool = True


class EpisodicPolicy(BaseModel):
    enabled: bool = True

    max_chars: int = Field(default=3000, ge=200, le=200_000)
    max_versions: int = Field(default=20, ge=1, le=500)
    ttl_days: int = Field(default=30, ge=1, le=3650)


class LongTermPolicy(BaseModel):
    enabled: bool = True
    backend: Literal["auto", "mem0", "agentic", "local", "off"] = "auto"
    scope: Literal["session", "user"] = "session"
    top_k: int = Field(default=5, ge=1, le=50)

    min_score: float = Field(default=0.30, ge=0, le=1)
    max_entries: int = Field(default=200, ge=1, le=10_000)
    ttl_days: int = Field(default=90, ge=1, le=3650)

    write_on: Literal["turn"] = "turn"

    retrieval: Literal["bm25", "overlap"] = "bm25"

    summarize: Literal["off", "extractive", "model"] = "extractive"

    summary_max_chars: int = Field(default=240, ge=40, le=2000)


class MemoryBudgetPolicy(BaseModel):
    short_term_ratio: float = Field(default=0.50, ge=0, le=1)
    episodic_ratio: float = Field(default=0.30, ge=0, le=1)
    long_term_ratio: float = Field(default=0.10, ge=0, le=1)
    headroom_ratio: float = Field(default=0.10, ge=0, le=1)

    estimate_margin_ratio: float = Field(default=0.1, ge=0, le=1)

    @model_validator(mode="after")
    def _check_sum(self) -> MemoryBudgetPolicy:
        total = (
            self.short_term_ratio + self.episodic_ratio + self.long_term_ratio + self.headroom_ratio
        )
        if abs(total - 1.0) > 1e-6:
            raise ValueError("memory.budget 四项比例之和必须为 1")
        return self


class MemoryContextPolicy(BaseModel):
    enabled: bool = True

    note_max_chars: int = Field(default=3000, ge=0, le=200_000)
    episodic_note_ratio: float = Field(default=0.4, ge=0, le=1)
    snapshot_max_chars: int = Field(default=1_500_000, ge=10_000, le=100_000_000)
    snapshot_version: int = Field(default=2, ge=1, le=100)
    assemble_event: bool = True

    estimate_audit: bool = True


class MemoryTracePolicy(BaseModel):
    query_preview_chars: int = Field(default=120, ge=10, le=2000)
    hit_preview_chars: int = Field(default=80, ge=10, le=2000)
    summary_preview_chars: int = Field(default=160, ge=10, le=4000)


class MemoryPolicy(BaseModel):
    enabled: bool = True
    user_id: str = ""
    short_term: ShortTermPolicy = Field(default_factory=ShortTermPolicy)
    episodic: EpisodicPolicy = Field(default_factory=EpisodicPolicy)
    long_term: LongTermPolicy = Field(default_factory=LongTermPolicy)
    budget: MemoryBudgetPolicy = Field(default_factory=MemoryBudgetPolicy)
    context: MemoryContextPolicy = Field(default_factory=MemoryContextPolicy)
    trace: MemoryTracePolicy = Field(default_factory=MemoryTracePolicy)


__all__ = [
    "EpisodicPolicy",
    "LongTermPolicy",
    "MemoryBudgetPolicy",
    "MemoryContextPolicy",
    "MemoryPolicy",
    "MemoryTracePolicy",
    "ShortTermPolicy",
]
