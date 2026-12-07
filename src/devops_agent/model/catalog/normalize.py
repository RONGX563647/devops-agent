from __future__ import annotations

from typing import Any

from devops_agent.model.catalog.schema import DiscoveryItem

WINDOW_KEYS: tuple[str, ...] = (
    "max_model_len",
    "context_length",
    "context_window",
    "max_context_length",
    "inputTokenLimit",
)


OUTPUT_KEYS: tuple[str, ...] = ("max_output_tokens", "outputTokenLimit", "max_completion_tokens")


_MODALITIES = {
    "text": "text/plain",
    "image": "image/*",
    "file": "application/pdf",
    "audio": "audio/*",
    "video": "video/*",
}


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float):
        return int(value) if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        parsed = int(value.strip())
        return parsed if parsed > 0 else None
    return None


def _first_int(raw: dict[str, Any], keys: tuple[str, ...]) -> int | None:
    for key in keys:
        got = _int(raw.get(key))
        if got is not None:
            return got
    return None


def _window(raw: dict[str, Any]) -> int | None:
    got = _first_int(raw, WINDOW_KEYS)
    if got is not None:
        return got
    top = raw.get("top_provider")
    if isinstance(top, dict):
        return _int(top.get("context_length"))
    return None


def _modalities(raw: dict[str, Any]) -> tuple[str, ...] | None:
    architecture = raw.get("architecture")
    if not isinstance(architecture, dict):
        return None
    declared = architecture.get("input_modalities")
    if not isinstance(declared, list):
        return None
    mapped = tuple(dict.fromkeys(_MODALITIES.get(str(item), f"{item}/*") for item in declared))
    return mapped or None


def _created(raw: dict[str, Any]) -> str:
    for key in ("created_at", "created", "modified_at"):
        value = raw.get(key)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
    return ""


def _item(raw: dict[str, Any], model_id: str, origin: str) -> DiscoveryItem:
    label = str(raw.get("display_name") or raw.get("displayName") or raw.get("name") or model_id)
    modalities = _modalities(raw)
    return DiscoveryItem(
        id=model_id,
        label=label,
        created_at=_created(raw),
        context_size=_window(raw),
        output_size=_first_int(raw, OUTPUT_KEYS),
        input_types=modalities or (),
        output_types=("text/plain",),
        status="implicitly_active",
        origin=origin,
    )


def _openai_like(payload: dict[str, Any], origin: str) -> list[DiscoveryItem] | None:
    data = payload.get("data")
    if not isinstance(data, list):
        return None
    items: list[DiscoveryItem] = []
    for raw in data:
        if not isinstance(raw, dict):
            continue
        model_id = raw.get("id") or raw.get("name")
        if model_id:
            items.append(_item(raw, str(model_id), origin))
    return items


def _gemini(payload: dict[str, Any]) -> list[DiscoveryItem] | None:
    models = payload.get("models")
    if not isinstance(models, list):
        return None
    items: list[DiscoveryItem] = []
    for raw in models:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "")
        if not name:
            continue
        methods = raw.get("supportedGenerationMethods")

        if isinstance(methods, list) and methods and "generateContent" not in methods:
            continue

        items.append(_item(raw, name.split("/", 1)[-1], "gemini"))
    return items


def _ollama(payload: dict[str, Any]) -> list[DiscoveryItem] | None:
    models = payload.get("models")
    if not isinstance(models, list):
        return None
    items: list[DiscoveryItem] = []
    for raw in models:
        if not isinstance(raw, dict):
            continue
        name = raw.get("name") or raw.get("model")
        if name:
            items.append(_item(raw, str(name), "ollama"))
    return items


def normalize(payload: Any, family: str) -> list[DiscoveryItem] | None:
    if not isinstance(payload, dict):
        return None
    if family == "gemini":
        return _gemini(payload)
    if family == "ollama":
        return _ollama(payload)
    return _openai_like(payload, family)
