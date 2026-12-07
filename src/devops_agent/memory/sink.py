from __future__ import annotations

from collections import deque
from typing import Any


class MemorySink:
    def __init__(self) -> None:
        self._frames: deque[dict[str, Any]] = deque()

    def emit(self, frame: dict[str, Any]) -> None:
        self._frames.append(frame)

    def drain(self) -> list[dict[str, Any]]:
        frames = list(self._frames)
        self._frames.clear()
        return frames
