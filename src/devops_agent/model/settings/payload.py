from __future__ import annotations

from typing import Any

from devops_agent.config import load_model
from devops_agent.model.settings.bounds import (
    EDITABLE,
    READONLY,
    _warnings,
    bounds_payload,
)
from devops_agent.model.settings.file_store import local_path
from devops_agent.model.settings.resolve import Resolved, Source, sources_of, values_of

_CONTEXT_TRUSTED = frozenset(
    {
        Source.STORED.value,
        Source.SESSION.value,
        Source.CALIBRATED.value,
        Source.DISCOVERED.value,
        Source.CARD.value,
    }
)


def _context_uncalibrated(source: str) -> bool:
    if source in _CONTEXT_TRUSTED:
        return False
    return not load_model().context_calibrated


def derived(values: dict[str, Any], sources: dict[str, str]) -> dict[str, Any]:
    threshold = int(float(values["trigger_ratio"]) * int(values["context_size"]))
    worst = (1 + int(values["model_max_retries"])) * (1 + int(values["agent_max_retries"]))
    source = str(sources.get("context_size", ""))
    return {
        "compression_threshold": threshold,
        "worst_case_attempts": worst,
        "context_uncalibrated": _context_uncalibrated(source),
        "context_source": source,
        "context_card_may_be_stale": source == Source.CARD.value,
    }


def payload(resolved: dict[str, Resolved], version: int = 0) -> dict[str, Any]:
    values = values_of(resolved)
    sources = sources_of(resolved)
    return {
        "effective": values,
        "sources": sources,
        "bounds": bounds_payload(),
        "editable": list(EDITABLE),
        "readonly": dict(READONLY),
        "derived": derived(values, sources),
        "warnings": _warnings(values),
        "version": version,
        "file_path": str(local_path()),
    }
