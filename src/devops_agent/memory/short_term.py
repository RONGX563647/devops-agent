from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from agentscope.message import Msg, UserMsg

from devops_agent.config import ShortTermPolicy
from devops_agent.memory.tokens import estimate_messages

_OMITTED = "[重复读取已省略]"
_MIN_TOOL_CHARS = 200

_DEFAULT_READ_LINES = 2000
_READ_TARGET_KEYS = ("file_path", "path", "file")


STAGE_REASON = {
    "s1": "trim_tail",
    "s2": "dedup",
    "s3": "trim_mid",
    "s4": "drop_turns",
    "s5": "trim_tail",
}


@dataclass
class TrimReport:
    dropped_tool_results: int = 0
    deduped_reads: int = 0
    dropped_turns: int = 0
    reclaimed_chars: int = 0

    exempt_results: int = 0
    truncated_lines: int = 0
    stage: str = ""

    tokens_before: int = 0
    tokens_after: int = 0
    limit: int = 0
    over_budget: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.dropped_tool_results or self.deduped_reads or self.dropped_turns)

    @property
    def changes(self) -> int:
        return self.dropped_tool_results + self.deduped_reads + self.dropped_turns

    @property
    def changed_by(self) -> str:
        return STAGE_REASON.get(self.stage, "none") if self.changed else "none"

    def as_dict(self) -> dict[str, int | str]:
        return {
            "dropped_tool_results": self.dropped_tool_results,
            "deduped_reads": self.deduped_reads,
            "dropped_turns": self.dropped_turns,
            "reclaimed_chars": self.reclaimed_chars,
            "exempt_results": self.exempt_results,
            "truncated_lines": self.truncated_lines,
            "stage": self.stage,
            "tokens_before": self.tokens_before,
            "tokens_after": self.tokens_after,
            "limit": self.limit,
            "over_budget": self.over_budget,
        }


def _split_at_lines(text: str, head: int, tail: int) -> tuple[str, str]:
    head_end = head
    cut = text.rfind("\n", 0, head)
    if cut >= int(head * 0.8):
        head_end = cut + 1
    tail_start = len(text) - tail
    nxt = text.find("\n", tail_start)
    if 0 <= nxt < len(text) - 1:
        tail_start = nxt + 1
    return text[:head_end], text[tail_start:]


def truncate_output(text: str, limit: int, head_ratio: float) -> tuple[str, int]:
    if limit <= 0 or len(text) <= limit:
        return text, 0
    head = max(1, int(limit * head_ratio))
    tail = max(1, limit - head)
    if len(text) - head - tail <= 0:
        return text, 0
    head_text, tail_text = _split_at_lines(text, head, tail)
    omitted = len(text) - len(head_text) - len(tail_text)
    if omitted <= 0:
        return text, 0
    first = text.count("\n", 0, len(head_text)) + 1
    lines = text.count("\n", len(head_text), len(text) - len(tail_text))
    last = first + max(0, lines - 1)
    mark = (
        f"\n…[已截断 {omitted} 字 / {lines} 行（原第 {first}–{last} 行）"
        f"：重新读取时用 offset/limit 或更窄的过滤取中段]…\n"
    )
    return f"{head_text}{mark}{tail_text}", lines


def _output_text(output: Any) -> str:
    if isinstance(output, str):
        return output
    return json.dumps(output, ensure_ascii=False, default=str)


def _is_tool_result(block: Any) -> bool:
    return str(getattr(block, "type", "")) == "tool_result"


def _with_blocks(msg: Msg, blocks: list[Any]) -> Msg:
    return msg.model_copy(update={"content": blocks})


def _exempt_positions(messages: list[Msg], count: int) -> set[tuple[int, int]]:
    if count <= 0:
        return set()
    found: set[tuple[int, int]] = set()
    remaining = count
    for index in range(len(messages) - 1, -1, -1):
        content = messages[index].content
        if not isinstance(content, list):
            continue
        for pos in range(len(content) - 1, -1, -1):
            if not _is_tool_result(content[pos]):
                continue
            found.add((index, pos))
            remaining -= 1
            if remaining <= 0:
                return found
    return found


def _truncate_blocks(
    msg: Msg,
    index: int,
    policy: ShortTermPolicy,
    report: TrimReport,
    exempt: set[tuple[int, int]],
    *,
    limit: int,
    only_exempt: bool,
) -> Msg:
    if not isinstance(msg.content, list):
        return msg
    blocks: list[Any] = []
    touched = False
    for pos, block in enumerate(msg.content):
        if not _is_tool_result(block):
            blocks.append(block)
            continue
        if ((index, pos) in exempt) != only_exempt:
            blocks.append(block)
            continue
        raw = _output_text(getattr(block, "output", ""))
        shortened, lines = truncate_output(raw, limit, policy.tool_output_head_ratio)
        if shortened == raw:
            blocks.append(block)
            continue
        touched = True
        report.dropped_tool_results += 1
        report.truncated_lines += lines
        report.reclaimed_chars += len(raw) - len(shortened)
        blocks.append(block.model_copy(update={"output": shortened}))
    return _with_blocks(msg, blocks) if touched else msg


@dataclass(frozen=True, slots=True)
class _ReadSpan:
    target: str
    start: int
    end: int


def _as_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.lstrip().startswith("{"):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _call_inputs(messages: list[Msg]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for msg in messages:
        if not isinstance(msg.content, list):
            continue
        for block in msg.content:
            if str(getattr(block, "type", "")) != "tool_call":
                continue
            call_id = str(getattr(block, "id", "") or "")
            data = _as_dict(getattr(block, "input", None))
            if call_id and data:
                found[call_id] = data
    return found


def _span_of(block: Any, inputs: dict[str, dict[str, Any]]) -> _ReadSpan | None:
    data = inputs.get(str(getattr(block, "id", "") or ""))
    if not data:
        return None
    target = next((str(data[key]) for key in _READ_TARGET_KEYS if data.get(key)), "")
    if not target:
        return None
    start = int(data.get("offset") or 1)
    limit = int(data.get("limit") or _DEFAULT_READ_LINES)
    return _ReadSpan(target, start, start + max(0, limit) - 1)


def _supersede(
    seen: dict[str, list[tuple[int, int, Any]]],
    superseded: set[tuple[int, int]],
    span: Any,
    index: int,
    pos: int,
) -> None:
    for prev_index, prev_pos, prev in seen.get(span.target, []):
        if span.start <= prev.start and span.end >= prev.end:
            superseded.add((prev_index, prev_pos))
    seen.setdefault(span.target, []).append((index, pos, span))


def _superseded_reads(
    messages: list[Msg], inputs: dict[str, dict[str, Any]]
) -> set[tuple[int, int]]:
    superseded: set[tuple[int, int]] = set()
    seen: dict[str, list[tuple[int, int, Any]]] = {}
    for index, msg in enumerate(messages):
        if not isinstance(msg.content, list):
            continue
        for pos, block in enumerate(msg.content):
            if not _is_tool_result(block):
                continue
            span = _span_of(block, inputs)
            if span is None:
                continue
            _supersede(seen, superseded, span, index, pos)
    return superseded


def _last_by_hash(messages: list[Msg]) -> dict[tuple[str, int], int]:
    seen: dict[tuple[str, int], int] = {}
    for index, msg in enumerate(messages):
        for block in msg.content if isinstance(msg.content, list) else []:
            if not _is_tool_result(block):
                continue
            text = _output_text(getattr(block, "output", ""))
            if len(text) >= _MIN_TOOL_CHARS:
                seen[(str(getattr(block, "name", "")), hash(text))] = index
    return seen


def _should_drop(
    block: Any,
    index: int,
    pos: int,
    hashes: dict[tuple[str, int], int],
    superseded: set[tuple[int, int]],
    exempt: set[tuple[int, int]],
) -> bool:
    if (index, pos) in exempt:
        return False
    if (index, pos) in superseded:
        return True
    text = _output_text(getattr(block, "output", ""))
    if len(text) < _MIN_TOOL_CHARS:
        return False
    return hashes.get((str(getattr(block, "name", "")), hash(text))) != index


def _dedupe_reads(
    messages: list[Msg], report: TrimReport, exempt: set[tuple[int, int]]
) -> list[Msg]:
    hashes = _last_by_hash(messages)
    superseded = _superseded_reads(messages, _call_inputs(messages))
    out = list(messages)
    for index, msg in enumerate(messages):
        if not isinstance(msg.content, list):
            continue
        blocks: list[Any] = []
        touched = False
        for pos, block in enumerate(msg.content):
            if not _is_tool_result(block) or not _should_drop(
                block, index, pos, hashes, superseded, exempt
            ):
                blocks.append(block)
                continue
            report.deduped_reads += 1
            report.reclaimed_chars += max(
                0, len(_output_text(getattr(block, "output", ""))) - len(_OMITTED)
            )
            blocks.append(block.model_copy(update={"output": _OMITTED}))
            touched = True
        if touched:
            out[index] = _with_blocks(msg, blocks)
    return out


def _turn_starts(messages: list[Msg]) -> list[int]:
    return [index for index, msg in enumerate(messages) if is_user_turn(msg)]


def _drop_old_turns(messages: list[Msg], max_turns: int, report: TrimReport) -> list[Msg]:
    starts = _turn_starts(messages)
    if len(starts) <= max_turns:
        return messages
    keep_from = starts[len(starts) - max_turns]
    head = messages[: starts[0]]
    report.dropped_turns += len(starts) - max_turns
    return head + messages[keep_from:]


def _settle_stage(report: TrimReport) -> None:
    if report.stage == "s5":
        return
    if report.dropped_turns:
        report.stage = "s4"
    elif report.dropped_tool_results:
        report.stage = "s3"
    elif report.deduped_reads:
        report.stage = "s2"


def _open_report(messages: list[Msg], history_limit: int | None) -> TrimReport:
    report = TrimReport()
    report.limit = int(history_limit or 0)
    report.tokens_before = estimate_messages(messages)
    return report


def _close_report(report: TrimReport, trimmed: list[Msg], history_limit: int | None) -> None:
    report.tokens_after = estimate_messages(trimmed)
    report.over_budget = history_limit is not None and report.tokens_after > history_limit


def _truncate_all(
    messages: list[Msg],
    policy: ShortTermPolicy,
    report: TrimReport,
    exempt: set[tuple[int, int]],
    *,
    recent: bool,
) -> list[Msg]:
    limit = policy.recent_output_chars if recent else policy.tool_output_chars
    return [
        _truncate_blocks(
            msg,
            index,
            policy,
            report,
            exempt,
            limit=limit,
            only_exempt=recent,
        )
        for index, msg in enumerate(messages)
    ]


def _within_budget(report: TrimReport, policy: ShortTermPolicy, history_limit: int | None) -> bool:
    if not (policy.trim_on_budget and history_limit is not None):
        return False
    if report.tokens_before > history_limit:
        return False
    report.stage = "s0"
    report.tokens_after = report.tokens_before
    return True


def trim_messages(
    messages: list[Msg],
    policy: ShortTermPolicy,
    history_limit: int | None = None,
) -> tuple[list[Msg], TrimReport]:
    report = _open_report(messages, history_limit)
    if _within_budget(report, policy, history_limit):
        return list(messages), report
    trimmed = list(messages)
    exempt = _exempt_positions(trimmed, policy.recent_exempt_results)
    report.exempt_results = len(exempt)
    if policy.dedup_reads:
        trimmed = _dedupe_reads(trimmed, report, exempt)
    trimmed = _truncate_all(trimmed, policy, report, exempt, recent=False)
    trimmed = _drop_old_turns(trimmed, policy.max_turns, report)
    if history_limit is not None and estimate_messages(trimmed) > history_limit:
        fresh = _exempt_positions(trimmed, policy.recent_exempt_results)
        if fresh:
            trimmed = _truncate_all(trimmed, policy, report, fresh, recent=True)
            report.stage = "s5"
    _settle_stage(report)
    _close_report(report, trimmed, history_limit)
    return trimmed, report


def _size(messages: list[Msg]) -> int:
    return len(json.dumps([msg.model_dump(mode="json") for msg in messages], default=str))


def trim_context_for_snapshot(
    messages: list[Msg], policy: ShortTermPolicy, max_chars: int
) -> tuple[list[Msg], TrimReport]:
    report = TrimReport(stage="snapshot")
    trimmed = list(messages)
    while len(_turn_starts(trimmed)) > 1 and _size(trimmed) > max_chars:
        starts = _turn_starts(trimmed)
        dropped = trimmed[starts[0] : starts[1]]
        report.dropped_turns += 1
        report.reclaimed_chars += _size(dropped)
        trimmed = trimmed[: starts[0]] + trimmed[starts[1] :]
    return trimmed, report


__all__ = [
    "TrimReport",
    "trim_context_for_snapshot",
    "trim_messages",
    "truncate_output",
]

INJECTED_METADATA_KEY = "injected"
_LEGACY_INJECTED_NAMES = frozenset({"system", "user"})


def injected_note(text: str, *, kind: str) -> Msg:
    return UserMsg(name="system", content=text, metadata={INJECTED_METADATA_KEY: kind})


def attach_note(messages: list[Msg], text: str, *, kind: str) -> list[Msg]:
    note = injected_note(text, kind=kind)
    for index in range(len(messages) - 1, -1, -1):
        if is_user_turn(messages[index]):
            return [*messages[:index], note, *messages[index:]]
    return [*messages, note]


def is_injected(msg: Any) -> bool:
    metadata = getattr(msg, "metadata", None)
    if isinstance(metadata, dict) and metadata.get(INJECTED_METADATA_KEY):
        return True
    return getattr(msg, "name", "") in _LEGACY_INJECTED_NAMES


def is_user_turn(msg: Any) -> bool:
    return getattr(msg, "role", "") == "user" and not is_injected(msg)
