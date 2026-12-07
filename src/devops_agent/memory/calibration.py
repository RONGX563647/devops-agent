from __future__ import annotations

import json
import statistics
import threading
from collections import deque
from pathlib import Path
from typing import Any

WINDOW = 32

MIN_SAMPLES = 3
NOISE = 0.02
DRIFT = 0.10
_LOCK = threading.Lock()
_SAMPLES: deque[float] = deque(maxlen=WINDOW)
_ALPHA = 1.0
_STATE = "ok"


def reset() -> None:
    global _ALPHA, _STATE
    with _LOCK:
        _SAMPLES.clear()
        _ALPHA = 1.0
        _STATE = "ok"


def alpha() -> float:
    with _LOCK:
        return _ALPHA


def observe(estimated: int, actual: int) -> tuple[str, float]:
    global _ALPHA, _STATE
    if estimated <= 0 or actual <= 0:
        return _STATE, _ALPHA
    with _LOCK:
        _SAMPLES.append(actual / estimated)
        if len(_SAMPLES) < MIN_SAMPLES:
            return _STATE, _ALPHA
        ratio = statistics.median(_SAMPLES)
        _ALPHA = min(2.0, max(0.5, ratio))
        deviation = abs(ratio - 1.0)
        _STATE = "ok" if deviation <= NOISE else "adjusted" if deviation <= DRIFT else "error"
        snapshot = (_STATE, _ALPHA)
    _persist(*snapshot)
    return snapshot


def drift() -> dict[str, Any]:
    with _LOCK:
        return {
            "state": _STATE,
            "alpha": round(_ALPHA, 4),
            "samples": len(_SAMPLES),
            "window": WINDOW,
        }


def _persist(state: str, value: float) -> None:
    path = _path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"state": state, "alpha": round(value, 4)}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        return


def _path() -> Path:
    return Path(__file__).resolve().parents[3] / "workspace" / "token_calibration.json"
