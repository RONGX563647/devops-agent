"""ModelPlan：参数、压缩比例与迭代/重试上限必须来自同一份 ModelParams。"""

from __future__ import annotations

from devops_agent.conversation.runtime.chat_model import ModelPlan
from devops_agent.model import ModelParams

_PARAMS = ModelParams(
    name="m",
    context_size=1000,
    model_max_retries=1,
    agent_max_retries=2,
    max_iters=7,
    temperature=None,
    max_tokens=None,
    top_p=None,
    reasoning_effort=None,
    thinking_enable=None,
    parallel_tool_calls=True,
    trigger_ratio=0.7,
    reserve_ratio=0.1,
    context_buffer_ratio=0.2,
)


def test_plan_derives_all_runtime_fields_from_one_params() -> None:
    plan = ModelPlan.from_params(_PARAMS)
    assert plan.max_iters == 7
    assert plan.max_retries == 2
    assert plan.context_config.trigger_ratio == 0.7
    assert plan.context_config.reserve_ratio == 0.1
    assert plan.context_config.context_buffer_ratio == 0.2


def test_context_update_preserves_the_same_ratios() -> None:
    assert ModelPlan.from_params(_PARAMS).context_update == {
        "trigger_ratio": 0.7,
        "reserve_ratio": 0.1,
        "context_buffer_ratio": 0.2,
    }
