from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from devops_agent.config import (
    GatewayPolicy,
    GatewayStreamPolicy,
    env_dynamic,
    env_str,
    load_gateway,
)
from devops_agent.conversation.ports import AgentRuntime, EchoRuntime
from devops_agent.conversation.runtime.assembly import (
    build_agentscope_runtime,
    resolved_model_values,
)
from devops_agent.execution import describe_failure
from devops_agent.execution import report as subprocess_report
from devops_agent.model import DEFAULT_ID, get_catalog
from devops_agent.tooling import missing_tools

logger = logging.getLogger(__name__)


KIND_ECHO = "echo"
KIND_AGENTSCOPE = "agentscope"

CODE_NO_CREDENTIALS = "no_model_credentials"
NOTICE_NO_CREDENTIALS = "未配置模型凭据（DEVOPS_AGENT_API_KEY），当前回复只是回显输入，不会调用模型"


WORKERS_ENVS: tuple[str, ...] = ("WEB_CONCURRENCY", "UVICORN_WORKERS")
NOTICE_MULTI_WORKER = (
    "检测到多 worker：会话锁与 Agent 实例是进程内的，同一会话可能并发写 session_states。"
    "请固定单 worker，或在接入 DB 会话租约前不要横向扩展。"
)


def _configure_catalog() -> None:
    try:
        from devops_agent.model import configure

        configure()
    except Exception:  # noqa: BLE001 - 模型目录坏了不该拦住进程
        logger.exception("模型目录初始化失败，窗口回落到静态配置")


def select_runtime(execution: Any | None = None) -> AgentRuntime:
    _configure_catalog()
    if Settings().has_credentials():
        return build_agentscope_runtime(execution=execution)
    return EchoRuntime()


def pick_runtime(execution: Any | None = None) -> AgentRuntime:
    try:
        return select_runtime(execution)
    except Exception:  # noqa: BLE001 - 任何装配失败都不该拦住进程
        logger.exception("运行时装配失败，降级为 Echo；对话不会调用模型")
        return EchoRuntime()


def load_settings() -> Settings:
    try:
        return Settings.load()
    except Exception:  # noqa: BLE001 - 策略读不到不该拦住进程
        logger.exception("网关策略加载失败，使用代码默认值")
        return Settings()


def _resolved_values() -> dict[str, object]:
    return resolved_model_values(Settings().domain())


def _effective_model() -> str:
    try:
        values = _resolved_values()
        name = str(values.get("model") or "")
        provider = str(values.get("provider") or "")
        if provider and provider != DEFAULT_ID:
            return f"{provider}/{name}"
        return name
    except Exception:  # noqa: BLE001 - 自述失败不该让 /health 500
        logger.warning("读取生效模型名失败，回落环境变量", exc_info=True)
        return Settings().model()


def _as_int(value: object) -> int:
    return int(value) if isinstance(value, (int, float)) else 0


def model_status() -> dict[str, object]:
    try:
        values = _resolved_values()
        catalog = get_catalog()
        registry = catalog.registry

        provider = str(values.get("provider") or "") or registry.default_id
        spec = registry.get(provider)
        return {
            "provider": spec.id,
            "name": str(values.get("model") or ""),
            "kind": spec.kind,
            "context_size": _as_int(values.get("context_size")),
            "context_auto": bool(values.get("context_auto")),
            "catalog": catalog.status(),
        }
    except Exception:  # noqa: BLE001 - 目录读不到时仍要能说明「没读到」
        logger.warning("模型目录自述失败", exc_info=True)
        return {
            "provider": "",
            "name": "",
            "kind": "",
            "context_size": 0,
            "context_auto": False,
            "catalog": {},
        }


def _worker_count() -> int:
    for name in WORKERS_ENVS:
        raw = env_dynamic(name, "").strip()
        if not raw:
            continue
        try:
            return max(1, int(raw))
        except ValueError:
            continue
    return 1


def concurrency_status() -> dict[str, object]:
    workers = _worker_count()
    safe = workers <= 1
    return {
        "mode": "single_process" if safe else "multi_process",
        "workers": workers,
        "safe": safe,
        "notice": "" if safe else NOTICE_MULTI_WORKER,
    }


def warn_concurrency() -> None:
    status = concurrency_status()
    if not status["safe"]:
        logger.warning("%s", status["notice"])


def describe_runtime(runtime: AgentRuntime) -> dict[str, str]:
    if isinstance(runtime, EchoRuntime):
        return {
            "kind": KIND_ECHO,
            "model": "",
            "code": CODE_NO_CREDENTIALS,
            "notice": NOTICE_NO_CREDENTIALS,
        }
    return {"kind": KIND_AGENTSCOPE, "model": _effective_model(), "code": "", "notice": ""}


def warn_missing_tools() -> None:
    missing = missing_tools()
    if missing:
        logger.warning(
            "外部依赖缺失，以下工具会持续失败：%s；安装方式见 GET /api/tools/preflight",
            ", ".join(missing),
        )


def warn_memory_backend() -> None:
    from devops_agent.memory import memory_status

    status = memory_status()
    if status.get("reason"):
        logger.warning(
            "长期记忆降级：requested=%s effective=%s（%s）",
            status.get("requested", ""),
            status.get("effective", ""),
            status["reason"],
        )


def describe_sandbox(state: Any) -> dict[str, Any]:
    manager = getattr(state, "sandbox_manager", None)
    execution = getattr(state, "execution", None)
    error = getattr(state, "sandbox_error", None)
    if manager is not None:
        payload: dict[str, Any] = dict(manager.status())
    else:
        mode = execution.mode if execution is not None else "local"
        payload = {
            "mode": mode,
            "effective": mode,
            "provider": mode,
            "degraded": False,
            "reason": "",
            "workspace_id": "",
            "sandbox_id": execution.sandbox_id if execution is not None else "",
            "image": "",
            "host_workdir": str(execution.host_workdir) if execution is not None else "",
            "tool_workdir": execution.tool_workdir if execution is not None else "",
            "containers": 0,
            "init_ms": execution.init_ms if execution is not None else 0,
            "reused": None,
            "bootstrap_skipped": None,
        }
    if error is not None:
        message = getattr(error, "message", "") or ""
        code = getattr(error, "code", "sandbox_unavailable")
        payload.update(describe_failure(code, message))
        payload["state"] = "failed"
        payload["degraded"] = True
        payload["reason"] = f"{code}: {message}".strip(": ")

    payload["subprocess"] = subprocess_report()
    return payload


def warn_runtime(runtime: AgentRuntime) -> None:
    status = describe_runtime(runtime)
    if status["kind"] == KIND_ECHO:
        logger.warning("%s", status["notice"])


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
