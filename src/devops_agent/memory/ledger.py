from __future__ import annotations

from typing import Any

from agentscope.middleware import Mem0Middleware


def build_mem0_middleware(
    user_id: str,
    *,
    client: Any = None,
    mem0_config: dict[str, Any] | None = None,
    mode: str = "both",
    top_k: int = 5,
) -> Mem0Middleware:
    return Mem0Middleware(
        user_id=user_id,
        client=client,
        mem0_config=mem0_config,
        mode=mode,  # type: ignore[arg-type]
        top_k=top_k,
    )
