"""上下文接口单测：轨迹「第 0 步」展示的是模型动手前手里真正有的东西。"""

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
    # 系统提示词里必须真写着工具约定，否则模型不知道自己有工具
    assert "DevOps 助手" in prompt
    assert "Bash" in prompt
    assert body["system_prompt_chars"] == len(prompt)

    names = {tool["name"] for tool in body["tools"]}
    # Grep 依赖外部 `rg`：机器上没有时它不会出现在注册清单里（这正是接口要如实反映的），
    # 所以这里只断言与外部依赖无关的工具。
    assert {"Bash", "Read", "Glob"} <= names
    assert all(tool["description"] for tool in body["tools"] if tool["name"] == "Bash")

    assert body["workdir"]


def test_context_tools_are_subset_of_declared_schema() -> None:
    """注册清单是声明清单的子集：缺依赖的工具被排除，但不会凭空多出未声明的工具。

    `/api/tools/schema` 回答「工具声明了哪些参数」（不裁剪），`/api/context`
    回答「模型手里实际有什么」——两处语义不同，但注册项必须都能在声明里找到。
    """
    context = client.get("/api/context").json()
    schema = client.get("/api/tools/schema").json()
    declared = [item["function"]["name"] for item in schema]
    registered = [tool["name"] for tool in context["tools"]]
    declared_set, registered_set = set(declared), set(registered)
    # 两边都按声明顺序比较（web_search 不在档位 schema 里，属允许的额外项）
    assert [name for name in registered if name in declared_set] == [
        name for name in declared if name in registered_set
    ]
    assert len(registered) == len(context["tool_inventory"]["registered"])


def test_context_reports_size_and_prefix() -> None:
    """工具 schema 是上下文的大头：只说「4 个工具」等于把它藏起来。"""
    body = client.get("/api/context").json()
    assert body["tools_chars"] == sum(tool["schema_chars"] for tool in body["tools"])
    assert body["tools_tokens"] == sum(tool["tokens"] for tool in body["tools"])
    assert body["tools_tokens"] > body["system_prompt_tokens"] * 5
    assert body["prefix_tokens"] == body["system_prompt_tokens"] + body["tools_tokens"]
    assert len(body["prefix_fingerprint"]) == 8
    # 每个工具都带完整 parameters，界面点开就能看，不用再猜
    assert all(tool["parameters"] for tool in body["tools"])


def test_fingerprint_survives_profile_switch() -> None:
    """同档位下前缀稳定；可写档之间前缀一致，只读档因为少两个写工具而不同。

    这条以前断言「所有档位指纹相同」——那是把「档位不动工具集」当成了不变量。
    代价是只读档也得挂着写工具，靠 mode 兜；现在只读档从工具集层面就没有写能力，
    换来的成本仅是「从只读档切出去」时前缀缓存失效一次（只读档本来也写不了东西，
    切出去就是能力变了，重新算一次前缀是合理的）。
    """
    first = client.get("/api/context?profile=readonly").json()
    second = client.get("/api/context?profile=readonly").json()
    workspace = client.get("/api/context?profile=workspace").json()
    execute = client.get("/api/context?profile=execute").json()

    assert first["prefix_fingerprint"] == second["prefix_fingerprint"]
    assert workspace["prefix_fingerprint"] == execute["prefix_fingerprint"]
    assert first["prefix_fingerprint"] != workspace["prefix_fingerprint"]
    # 档位说明本身仍然不同，只是放在消息末尾而不是前缀里
    assert first["policy_note"] != workspace["policy_note"]
    assert "只读" in first["policy_note"]


def test_fingerprint_tracks_workdir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """工作目录变了（换了部署/实验环境），前缀也就变了，指纹必须跟着变。"""
    from devops_agent.tooling.schema import WORKDIR_ENV

    before = client.get("/api/context").json()["prefix_fingerprint"]
    monkeypatch.setenv(WORKDIR_ENV, str(tmp_path))
    after = client.get("/api/context").json()["prefix_fingerprint"]
    assert before != after


def test_context_exposes_tool_inventory_note() -> None:
    """界面要能看到「模型被告知手里有几个工具」，且清单与 schema 同源。"""
    body = client.get("/api/context").json()
    inventory = body["tool_inventory"]
    assert len(inventory["registered"]) == len(body["tools"])
    assert body["tools_note"].startswith(
        f"本会话可用工具（共 {len(inventory['registered'])} 个）："
    )
    assert isinstance(inventory["unavailable"], dict)


def test_context_unknown_profile_falls_back_to_default() -> None:
    body = client.get("/api/context?profile=not-a-profile").json()
    assert body["profile"]  # 不报错，回落到默认档


def test_estimate_tokens_calibrated_on_real_context() -> None:
    """估算要和实测同量级：5–6 个工具时提示 + schema 约 2900–3700 token。

    工具数随机器上有没有 `rg` 变化（Grep 会被排除），上限按 6 个工具留余量。
    """
    body = client.get("/api/context").json()
    assert 2500 < body["prefix_tokens"] < 4500
    # qwen 族的中文系数是 0.72 字/token（线上真值反推）：5 个汉字向上取整为 7
    assert estimate_tokens("中文四个字") == 7
