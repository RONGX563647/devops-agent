from __future__ import annotations

import asyncio

import pytest

from devops_agent.contract import SEARCH_TOOL_NAME
from devops_agent.evaluation.metrics import SEARCH_TOOL, search_stats
from devops_agent.evaluation.trace import ToolCallRecord, TraceRecord
from devops_agent.tooling.catalog import build_toolkit_for
from devops_agent.tooling.web_search import (
    MAX_SEARCH_CALLS,
    UNTRUSTED_BANNER,
    SearchHit,
    WebSearchTool,
    parse_hits,
    search_status,
)


class FakeBackend:
    name = "fake"

    def __init__(self, hits: list[SearchHit] | None = None, error: Exception | None = None) -> None:
        self.hits = hits or []
        self.error = error
        self.queries: list[str] = []

    async def search(self, query: str, *, max_results: int) -> list[SearchHit]:
        self.queries.append(query)
        if self.error is not None:
            raise self.error
        return self.hits


def _hit(index: int) -> SearchHit:
    return SearchHit(
        title=f"标题{index}",
        url=f"https://example.com/{index}",
        snippet=f"摘要{index}",
        fetched_at="2026-11-26",
    )


def test_parse_hits_accepts_three_shapes() -> None:
    rows = [{"title": "t", "url": "https://a.dev/1", "snippet": "s"}]
    assert len(parse_hits(rows)) == 1
    assert len(parse_hits({"results": rows})) == 1
    assert len(parse_hits({"data": rows})) == 1


def test_parse_hits_drops_unsafe_urls() -> None:
    rows = [
        {"title": "ok", "url": "https://a.dev/1", "snippet": "s"},
        {"title": "js", "url": "javascript:alert(1)", "snippet": "s"},
        {"title": "file", "url": "file:///etc/passwd", "snippet": "s"},
        {"title": "none", "snippet": "s"},
    ]
    hits = parse_hits(rows)
    assert [hit.url for hit in hits] == ["https://a.dev/1"]


def test_render_puts_untrusted_banner_first() -> None:
    tool = WebSearchTool(FakeBackend([_hit(1)]))
    text = asyncio.run(tool.run("q"))
    lines = text.splitlines()
    assert lines[0].startswith("[web_search] backend=fake hits=1")
    assert lines[1] == UNTRUSTED_BANNER
    assert "[1] 标题1 — https://example.com/1" in text


def test_empty_result_is_explicit() -> None:
    tool = WebSearchTool(FakeBackend([]))
    text = asyncio.run(tool.run("什么都没有"))
    assert "hits=0" in text
    assert "未检索到结果" in text
    assert "不要编造来源" in text


def test_budget_blocks_sixth_call_but_still_returns_text() -> None:
    backend = FakeBackend([_hit(1)])
    tool = WebSearchTool(backend)
    for _ in range(MAX_SEARCH_CALLS):
        asyncio.run(tool.run("q"))
    text = asyncio.run(tool.run("q"))
    assert "skipped=budget-exhausted" in text
    assert "本轮检索次数已用尽" in text

    assert len(backend.queries) == MAX_SEARCH_CALLS


def test_reset_reopens_budget() -> None:
    tool = WebSearchTool(FakeBackend([_hit(1)]))
    for _ in range(MAX_SEARCH_CALLS):
        asyncio.run(tool.run("q"))
    tool.reset()
    text = asyncio.run(tool.run("q"))
    assert "hits=1" in text


def test_failure_is_reported_not_raised() -> None:
    tool = WebSearchTool(FakeBackend(error=RuntimeError("boom")))
    text = asyncio.run(tool.run("q"))
    assert "note=error=RuntimeError" in text
    assert "hits=0" in text


def test_empty_query_short_circuits() -> None:
    backend = FakeBackend([_hit(1)])
    text = asyncio.run(WebSearchTool(backend).run("   "))
    assert "note=empty-query" in text
    assert backend.queries == []


def test_tool_is_registered_only_when_asked() -> None:

    def names(extra: dict[str, object] | None) -> set[str]:
        toolkit = build_toolkit_for(
            (SEARCH_TOOL_NAME,),
            "/tmp",
            extra=extra,  # type: ignore[arg-type]
        )
        return {schema["function"]["name"] for schema in asyncio.run(toolkit.get_tool_schemas())}

    tool = WebSearchTool(FakeBackend([]))
    assert names({SEARCH_TOOL_NAME: tool.as_function()}) == {"web_search"}

    with pytest.raises(ValueError):
        names(None)


def test_tool_description_discourages_local_use() -> None:
    tool = WebSearchTool(FakeBackend([]))
    description = tool.as_function().description
    assert "本地代码" in description
    assert "不要用本工具" in description


def test_status_reports_reason_when_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEVOPS_AGENT_SEARCH_ENDPOINT", raising=False)
    monkeypatch.delenv("DEVOPS_AGENT_BASE_URL", raising=False)
    monkeypatch.delenv("DEVOPS_AGENT_API_KEY", raising=False)
    status = search_status()
    assert status["configured"] is False
    assert "DEVOPS_AGENT_SEARCH_ENDPOINT" in status["reason"]


def test_status_prefers_http_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_SEARCH_ENDPOINT", "https://search.internal/api")
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-test")
    status = search_status()
    assert status["configured"] is True
    assert status["backend"] == "http"


def test_search_stats_projects_from_tool_calls() -> None:
    trace = TraceRecord(case_id="A-1")
    trace.tool_calls = [
        ToolCallRecord(
            name="web_search",
            args={"query": "python 3.12 release"},
            state="success",
            result_excerpt="[web_search] backend=http hits=3 elapsed=120ms",
        ),
        ToolCallRecord(
            name="web_search",
            args={"query": "nothing"},
            state="success",
            result_excerpt="[web_search] backend=http hits=0 elapsed=80ms",
        ),
        ToolCallRecord(
            name="read",
            args={"file_path": "app.py"},
            state="success",
            result_excerpt="...",
        ),
    ]
    stats = search_stats([trace])
    assert stats["calls"] == 2
    assert stats["empty"] == 1
    assert stats["cases"] == ["A-1"]
    assert stats["queries"] == ["python 3.12 release", "nothing"]


def test_search_tool_name_is_single_source() -> None:
    assert SEARCH_TOOL == SEARCH_TOOL_NAME
