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


def test_registry_key_space_matches_store() -> None:
    """注册表的叶子集合必须等于存储层接受的键集合。

    回归：dict 字段曾被整体当成一个叶子，注册表说 `model.max_iters`，
    存储层却只认 `max_iters.default` ——「哪个键能改」有两份答案，
    配置总览会列出一个写不进去的键。
    """
    from devops_agent.config.store.registry import defaults_of, spec_of
    from devops_agent.config.store.structure import flatten

    for meta in DOMAIN_META:
        if meta.model_cls is None:
            continue
        spec = spec_of(meta.key)
        store_keys = set(flatten(defaults_of(spec)))
        registry_keys = {item.key[len(meta.key) + 1 :] for item in specs_for_domain(meta.key)}
        assert store_keys == registry_keys, meta.key


def test_dict_fields_expand_into_dotted_keys() -> None:
    """dict 字段按 flatten 规则展开；空 dict（动态映射）不产生叶子。"""
    keys = {item.key for item in specs_for_domain("model")}
    assert "model.max_iters.default" in keys
    assert "model.max_iters" not in keys
    # 动态映射（值为 dict 且默认为空）无法枚举，不该出现在叶子里
    assert not any(key.startswith("model.env.") for key in keys)


def test_domain_keys_are_unique() -> None:
    """每个域在注册表里只出现一次（`BY_DOMAIN_KEYS` 还含 build/secret/bootstrap）。"""
    keys = [meta.key for meta in DOMAIN_META]
    assert len(keys) == len(set(keys))
    assert set(keys) <= set(BY_DOMAIN_KEYS)
