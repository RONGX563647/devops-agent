from __future__ import annotations

from pathlib import Path

import pytest

from devops_agent import config as cfg
from devops_agent.model.catalog import registry
from devops_agent.model.catalog.schema import ProviderError
from devops_agent.model.settings import Source, resolve, sources_of, values_of


@pytest.fixture(autouse=True)
def _clear() -> None:
    registry.invalidate()
    cfg.clear_cache()
    yield
    registry.invalidate()
    cfg.clear_cache()


def _write_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    (tmp_path / "providers.yaml").write_text(body, encoding="utf-8")
    monkeypatch.setenv("DEVOPS_AGENT_CONFIG_DIR", str(tmp_path))
    registry.invalidate()
    cfg.clear_cache()


def test_anonymous_registry_is_equivalent_to_before(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEVOPS_AGENT_MODEL", raising=False)
    monkeypatch.delenv("DEVOPS_AGENT_BASE_URL", raising=False)
    reg = registry.load_registry()
    assert reg.anonymous is True
    assert reg.ids() == ["default"]
    assert reg.providers[0].kind == "openai_chat"

    resolved = resolve()
    values = values_of(resolved)
    sources = sources_of(resolved)

    assert values["context_size"] == 128_000
    assert sources["context_size"] == Source.YAML.value
    assert values["temperature"] is None
    assert sources["temperature"] == Source.YAML.value
    assert values["max_iters"] == 12
    assert sources["max_iters"] == Source.YAML.value

    assert values["model"] == ""
    assert sources["model"] == Source.FRAMEWORK.value

    assert values["provider"] == ""
    assert values["context_auto"] is False


def test_anonymous_kind_comes_from_env_not_hostname(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVOPS_AGENT_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    registry.invalidate()
    assert registry.load_registry().providers[0].kind == "openai_chat"

    monkeypatch.setenv("DEVOPS_AGENT_PROVIDER_KIND", "dashscope_chat")
    registry.invalidate()
    assert registry.load_registry().providers[0].kind == "dashscope_chat"


def test_anonymous_discovers_models_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(registry.DISCOVER_ENV, raising=False)
    registry.invalidate()
    assert registry.load_registry().providers[0].discover == "models"


def test_anonymous_discover_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry.DISCOVER_ENV, "OFF")
    registry.invalidate()
    assert registry.load_registry().providers[0].discover == "off"

    monkeypatch.setenv(registry.DISCOVER_ENV, "manual")
    registry.invalidate()
    assert registry.load_registry().providers[0].discover == "manual"

    monkeypatch.setenv(registry.DISCOVER_ENV, "sometimes")
    registry.invalidate()
    assert registry.load_registry().providers[0].discover == "models"


def test_empty_providers_list_is_anonymous(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_config(tmp_path, monkeypatch, "providers: []\n")
    assert registry.load_registry().anonymous is True


@pytest.mark.parametrize(
    "url",
    [
        "http://1.2.3.4/v1",
        "https://u:p@host/v1",
        "file:///x",
        "ftp://example.com/v1",
        "https://",
    ],
)
def test_check_url_rejects(url: str) -> None:
    with pytest.raises(ProviderError):
        registry.check_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000/v1",
        "http://localhost:11434",
        "http://[::1]:8000/v1",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "",
    ],
)
def test_check_url_accepts(url: str) -> None:
    registry.check_url(url)


def test_url_rejection_message_says_how_to_fix() -> None:
    with pytest.raises(ProviderError) as exc:
        registry.check_url("http://10.0.0.5/v1")
    assert "https" in exc.value.reason
    assert "127.0.0.1" in exc.value.reason


def _provider(body: str) -> str:
    return "providers:\n" + body


def test_duplicate_id_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_config(
        tmp_path,
        monkeypatch,
        _provider(
            "  - {id: a, kind: openai_chat, base_url: 'https://x/v1', api_key: none}\n"
            "  - {id: a, kind: openai_chat, base_url: 'https://y/v1', api_key: none}\n"
        ),
    )
    with pytest.raises(ProviderError) as exc:
        registry.load_registry()
    assert "重复" in exc.value.reason


def test_unknown_kind_lists_valid_values(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_config(
        tmp_path,
        monkeypatch,
        _provider("  - {id: a, kind: nope_chat, base_url: 'https://x/v1', api_key: none}\n"),
    )
    with pytest.raises(ProviderError) as exc:
        registry.load_registry()
    assert "openai_chat" in exc.value.reason


def test_bad_id_pattern_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_config(
        tmp_path,
        monkeypatch,
        _provider(
            "  - {id: 'Bad Id', kind: openai_chat, base_url: 'https://x/v1', api_key: none}\n"
        ),
    )
    with pytest.raises(ProviderError):
        registry.load_registry()


def test_default_must_exist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_config(
        tmp_path,
        monkeypatch,
        _provider("  - {id: a, kind: openai_chat, base_url: 'https://x/v1', api_key: none}\n")
        + "default: ghost\n",
    )
    with pytest.raises(ProviderError) as exc:
        registry.load_registry()
    assert "ghost" in exc.value.reason
    assert "a" in exc.value.reason


def test_bad_discover_mode_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_config(
        tmp_path,
        monkeypatch,
        _provider(
            "  - {id: a, kind: openai_chat, base_url: 'https://x/v1', api_key: none,"
            " discover: sometimes}\n"
        ),
    )
    with pytest.raises(ProviderError):
        registry.load_registry()


def test_discover_off_survives_yaml_boolean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_config(
        tmp_path,
        monkeypatch,
        _provider(
            "  - {id: a, kind: openai_chat, base_url: 'https://x/v1', api_key: none,"
            " discover: off}\n"
            "  - {id: b, kind: openai_chat, base_url: 'https://y/v1', api_key: none,"
            " discover: on}\n"
        ),
    )
    loaded = registry.load_registry()
    assert loaded.get("a").discover == "off"

    assert loaded.get("b").discover == "models"


def test_key_forms(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOME_KEY", "sk-abcdefghijklmnopqrstuvwxyz012345")
    from devops_agent.model.catalog.schema import ProviderSpec

    env_spec = ProviderSpec(
        id="a", kind="openai_chat", base_url="https://x/v1", api_key="env:SOME_KEY"
    )
    assert env_spec.resolved_key == "sk-abcdefghijklmnopqrstuvwxyz012345"
    assert env_spec.configured is True

    missing = ProviderSpec(id="b", kind="openai_chat", base_url="https://x/v1", api_key="env:NOPE")
    assert missing.resolved_key is None
    assert missing.has_key is False
    assert missing.configured is False

    no_auth = ProviderSpec(
        id="c", kind="ollama_chat", base_url="http://127.0.0.1:11434", api_key="none"
    )
    assert no_auth.resolved_key == ""
    assert no_auth.has_key is True
    assert no_auth.configured is True


def test_key_fingerprint_tracks_key_not_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    from devops_agent.model.catalog.schema import ProviderSpec

    monkeypatch.setenv("KEY_ONE", "sk-" + "a" * 32)
    monkeypatch.setenv("KEY_TWO", "sk-" + "b" * 32)
    one = ProviderSpec(id="x", kind="openai_chat", base_url="https://h/v1", api_key="env:KEY_ONE")
    two = ProviderSpec(id="x", kind="openai_chat", base_url="https://h/v1", api_key="env:KEY_TWO")
    other_id = ProviderSpec(
        id="y", kind="openai_chat", base_url="https://h/v1", api_key="env:KEY_ONE"
    )
    assert one.key_fingerprint != two.key_fingerprint
    assert one.key_fingerprint == other_id.key_fingerprint
    assert len(one.key_fingerprint) == 8


def test_host_hides_path_and_query() -> None:
    from devops_agent.model.catalog.schema import ProviderSpec

    spec = ProviderSpec(
        id="x",
        kind="openai_chat",
        base_url="https://gw.example.com:8443/v1?token=secret",
        api_key="none",
    )
    assert spec.host == "gw.example.com"


def test_missing_key_is_reported_not_fatal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HAS_KEY", raising=False)
    monkeypatch.setenv("REAL_KEY", "sk-" + "c" * 32)
    _write_config(
        tmp_path,
        monkeypatch,
        _provider(
            "  - {id: broken, kind: openai_chat, base_url: 'https://x/v1', api_key: env:HAS_KEY}\n"
            "  - {id: good, kind: openai_chat, base_url: 'https://y/v1', api_key: env:REAL_KEY}\n"
        ),
    )
    reg = registry.load_registry()
    assert reg.missing_key() == ["broken"]
    assert reg.has_any_key() is True
    assert reg.get("good").configured is True
