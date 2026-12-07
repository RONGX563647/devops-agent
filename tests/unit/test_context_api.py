from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from devops_agent.app import app
from devops_agent.memory.tokens import estimate_tokens

client = TestClient(app)


def test_context_returns_system_prompt_tools_and_workdir() -> None:
    resp = client.get("/api/context")
    assert resp.status_code == 200
    body = resp.json()

    prompt = body["system_prompt"]

    assert "DevOps 助手" in prompt
    assert "Bash" in prompt
    assert body["system_prompt_chars"] == len(prompt)

    names = {tool["name"] for tool in body["tools"]}

    assert {"Bash", "Read", "Glob"} <= names
    assert all(tool["description"] for tool in body["tools"] if tool["name"] == "Bash")

    assert body["workdir"]


def test_context_tools_are_subset_of_declared_schema() -> None:
    context = client.get("/api/context").json()
    schema = client.get("/api/tools/schema").json()
    declared = [item["function"]["name"] for item in schema]
    registered = [tool["name"] for tool in context["tools"]]
    declared_set, registered_set = set(declared), set(registered)

    assert [name for name in registered if name in declared_set] == [
        name for name in declared if name in registered_set
    ]
    assert len(registered) == len(context["tool_inventory"]["registered"])


def test_context_reports_size_and_prefix() -> None:
    body = client.get("/api/context").json()
    assert body["tools_chars"] == sum(tool["schema_chars"] for tool in body["tools"])
    assert body["tools_tokens"] == sum(tool["tokens"] for tool in body["tools"])
    assert body["tools_tokens"] > body["system_prompt_tokens"] * 5
    assert body["prefix_tokens"] == body["system_prompt_tokens"] + body["tools_tokens"]
    assert len(body["prefix_fingerprint"]) == 8

    assert all(tool["parameters"] for tool in body["tools"])


def test_fingerprint_survives_profile_switch() -> None:
    first = client.get("/api/context?profile=readonly").json()
    second = client.get("/api/context?profile=readonly").json()
    workspace = client.get("/api/context?profile=workspace").json()
    execute = client.get("/api/context?profile=execute").json()

    assert first["prefix_fingerprint"] == second["prefix_fingerprint"]
    assert workspace["prefix_fingerprint"] == execute["prefix_fingerprint"]
    assert first["prefix_fingerprint"] != workspace["prefix_fingerprint"]

    assert first["policy_note"] != workspace["policy_note"]
    assert "只读" in first["policy_note"]


def test_fingerprint_tracks_workdir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from devops_agent.tooling.schema import WORKDIR_ENV

    before = client.get("/api/context").json()["prefix_fingerprint"]
    monkeypatch.setenv(WORKDIR_ENV, str(tmp_path))
    after = client.get("/api/context").json()["prefix_fingerprint"]
    assert before != after


def test_context_exposes_tool_inventory_note() -> None:
    body = client.get("/api/context").json()
    inventory = body["tool_inventory"]
    assert len(inventory["registered"]) == len(body["tools"])
    assert body["tools_note"].startswith(
        f"本会话可用工具（共 {len(inventory['registered'])} 个）："
    )
    assert isinstance(inventory["unavailable"], dict)


def test_context_unknown_profile_falls_back_to_default() -> None:
    body = client.get("/api/context?profile=not-a-profile").json()
    assert body["profile"]


def test_estimate_tokens_calibrated_on_real_context() -> None:
    body = client.get("/api/context").json()
    assert 2500 < body["prefix_tokens"] < 4500

    assert estimate_tokens("中文四个字") == 7
