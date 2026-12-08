from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urljoin

import httpx

from devops_agent.workflow.models import DeployRecord, HealthProbe, WorkflowError
from devops_agent.workflow.service import WorkflowService
from devops_agent.workflow.states import DeployStatus, HealthState

_DEFAULT_PATH = "/health"
_DEFAULT_TIMEOUT_S = 3.0
_OK_STATUSES = frozenset({200, 204})
_NO_ROLLBACK_POINT = "没有可用回滚点，需人工介入"


@dataclass(frozen=True, slots=True)
class HealthCheck:
    deploy: DeployRecord
    probe: HealthProbe
    state: HealthState
    evidence_id: str
    diagnosis_id: str
    suggestion: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "deploy": self.deploy.to_dict(),
            "probe": self.probe.to_dict(),
            "health_state": self.state.value,
            "evidence_id": self.evidence_id,
            "diagnosis_id": self.diagnosis_id,
            "suggestion": self.suggestion,
        }


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def resolve_url(base_url: str, path: str) -> str:
    base = base_url.strip()
    if not base:
        return ""
    target = path.strip() or _DEFAULT_PATH
    return urljoin(base.rstrip("/") + "/", target.lstrip("/"))


class HealthService:
    def __init__(
        self,
        service: WorkflowService,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._service = service
        self._transport = transport

    def probe(self, url: str, *, timeout_s: float = _DEFAULT_TIMEOUT_S) -> HealthProbe:
        if not url:
            return HealthProbe(
                healthy=False,
                status_code=0,
                latency_ms=0,
                url="",
                detail="未配置探活地址",
            )
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=timeout_s, transport=self._transport) as client:
                response = client.get(url)
        except httpx.TimeoutException:
            return self._failure(url, started, "探活超时")
        except httpx.HTTPError as exc:
            return self._failure(url, started, f"{type(exc).__name__}: {exc}")
        latency_ms = int((time.perf_counter() - started) * 1000)
        healthy = response.status_code in _OK_STATUSES
        detail = "ok" if healthy else (response.text.strip()[:200] or "非 2xx 响应")
        return HealthProbe(
            healthy=healthy,
            status_code=response.status_code,
            latency_ms=latency_ms,
            url=url,
            detail=detail,
        )

    def _failure(self, url: str, started: float, detail: str) -> HealthProbe:
        return HealthProbe(
            healthy=False,
            status_code=0,
            latency_ms=int((time.perf_counter() - started) * 1000),
            url=url,
            detail=detail,
        )

    def check(
        self,
        deploy_id: str,
        *,
        base_url: str = "",
        path: str = "",
        timeout_s: float = _DEFAULT_TIMEOUT_S,
    ) -> HealthCheck:
        deploy = self._service.deploys().get(deploy_id)
        target = (path or deploy.health_path or _DEFAULT_PATH).strip() or _DEFAULT_PATH
        url = resolve_url(base_url, target)
        probe = self.probe(url, timeout_s=timeout_s)
        state = self._state(deploy, probe, url)
        checked_at = _now()
        updated = self._settle(deploy, state, target, checked_at)
        evidence_id = self._evidence(updated, probe, target, state, checked_at)
        diagnosis = self._diagnosis(probe, state)
        diagnosis_id = "" if not diagnosis else self._diagnosis_artifact(updated, diagnosis)
        return HealthCheck(
            deploy=self._service.deploys().get(deploy_id),
            probe=probe,
            state=state,
            evidence_id=evidence_id,
            diagnosis_id=diagnosis_id,
            suggestion=self._suggestion(updated, state),
        )

    def _state(self, deploy: DeployRecord, probe: HealthProbe, url: str) -> HealthState:
        if not url:
            return HealthState.SKIPPED
        if deploy.status is DeployStatus.FAILED:
            return HealthState.SKIPPED
        return HealthState.PASSING if probe.healthy else HealthState.FAILING

    def _settle(
        self,
        deploy: DeployRecord,
        state: HealthState,
        path: str,
        checked_at: str,
    ) -> DeployRecord:
        if state is HealthState.PASSING and deploy.status is DeployStatus.DEPLOYING:
            deploy = self._service.deploys().succeed(deploy.id)
        try:
            return self._service.deploys().record_health(
                deploy.id, state=state.value, path=path, checked_at=checked_at
            )
        except ValueError as exc:
            raise WorkflowError("workflow_deploy_not_found", "部署单不存在", 404) from exc

    def _evidence(
        self,
        deploy: DeployRecord,
        probe: HealthProbe,
        path: str,
        state: HealthState,
        checked_at: str,
    ) -> str:
        body = _canonical(
            {
                "deploy_id": deploy.id,
                "run_id": deploy.run_id,
                "env": deploy.env.value,
                "commit": deploy.commit,
                "health_path": path,
                "health_state": state.value,
                "url": probe.url,
                "status_code": probe.status_code,
                "latency_ms": probe.latency_ms,
                "healthy": probe.healthy,
                "detail": probe.detail,
                "checked_at": checked_at,
            }
        )
        artifact = self._service.append_artifact(
            deploy.run_id, "", "evidence", sha256=_sha256(body), summary=probe.evidence()
        )
        return artifact.id

    def _diagnosis_artifact(self, deploy: DeployRecord, text: str) -> str:
        artifact = self._service.append_artifact(
            deploy.run_id, "", "report", sha256=_sha256(text), summary=text
        )
        return artifact.id

    def _suggestion(self, deploy: DeployRecord, state: HealthState) -> str:
        if state is HealthState.PASSING:
            return ""
        if state is HealthState.SKIPPED:
            return "探活未执行：部署环境未提供可访问的探活地址；补齐探活基址后重试。"
        target = self._rollback_target(deploy)
        if target is not None:
            return (
                f"建议回滚到部署单 {target.id}（提交 {target.commit}）；"
                "执行前需通过 deploy_gate 审批。"
            )
        return f"建议人工排查后重试；{_NO_ROLLBACK_POINT}。"

    def _rollback_target(self, deploy: DeployRecord) -> DeployRecord | None:
        if not deploy.rollback_point:
            return None
        try:
            return self._service.deploys().get(deploy.rollback_point)
        except WorkflowError:
            return None

    def _diagnosis(self, probe: HealthProbe, state: HealthState) -> str:
        if state is HealthState.PASSING:
            return ""
        if state is HealthState.SKIPPED:
            return "探活未执行：部署环境未提供可访问的探活地址，无法判定部署健康度。"
        if probe.status_code == 0:
            cause = f"探活请求未得到响应（{probe.detail}）"
        elif probe.status_code >= 500:
            cause = f"服务端错误 HTTP {probe.status_code}"
        elif probe.status_code >= 400:
            cause = f"探活路径不可用 HTTP {probe.status_code}（检查 health_path）"
        else:
            cause = f"探活状态异常 HTTP {probe.status_code}"
        return (
            f"探活失败：{cause}。请检查部署日志、端口占用与依赖启动顺序，"
            "确认最近一次提交的改动是否影响该路径。"
        )


__all__ = ["HealthCheck", "HealthService", "resolve_url"]
