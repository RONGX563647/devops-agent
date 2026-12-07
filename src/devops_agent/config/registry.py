"""配置注册表 —— 一个键只在这里声明一次：类、默认、来源链、生效时机、owner。

为什么需要它：仓库里同时存在四套“配置元信息”——

- `store/registry.py` 的域清单与 `ENV_OVERLAY`；
- pydantic 模型里的默认值与校验；
- `model/settings/bounds.py` 的 `EDITABLE` / `BOUNDS`；
- 各模块里直接写死的 `os.environ.get`。

新增一个配置键要改四处，漏一处就出现“界面没有、日志没有、来源说不清”。本模块
把这些合并成一张 `REGISTRY`：

- 从 pydantic 字段**自动展开**叶子键（默认值、类型）；
- 从 `environment.ENV_SPECS` 关联环境变量；
- 从 `DOMAIN_META` 取域级元信息（class / hot / owner / 写入口）；
- 构建期与密钥类单独登记，运行时只读。

它不是 DI、也不是反射魔法：只在 import 期生成一次数据表，供 doctor / API /
测试查询。任何“运行时才 import 的字符串”都不允许出现在这里。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from devops_agent.config import memory_policy, schema
from devops_agent.config.environment import ENV_SPECS, EnvSpec
from devops_agent.config.store.structure import flatten


class ConfigClass(StrEnum):
    """存储与写权限的分类；决定一个键能出现在哪里、谁能写。"""

    RUNTIME = "runtime"
    REVIEWED = "reviewed"
    BUILD = "build"
    SECRET = "secret"
    BOOTSTRAP = "bootstrap"
    FACTS = "facts"


@dataclass(frozen=True, slots=True)
class ConfigSpec:
    """一个叶子配置键的完整声明。"""

    key: str
    cls: ConfigClass
    domain: str
    type_name: str
    default: Any
    env: str = ""
    hot: str = "restart"
    owner: str = ""
    writable_via: str = ""
    secret: bool = False
    choices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DomainMeta:
    """域级元信息；`store/registry.py` 与面板都从这里派生。"""

    key: str
    title: str
    section: str
    model_cls: type[BaseModel] | None
    cls: ConfigClass = ConfigClass.RUNTIME
    writable: bool = True
    hot: str = "immediate"
    owner: str = ""
    note: str = ""
    managed_by: str = ""
    writable_via: str = ""
    root: bool = False


DOMAIN_META: tuple[DomainMeta, ...] = (
    DomainMeta(
        key="health",
        title="健康分口径",
        section="health",
        model_cls=schema.HealthPolicy,
        owner="telemetry",
        writable_via="/api/config/health",
        note="四类权重、时间与 token 预算、等级阈值；评分时读取，改完下一单即生效。",
    ),
    DomainMeta(
        key="input",
        title="输入管线",
        section="input",
        model_cls=schema.InputPolicy,
        owner="input",
        writable_via="/api/config/input",
        note="抓取超时、体积上限、域名黑白名单；每次抓取读取，改完立即生效。",
    ),
    DomainMeta(
        key="memory",
        title="记忆策略",
        section="memory",
        model_cls=memory_policy.MemoryPolicy,
        owner="memory",
        hot="next_turn",
        writable_via="/api/config/memory",
        note="三层记忆的裁剪与预算；装配时读取，改完下一轮生效。",
    ),
    DomainMeta(
        key="gateway",
        title="网关策略",
        section="gateway",
        model_cls=schema.GatewayPolicy,
        owner="conversation",
        hot="restart",
        writable_via="/api/config/gateway",
        note="确认打扰上限、挂起有效期、SSE 心跳；装配期固定，改完需重启进程。",
    ),
    DomainMeta(
        key="policy",
        title="确认协议（只读）",
        section="policy",
        model_cls=schema.RuntimePolicy,
        cls=ConfigClass.REVIEWED,
        writable=False,
        hot="restart",
        owner="permission",
        root=True,
        note="高危正则与永不沉淀名单是安全域知识：改这里等于给自己发权限，只能走 git 评审。",
    ),
    DomainMeta(
        key="model",
        title="模型参数",
        section="model",
        model_cls=schema.ModelSettings,
        writable=False,
        managed_by="model_settings",
        writable_via="/api/model-config",
        owner="model",
        hot="immediate",
        note="写入口在设置 › 模型与网关 › 模型参数；底层与其它运行期域共用 config.db。",
    ),
    DomainMeta(
        key="sandbox",
        title="沙箱执行面",
        section="sandbox",
        model_cls=schema.SandboxPolicy,
        owner="execution",
        hot="restart",
        writable_via="/api/config/sandbox",
        note="执行模式、是否允许回落、空闲回收与 Docker 参数；启动期固定，改完需重启进程。",
    ),
    DomainMeta(
        key="workspace",
        title="工作区",
        section="workspaces",
        model_cls=schema.WorkspacePolicy,
        owner="workspace",
        hot="restart",
        writable_via="/api/config/workspace",
        note="本地目录白名单与受管克隆根；装配期固定，改完需重启进程。",
    ),
    DomainMeta(
        key="capability",
        title="能力中心",
        section="capability",
        model_cls=schema.CapabilityPolicy,
        owner="capability",
        hot="restart",
        writable_via="/api/config/capability",
        note="宿主执行 stdio MCP、技能路径导入与数量/体积上限；装配期固定，改完需重启。",
    ),
)

BY_DOMAIN: dict[str, DomainMeta] = {meta.key: meta for meta in DOMAIN_META}

# 构建期契约：只读、不进库，CI 在干净 checkout 上运行。
_BUILD_KEYS: tuple[tuple[str, str, str], ...] = (
    ("gates.coverage_fail_under", "int", "gates.yaml"),
    ("gates.complexity_threshold", "int", "gates.yaml"),
    ("gates.mutation_score", "int", "gates.yaml"),
    ("gates.soft_lines", "int", "gates.yaml"),
    ("gates.hard_lines", "int", "gates.yaml"),
    ("size_baseline", "json", "config/size-baseline.json"),
    ("arch_baseline", "json", "config/arch-baseline.json"),
    ("architecture", "yaml", "config/architecture.yaml"),
)


def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, (list, tuple)):
        return "list"
    if isinstance(value, dict):
        return "dict"
    return type(value).__name__


def _default_of(field_info: Any) -> Any:
    try:
        return field_info.get_default(call_default_factory=True)
    except Exception:  # noqa: BLE001 - 默认值工厂异常时退回 None，由模型校验兜底
        return None


def _walk(
    model: type[BaseModel],
    *,
    domain: str,
    prefix: str = "",
    meta: DomainMeta,
    env_by_key: dict[str, EnvSpec],
) -> list[ConfigSpec]:
    """把一个 pydantic 模型展开成叶子键。

    展开规则必须与存储层**逐字一致**，否则注册表列出的键不是真正能写的键：

    - 嵌套模型 → 递归（`sandbox.opensandbox.domain`）；
    - dict 字段 → 按默认值展开成点号子键（`model.max_iters.default`），
      与 `store.structure.flatten` 的规则相同；空 dict 不产生叶子（那是动态映射，
      键由使用者给，无法枚举）；
    - 列表与标量 → 一个叶子（`allowed_ports` 是一个值，不拆成 `allowed_ports.0`）。

    旧实现把 dict 字段整体当一个叶子，于是注册表说 `model.max_iters`，
    存储层却只认 `max_iters.default` —— 「哪个键能改」有两份答案。
    """
    specs: list[ConfigSpec] = []
    for name, info in model.model_fields.items():
        key = f"{prefix}{name}"
        annotation = info.annotation
        default = _default_of(info)
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            specs.extend(
                _walk(
                    annotation,
                    domain=domain,
                    prefix=f"{key}.",
                    meta=meta,
                    env_by_key=env_by_key,
                )
            )
            continue
        if isinstance(default, dict):
            # 与 flatten 同规则展开；空 dict（动态映射）不产生叶子
            for leaf, value in flatten(default).items():
                specs.append(_spec_for(f"{key}.{leaf}", domain, value, meta, env_by_key))
            continue
        specs.append(_spec_for(key, domain, default, meta, env_by_key))
    return specs


def _spec_for(
    key: str,
    domain: str,
    default: Any,
    meta: DomainMeta,
    env_by_key: dict[str, EnvSpec],
) -> ConfigSpec:
    """造一个叶子键的声明；env 关联按「域.叶子路径」查。"""
    full_key = f"{domain}.{key}"
    env = env_by_key.get(full_key)
    return ConfigSpec(
        key=full_key,
        cls=meta.cls,
        domain=domain,
        type_name=_type_name(default),
        default=default,
        env=env.name if env else "",
        hot=meta.hot,
        owner=meta.owner,
        writable_via=meta.writable_via,
        choices=env.choices if env else (),
    )


def _build_registry() -> tuple[dict[str, ConfigSpec], dict[str, tuple[ConfigSpec, ...]]]:
    env_by_key = {spec.config_key: spec for spec in ENV_SPECS if spec.config_key}
    by_key: dict[str, ConfigSpec] = {}
    by_domain: dict[str, tuple[ConfigSpec, ...]] = {}
    for meta in DOMAIN_META:
        if meta.model_cls is None:
            continue
        specs = _walk(meta.model_cls, domain=meta.key, meta=meta, env_by_key=env_by_key)
        by_domain[meta.key] = tuple(specs)
        for spec in specs:
            by_key[spec.key] = spec

    for key, type_name, _source in _BUILD_KEYS:
        spec = ConfigSpec(
            key=key,
            cls=ConfigClass.BUILD,
            domain="build",
            type_name=type_name,
            default=None,
            hot="build",
            owner="ci",
            writable_via="",
        )
        by_key[key] = spec
        by_domain.setdefault("build", ())
        by_domain["build"] += (spec,)

    for env in ENV_SPECS:
        if env.scope == "bootstrap":
            spec = ConfigSpec(
                key=f"bootstrap.{env.name}",
                cls=ConfigClass.BOOTSTRAP,
                domain="bootstrap",
                type_name=env.kind,
                default=env.default,
                env=env.name,
                hot="restart",
                owner="app",
                secret=env.secret,
            )
            by_key[spec.key] = spec
            by_domain.setdefault("bootstrap", ())
            by_domain["bootstrap"] += (spec,)
        elif env.secret:
            spec = ConfigSpec(
                key=f"secret.{env.name}",
                cls=ConfigClass.SECRET,
                domain="secret",
                type_name=env.kind,
                default="",
                env=env.name,
                hot="restart",
                owner="security",
                secret=True,
            )
            by_key[spec.key] = spec
            by_domain.setdefault("secret", ())
            by_domain["secret"] += (spec,)

    return by_key, by_domain


REGISTRY, BY_DOMAIN_KEYS = _build_registry()


def spec_of(key: str) -> ConfigSpec:
    spec = REGISTRY.get(key)
    if spec is None:
        raise KeyError(f"配置键未声明：{key}")
    return spec


def specs_for_domain(domain: str) -> tuple[ConfigSpec, ...]:
    return BY_DOMAIN_KEYS.get(domain, ())


def domain_meta(domain: str) -> DomainMeta | None:
    return BY_DOMAIN.get(domain)


def domain_classes() -> dict[str, str]:
    """域 → class；面板按它分组。"""
    return {meta.key: meta.cls.value for meta in DOMAIN_META}


def env_for(key: str) -> EnvSpec | None:
    spec = REGISTRY.get(key)
    if spec is None or not spec.env:
        return None
    return next((item for item in ENV_SPECS if item.name == spec.env), None)


__all__ = [
    "BY_DOMAIN",
    "BY_DOMAIN_KEYS",
    "DOMAIN_META",
    "REGISTRY",
    "ConfigClass",
    "ConfigSpec",
    "DomainMeta",
    "domain_classes",
    "domain_meta",
    "env_for",
    "spec_of",
    "specs_for_domain",
]
