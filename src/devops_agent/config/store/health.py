from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

_LOCK = threading.Lock()


@dataclass
class LayerHealth:
    failures: int = 0
    last_reason: str = ""
    last_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "failures": self.failures,
            "last_reason": self.last_reason,
            "last_at": self.last_at,
        }


_LAYERS: dict[str, LayerHealth] = {}


def note_failure(layer: str, reason: str) -> None:
    with _LOCK:
        item = _LAYERS.setdefault(layer, LayerHealth())
        item.failures += 1
        item.last_reason = reason
        item.last_at = datetime.now(UTC).isoformat(timespec="seconds")


def note_success(layer: str) -> None:
    with _LOCK:
        _LAYERS.setdefault(layer, LayerHealth()).last_reason = ""


def snapshot() -> dict[str, Any]:
    with _LOCK:
        layers = {name: item.as_dict() for name, item in _LAYERS.items()}
        error = next((item["last_reason"] for item in layers.values() if item["last_reason"]), "")
    return {
        "degraded": bool(error),
        "error": error,
        "layers": layers,
    }


def reset() -> None:
    with _LOCK:
        _LAYERS.clear()


__all__ = ["LayerHealth", "note_failure", "note_success", "reset", "snapshot"]
