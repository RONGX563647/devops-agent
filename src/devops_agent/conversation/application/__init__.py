"""一轮 run 的用例编排：租约、输入准备、流式帧、收尾与端口。

本层不 import FastAPI / AgentScope；端口由 `app` 注入。
"""

from __future__ import annotations

__all__ = [
    "ending",
    "input_prep",
    "lease",
    "orchestrate",
    "ports",
    "sse",
]
