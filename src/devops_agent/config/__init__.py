from __future__ import annotations

from functools import cache

from devops_agent.config import doctor as doctor
from devops_agent.config.agents import DEFAULT_AGENT_KEY as DEFAULT_AGENT_KEY
from devops_agent.config.agents import AgentDefinition as AgentDefinition
from devops_agent.config.agents import UnknownAgent as UnknownAgent
from devops_agent.config.agents import clear_agent_cache as clear_agent_cache
from devops_agent.config.agents import default_agent as default_agent
from devops_agent.config.agents import definition_prompt as definition_prompt
from devops_agent.config.agents import effective_tools as effective_tools
from devops_agent.config.agents import list_agents as list_agents
from devops_agent.config.agents import load_agent as load_agent
from devops_agent.config.env import load_env as load_env
from devops_agent.config.envfile import EnvWriteError as EnvWriteError
from devops_agent.config.envfile import read_var as read_var
from devops_agent.config.envfile import set_var as set_var
from devops_agent.config.environment import UnknownEnv as UnknownEnv
from devops_agent.config.environment import env_bool as env_bool
from devops_agent.config.environment import env_dynamic as env_dynamic
from devops_agent.config.environment import env_float as env_float
from devops_agent.config.environment import env_int as env_int
from devops_agent.config.environment import env_list as env_list
from devops_agent.config.environment import env_optional as env_optional
from devops_agent.config.environment import env_paths as env_paths
from devops_agent.config.environment import env_secret as env_secret
from devops_agent.config.environment import env_str as env_str
from devops_agent.config.environment import invalid_values as env_invalid_values
from devops_agent.config.environment import process_env as env_process
from devops_agent.config.environment import snapshot as env_snapshot
from devops_agent.config.files import CONFIG_DIR_ENV as CONFIG_DIR_ENV
from devops_agent.config.files import config_dir as config_dir
from devops_agent.config.files import read_yaml
from devops_agent.config.memory_policy import EpisodicPolicy as EpisodicPolicy
from devops_agent.config.memory_policy import LongTermPolicy as LongTermPolicy
from devops_agent.config.memory_policy import MemoryBudgetPolicy as MemoryBudgetPolicy
from devops_agent.config.memory_policy import MemoryContextPolicy as MemoryContextPolicy
from devops_agent.config.memory_policy import MemoryPolicy as MemoryPolicy
from devops_agent.config.memory_policy import MemoryTracePolicy as MemoryTracePolicy
from devops_agent.config.memory_policy import ShortTermPolicy as ShortTermPolicy
from devops_agent.config.registry import REGISTRY as CONFIG_REGISTRY
from devops_agent.config.registry import ConfigClass as ConfigClass
from devops_agent.config.registry import ConfigSpec as ConfigSpec
from devops_agent.config.registry import domain_classes as config_domain_classes
from devops_agent.config.registry import spec_of as config_spec_of
from devops_agent.config.registry import specs_for_domain as config_specs_for
from devops_agent.config.schema import CapabilityPolicy as CapabilityPolicy
from devops_agent.config.schema import ConfirmPolicy as ConfirmPolicy
from devops_agent.config.schema import GatewayPolicy as GatewayPolicy
from devops_agent.config.schema import GatewaySessionsPolicy as GatewaySessionsPolicy
from devops_agent.config.schema import GatewayStreamPolicy as GatewayStreamPolicy
from devops_agent.config.schema import HealthPolicy as HealthPolicy
from devops_agent.config.schema import HealthWeights as HealthWeights
from devops_agent.config.schema import InputPolicy as InputPolicy
from devops_agent.config.schema import ModelSettings as ModelSettings
from devops_agent.config.schema import QualityGates as QualityGates
from devops_agent.config.schema import RiskPolicy as RiskPolicy
from devops_agent.config.schema import RulePolicy as RulePolicy
from devops_agent.config.schema import RuntimePolicy as RuntimePolicy
from devops_agent.config.schema import SandboxDockerPolicy as SandboxDockerPolicy
from devops_agent.config.schema import SandboxOpensandboxPolicy as SandboxOpensandboxPolicy
from devops_agent.config.schema import SandboxPolicy as SandboxPolicy
from devops_agent.config.schema import TokenizerSettings as TokenizerSettings
from devops_agent.config.schema import WorkspacePolicy as WorkspacePolicy
from devops_agent.config.store import health as health
from devops_agent.config.store import invalidate as invalidate_config
from devops_agent.config.store import mode as mode
from devops_agent.config.store import patch_managed as patch_managed
from devops_agent.config.store import raw_overrides as raw_overrides
from devops_agent.config.store import raw_version as raw_version
from devops_agent.config.store import replace_managed as replace_managed
from devops_agent.config.store import store as _store
from devops_agent.config.store.errors import ConfigConflict as ConfigConflict
from devops_agent.config.store.errors import ConfigUnavailable as ConfigUnavailable
from devops_agent.config.store.errors import InvalidConfig as InvalidConfig
from devops_agent.config.store.errors import UnknownDomain as UnknownDomain
from devops_agent.config.store.schema import CONFIG_DB_ENV as CONFIG_DB_ENV
from devops_agent.config.store.schema import MODE_ENV as MODE_ENV

__all__ = [
    "CONFIG_DB_ENV",
    "CONFIG_DIR_ENV",
    "CONFIG_REGISTRY",
    "DEFAULT_AGENT_KEY",
    "MODE_ENV",
    "AgentDefinition",
    "CapabilityPolicy",
    "ConfigClass",
    "ConfigConflict",
    "ConfigUnavailable",
    "ConfigSpec",
    "InvalidConfig",
    "UnknownAgent",
    "UnknownDomain",
    "UnknownEnv",
    "ConfirmPolicy",
    "EnvWriteError",
    "GatewayPolicy",
    "GatewaySessionsPolicy",
    "GatewayStreamPolicy",
    "HealthPolicy",
    "HealthWeights",
    "InputPolicy",
    "EpisodicPolicy",
    "LongTermPolicy",
    "MemoryBudgetPolicy",
    "MemoryContextPolicy",
    "MemoryPolicy",
    "MemoryTracePolicy",
    "ShortTermPolicy",
    "ModelSettings",
    "QualityGates",
    "RiskPolicy",
    "RulePolicy",
    "RuntimePolicy",
    "SandboxDockerPolicy",
    "SandboxOpensandboxPolicy",
    "SandboxPolicy",
    "TokenizerSettings",
    "WorkspacePolicy",
    "clear_cache",
    "clear_agent_cache",
    "doctor",
    "default_agent",
    "definition_prompt",
    "effective_tools",
    "config_dir",
    "config_domain_classes",
    "config_spec_of",
    "config_specs_for",
    "env_bool",
    "env_dynamic",
    "env_float",
    "env_int",
    "env_invalid_values",
    "env_list",
    "env_optional",
    "env_paths",
    "env_process",
    "env_secret",
    "env_snapshot",
    "env_str",
    "health",
    "invalidate_config",
    "load_capability",
    "load_agent",
    "load_env",
    "load_gates",
    "load_gateway",
    "load_health",
    "load_input",
    "load_memory",
    "load_model",
    "load_policy",
    "load_sandbox",
    "load_workspace",
    "list_agents",
    "mode",
    "patch_managed",
    "raw_overrides",
    "raw_version",
    "read_var",
    "read_yaml",
    "replace_managed",
    "set_var",
]


_load_yaml = read_yaml


@cache
def load_policy() -> RuntimePolicy:
    return RuntimePolicy.model_validate(_load_yaml("policy.yaml"))


@cache
def load_gates() -> QualityGates:
    data = _load_yaml("gates.yaml")
    return QualityGates.model_validate(data.get("quality_gates", data))


def load_health() -> HealthPolicy:
    return HealthPolicy.model_validate(_store.effective("health"))


def load_model() -> ModelSettings:
    data = _load_yaml("model.yaml")
    return ModelSettings.model_validate(data.get("model", data))


@cache
def load_gateway() -> GatewayPolicy:
    return GatewayPolicy.model_validate(_store.effective("gateway"))


def load_input() -> InputPolicy:
    return InputPolicy.model_validate(_store.effective("input"))


@cache
def load_capability() -> CapabilityPolicy:
    return CapabilityPolicy.model_validate(_store.effective("capability"))


@cache
def load_sandbox() -> SandboxPolicy:
    return SandboxPolicy.model_validate(_store.effective("sandbox"))


def load_memory() -> MemoryPolicy:
    return MemoryPolicy.model_validate(_store.effective("memory"))


@cache
def load_workspace() -> WorkspacePolicy:
    return WorkspacePolicy.model_validate(_store.effective("workspace"))


def clear_cache() -> None:
    load_policy.cache_clear()
    load_gates.cache_clear()
    load_gateway.cache_clear()
    load_capability.cache_clear()
    load_sandbox.cache_clear()
    load_workspace.cache_clear()
    _store.invalidate()
