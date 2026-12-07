"""逐项解析「值 + 来源」，以及部署默认的进程内缓存。"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from devops_agent.config import (
    ModelSettings,
    env_str,
    invalidate_config,
    load_model,
    patch_managed,
    raw_overrides,
    raw_version,
)
from devops_agent.config import health as config_health
from devops_agent.model.settings import file_store
from devops_agent.model.settings.bounds import EDITABLE
from devops_agent.model.settings.file_store import load_setting

if TYPE_CHECKING:
    from devops_agent.model.settings.ports import CapabilityLookup

logger = logging.getLogger(__name__)

MODEL_ENV = "DEVOPS_AGENT_MODEL"
# settings 表里这份配置的键名：一张 KV 表装所有「前端可改的配置域」
SETTING_KEY = "model_config"
# 进程内缓存 TTL：配置写进 DB 后可能被另一个进程读到，5 秒足够让单 worker 外的
# 场景在下一轮收敛，又不会让每次读参数都打一次 SQLite。
# 不加 Redis / pub-sub：这个规模不需要第二套通知机制。
STORED_TTL_S = 5.0


class Source(StrEnum):
    """一个参数值是从哪一层来的。前端按它画徽标。

    后四项来自能力合并（SPEC-0018 §6）：它们不是「哪个人填的」，而是
    「这个数字是怎么查出来的」—— 混在一起会让「为什么是 262144」无从解释。
    """

    SESSION = "session"
    STORED = "stored"
    YAML = "yaml"
    ENV = "env"
    FRAMEWORK = "framework-default"
    #: 本地校准表 config/models[.local].yaml
    CALIBRATED = "calibrated"
    #: 网关 /models 的声明
    DISCOVERED = "discovered"
    #: AgentScope 内置模型卡
    CARD = "card"


@dataclass(frozen=True)
class Resolved:
    """解析结果：值 + 来源。来源不是装饰，它是「缺陷一为什么藏了这么久」的答案。"""

    value: Any
    source: Source


def _model_name(settings: ModelSettings, declared: set[str]) -> Resolved:
    """模型名：yaml 显式写了就认 yaml，否则环境变量，都没有就空（Echo 场景）。"""
    from_yaml = bool(settings.name) and "name" in declared
    if from_yaml:
        return Resolved(settings.name, Source.YAML)
    env_name = env_str(MODEL_ENV, "")
    if env_name:
        return Resolved(env_name, Source.ENV)
    return Resolved(env_name, Source.FRAMEWORK)


def _scalar(settings: ModelSettings, declared: set[str], key: str, value: Any) -> Resolved:
    """yaml 里显式声明过就是 yaml，否则是框架默认 —— 这是「未校准」的判据。"""
    return Resolved(value, Source.YAML if key in declared else Source.FRAMEWORK)


def _base(domain: str) -> dict[str, Resolved]:
    """yaml + env + 框架默认三层合成的地板值。"""
    settings = load_model()
    declared = set(settings.model_fields_set)
    values: dict[str, Resolved] = {
        "model": _model_name(settings, declared),
        "max_iters": _scalar(settings, declared, "max_iters", settings.max_iters_for(domain)),
    }
    for key in EDITABLE:
        if key in values:
            continue
        values[key] = _scalar(settings, declared, key, getattr(settings, key))
    return values


def _apply_layer(values: dict[str, Resolved], layer: dict[str, Any] | None, source: Source) -> None:
    """把一层覆盖叠上去。null 表示「该项回落下层」，所以跳过而不是写入。"""
    for key, value in (layer or {}).items():
        if key in values and value is not None:
            values[key] = Resolved(value, source)


def _source_or_default(name: str) -> Source:
    """能力来源字符串 → 枚举。未来新增来源不认识的，退回「框架默认」。

    这里刻意不抛：一次能力合并的未知来源不该让整个参数解析失败，
    界面上显示「未知来源」比 500 好（A44 的另一半）。
    """
    try:
        return Source(name)
    except ValueError:
        return Source.FRAMEWORK


def _apply_capability(values: dict[str, Resolved], capability: CapabilityLookup | None) -> None:
    """把能力合并结果并进 `context_size`，并定下 `context_auto` 的默认值。

    顺序很关键：先定 `context_auto`（它可能来自会话/部署默认，也可能谁都没写），
    再决定要不要用合并值覆盖窗口。`context_auto=false` 时**完全不碰**
    `context_size` —— 用户手填的值哪怕与模型不符也是他的选择，只给警告。
    """
    auto = values["context_auto"].value
    if auto is None:
        auto = capability.default_context_auto() if capability is not None else False
        values["context_auto"] = Resolved(auto, Source.FRAMEWORK)
    if not auto or capability is None:
        return
    provider = str(values["provider"].value or "")
    model = str(values["model"].value or "")
    if not model:
        # 没模型名就没有可查的能力卡；Echo 自检就是这种状态
        return
    try:
        view = capability.capability(provider, model)
    except Exception:  # noqa: BLE001 - 查不到能力不该挡住一次参数解析
        logger.warning("能力卡查询失败，窗口回落到静态值", exc_info=True)
        return
    if view is None:
        return
    values["context_size"] = Resolved(
        view.context_size, _source_or_default(view.source_of("context_size"))
    )


def resolve(
    session: dict[str, Any] | None = None,
    stored: dict[str, Any] | None = None,
    *,
    domain: str = "devops",
    capability: CapabilityLookup | None = None,
) -> dict[str, Resolved]:
    """逐项解析「值 + 来源」。纯函数：三份 dict 进，一份 dict 出，不碰 DB。

    `capability` 省略时行为与改动前完全相同（A35），且 `context_auto` 恒为 false ——
    拿不到合并值就不能声称「跟随模型」，否则是「说了但做不到」。
    """
    values = _base(domain)
    _apply_layer(values, stored, Source.STORED)
    _apply_layer(values, session, Source.SESSION)
    _apply_capability(values, capability)
    return values


def values_of(resolved: dict[str, Resolved]) -> dict[str, Any]:
    """去掉来源，只留值。构造模型 / 校验 / 写 run 记录都用这份。"""
    return {key: item.value for key, item in resolved.items()}


# --- 部署默认（DB）的进程内缓存 ----------------------------------------

_stored_cache: tuple[float, dict[str, Any], int] | None = None


def invalidate() -> None:
    """写入部署默认后清缓存：本进程立刻看到自己的改动，别的进程靠 TTL 收敛。"""
    global _stored_cache, _migrated
    _stored_cache = None
    _migrated = False
    invalidate_config("model")


def _read_stored() -> tuple[dict[str, Any], int]:
    """从 settings 表读部署默认；库不可用时返回空配置（回落 yaml/env）。

    `except Exception` 保留（存储故障不该挡住一次对话），但不再静默：与
    `config.store` 共用一份降级计数，`/health` 的 `config.degraded` 会亮起来。
    旧实现的三种失败语义各说各话（500 / 静默 / 报错），排障时根本分不清是
    「没配」还是「读不到」。
    """
    try:
        saved = load_setting(SETTING_KEY)
    except Exception as exc:  # noqa: BLE001 - 存储故障不该挡住一次对话
        config_health.note_failure("model", f"{type(exc).__name__}: {exc}")
        logger.warning("模型参数库不可读，回落 config/model*.yaml 与环境变量", exc_info=True)
        return {}, 0
    return saved if saved is not None else ({}, 0)


_migrated = False


def _ensure_migrated() -> None:
    """把旧版 `settings['model_config']` 一次性导入 config.db 的 model 域。

    迁移放在读路径是刻意的：老部署升级后第一次读参数就完成迁移，不需要运维
    额外执行命令；只在「config.db 里还没有 model 覆盖」时发生，幂等。
    """
    global _migrated
    if _migrated:
        return
    _migrated = True
    try:
        if raw_overrides("model"):
            return
        legacy, _ = _read_stored_cached(force=True)
        if legacy:
            patch_managed("model", to_store_values(legacy), by="migrate")
            logger.info("已把历史模型默认迁移到 config.db（%d 项）", len(legacy))
    except Exception:  # noqa: BLE001 - 迁移失败仍可按基线运行
        logger.warning("历史模型默认迁移失败，继续使用 yaml/local 基线", exc_info=True)


def _flat_overrides() -> dict[str, Any]:
    """config.db 的覆盖值 → 模型面板的扁平形状。

    两处形状差异在这里一次性抹平，别的层只认面板形状：

    - `name`（存储 / yaml 的字段名）↔ `model`（面板的键名）；
    - `max_iters.default`（存储的点号键）↔ `max_iters`（面板的整数）。
    """
    raw = dict(raw_overrides("model"))
    flat: dict[str, Any] = {}
    for key, value in raw.items():
        if key == "name":
            flat["model"] = value
        elif key == "max_iters.default":
            flat["max_iters"] = value
        else:
            flat[key] = value
    return flat


def to_store_values(values: dict[str, Any]) -> dict[str, Any]:
    """模型面板的扁平值 → config.db 的点号键（写路径调用）。"""
    out = dict(values)
    name = out.pop("model", None)
    if name is not None:
        out["name"] = name
    max_iters = out.pop("max_iters", None)
    if isinstance(max_iters, int):
        out["max_iters.default"] = max_iters
    elif isinstance(max_iters, dict):
        for domain, value in max_iters.items():
            out[f"max_iters.{domain}"] = value
    return out


def file_layer() -> dict[str, Any]:
    """`config/model.local.yaml` 里的覆盖项（手改也生效，低于数据库）。"""
    return file_store.load()


def stored_defaults(*, force: bool = False) -> dict[str, Any]:
    """部署默认参数：数据库覆盖优先，`model.local.yaml` 作为其下的兜底。

    顺序即优先级：`{**file, **db}` —— 文件里的值只有在数据库没写同一键时才生效。
    两者都是「部署默认」，来源统一报 `stored`；两层各自的原始值由 `layers()`
    分别给出，界面能看清到底是哪一层写的。
    """
    _ensure_migrated()
    return {**file_layer(), **_flat_overrides()}


def _read_stored_cached(*, force: bool = False) -> tuple[dict[str, Any], int]:
    """旧版 settings 表：只用于一次性迁移，不再参与运行期解析。"""
    global _stored_cache
    now = time.monotonic()
    if not force and _stored_cache is not None and now - _stored_cache[0] < STORED_TTL_S:
        return _stored_cache[1], _stored_cache[2]
    value, version = _read_stored()
    _stored_cache = (now, value, version)
    return value, version


def stored_version() -> int:
    """部署默认的版本号：与其它运行期域共用 config.db 的版本账本。"""
    _ensure_migrated()
    return raw_version("model")


def stored_db(*, force: bool = False) -> dict[str, Any]:
    """只看数据库层（layers 面板用来区分基线与覆盖）。"""
    _ensure_migrated()
    return _flat_overrides()


def layers(
    session: dict[str, Any] | None = None,
    *,
    domain: str = "devops",
) -> list[dict[str, Any]]:
    """四层原始值，供前端画「这个值到底从哪来」的链路。

    顺序即优先级（高 → 低）；`writable=false` 的层只能改文件或环境变量，
    前端据此把「在文件中修改」的提示指向具体路径。
    """
    base = _base(domain)
    return [
        {"id": "session", "label": "本次会话", "writable": True, "values": dict(session or {})},
        {
            "id": "file",
            "label": "config/model.local.yaml（基线，可手改）",
            "writable": True,
            "path": str(file_store.local_path()),
            "values": file_store.load(),
        },
        {
            "id": "stored",
            "label": "config.db（部署默认，模型抽屉写入）",
            "writable": True,
            "values": stored_db(),
        },
        {
            "id": "base",
            "label": "config/model.yaml / 环境变量 / 框架默认",
            "writable": False,
            "values": values_of(base),
        },
    ]


def sources_of(resolved: dict[str, Resolved]) -> dict[str, str]:
    """只看来源。前端徽标与 `sources` 响应是同一份数据。"""
    return {key: item.source.value for key, item in resolved.items()}
