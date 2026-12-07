from __future__ import annotations

from datetime import UTC, datetime

from devops_agent.records import SpanRecord


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _elapsed_ms(start: str, end: str) -> int:
    try:
        delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
        return max(0, int(delta.total_seconds() * 1000))
    except (ValueError, TypeError):
        return 0


def _union_ms(intervals: list[tuple[int, int]]) -> int:
    total = 0
    cur_start: int | None = None
    cur_end = 0
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if cur_start is None:
            cur_start, cur_end = start, end
        elif start <= cur_end:
            cur_end = max(cur_end, end)
        else:
            total += cur_end - cur_start
            cur_start, cur_end = start, end
    if cur_start is not None:
        total += cur_end - cur_start
    return total


def _iso_to_epoch_ms(value: str) -> int:
    try:
        return int(datetime.fromisoformat(value).timestamp() * 1000)
    except (ValueError, TypeError):
        return int(datetime.now(UTC).timestamp() * 1000)


def _pending_t0(pending: dict[str, object]) -> int:
    value = pending.get("t0", 0)
    return value if isinstance(value, int) else 0


def _work_ms(spans: list[SpanRecord], wall_ms: int) -> int:
    return min(
        _union_ms(
            [
                (span.start_offset_ms, span.start_offset_ms + (span.duration_ms or 0))
                for span in spans
            ]
        ),
        wall_ms,
    )


def span_duration(pending: dict[str, object], start_at: str, end_at: str, end_ns: int) -> int:
    if pending.get("has_time") and end_at:
        measured = _elapsed_ms(start_at, end_at)
        if measured > 0:
            return measured
    t0 = _pending_t0(pending)
    return max(0, (end_ns - t0) // 1_000_000)
