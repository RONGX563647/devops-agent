from __future__ import annotations

from functools import cache
from typing import Any

from agentscope.credential import (
    AnthropicCredential,
    DashScopeCredential,
    DeepSeekCredential,
    GeminiCredential,
    MiniMaxCredential,
    MoonshotCredential,
    OllamaCredential,
    OpenAICredential,
    VolcengineCredential,
    XAICredential,
)
from agentscope.model import (
    AnthropicChatModel,
    DashScopeChatModel,
    DeepSeekChatModel,
    GeminiChatModel,
    MiniMaxChatModel,
    MoonshotChatModel,
    OllamaChatModel,
    OpenAIChatModel,
    OpenAIResponseModel,
    VolcengineChatModel,
    XAIChatModel,
)
from pydantic import SecretStr

from devops_agent.model.catalog.schema import KindSpec, ProviderError, ProviderSpec

KINDS: dict[str, KindSpec] = {
    "openai_chat": KindSpec(OpenAIChatModel, OpenAICredential, "openai"),
    "openai_response": KindSpec(OpenAIResponseModel, OpenAICredential, "openai"),
    "dashscope_chat": KindSpec(DashScopeChatModel, DashScopeCredential, "dashscope"),
    "anthropic_chat": KindSpec(AnthropicChatModel, AnthropicCredential, "anthropic"),
    "gemini_chat": KindSpec(GeminiChatModel, GeminiCredential, "gemini", url_field=None),
    "deepseek_chat": KindSpec(DeepSeekChatModel, DeepSeekCredential, "openai"),
    "moonshot_chat": KindSpec(MoonshotChatModel, MoonshotCredential, "openai"),
    "xai_chat": KindSpec(XAIChatModel, XAICredential, "openai", url_field="api_host"),
    "minimax_chat": KindSpec(MiniMaxChatModel, MiniMaxCredential, "openai"),
    "volcengine_chat": KindSpec(VolcengineChatModel, VolcengineCredential, "openai"),
    "ollama_chat": KindSpec(OllamaChatModel, OllamaCredential, "ollama", url_field="host"),
}


EXTRA_BODY_KINDS: frozenset[str] = frozenset({"openai_chat"})


CLIENT_KWARGS_KINDS: frozenset[str] = frozenset({"gemini_chat"})


def kind_of(spec: ProviderSpec) -> KindSpec:
    try:
        return KINDS[spec.kind]
    except KeyError:
        raise ProviderError(
            f"providers.{spec.id}.kind",
            f"未知协议 {spec.kind!r}；合法值：{', '.join(sorted(KINDS))}",
        ) from None


def build_credential(spec: ProviderSpec) -> Any:
    key = spec.resolved_key
    if key is None:
        raise ProviderError(f"providers.{spec.id}.api_key", "凭据未配置，无法构造模型")
    kind = kind_of(spec)
    fields: dict[str, Any] = {"api_key": SecretStr(key)}
    if kind.url_field is not None and spec.base_url:
        fields[kind.url_field] = spec.base_url

    if spec.kind == "ollama_chat":
        fields = {"host": spec.base_url}
    return kind.credential_cls(**fields)


def build_parameters(kind: str, sampling: dict[str, Any]) -> Any:
    spec = KINDS.get(kind)
    if spec is None:
        raise ProviderError("kind", f"未知协议 {kind!r}")
    fields = getattr(spec.model_cls, "Parameters", None)
    allowed = set(fields.model_fields) if fields is not None else set()
    payload = {
        name: value for name, value in sampling.items() if value is not None and name in allowed
    }
    return fields(**payload) if fields is not None else None


def build_client_kwargs(spec: ProviderSpec) -> dict[str, Any] | None:
    if spec.kind not in CLIENT_KWARGS_KINDS or not spec.base_url:
        return None
    return {"http_options": {"base_url": spec.base_url}}


@cache
def kinds_payload() -> list[dict[str, str]]:
    return [{"kind": name, "family": spec.family} for name, spec in sorted(KINDS.items())]
