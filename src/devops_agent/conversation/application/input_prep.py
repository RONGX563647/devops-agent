from __future__ import annotations

from devops_agent.input import Attachment, AttachmentStore, PreparedInput, prepare
from devops_agent.input import redact_preview as _redact_preview
from devops_agent.security import get_vault


def load_attachments(ids: list[str]) -> list[Attachment]:
    if not ids:
        return []
    try:
        return AttachmentStore().load(ids)
    except Exception:  # noqa: BLE001 - 附件是增强项，不是前置条件
        return []


def save_secret(name: str, value: str) -> None:
    try:
        get_vault().put(name, value, source="input")
    except Exception:  # noqa: BLE001 - 存不下也不能让对话失败
        return


def redact_for_record(user_input: str) -> str:
    try:
        return _redact_preview(user_input)
    except Exception:  # noqa: BLE001 - 脱敏失败退回原文，与管线降级语义一致
        return user_input


def prepare_input(user_input: str, attachments: list[Attachment]) -> PreparedInput | None:
    try:
        return prepare(user_input, attachments=attachments, on_secret=save_secret)
    except Exception:  # noqa: BLE001 - 解析失败退回原始输入
        return None
