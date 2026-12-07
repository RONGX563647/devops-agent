from __future__ import annotations


def _as_int(value: object) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return 0
    return 0


def _token_delta(event: dict[str, object]) -> tuple[int, int, int, int]:
    return (
        _as_int(event.get("input_tokens", 0)),
        _as_int(event.get("output_tokens", 0)),
        _as_int(event.get("cache_input_tokens", 0)),
        _as_int(event.get("cache_creation_input_tokens", 0)),
    )
