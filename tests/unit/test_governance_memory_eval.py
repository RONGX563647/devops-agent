from unittest.mock import MagicMock

from devops_agent.memory import ledger
from devops_agent.memory.ledger import build_mem0_middleware
from devops_agent.records import EvalDimension


def test_build_mem0_middleware(monkeypatch: object) -> None:
    captured: dict[str, object] = {}

    class FakeMem0:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(ledger, "Mem0Middleware", FakeMem0)  # type: ignore[attr-defined]
    fake_client = MagicMock()
    instance = build_mem0_middleware("user-1", client=fake_client, top_k=7)
    assert type(instance).__name__ == "FakeMem0"
    assert captured["user_id"] == "user-1"
    assert captured["top_k"] == 7
    assert captured["client"] is fake_client


def test_eval_dimension_values() -> None:
    assert EvalDimension.CORRECTNESS == "correctness"
    assert EvalDimension.PERFORMANCE == "performance"
    assert EvalDimension.SAFETY == "safety"
    assert set(EvalDimension) == {
        EvalDimension.CORRECTNESS,
        EvalDimension.PERFORMANCE,
        EvalDimension.SAFETY,
    }
