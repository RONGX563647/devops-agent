from __future__ import annotations

from dataclasses import dataclass, field

from devops_agent.config import GatewayPolicy, GatewayStreamPolicy, env_str, load_gateway

ENV_API_KEY = "DEVOPS_AGENT_API_KEY"
ENV_MODEL = "DEVOPS_AGENT_MODEL"
ENV_DOMAIN = "DEVOPS_AGENT_DOMAIN"
DEFAULT_DOMAIN = "debug"


@dataclass(frozen=True, slots=True)
class Settings:
    policy: GatewayPolicy = field(default_factory=GatewayPolicy)

    @classmethod
    def load(cls) -> Settings:
        return cls(policy=load_gateway())

    @property
    def stream(self) -> GatewayStreamPolicy:
        return self.policy.stream

    def domain(self) -> str:
        return env_str(ENV_DOMAIN) or DEFAULT_DOMAIN

    def model(self) -> str:
        return env_str(ENV_MODEL, "")

    def has_credentials(self) -> bool:
        if env_str(ENV_API_KEY):
            return True
        return any(bool(item.api_key) for item in getattr(self.policy, "providers", ()))


__all__ = [
    "DEFAULT_DOMAIN",
    "ENV_API_KEY",
    "ENV_DOMAIN",
    "ENV_MODEL",
    "Settings",
]
