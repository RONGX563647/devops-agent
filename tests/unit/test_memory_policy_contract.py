from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

import devops_agent.config.store as cs
from devops_agent import config as cfg
from devops_agent.config.memory_policy import EpisodicPolicy, LongTermPolicy, MemoryPolicy
from devops_agent.memory.runtime import MemoryRuntime
from devops_agent.memory.sink import MemorySink

ROOT = Path(__file__).resolve().parents[2]


def _leaves(model: type[BaseModel], prefix: str = "") -> list[str]:
    out: list[str] = []
    for name, field in model.model_fields.items():
        annotation = field.annotation
        path = f"{prefix}{name}"
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            out.extend(_leaves(annotation, f"{path}."))
        else:
            out.append(path)
    return out


def test_memory_defaults_load_without_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(cfg.CONFIG_DIR_ENV, str(tmp_path))
    monkeypatch.setenv(cs.MODE_ENV, "file")
    cfg.clear_cache()
    cs.invalidate()
    try:
        assert cfg.load_memory() == MemoryPolicy()
    finally:
        cs.invalidate()


def test_trigger_turns_is_gone() -> None:
    assert "trigger_turns" not in EpisodicPolicy.model_fields


def test_write_on_rejects_session_end() -> None:
    with pytest.raises(ValidationError):
        LongTermPolicy(write_on="session_end")  # type: ignore[arg-type]
    assert LongTermPolicy().write_on == "turn"


def test_every_policy_field_has_a_consumer() -> None:
    keys = _leaves(MemoryPolicy)
    assert keys
    body = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "src").rglob("*.py")
        if path.name != "memory_policy.py"
    )
    missing = sorted(key for key in keys if key.split(".")[-1] not in body)
    assert missing == [], f"以下配置字段没有任何消费点：{missing}"


def test_status_separates_requested_and_effective() -> None:
    policy = MemoryPolicy(long_term=LongTermPolicy(backend="mem0"))
    status = MemoryRuntime("s1", policy, MemorySink(), None).status()
    assert status["requested"] == "mem0"
    assert status["effective"] == "local"

    assert status["backend"] == "local"
    assert "未接入" in status["reason"]


def test_auto_resolves_to_local_without_noise() -> None:
    status = MemoryRuntime("s1", MemoryPolicy(), MemorySink(), None).status()
    assert status["requested"] == "auto"
    assert status["effective"] == "local"
    assert status["reason"] == ""
