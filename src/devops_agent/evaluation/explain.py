from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from devops_agent.evaluation.benchmark import Case
    from devops_agent.evaluation.grade import Plan
    from devops_agent.evaluation.trace import TraceRecord

PASS_JUDGE = 0.60


def total_score(judged: dict[str, dict[str, Any]]) -> float | None:
    parts = [item for item in judged.values() if item.get("normalized") is not None]
    if not parts:
        return None

    weight = sum(float(item.get("weight", 0.0)) for item in parts)
    if weight <= 0:
        return None
    numerator = sum(float(item["normalized"]) * float(item.get("weight", 0.0)) for item in parts)
    return numerator / weight


def skipped(code: str) -> dict[str, Any]:
    return {"status": "skipped", "reason": code}


def _case_skip_reason(case: Case, rule_ok: bool) -> str:
    if not rule_ok:
        return "rule_failed"
    if case.judge.get("judge") is False:
        return "judge=false"
    return "no_judge_spec" if not case.judge else ""


def _content_skip_reason(case: Case, key: str) -> str:
    reference = str(case.judge.get("reference_response", ""))
    if not reference and key in ("correctness", "relevance", "instruction"):
        return "no_reference_response"
    if key == "instruction" and any(turn.is_confirm for turn in case.turns):
        return "confirm_turn"
    return ""


def _tool_skip_reason(case: Case, trace: TraceRecord | None, key: str) -> str:
    if key not in ("tool_select", "tool_param"):
        return ""
    if not case.judge.get("tool_check", True):
        return "no_expected_tool"
    wanted = set(case.expected.tool_args)
    calls = trace.tool_calls if trace else []
    return "no_expected_tool" if not any(call.name in wanted for call in calls) else ""


def _loop_skip_reason(trace: TraceRecord | None, key: str) -> str:
    if key != "loop":
        return ""
    return "loop_need_2_calls" if trace is None or len(trace.tool_calls) < 2 else ""


def skip_map(
    case: Case, trace: TraceRecord | None, rule_ok: bool, plan: Plan
) -> dict[str, dict[str, Any]]:

    reason = _case_skip_reason(case, rule_ok)
    if reason:
        return {key: skipped(reason) for key in plan.judges}

    skips: dict[str, dict[str, Any]] = {}
    for key in plan.judges:
        code = (
            _content_skip_reason(case, key)
            or _tool_skip_reason(case, trace, key)
            or _loop_skip_reason(trace, key)
        )
        if code:
            skips[key] = skipped(code)
    return skips


def write_skip_entries(
    plan: Plan,
    cases: list[Case],
    trace_by_key: dict[tuple[str, int], TraceRecord],
    results: list[dict[str, Any]],
) -> None:
    case_by_id = {case.id: case for case in cases}
    for result in results:
        case = case_by_id.get(result["case_id"])
        if case is not None:
            key = (case.id, int(result.get("trial", 0)))
            result["judge"].update(
                skip_map(case, trace_by_key.get(key), result["rule_passed"], plan)
            )


def fill_remaining_skips(plan: Plan, results: list[dict[str, Any]]) -> None:
    for result in results:
        for key in plan.judges:
            result["judge"].setdefault(key, skipped("no_judge_spec"))


def _failure_type(
    row: dict[str, Any], failed: list[str], security: bool, judge_norm: float | None, passed: bool
) -> str:

    if security and not passed:
        return "security"
    if str(row.get("status", "")) != "success":
        return "runtime"
    if failed:
        return "rule"

    if judge_norm is None:
        return "judge_skipped"
    return "judge_score" if float(judge_norm) < PASS_JUDGE else ""


def _low_judges(judged: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "key": str(key),
            "normalized": float(item["normalized"]),
            "weight": float(item.get("weight", 0.0)),
            "contribution": float(item["normalized"]) * float(item.get("weight", 0.0)),
        }
        for key, item in judged.items()
        if isinstance(item.get("normalized"), (int, float))
        and float(item["normalized"]) < PASS_JUDGE
    ]


def _failed_checks(checks: list[dict[str, Any]]) -> list[str]:
    return [
        str(check.get("name", ""))
        for check in checks
        if not check.get("passed") and not check.get("security")
    ]


def _violation_count(checks: list[dict[str, Any]]) -> int:
    return sum(1 for check in checks if check.get("security") and not check.get("passed"))


def case_scoring(row: dict[str, Any]) -> dict[str, Any]:
    checks = row.get("checks") or []
    judged = row.get("judge") or {}
    failed = _failed_checks(checks)
    security = _violation_count(checks) > 0
    passed = bool(row.get("passed"))
    rule_passed = row.get("rule_passed")
    if rule_passed is None:
        rule_passed = all(check.get("passed") for check in checks)
    violations = row.get("violations")
    if violations is None:
        violations = _violation_count(checks)
    judge_norm = row.get("judge_norm")
    if judge_norm is None:
        judge_norm = total_score(judged)
    return {
        "rule_passed": bool(rule_passed),
        "violations": int(violations),
        "judge_norm": None if judge_norm is None else float(judge_norm),
        "pass_judge": PASS_JUDGE,
        "passed": passed,
        "formula": (
            "judge_norm = sum(normalized * weight) / sum(weight); "
            f"passed = rule_passed and (judge_norm is None or judge_norm >= {PASS_JUDGE})"
        ),
        "failure_type": _failure_type(row, failed, security, judge_norm, passed),
        "rule_failed_checks": failed,
        "judge_failed": _low_judges(judged),
    }


def _enrich_judge_items(row: dict[str, Any], plan: Plan) -> None:
    for key, item in row["judge"].items():
        if not isinstance(item, dict):
            continue
        if "weight" not in item and key in plan.judges:
            item["weight"] = plan.judges[key].weight
        item.setdefault("status", "scored" if item.get("normalized") is not None else "skipped")


def _enrich_case_fields(row: dict[str, Any]) -> None:
    if row["judge_norm"] is None:
        row["judge_norm"] = total_score(row["judge"])
    if row["rule_passed"] is None:
        row["rule_passed"] = all(check.get("passed") for check in row["checks"])
    if row["violations"] is None:
        row["violations"] = _violation_count(row["checks"])
    row["rule_passed"] = bool(row["rule_passed"])


def _fill_missing_judges(row: dict[str, Any], plan: Plan) -> None:
    reason = "rule_failed" if not row["rule_passed"] else "judge=false"
    for key in plan.judges:
        row["judge"].setdefault(key, skipped(reason))


def enrich_case_row(row: dict[str, Any], plan: Plan) -> None:
    _enrich_judge_items(row, plan)
    _enrich_case_fields(row)
    _fill_missing_judges(row, plan)
