from __future__ import annotations

from typing import Any

from devops_agent.config import env_str


def judge_model(name: str = "") -> Any:
    from devops_agent.evaluation import settings
    from devops_agent.evaluation.grade import ConfigError

    try:
        from openjudge.models import OpenAIChatModel
    except ImportError as exc:
        raise ConfigError("未安装 py-openjudge：uv pip install py-openjudge==0.2.5") from exc

    api_key = env_str("DEVOPS_AGENT_API_KEY", "").strip()
    base_url = env_str("DEVOPS_AGENT_BASE_URL", "").strip()
    model = name.strip() or settings.resolved()["judge_model"]
    missing = [
        label
        for label, value in (
            ("DEVOPS_AGENT_API_KEY", api_key),
            ("DEVOPS_AGENT_BASE_URL", base_url),
            ("裁判模型（界面「用例与模型」或 DEVOPS_AGENT_MODEL）", model),
        )
        if not value
    ]
    if missing:
        raise ConfigError(f"缺少配置: {', '.join(missing)}")

    return OpenAIChatModel(
        model=model,
        api_key=api_key,
        base_url=base_url,
        max_retries=3,
        timeout=90.0,
    )
