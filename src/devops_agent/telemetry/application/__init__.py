from __future__ import annotations

from devops_agent.storage import repository as repo
from devops_agent.telemetry.application.recovery import (
    ORPHAN_AFTER_SECONDS as ORPHAN_AFTER_SECONDS,
)
from devops_agent.telemetry.application.recovery import (
    ORPHAN_REASON as ORPHAN_REASON,
)
from devops_agent.telemetry.application.recovery import (
    reap_orphan_runs as reap_orphan_runs,
)
from devops_agent.telemetry.domain import scoring as health_mod
from devops_agent.telemetry.domain.pricing import load_prices

__all__ = [
    "ORPHAN_AFTER_SECONDS",
    "ORPHAN_REASON",
    "cost_payload",
    "reap_orphan_runs",
]


def _timing_block(samples: list[int]) -> dict[str, object]:
    if not samples:
        return {"avg": None, "p95": None, "samples": 0}
    return {
        "avg": round(sum(samples) / len(samples)),
        "p95": health_mod.percentile(samples, 0.95) if len(samples) > 1 else None,
        "samples": len(samples),
    }


def cost_payload(limit: int = 500, workspace_id: str | None = None) -> dict[str, object]:
    prices = load_prices()
    with repo.connect() as conn:
        repo.init_db(conn)
        models = repo.model_usage(conn, workspace_id=workspace_id)
        model_ms = repo.timing_samples(conn, "model", limit, workspace_id=workspace_id)
        tool_ms = repo.timing_samples(conn, "tool", limit, workspace_id=workspace_id)
        ttft = repo.ttft_samples(conn, limit, workspace_id=workspace_id)
    rows: list[dict[str, object]] = []
    total_cost = 0.0
    priced = 0
    unpriced = 0
    for item in models:
        name = str(item["name"])
        cost = prices.cost_of(
            name,
            int(str(item["input_tokens"])),
            int(str(item["output_tokens"])),
        )
        if cost is None:
            unpriced += 1
        else:
            priced += 1
            total_cost += cost
        rows.append({**item, "cost": cost, "priced": cost is not None})
    return {
        "currency": prices.currency,
        "unit_tokens": prices.unit_tokens,
        "priced_models": priced,
        "unpriced_models": unpriced,
        "total_cost": round(total_cost, 6) if priced else None,
        "models": rows,
        "ttft": _timing_block(ttft),
        "model_ms": _timing_block(model_ms),
        "tool_ms": _timing_block(tool_ms),
    }
