from __future__ import annotations

from dataclasses import dataclass
from typing import Any

REASONING_EFFORTS: tuple[str, ...] = ("none", "minimal", "low", "medium", "high", "xhigh")


READONLY: dict[str, str] = {
    "api_key": "环境变量 DEVOPS_AGENT_API_KEY（重启生效）；凭据不经 HTTP 往返",
    "base_url": "注册表 config/providers.yaml（多网关），或匿名 provider 的 DEVOPS_AGENT_BASE_URL",
    "providers_file": (
        "config/providers.yaml（设置 › 模型与网关 › 网关 可增删改；保存后热加载，"
        "运行中的会话下次装配生效）"
    ),
    "stream": "固定 true：关闭会让前端从逐字渲染退化为一次性出现",
    "judge_model": "环境变量 DEVOPS_AGENT_JUDGE_MODEL（重启生效）；属于评测侧配置",
}


SCHEMA_FIELDS: tuple[str, ...] = (
    "max_tokens",
    "temperature",
    "top_p",
    "reasoning_effort",
    "thinking_enable",
    "parallel_tool_calls",
)


class InvalidConfig(ValueError):
    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


@dataclass(frozen=True)
class Bound:
    kind: str
    min: float | None = None
    max: float | None = None
    step: float | None = None
    nullable: bool = False
    choices: tuple[str, ...] = ()


BOUNDS: dict[str, Bound] = {
    "provider": Bound("str", nullable=True),
    "model": Bound("str", nullable=False),
    "context_size": Bound("int", min=8192, max=2_000_000, step=1024),
    "context_auto": Bound("bool", nullable=False),
    "temperature": Bound("float", min=0, max=2, step=0.1, nullable=True),
    "max_tokens": Bound("int", min=1, nullable=True),
    "top_p": Bound("float", min=0, max=1, step=0.05, nullable=True),
    "reasoning_effort": Bound("enum", nullable=True, choices=REASONING_EFFORTS),
    "thinking_enable": Bound("bool", nullable=True),
    "parallel_tool_calls": Bound("bool", nullable=False),
    "max_iters": Bound("int", min=1, max=200, step=1),
    "model_max_retries": Bound("int", min=0, max=5, step=1),
    "agent_max_retries": Bound("int", min=0, max=5, step=1),
    "trigger_ratio": Bound("float", min=0.1, max=0.9, step=0.05),
    "reserve_ratio": Bound("float", min=0.01, max=0.89, step=0.01),
    "context_buffer_ratio": Bound("float", min=0, max=1, step=0.05),
}


EDITABLE: tuple[str, ...] = tuple(BOUNDS)


def _check_bool(field: str, _bound: Bound, value: Any) -> None:
    if not isinstance(value, bool):
        raise InvalidConfig(field, "应为布尔值")


def _check_enum(field: str, bound: Bound, value: Any) -> None:
    if value not in bound.choices:
        raise InvalidConfig(field, f"可选值：{', '.join(bound.choices)}")


def _check_str(field: str, _bound: Bound, value: Any) -> None:

    if not isinstance(value, str) or len(value) > 128:
        raise InvalidConfig(field, "应为不超过 128 字符的字符串")


def _check_number(field: str, bound: Bound, value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidConfig(field, "应为数字")
    if bound.kind == "int" and not isinstance(value, int):
        raise InvalidConfig(field, "应为整数")


_CHECKERS = {
    "bool": _check_bool,
    "enum": _check_enum,
    "str": _check_str,
    "int": _check_number,
    "float": _check_number,
}


def _check_kind(field: str, bound: Bound, value: Any) -> None:
    _CHECKERS.get(bound.kind, _check_number)(field, bound, value)


def _check_range(field: str, bound: Bound, value: Any) -> None:
    if bound.min is not None and value < bound.min:
        raise InvalidConfig(field, f"不得小于 {bound.min}")
    if bound.max is not None and value > bound.max:
        raise InvalidConfig(field, f"不得大于 {bound.max}")


def _check_field(field: str, value: Any) -> None:
    bound = BOUNDS.get(field)
    if bound is None:
        raise InvalidConfig(field, "未知参数")
    if value is None:
        if bound.nullable:
            return
        raise InvalidConfig(field, "不允许为空")
    _check_kind(field, bound, value)
    if bound.kind in {"int", "float"}:
        _check_range(field, bound, value)


def _check_cross(values: dict[str, Any]) -> None:
    if float(values["reserve_ratio"]) >= float(values["trigger_ratio"]):
        raise InvalidConfig("reserve_ratio", "必须小于触发比例，否则压缩后仍超阈值")
    max_tokens = values.get("max_tokens")
    if max_tokens is not None and int(max_tokens) > int(values["context_size"]):
        raise InvalidConfig("max_tokens", "输出上限不能超过上下文窗口，否则必然截断")


def _warnings(values: dict[str, Any]) -> list[str]:
    hints: list[str] = []
    worst = (1 + int(values["model_max_retries"])) * (1 + int(values["agent_max_retries"]))
    if worst > 6:
        hints.append(f"最坏情况一次提问会发出 {worst} 次模型请求")
    if int(values["max_iters"]) > 50:
        hints.append(f"单次回复最多 {values['max_iters']} 轮工具调用，耗时与 token 会相应放大")
    effort = values.get("reasoning_effort")
    if values.get("thinking_enable") is False and effort not in (None, "none"):
        hints.append("thinking_enable=false 会覆盖推理强度，后者实际不生效")
    if values.get("context_auto") is False and values.get("provider"):
        hints.append("窗口按手填值，未跟随模型能力；可开启「按模型重置」让窗口跟随")
    return hints


def _limit(raw: Any) -> float | None:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    return None


def _check_maximum(field: str, constraint: dict[str, Any], value: Any) -> None:
    maximum = _limit(constraint.get("maximum"))
    if maximum is not None and value > maximum:
        raise InvalidConfig(field, f"该模型上限为 {int(maximum)}")


def _check_minimum(field: str, constraint: dict[str, Any], value: Any) -> None:
    minimum = _limit(constraint.get("minimum"))
    if minimum is not None and value < minimum:
        raise InvalidConfig(field, f"该模型下限为 {int(minimum)}")


def _check_choices(field: str, constraint: dict[str, Any], value: Any) -> None:
    choices = constraint.get("enum")
    if isinstance(choices, list) and choices and value not in choices:
        raise InvalidConfig(field, f"该模型可选值：{', '.join(str(item) for item in choices)}")


def _check_schema_value(field: str, constraint: dict[str, Any], value: Any) -> None:
    _check_maximum(field, constraint, value)
    _check_minimum(field, constraint, value)
    _check_choices(field, constraint, value)


def _check_schema(values: dict[str, Any], schema: dict[str, Any] | None) -> None:
    properties = (schema or {}).get("properties")
    if not isinstance(properties, dict):
        return
    for field in SCHEMA_FIELDS:
        constraint = properties.get(field)
        value = values.get(field)
        if isinstance(constraint, dict) and value is not None:
            _check_schema_value(field, constraint, value)


def validate(values: dict[str, Any], *, schema: dict[str, Any] | None = None) -> list[str]:
    for field in EDITABLE:
        _check_field(field, values.get(field))
    _check_cross(values)
    _check_schema(values, schema)
    return _warnings(values)


def apply_patch(layer: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = {key: value for key, value in layer.items() if key in EDITABLE}
    for key, value in patch.items():
        if key not in EDITABLE:
            raise InvalidConfig(key, "不可编辑或未知参数")
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


def bound_payload(field: str) -> dict[str, Any]:
    bound = BOUNDS.get(field)
    if bound is None:
        return {}
    item: dict[str, Any] = {"kind": bound.kind, "nullable": bound.nullable}
    if bound.min is not None:
        item["min"] = bound.min
    if bound.max is not None:
        item["max"] = bound.max
    if bound.step is not None:
        item["step"] = bound.step
    if bound.choices:
        item["choices"] = list(bound.choices)
    return item


def bounds_payload() -> dict[str, dict[str, Any]]:
    return {field: bound_payload(field) for field in BOUNDS}
