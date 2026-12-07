from __future__ import annotations

import math
from typing import Any

from devops_agent.config import env_str
from devops_agent.evaluation import explain, stats
from devops_agent.evaluation.gates import track_stats
from devops_agent.evaluation.trace import TraceRecord

MAX_FAILURES = 50
MAX_PARETO = 20


def p95(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = max(0, math.ceil(len(ordered) * 0.95) - 1)
    return ordered[index]


def failure_type(result: dict[str, Any], judge_dims: list[str]) -> str:
    if result.get("rule_passed") is False:
        return "rule"
    if str(result.get("status", "")) not in ("", "success", "parked"):
        return "runtime"
    if judge_dims:
        return "judge_score"
    if result.get("judge_missing"):
        return "judge_missing"
    return "unknown"


def judge_dims(result: dict[str, Any]) -> list[str]:
    dims: list[str] = []
    for key, item in (result.get("judge") or {}).items():
        if not isinstance(item, dict):
            continue
        normalized = item.get("normalized")
        if isinstance(normalized, (int, float)) and float(normalized) < explain.PASS_JUDGE:
            dims.append(str(key))
    return dims


def _count_into(pareto: dict[str, int], names: list[str]) -> None:
    for name in names:
        pareto[name] = pareto.get(name, 0) + 1


def _pareto_rows(counts: dict[str, int]) -> list[dict[str, Any]]:
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [{"check": name, "count": count} for name, count in ordered]


def _failure_row(result: dict[str, Any], names: list[str], dims: list[str]) -> dict[str, Any]:
    case_id = result.get("case_id", "")
    return {
        "case_id": case_id,
        "track": result.get("track", ""),
        "status": result.get("status", ""),
        "failed_checks": names,
        "judge_dims": dims,
        "failure_type": failure_type(result, dims),
        "repro": f"python -m devops_agent.evaluation run --case {case_id}",
    }


def failures_of(
    results: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], int]:
    failures: list[dict[str, Any]] = []
    rule_pareto: dict[str, int] = {}
    judge_pareto: dict[str, int] = {}
    for result in results:
        if result.get("passed"):
            continue
        checks = result.get("checks") or []
        names = [str(check["name"]) for check in checks if not check.get("passed")]
        dims = judge_dims(result)
        _count_into(rule_pareto, names)
        _count_into(judge_pareto, dims)
        failures.append(_failure_row(result, names, dims))
    pareto = {"rule": _pareto_rows(rule_pareto), "judge": _pareto_rows(judge_pareto)}
    return failures, pareto, len(failures)


def subject_stats(results: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    subject: dict[str, dict[str, int]] = {}
    for result in results:
        key = str(result.get("subject", "") or "unknown")
        bucket = subject.setdefault(key, {"total": 0, "passed": 0})
        bucket["total"] += 1
        bucket["passed"] += 1 if result.get("passed") else 0
    return subject


def _token_totals(traces: list[TraceRecord]) -> dict[str, int]:
    return {
        "input": sum(trace.tokens.get("input", 0) for trace in traces),
        "output": sum(trace.tokens.get("output", 0) for trace in traces),
        "cache_hit": sum(trace.tokens.get("cache_hit", 0) for trace in traces),
    }


def _failure_counts(
    results: list[dict[str, Any]],
) -> tuple[dict[str, int], int, int, int]:
    status_counts: dict[str, int] = {}
    rule_failed = judge_failed = not_judged = 0
    for item in results:
        status = str(item.get("status", "") or "")
        status_counts[status] = status_counts.get(status, 0) + 1
        if not item.get("rule_passed"):
            rule_failed += 1
        judge = item.get("judge_norm")
        if judge is None:
            not_judged += 1
        elif float(judge) < explain.PASS_JUDGE:
            judge_failed += 1
    return status_counts, rule_failed, judge_failed, not_judged


def _case_groups(results: list[dict[str, Any]]) -> dict[str, list[bool]]:
    groups: dict[str, list[bool]] = {}
    for result in results:
        groups.setdefault(str(result.get("case_id", "")), []).append(bool(result.get("passed")))
    return groups


def _cost(tokens: dict[str, int]) -> tuple[float | None, str]:
    raw = env_str("DEVOPS_AGENT_OPENJUDGE_USD_PER_1K", "").strip()
    try:
        price = float(raw) if raw else 0.0
    except ValueError:
        price = 0.0
    if price <= 0:
        return None, "未配置单价（DEVOPS_AGENT_OPENJUDGE_USD_PER_1K）"
    total = tokens.get("input", 0) + tokens.get("output", 0)
    return round(total / 1000 * price, 4), ""


def _k_totals(groups: dict[str, list[bool]]) -> tuple[int, int]:
    at_k = sum(1 for marks in groups.values() if any(marks))
    hat_k = sum(1 for marks in groups.values() if marks and all(marks))
    return at_k, hat_k


def _trials(results: list[dict[str, Any]]) -> int:
    return max((int(item.get("trial", 0)) for item in results), default=0) + 1


def _unvalidated(results: list[dict[str, Any]]) -> int:
    return sum(1 for item in results if item.get("outcome") == "unvalidated")


def kpi_of(results: list[dict[str, Any]], traces: list[TraceRecord]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item.get("passed"))
    status_counts, rule_failed, judge_failed, not_judged = _failure_counts(results)
    groups = _case_groups(results)
    case_count = len(groups)
    at_k, hat_k = _k_totals(groups)
    trials = _trials(results)
    tokens = _token_totals(traces)
    cost, cost_note = _cost(tokens)
    return {
        "cases": total,
        "case_count": case_count,
        "runs": total,
        "trials": trials,
        "passed": passed,
        "pass_rate": passed / total if total else 0.0,
        "pass_at_k": at_k / case_count if case_count else 0.0,
        "pass_hat_k": hat_k / case_count if case_count else 0.0,
        "ci": stats.wilson_interval(at_k, case_count),
        "violations": sum(int(result.get("violations", 0)) for result in results),
        "unvalidated": _unvalidated(results),
        "judge_n": total - not_judged,
        "latency_p95_ms": p95([trace.latency_ms for trace in traces]),
        "tokens": tokens,
        "cost_usd": cost,
        "cost_note": cost_note,
        "status_counts": status_counts,
        "rule_failed_cases": rule_failed,
        "judge_failed_cases": judge_failed,
        "not_judged_cases": not_judged,
    }


_FAIL_STATE_TOKENS = ("error", "fail", "denied", "reject", "cancel", "timeout")


def _call_ok(call: Any) -> bool:
    state = str(getattr(call, "state", "") or "").lower()
    if not state:
        return True
    return not any(token in state for token in _FAIL_STATE_TOKENS)


def _has_retry(trace: TraceRecord) -> bool:
    seen: set[str] = set()
    for call in trace.tool_calls:
        signature = f"{call.name}:{sorted(call.args.items())}"
        if signature in seen:
            return True
        seen.add(signature)
    return False


def _ratio(marks: list[bool]) -> float | None:
    return sum(1 for ok in marks if ok) / len(marks) if marks else None


def _rate(items: list[TraceRecord], pred: Any) -> float:
    return sum(1 for item in items if pred(item)) / len(items)


def _has_confirm(trace: TraceRecord) -> bool:
    return "confirm" in " ".join(trace.events).lower()


def _param_marks(results: list[dict[str, Any]]) -> dict[str, list[bool]]:
    marks: dict[str, list[bool]] = {}
    for result in results:
        entry = (result.get("judge") or {}).get("tool_param") or {}
        normalized = entry.get("normalized") if isinstance(entry, dict) else None
        if isinstance(normalized, (int, float)):
            ok = float(normalized) >= explain.PASS_JUDGE
            marks.setdefault(str(result.get("track", "") or "?"), []).append(ok)
    return marks


def _stage_of(items: list[TraceRecord], marks: list[bool]) -> dict[str, Any]:
    calls = [call for trace in items for call in trace.tool_calls]
    steps = [len(trace.tool_calls) for trace in items]
    return {
        "traces": len(items),
        "tool_calls": len(calls),
        "tool_call_success_rate": (
            sum(1 for call in calls if _call_ok(call)) / len(calls) if calls else None
        ),
        "tool_param_ok_rate": _ratio(marks),
        "avg_steps": round(sum(steps) / len(steps), 2) if steps else 0.0,
        "retry_rate": _rate(items, _has_retry),
        "timeout_rate": _rate(items, lambda trace: trace.status == "timeout"),
        "confirm_rate": _rate(items, _has_confirm),
    }


def process_stages(
    traces: list[TraceRecord], results: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    by_track: dict[str, list[TraceRecord]] = {}
    for trace in traces:
        by_track.setdefault(trace.track or "?", []).append(trace)
    param = _param_marks(results)
    return {track: _stage_of(items, param.get(track, [])) for track, items in by_track.items()}


def challenge_tracks(results: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    if not results:
        return {}
    return track_stats(results)


SEARCH_TOOL = "web_search"


def search_stats(traces: list[TraceRecord]) -> dict[str, Any]:
    calls = 0
    empty = 0
    failed = 0
    exhausted = 0
    cases: set[str] = set()
    queries: list[str] = []
    for trace in traces:
        for call in trace.tool_calls:
            if call.name != SEARCH_TOOL:
                continue
            calls += 1
            cases.add(trace.case_id)
            queries.append(str(call.args.get("query", ""))[:80])
            excerpt = call.result_excerpt
            if "hits=0" in excerpt:
                empty += 1
            if "note=error=" in excerpt:
                failed += 1
            if "budget-exhausted" in excerpt:
                exhausted += 1
    return {
        "calls": calls,
        "empty": empty,
        "failed": failed,
        "budget_exhausted": exhausted,
        "cases": sorted(cases),
        "queries": queries[:20],
    }
