"""链接导入：分类、SSRF 拦截、MCP 配置解析与一键安装（SPEC-0025）。"""

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from collections.abc import Mapping
from pathlib import Path

import pytest

from devops_agent.app.container import ApplicationContainer
from devops_agent.capability import CapabilityError, CapabilityService
from devops_agent.capability import links as link_io
from devops_agent.config import CapabilityPolicy
from devops_agent.ports import DiscoveredTool, MaterializeResult, McpServerSpec, ProbeResult

_SKILL = """---
name: code-review
description: 代码评审清单
---
# 代码评审
"""


class _Runner:
    async def probe_mcp(self, spec: McpServerSpec) -> ProbeResult:
        return ProbeResult(
            True,
            tools=(DiscoveredTool("search", "搜索", {"type": "object"}, read_only=True),),
        )

    async def call_mcp(
        self, spec: McpServerSpec, tool_name: str, arguments: Mapping[str, object]
    ) -> str:
        return "ok"

    async def materialize_skill(self, skill: object) -> MaterializeResult:
        return MaterializeResult(True)


def _zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _service(tmp_path: Path, **policy: object) -> CapabilityService:
    defaults: dict[str, object] = {"seed_builtins": False, "allow_link_import": True}
    defaults.update(policy)
    return CapabilityService(
        CapabilityPolicy(**defaults),
        _Runner(),
        db_path=tmp_path / "obs.db",
    )


def test_classify_link_prefix_and_extension() -> None:
    """前缀优先；没有前缀时按 .zip / .json 提示类型。"""
    assert link_io.classify_link("skill+https://example.com/a.zip").kind == "skill"
    assert link_io.classify_link("https://example.com/a.json").kind == "mcp"
    assert link_io.classify_link("https://example.com/a.bin").kind == ""


def test_link_rejects_plain_http_and_private_hosts() -> None:
    """只允许 HTTPS，且不能指向本机/内网。"""
    for link in (
        "http://example.com/a.zip",
        "https://127.0.0.1/a.zip",
        "https://localhost/a.zip",
    ):
        with pytest.raises(CapabilityError) as excinfo:
            link_io.classify_link(link)
        assert excinfo.value.code in {"capability_link_invalid", "capability_link_blocked"}


def test_parse_mcp_config_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    """stdio / http / sse 都归一成 McpBody；坏项只标记该条。"""
    monkeypatch.setattr(link_io, "validate_public_https", lambda url: url)
    payload = {
        "mcpServers": {
            "github-server": {"command": "npx", "args": ["-y", "server"]},
            "sentry": {"type": "http", "url": "https://mcp.example.com"},
            "broken": {"type": "http"},
        }
    }
    entries = link_io.parse_mcp_config(json.dumps(payload))
    by_name = {entry.name: entry for entry in entries}
    assert by_name["github-server"].payload is not None
    assert by_name["github-server"].payload["transport"] == "stdio"
    assert by_name["sentry"].payload["transport"] == "http"
    assert by_name["broken"].error


def test_install_skill_link_enables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """技能 zip 一键安装后默认全局开启，并进入技能列表。"""

    monkeypatch.setattr(link_io, "validate_public_https", lambda url: url)
    monkeypatch.setattr(
        link_io,
        "download_bytes",
        lambda url, max_bytes, timeout: _zip({"SKILL.md": _SKILL}),
    )
    service = _service(tmp_path)
    result = asyncio.run(service.install_link("skill+https://example.com/code-review.zip"))
    assert result["kind"] == "skill"
    assert result["active"] is True
    assert result["error"] == ""

    items = service.list_capabilities(kind="skill")["items"]
    assert [item["name"] for item in items] == ["code-review"]
    assert items[0]["enabled"] is True


def test_install_mcp_link_enables_remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """MCP 配置里的 http server 安装后探测成功并开启。"""

    monkeypatch.setattr(link_io, "validate_public_https", lambda url: url)
    body = json.dumps(
        {"mcpServers": {"sentry": {"type": "http", "url": "https://mcp.example.com/sse"}}}
    ).encode()
    monkeypatch.setattr(link_io, "download_bytes", lambda url, max_bytes, timeout: body)
    service = _service(tmp_path)
    result = asyncio.run(service.install_link("mcp+https://example.com/mcp.json"))
    assert result["items"][0]["active"] is True
    assert result["items"][0]["error"] == ""
    assert [server.name for server in service.effective().mcp_servers] == ["sentry"]


def test_install_mcp_stdio_blocked_is_per_item_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """宿主 stdio 未开启时该项失败，但接口本身不整体失败。"""

    monkeypatch.setattr(link_io, "validate_public_https", lambda url: url)
    body = json.dumps({"mcpServers": {"local": {"command": "npx"}}}).encode()
    monkeypatch.setattr(link_io, "download_bytes", lambda url, max_bytes, timeout: body)
    service = _service(tmp_path)
    result = asyncio.run(service.install_link("mcp+https://example.com/mcp.json"))
    assert result["items"][0]["error_code"] == "capability_transport_unsupported"


def test_http_link_import_rejects_plain_http(tmp_path: Path) -> None:
    """HTTP 面把链接错误翻成结构化 detail。"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from devops_agent.capability.adapters.http import router

    service = _service(tmp_path)
    app = FastAPI()
    ApplicationContainer.install(app, capability_service_factory=lambda: service)
    app.include_router(router)
    response = TestClient(app).post(
        "/api/capabilities/links/import",
        json={"link": "http://example.com/a.zip"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "capability_link_invalid"


def test_link_import_switch_off(tmp_path: Path) -> None:
    """部署关闭链接导入后，接口直接拒绝。"""

    service = _service(tmp_path, allow_link_import=False)
    with pytest.raises(CapabilityError) as excinfo:
        asyncio.run(service.install_link("skill+https://example.com/a.zip"))
    assert excinfo.value.code == "capability_link_invalid"
