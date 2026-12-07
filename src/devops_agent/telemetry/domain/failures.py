from __future__ import annotations

from collections import Counter

from devops_agent.records import RunRecord

MAX_REASON_TEXT = 120


def reason_line(raw: str, fallback: str) -> str:
    for line in raw.strip().splitlines():
        text = line.strip()
        if text:
            return text[:MAX_REASON_TEXT]
    return fallback


def failure_clusters(
    runs: list[RunRecord],
    spans: list[dict[str, str]],
    top: int = 8,
) -> list[dict[str, object]]:
    counter: Counter[tuple[str, str, str]] = Counter()
    for run in runs:
        if run.status == "success":
            continue
        reason = reason_line(run.error or "", "(未记录失败原因)")
        counter[(reason, "run", "")] += 1
    for span in spans:
        reason = reason_line(span.get("error", ""), "(未记录失败原因)")
        counter[(reason, span.get("type", ""), span.get("name", ""))] += 1
    return [
        {"reason": reason, "count": count, "kind": kind, "name": name}
        for (reason, kind, name), count in counter.most_common(top)
    ]
