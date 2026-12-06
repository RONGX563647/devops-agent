"""配置加载 —— 强类型对象的唯一入口。

三层分工，方向上不允许成环：

- `config_schema.py`：pydantic 模型与内置默认值（纯类型，无 IO）；
- `config.store`：四层合流（代码默认 ← yaml 基线 ← config.db 覆盖 ← 环境变量）；
- 本文件：把合流后的 dict 变成模型，并对纯 yaml 的三类值（policy / gates / model）
  保留直接读取。

`policy` / `gates` / `model` 仍是纯 yaml：前者属于「安全域知识」、中间那份是
「CI 构建期契约」、后者有自己一套落盘实现（`model_settings/`）。它们不进配置库的
理由见 ADR-0005。
"""

from __future__ import annotations

from functools import cache

# 配置统一层：环境变量 Broker 与注册表（ADR-0009 / SPEC-0027）。
from devops_agent.config import doctor as doctor

# 显式再导出（`as` 同名）：模型已下沉到 config_schema，但旧代码与测试都从
# `devops_agent.config` 取这些名字，改名只该改 import 源、不该改调用方。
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
    "MODE_ENV",
    "CapabilityPolicy",
    "ConfigClass",
    "ConfigConflict",
    "ConfigUnavailable",
    "ConfigSpec",
    "InvalidConfig",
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
    "doctor",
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
    "mode",
    "patch_managed",
    "raw_overrides",
    "raw_version",
    "read_var",
    "read_yaml",
    "replace_managed",
    "set_var",
]

# 兼容旧名：既有代码与测试都通过 `config._load_yaml` / `config.config_dir` 取配置。
_load_yaml = read_yaml

# 权限（档位、工具集、builtin 规则）不在这里读配置：它是代码契约，声明在
# `governance/model.py`，编译在 `governance/compile.py`。同一份可用档位曾在
# policy.yaml 与代码里各写一遍，改一处忘另一处就会出现「前端列出的档位不是真正
# 开放的档位」——这类重复已随该次重构删除。


@cache
def load_policy() -> RuntimePolicy:
    """加载并缓存运行时策略（policy.yaml 的 confirm 段）。"""
    return RuntimePolicy.model_validate(_load_yaml("policy.yaml"))


@cache
def load_gates() -> QualityGates:
    """加载并缓存 CI 质量阈值。"""
    data = _load_yaml("gates.yaml")
    return QualityGates.model_validate(data.get("quality_gates", data))


def load_health() -> HealthPolicy:
    """健康分口径：代码默认 ← config.db 覆盖 ← 环境变量。

    不在这里 @cache：存取层自带 TTL 缓存，函数级缓存会让面板改完仍算旧口径。
    """
    return HealthPolicy.model_validate(_store.effective("health"))


def load_model() -> ModelSettings:
    """模型参数的**基线**（model.yaml）。

    不含 config.db，也不含 `model.local.yaml`：这两层分别由
    `model.settings.resolve` 以 `stored` / `file` 两个独立来源叠加，
    这样来源徽标能说清「这个值是 yaml 写的、文件写的、数据库写的还是框架默认」。

    刻意**不**走 `_store.baseline`：那一层会把默认值一并灌进模型，
    `model_fields_set` 就变成「所有键」，来源标注随之全变成 yaml。

    不缓存：model.yaml 改完要重启才生效是既有约定（ADR-0003）。
    """
    data = _load_yaml("model.yaml")
    return ModelSettings.model_validate(data.get("model", data))


@cache
def load_gateway() -> GatewayPolicy:
    """网关策略：代码默认 ← config.db 覆盖 ← 环境变量。

    仍保留 @cache：装配期读一次就固定（`Settings.load()`），改完要重启进程 ——
    与其假装热更新，不如让界面明说「重启后生效」。
    """
    return GatewayPolicy.model_validate(_store.effective("gateway"))


def load_input() -> InputPolicy:
    """输入管线策略：代码默认 ← config.db 覆盖 ← 环境变量。

    每次抓取都读（存取层有 TTL 缓存），所以面板改完立即生效。
    """
    return InputPolicy.model_validate(_store.effective("input"))


@cache
def load_capability() -> CapabilityPolicy:
    """能力中心配置：代码默认 ← config.db 覆盖 ← 环境变量。

    与 sandbox 一样属于「装配期固定」的事实：允许宿主执行 stdio 这种开关
    不能在进程内半开半关，否则同一台机器上的能力行为无法解释。
    """
    return CapabilityPolicy.model_validate(_store.effective("capability"))


@cache
def load_sandbox() -> SandboxPolicy:
    """沙箱执行面配置：代码默认 ← config.db 覆盖 ← 环境变量。

    与 `load_gateway` 一样在装配期读一次就固定（`hot=restart`）：执行模式在
    进程生命周期内不能变，否则会出现「半进程用容器、半进程用宿主」。
    """
    return SandboxPolicy.model_validate(_store.effective("sandbox"))


def load_memory() -> MemoryPolicy:
    """记忆策略：代码默认 ← config.db 覆盖 ← 环境变量。

    环境变量（enabled / backend / scope / user_id）由存取层的白名单合并，
    不再在这里二次覆盖 —— 两处都写会让优先级说不清。装配时读取，下一轮生效。
    """
    return MemoryPolicy.model_validate(_store.effective("memory"))


@cache
def load_workspace() -> WorkspacePolicy:
    """工作区策略：代码默认 ← config.db 覆盖 ← 环境变量。

    与 gateway 域同样在装配期固定（根目录与白名单启动期就定），改完需重启；
    缓存让「每轮都读一次策略」不产生额外 IO。
    """
    return WorkspacePolicy.model_validate(_store.effective("workspace"))


def clear_cache() -> None:
    """测试中切换配置目录 / 库路径后调用。"""
    load_policy.cache_clear()
    load_gates.cache_clear()
    load_gateway.cache_clear()
    load_capability.cache_clear()
    load_sandbox.cache_clear()
    load_workspace.cache_clear()
    _store.invalidate()
