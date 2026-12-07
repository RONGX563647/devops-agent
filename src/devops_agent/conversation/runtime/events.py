from __future__ import annotations

from typing import Any

from devops_agent.contract import (
    EVENT_BASE_FIELDS as _BASE_FIELDS,
)
from devops_agent.contract import (
    EVENT_MEMORY_FIELDS as _MEMORY_FIELDS,
)
from devops_agent.contract import (
    EVENT_SCALAR_FIELDS as _SCALAR_FIELDS,
)
from devops_agent.contract import (
    SPAN_EVENT_TYPES as SPAN_EVENT_TYPES,
)
from devops_agent.permission import pending_call


def _enum_value(value: Any) -> Any:
    return getattr(value, "value", value)


def _error_type(error: Any) -> str:
    if isinstance(error, dict):
        return str(error.get("type", "") or error)
    return str(_enum_value(getattr(error, "type", None)) or error)


def _from_pydantic(event: Any) -> dict[str, Any] | None:
    dumper = getattr(event, "model_dump", None)
    if not callable(dumper):
        return None
    try:
        raw = dumper(mode="json")
    except (TypeError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def _from_duck_typed(event: object) -> dict[str, Any]:
    data: dict[str, Any] = {"type": str(_enum_value(getattr(event, "type", "UNKNOWN")))}
    for key in _SCALAR_FIELDS:
        value = getattr(event, key, None)
        if value is not None:
            data[key] = _enum_value(value)
    for key in _MEMORY_FIELDS:
        value = getattr(event, key, None)
        if value is not None:
            data[key] = value
    for key in _BASE_FIELDS:
        if key != "type":
            data[key] = getattr(event, key, "") or ""
    error = getattr(event, "error", None)
    if error is not None:
        data["error"] = _error_type(error)
    calls = _duck_tool_calls(event)
    if calls:
        data["tool_calls"] = calls
    return data


def _duck_tool_calls(event: object) -> list[dict[str, Any]]:
    calls = getattr(event, "tool_calls", None)
    if not isinstance(calls, list):
        return []
    out: list[dict[str, Any]] = []
    for call in calls:
        dumper = getattr(call, "model_dump", None)
        if callable(dumper):
            out.append(dumper(mode="json"))
        elif isinstance(call, dict):
            out.append(call)
    return out


def _tool_call_names(raw: dict[str, Any]) -> str:
    calls = raw.get("tool_calls")
    if not isinstance(calls, list):
        return ""
    names = [
        str(call.get("name", "")).strip()
        for call in calls
        if isinstance(call, dict) and call.get("name")
    ]
    return ", ".join(names)


def _confirm_calls(raw: dict[str, Any]) -> list[dict[str, Any]]:
    calls = raw.get("tool_calls")
    if not isinstance(calls, list):
        return []
    result: list[dict[str, Any]] = []
    for call in calls:
        if not isinstance(call, dict):
            continue
        item = pending_call(call)
        result.append(
            {
                "tool_call_id": item.tool_call_id,
                "name": item.name,
                "input": item.input,
                "risk": item.risk,
            }
        )
    return result


def _copy_fields(raw: dict[str, Any], data: dict[str, Any], keys: tuple[str, ...]) -> None:
    for key in keys:
        value = raw.get(key)
        if value is not None:
            data[key] = value


def _project(raw: dict[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = {"type": str(raw.get("type", "UNKNOWN"))}
    for key in _BASE_FIELDS:
        if key != "type":
            data[key] = raw.get(key, "") or ""
    _copy_fields(raw, data, _SCALAR_FIELDS)
    _copy_fields(raw, data, _MEMORY_FIELDS)
    if "tool_call_name" not in data:
        names = _tool_call_names(raw)
        if names:
            data["tool_call_name"] = names
    if data["type"] == "REQUIRE_USER_CONFIRM":
        calls = _confirm_calls(raw)
        if calls:
            data["tool_calls"] = calls
    error = raw.get("error")
    if error is not None:
        data["error"] = _error_type(error)
    return data


def event_to_dict(event: object) -> dict[str, Any]:
    raw = _from_pydantic(event)
    if raw is None:
        raw = _from_duck_typed(event)
    return _project(raw)
