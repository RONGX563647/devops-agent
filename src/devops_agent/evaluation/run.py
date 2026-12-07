from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devops_agent.evaluation import benchmark, grade, report, sandbox, settings, store
from devops_agent.evaluation.trace import TraceRecord

DEFAULT_OUT_DIR = Path("workspace/evals/openjudge/latest")

MAX_TRIALS = 3


Progress = Callable[[int, int, str], None]

StopCheck = Callable[[], bool]


class RunCancelled(Exception):
    pass


@dataclass(slots=True)
class RunOptions:
    judge: bool = True
    concurrency: int = 4
    timeout: float = 180.0

    trials: int = 1
    plan: Path | None = None
    db: Path | None = None
    out_dir: Path | None = None

    target_model: str = ""
    judge_model: str = ""


@dataclass(slots=True)
class RunResult:
    batch_id: int | None
    summary: dict[str, Any]
    out_dir: Path
    traces: list[TraceRecord] = field(default_factory=list)


async def _capture(
    cases: list[benchmark.Case],
    *,
    suite: str,
    concurrency: int,
    timeout: float,
    progress: Progress | None,
    should_stop: StopCheck | None,
    target_model: str = "",
    trials: int = 1,
) -> list[TraceRecord]:
    from devops_agent.evaluation.harness import run_case

    total = len(cases)
    repeat = max(1, min(int(trials), MAX_TRIALS))
    traces: list[TraceRecord] = []
    cursor = 0
    done = 0

    async def worker() -> None:
        nonlocal cursor, done

        while cursor < total:
            if should_stop is not None and should_stop():
                return
            case = cases[cursor]
            cursor += 1

            for trial in range(repeat):
                if should_stop is not None and should_stop():
                    return
                trace = await run_case(
                    case, suite=suite, timeout=timeout, target_model=target_model
                )
                trace.trial = trial
                traces.append(trace)
            done += 1
            if progress is not None:
                progress(done, total, case.id)

    await asyncio.gather(*(worker() for _ in range(max(1, concurrency))))
    return traces


async def execute(
    cases: list[benchmark.Case],
    *,
    options: RunOptions | None = None,
    progress: Progress | None = None,
    should_stop: StopCheck | None = None,
) -> RunResult:
    if not cases:
        raise ValueError("没有可执行的用例")
    opts = options or RunOptions()

    models = settings.resolved(opts.target_model, opts.judge_model)
    suite = benchmark.suite_sha(cases)
    plan = grade.load_plan(opts.plan)
    rubric_sha = grade.rubric_sha(plan)
    started = datetime.now(UTC).isoformat()

    with store.connect(opts.db) as conn:
        store.init_db(conn)
        calibration = store.calibration_gate(
            conn,
            metrics=list(plan.judges),
            judge_model=models["judge_model"],
            rubric_sha=rubric_sha,
        )

    traces = await _capture(
        cases,
        suite=suite,
        concurrency=opts.concurrency,
        timeout=opts.timeout,
        progress=progress,
        should_stop=should_stop,
        target_model=models["target_model"] if opts.target_model else "",
        trials=opts.trials,
    )
    if should_stop is not None and should_stop():
        raise RunCancelled

    results = await grade.grade_traces(
        cases,
        traces,
        plan=plan,
        judge=opts.judge,
        judge_model_name=models["judge_model"],
        judge_level=str(calibration.get("level", "off")),
    )
    meta = meta_of(
        cases,
        plan,
        suite,
        models=models,
        calibration=calibration,
        trials=max(1, min(int(opts.trials), MAX_TRIALS)),
    )
    summary = report.summarize(cases, traces, results, meta=meta)
    out_dir = opts.out_dir or DEFAULT_OUT_DIR
    write_artifacts(out_dir, traces, summary)

    batch_id = persist(cases, traces, results, summary, db=opts.db, started=started)
    return RunResult(batch_id=batch_id, summary=summary, out_dir=out_dir, traces=traces)


def meta_of(
    cases: list[benchmark.Case],
    plan: grade.Plan,
    suite: str,
    *,
    models: dict[str, str] | None = None,
    calibration: dict[str, Any] | None = None,
    trials: int = 1,
) -> dict[str, Any]:
    from importlib.metadata import version

    try:
        oj_version = version("py-openjudge")
    except Exception:
        oj_version = ""
    active = models or settings.resolved()

    status = calibration or {
        "checked": False,
        "valid": False,
        "level": "off",
        "missing": [],
        "calibration_ids": [],
    }
    ids = status.get("calibration_ids") or []
    prompt_meta = _prompt_meta()
    return {
        "suite_sha": suite,
        "plan": plan.name,
        "plan_sha": grade.plan_sha(plan),
        "rubric_sha": grade.rubric_sha(plan),
        "rubric": grade.rubric_gate(plan),
        "calibration": status,
        "calibration_id": ids[0] if ids else None,
        "trials": trials,
        "refs_sha": benchmark.refs_sha(cases),
        "fixtures_sha": sandbox.fixtures_sha(),
        "prompt_sha": prompt_meta["prompt_sha"],
        "params_sha": prompt_meta["params_sha"],
        "model": active["target_model"],
        "judge_model": active["judge_model"],
        "judge_same_as_model": active["judge_model"] == active["target_model"],
        "oj_version": oj_version,
        "config_id": cases[0].config_id if cases else "",
        "case_count": len(cases),
    }


def _prompt_meta() -> dict[str, str]:
    from devops_agent.conversation import evaluation_api

    try:
        prompt = str(evaluation_api.prompt_fingerprint())
    except Exception:  # noqa: BLE001 - 提示词指纹不可用时只能记空
        prompt = ""
    try:
        params = str(evaluation_api.prompt_factors().get("params_sha", ""))
    except Exception:  # noqa: BLE001 - 模型参数不可用不应拖垮采集
        params = ""
    return {"prompt_sha": prompt, "params_sha": params}


def write_artifacts(out_dir: Path, traces: list[TraceRecord], summary: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    trace_file = out_dir / "traces.jsonl"
    trace_file.write_text(
        "".join(json.dumps(trace.to_dict(), ensure_ascii=False) + "\n" for trace in traces),
        encoding="utf-8",
    )
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "report.md").write_text(report.render_markdown(summary), encoding="utf-8")


def persist(
    cases: list[benchmark.Case],
    traces: list[TraceRecord],
    results: list[dict[str, Any]],
    summary: dict[str, Any],
    *,
    db: Path | None,
    started: str,
) -> int | None:
    del cases
    with store.connect(db) as conn:
        store.init_db(conn)

        batch_id = store.insert_batch(
            conn,
            suite_sha=str(summary["meta"].get("suite_sha", "")),
            plan_sha=str(summary["meta"].get("plan_sha", "")),
            rubric_sha=str(summary["meta"].get("rubric_sha", "")),
            prompt_sha=str(summary["meta"].get("prompt_sha", "")),
            refs_sha=str(summary["meta"].get("refs_sha", "")),
            model=str(summary["meta"].get("model", "")),
            oj_version=str(summary["meta"].get("oj_version", "")),
            config_id=str(summary["meta"].get("config_id", "")),
            started_at=started,
            finished_at=datetime.now(UTC).isoformat(),
            verdict=str(summary["verdict"]),
            summary=summary,
            calibration_id=summary["meta"].get("calibration_id"),
        )

        by_case = {item["case_id"]: item for item in results}

        for trace in traces:
            result = by_case.get(trace.case_id)
            if result is not None:
                store.insert_case(conn, batch_id, result=result, trace=trace.to_dict())
    return batch_id
