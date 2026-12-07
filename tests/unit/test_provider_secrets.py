from __future__ import annotations

import os
from pathlib import Path

import pytest

from devops_agent.config import envfile
from devops_agent.model.catalog import keyref

SECRET = "wbk_test-0123456789abcdef0123456789abcdef"


@pytest.fixture
def env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / ".env"
    target.write_text("# 手写注释\nDEVOPS_AGENT_MODEL=qwen\n", encoding="utf-8")
    monkeypatch.setenv("DEVOPS_AGENT_ENV_FILE", str(target))
    return target


@pytest.mark.parametrize(
    ("text", "source", "expected"),
    [
        (SECRET, "secret", ("secret", SECRET)),
        (SECRET, "auto", ("secret", SECRET)),
        ("sk-abcdefgh1234", "auto", ("secret", "sk-abcdefgh1234")),
        ("DASHSCOPE_API_KEY", "env", ("env", "DASHSCOPE_API_KEY")),
        ("env:DASHSCOPE_API_KEY", "auto", ("env", "DASHSCOPE_API_KEY")),
        ("  none  ", "auto", ("none", "")),
        ("", "auto", ("none", "")),
    ],
)
def test_classify_table(text: str, source: str, expected: tuple[str, str]) -> None:
    key = keyref.classify(text, source=source)
    assert (key.source, key.value) == expected


def test_classify_rejects_a_pasted_key_in_env_mode() -> None:
    with pytest.raises(keyref.KeyInputError, match="直接填密钥"):
        keyref.classify(SECRET, source="env")


def test_classify_rejects_short_secret_and_whitespace() -> None:
    with pytest.raises(keyref.KeyInputError, match="太短"):
        keyref.classify("abc", source="secret")
    with pytest.raises(keyref.KeyInputError, match="空格"):
        keyref.classify("sk-abcdefgh 1234", source="secret")


def test_env_name_is_derived_from_id_and_stays_stable() -> None:
    assert keyref.env_name_for("workbuddy") == "DEVOPS_AGENT_KEY_WORKBUDDY"
    assert keyref.env_name_for("a-b.c_d") == "DEVOPS_AGENT_KEY_A_B_C_D"
    long_name = keyref.env_name_for("x" * 80)
    assert len(long_name) <= 64
    assert long_name.endswith("X")


def test_set_var_appends_and_preserves_handwritten_lines(env_file: Path) -> None:
    assert envfile.set_var("DEVOPS_AGENT_KEY_DEMO", SECRET) is False
    lines = env_file.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# 手写注释"
    assert lines[1] == "DEVOPS_AGENT_MODEL=qwen"
    assert lines[2] == f"DEVOPS_AGENT_KEY_DEMO={SECRET}"
    assert os.environ["DEVOPS_AGENT_KEY_DEMO"] == SECRET


def test_set_var_overwrites_in_place(env_file: Path) -> None:
    envfile.set_var("DEVOPS_AGENT_KEY_DEMO", "old-value-0001")
    assert envfile.set_var("DEVOPS_AGENT_KEY_DEMO", SECRET) is True
    text = env_file.read_text(encoding="utf-8")
    assert text.count("DEVOPS_AGENT_KEY_DEMO=") == 1
    assert SECRET in text
    assert "old-value-0001" not in text


def test_read_var_round_trips_values_needing_quotes(env_file: Path) -> None:
    tricky = 'a b#c"d'
    envfile.set_var("DEVOPS_AGENT_KEY_TRICKY", tricky)
    assert envfile.read_var("DEVOPS_AGENT_KEY_TRICKY") == tricky


def test_set_var_reports_unwritable_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    blocked = tmp_path / ".env"
    blocked.mkdir()
    monkeypatch.setenv("DEVOPS_AGENT_ENV_FILE", str(blocked))
    with pytest.raises(envfile.EnvWriteError, match="无法写入"):
        envfile.set_var("DEVOPS_AGENT_KEY_X", SECRET)


def test_to_ref_writes_env_and_returns_the_name(env_file: Path) -> None:
    ref, name = keyref.to_ref(keyref.classify(SECRET, source="secret"), provider_id="demo")
    assert ref == "env:DEVOPS_AGENT_KEY_DEMO"
    assert name == "DEVOPS_AGENT_KEY_DEMO"
    assert SECRET in env_file.read_text(encoding="utf-8")


def test_preview_does_not_write_but_can_resolve(env_file: Path) -> None:
    envfile.set_var("DEVOPS_AGENT_KEY_SAVED", SECRET)
    before = env_file.read_bytes()
    resolved = keyref.preview(
        keyref.classify("DEVOPS_AGENT_KEY_SAVED", source="env"), provider_id="p"
    )
    assert resolved == SECRET
    assert env_file.read_bytes() == before


def test_preview_of_unknown_env_keeps_the_reference(env_file: Path) -> None:
    assert (
        keyref.preview(keyref.classify("NOPE_KEY", source="env"), provider_id="p") == "env:NOPE_KEY"
    )
