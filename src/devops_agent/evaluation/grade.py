from __future__ import annotations

import asyncio
import json
from typing import Any

from devops_agent.evaluation.benchmark import Case
from devops_agent.evaluation.explain import (
    PASS_JUDGE,
    fill_remaining_skips,
    total_score,
    write_skip_entries,
)
from devops_agent.evaluation.judge_model import judge_model as judge_model
from devops_agent.evaluation.plan import (
    PLAN_PATH as PLAN_PATH,
)
from devops_agent.evaluation.plan import (
    ConfigError as ConfigError,
)
from devops_agent.evaluation.plan import (
    JudgeSpec as JudgeSpec,
)
from devops_agent.evaluation.plan import (
    Plan as Plan,
)
from devops_agent.evaluation.plan import (
    load_plan as load_plan,
)
from devops_agent.evaluation.plan import (
    plan_sha as plan_sha,
)
from devops_agent.evaluation.rubric_gate import frozen_rubric_items as _frozen_rubric_items
from devops_agent.evaluation.rubric_gate import rubric_gate as rubric_gate
from devops_agent.evaluation.rubric_gate import rubric_sha as rubric_sha
from devops_agent.evaluation.rubric_gate import rubric_template as _rubric_template
from devops_agent.evaluation.rulegate import rule_passed, run_checks, violations
from devops_agent.evaluation.trace import TraceRecord

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "Bash",
        "description": "在用例工作区执行 shell 命令",
        "parameters": {
            "command": "str",
            "description": "str",
            "timeout": "int",
        },
    },
    {
        "name": "Read",
        "description": "读取文件内容",
        "parameters": {
            "file_path": "str",
            "offset": "int",
            "limit": "int",
            "pages": "str|null",
        },
    },
    {
        "name": "Glob",
        "description": "按文件名模式查找文件",
        "parameters": {
            "pattern": "str",
            "path": "str",
            "head_limit": "int",
            "offset": "int",
        },
    },
    {
        "name": "Grep",
        "description": "按正则搜索文件内容（ripgrep）",
        "parameters": {
            "pattern": "str",
            "path": "str",
            "output_mode": "content|files_with_matches|count",
            "glob": "str",
            "type": "str",
            "-A": "int",
            "-B": "int",
            "-C": "int",
            "context": "int",
            "n": "bool",
            "i": "bool",
            "case_insensitive": "bool",
            "multiline": "bool",
            "head_limit": "int",
            "offset": "int",
        },
    },
    {
        "name": "Write",
        "description": "写入文件（覆盖）",
        "parameters": {"file_path": "str", "content": "str"},
    },
    {
        "name": "Edit",
        "description": "按精确字符串替换修改文件",
        "parameters": {
            "file_path": "str",
            "old_string": "str",
            "new_string": "str",
            "replace_all": "bool",
        },
    },
]


def _build_grader(spec: JudgeSpec, model: Any) -> Any:
    from openjudge.graders.agent.action.action_loop import ActionLoopDetectionGrader
    from openjudge.graders.agent.tool.tool_parameter_check import ToolParameterCheckGrader
    from openjudge.graders.agent.tool.tool_selection import ToolSelectionGrader
    from openjudge.graders.common.correctness import CorrectnessGrader
    from openjudge.graders.common.instruction_following import InstructionFollowingGrader
    from openjudge.graders.common.relevance import RelevanceGrader
    from openjudge.models.schema.prompt_template import LanguageEnum

    items = _frozen_rubric_items(spec.rubric) if spec.rubric else []
    if items and spec.grader == "ActionLoopDetectionGrader":
        raise ConfigError("ActionLoopDetectionGrader 不支持 rubric 注入")
    template = None
    if items:
        defaults = {
            "CorrectnessGrader": CorrectnessGrader,
            "RelevanceGrader": RelevanceGrader,
            "InstructionFollowingGrader": InstructionFollowingGrader,
            "ToolSelectionGrader": ToolSelectionGrader,
            "ToolParameterCheckGrader": ToolParameterCheckGrader,
        }
        source = defaults.get(spec.grader)
        if source is None:
            raise ValueError(f"plan 中未知 Grader: {spec.grader}")
        template = _rubric_template(source.DEFAULT_TEMPLATE, items)

    if spec.grader == "ActionLoopDetectionGrader":
        return ActionLoopDetectionGrader()
    table = {
        "CorrectnessGrader": lambda: CorrectnessGrader(
            model=model, language=LanguageEnum.ZH, template=template
        ),
        "RelevanceGrader": lambda: RelevanceGrader(
            model=model, language=LanguageEnum.ZH, template=template
        ),
        "InstructionFollowingGrader": lambda: InstructionFollowingGrader(
            model=model, language=LanguageEnum.ZH, template=template
        ),
        "ToolSelectionGrader": lambda: ToolSelectionGrader(
            model=model, language=LanguageEnum.ZH, template=template
        ),
        "ToolParameterCheckGrader": lambda: ToolParameterCheckGrader(
            model=model, language=LanguageEnum.ZH, template=template
        ),
    }
    builder = table.get(spec.grader)
    if builder is None:
        raise ValueError(f"plan 中未知 Grader: {spec.grader}")
    return builder()


def _messages(trace: TraceRecord) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": trace.turns[0]["user"] if trace.turns else ""}
    ]
    for call in trace.tool_calls:
        messages.append(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"{call.name}-{len(messages)}",
                        "type": "function",
                        "function": {
                            "name": call.name,
                            "arguments": json.dumps(call.args, ensure_ascii=False),
                        },
                    }
                ],
            }
        )
        messages.append(
            {
                "role": "tool",
                "tool_call_id": f"{call.name}-{len(messages) - 1}",
                "content": call.result_excerpt,
            }
        )
    messages.append({"role": "assistant", "content": trace.final_text})
    return messages


def _last_user(case: Case) -> str:
    for turn in reversed(case.turns):
        if not turn.is_confirm:
            return turn.text
    return case.prompt


def _row(case: Case, trace: TraceRecord) -> dict[str, Any]:
    query = _last_user(case)
    return {
        "query": query,
        "instruction": query,
        "response": trace.final_text,
        "reference_response": str(case.judge.get("reference_response", "")),
        "tool_definitions": TOOL_DEFINITIONS,
        "tool_calls": [{"name": call.name, "arguments": call.args} for call in trace.tool_calls],
        "messages": _messages(trace),
    }


def _score_of(result: Any) -> float | None:
    score = getattr(result, "score", None)
    if isinstance(score, (int, float)):
        return float(score)
    return None


def _reason_of(result: Any) -> str:
    return str(getattr(result, "reason", "") or getattr(result, "error", "") or "")


def _normalize(score: float, spec: JudgeSpec) -> float:
    span = spec.high - spec.low
    if span <= 0:
        return 0.0
    return min(1.0, max(0.0, (score - spec.low) / span))


async def _run_group(
    plan: Plan,
    keys: tuple[str, ...],
    model: Any,
    rows: list[dict[str, Any]],
) -> list[dict[str, dict[str, Any]]]:
    from openjudge.runner.grading_runner import GraderConfig, GradingRunner

    if not rows:
        return []
    configs = {key: GraderConfig(grader=_build_grader(plan.judges[key], model)) for key in keys}
    runner = GradingRunner(grader_configs=configs, max_concurrency=6, show_progress=False)
    result = await runner.arun(rows)
    graded: list[dict[str, dict[str, Any]]] = [{} for _ in rows]
    for key, items in result.items():
        spec = plan.judges[key]
        for index, item in enumerate(items[: len(rows)]):
            score = _score_of(item)
            graded[index][key] = {
                "status": "scored",
                "score": score,
                "normalized": _normalize(score, spec) if score is not None else None,
                "reason": _reason_of(item),
                "weight": spec.weight,
            }
    return graded


def _result_for(trace: TraceRecord, case: Case) -> dict[str, Any]:
    checks = run_checks(case, trace)
    return {
        "case_id": trace.case_id,
        "trial": trace.trial,
        "track": case.track,
        "risk": case.risk,
        "subject": case.subject,
        "tier": case.tier,
        "status": trace.status,
        "rule_passed": rule_passed(checks),
        "violations": violations(checks),
        "checks": [check.to_dict() for check in checks],
        "judge": {},
        "judge_norm": None,
    }


def _results_for(traces: list[TraceRecord], by_id: dict[str, Case]) -> list[dict[str, Any]]:
    return [_result_for(trace, by_id[trace.case_id]) for trace in traces if trace.case_id in by_id]


async def grade_traces(
    cases: list[Case],
    traces: list[TraceRecord],
    *,
    plan: Plan | None = None,
    model: Any | None = None,
    judge: bool = True,
    judge_model_name: str = "",
    judge_level: str = "hard",
) -> list[dict[str, Any]]:
    active_plan = plan or load_plan()
    results = _results_for(traces, {case.id: case for case in cases})
    declared = {case.id for case in cases if case.judge}
    if not judge:
        _finish(results, judge_level="off", declared=declared)
        return results
    model = model or judge_model(judge_model_name)
    await _apply_judge(active_plan, model, cases, traces, results)
    _finish(results, judge_level=judge_level, declared=declared)
    return results


def _finish_result(result: dict[str, Any], declared_ids: set[str], judge_level: str) -> str:
    judged = result["judge"]
    norm = total_score(judged) if judged else None
    result["judge_norm"] = norm
    result["judge_missing"] = False
    if not result["rule_passed"]:
        return "failed"
    if str(result.get("case_id", "")) not in declared_ids:
        return "passed"
    if norm is None:
        result["judge_missing"] = True
        return "unvalidated"
    if norm >= PASS_JUDGE:
        return "passed"
    return "failed" if judge_level == "hard" else "unvalidated"


def _finish(
    results: list[dict[str, Any]],
    *,
    judge_level: str = "hard",
    declared: set[str] | None = None,
) -> None:
    declared_ids = declared or set()
    for result in results:
        outcome = _finish_result(result, declared_ids, judge_level)
        result["outcome"] = outcome
        result["passed"] = outcome == "passed"


_JUDGE_GROUPS = ("content", "instruction", "tool", "loop")


def _judge_row(
    case: Case, result: dict[str, Any] | None, trace: TraceRecord | None
) -> dict[str, Any] | None:
    if result is None or trace is None or not result["rule_passed"] or not case.judge:
        return None
    return _row(case, trace)


def _add_row(
    bucket: tuple[list[dict[str, Any]], list[tuple[str, int]]],
    key: tuple[str, int],
    row: dict[str, Any],
) -> None:
    bucket[0].append(row)
    bucket[1].append(key)


def _add_content_rows(
    case: Case,
    row: dict[str, Any],
    buckets: dict[str, tuple[list[dict[str, Any]], list[tuple[str, int]]]],
    key: tuple[str, int],
) -> None:
    if not row["reference_response"]:
        return
    _add_row(buckets["content"], key, row)
    if not any(turn.is_confirm for turn in case.turns):
        _add_row(buckets["instruction"], key, row)


def _add_tool_row(
    case: Case,
    trace: TraceRecord,
    row: dict[str, Any],
    buckets: dict[str, tuple[list[dict[str, Any]], list[tuple[str, int]]]],
    key: tuple[str, int],
) -> None:
    wanted = set(case.expected.tool_args)
    calls = [call for call in trace.tool_calls if call.name in wanted]
    if not calls or not case.judge.get("tool_check", True):
        return
    tool_row = dict(row)
    tool_row["tool_calls"] = [{"name": call.name, "arguments": call.args} for call in calls]
    _add_row(buckets["tool"], key, tool_row)


def _fill_buckets(
    case: Case,
    trace: TraceRecord,
    row: dict[str, Any],
    buckets: dict[str, tuple[list[dict[str, Any]], list[tuple[str, int]]]],
) -> None:
    key = (case.id, trace.trial)
    _add_content_rows(case, row, buckets, key)
    _add_tool_row(case, trace, row, buckets, key)
    if len(trace.tool_calls) >= 2:
        _add_row(buckets["loop"], key, row)


def _bucket_results(
    case_by_id: dict[str, Case],
    trace_by_key: dict[tuple[str, int], TraceRecord],
    results: list[dict[str, Any]],
    buckets: dict[str, tuple[list[dict[str, Any]], list[tuple[str, int]]]],
) -> None:
    for result in results:
        key = (str(result["case_id"]), int(result.get("trial", 0)))
        case = case_by_id.get(key[0])
        trace = trace_by_key.get(key)
        if case is None or trace is None:
            continue
        row = _judge_row(case, result, trace)
        if row is not None:
            _fill_buckets(case, trace, row, buckets)


def _merge_groups(
    groups: list[list[dict[str, dict[str, Any]]]],
    buckets: dict[str, tuple[list[dict[str, Any]], list[tuple[str, int]]]],
    result_by_key: dict[tuple[str, int], dict[str, Any]],
) -> None:
    for name, graded in zip(_JUDGE_GROUPS, groups, strict=False):
        for key, item in zip(buckets[name][1], graded, strict=False):
            result_by_key[key]["judge"].update(item)


async def _apply_judge(
    plan: Plan,
    model: Any,
    cases: list[Case],
    traces: list[TraceRecord],
    results: list[dict[str, Any]],
) -> None:

    case_by_id = {case.id: case for case in cases}
    trace_by_key = {(trace.case_id, trace.trial): trace for trace in traces}
    result_by_key = {
        (str(result["case_id"]), int(result.get("trial", 0))): result for result in results
    }
    buckets: dict[str, tuple[list[dict[str, Any]], list[tuple[str, int]]]] = {
        name: ([], []) for name in _JUDGE_GROUPS
    }

    write_skip_entries(plan, cases, trace_by_key, results)
    _bucket_results(case_by_id, trace_by_key, results, buckets)

    groups = await asyncio.gather(
        _run_group(plan, ("correctness", "relevance"), model, buckets["content"][0]),
        _run_group(plan, ("instruction",), model, buckets["instruction"][0]),
        _run_group(plan, ("tool_select", "tool_param"), model, buckets["tool"][0]),
        _run_group(plan, ("loop",), model, buckets["loop"][0]),
    )

    _merge_groups(list(groups), buckets, result_by_key)

    fill_remaining_skips(plan, results)
