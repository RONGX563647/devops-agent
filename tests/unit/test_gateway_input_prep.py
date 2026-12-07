from __future__ import annotations

from typing import Any

import pytest

from devops_agent.conversation.application import input_prep


class _BrokenStore:
    def load(self, ids: list[str]) -> list[Any]:
        raise RuntimeError("attachment store down")


class _BrokenVault:
    def put(self, name: str, value: str, *, source: str) -> None:
        raise RuntimeError("vault locked")


def test_attachment_failure_degrades_to_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(input_prep, "AttachmentStore", _BrokenStore)
    assert input_prep.load_attachments(["a1"]) == []


def test_empty_attachment_list_never_touches_store(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom() -> Any:
        raise AssertionError("没有附件时不该访问存储")

    monkeypatch.setattr(input_prep, "AttachmentStore", _boom)
    assert input_prep.load_attachments([]) == []


def test_prepare_failure_keeps_original_input(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("pipeline exploded")

    monkeypatch.setattr(input_prep, "prepare", _boom)
    assert input_prep.prepare_input("原始输入", []) is None


def test_redact_failure_falls_back_to_raw_text(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(_text: str) -> str:
        raise RuntimeError("redact exploded")

    monkeypatch.setattr(input_prep, "_redact_preview", _boom)
    assert input_prep.redact_for_record("原文") == "原文"


def test_vault_failure_is_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(input_prep, "get_vault", _BrokenVault)
    assert input_prep.save_secret("api_key", "sk-x") is None
