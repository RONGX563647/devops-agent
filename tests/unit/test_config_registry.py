"""配置注册表与体检：每个键都能回答「值 / 来源 / 存储 / 生效时机 / 谁能写」。"""

from __future__ import annotations

import pytest

from devops_agent.config import doctor
from devops_agent.config.registry import (
    BY_DOMAIN_KEYS,
    DOMAIN_META,
    REGISTRY,
    ConfigClass,
    specs_for_domain,
)


def test_every_domain_has_leaves() -> None:
    for meta in DOMAIN_META:
        assert specs_for_domain(meta.key), meta.key


def test_registry_covers_all_pydantic_fields() -> None:
    """pydantic 加了字段而没进注册表 → CI 必须红（声明完备）。"""
    from devops_agent.config import memory_policy, schema

    expected = {
        "health": len(schema.HealthPolicy().model_dump()),
        "input": len(schema.InputPolicy().model_dump()),
        "memory": len(memory_policy.MemoryPolicy().model_dump()),
        "gateway": len(schema.GatewayPolicy().model_dump()),
        "sandbox": len(schema.SandboxPolicy().model_dump()),
        "workspace": len(schema.WorkspacePolicy().model_dump()),
        "capability": len(schema.CapabilityPolicy().model_dump()),
    }
    for domain, count in expected.items():
        assert len(specs_for_domain(domain)) >= count, domain


def test_policy_domain_is_reviewed_not_writable() -> None:
    """安全域知识只能走 git 评审，不能在线改。"""
    meta = next(item for item in DOMAIN_META if item.key == "policy")
    assert meta.cls is ConfigClass.REVIEWED
    assert meta.writable is False


def test_runtime_domains_have_a_write_path() -> None:
    for meta in DOMAIN_META:
        if meta.cls is not ConfigClass.RUNTIME:
            continue
        assert meta.writable_via, meta.key


def test_env_backed_keys_have_an_env_name() -> None:
    """声明了 config_key 的键必须能查到对应的 env 变量名。"""
    for spec in REGISTRY.values():
        if not spec.env:
            continue
        assert spec.env.startswith("DEVOPS_AGENT_")


def test_doctor_lists_every_key() -> None:
    report = doctor.doctor()
    keys = {row["key"] for row in report["rows"]}
    assert keys == set(REGISTRY)
    assert report["by_class"]["runtime"] > 0


def test_doctor_never_leaks_secret_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_API_KEY", "sk-should-not-appear")
    rows = {row["key"]: row for row in doctor.doctor()["rows"]}
    secret_row = rows["secret.DEVOPS_AGENT_API_KEY"]
    assert secret_row["value"] == "******"
    assert secret_row["secret"] is True


def test_resolved_key_reports_source() -> None:
    payload = doctor.resolved_key("sandbox.mode")
    assert payload["key"] == "sandbox.mode"
    assert payload["source"] in ("default", "yaml", "db", "env")
    assert payload["class"] == "runtime"


def test_resolved_key_rejects_unknown() -> None:
    with pytest.raises(KeyError):
        doctor.resolved_key("nope.not.a.key")


def test_domain_keys_are_unique() -> None:
    """每个域在注册表里只出现一次（`BY_DOMAIN_KEYS` 还含 build/secret/bootstrap）。"""
    keys = [meta.key for meta in DOMAIN_META]
    assert len(keys) == len(set(keys))
    assert set(keys) <= set(BY_DOMAIN_KEYS)
