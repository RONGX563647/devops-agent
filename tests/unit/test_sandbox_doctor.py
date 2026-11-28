"""执行面诊断：只读检查项的 pass / fail / skip 三态与修复建议。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from devops_agent.config import SandboxPolicy
from devops_agent.execution import doctor
from devops_agent.execution.doctor import run_checks


def _by_id(payload: dict) -> dict[str, dict]:
    return {item["id"]: item for item in payload["checks"]}


def test_missing_cli_skips_daemon_and_image(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda _name: object())
    payload = run_checks(SandboxPolicy(mode="local"))
    checks = _by_id(payload)
    assert checks["docker_cli"]["status"] == "fail"
    assert checks["docker_cli"]["fix"]
    assert checks["docker_daemon"]["status"] == "skip"
    assert checks["docker_image"]["status"] == "skip"
    assert "checked_at" in payload


def test_daemon_failure_has_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: "/usr/bin/docker")
    monkeypatch.setattr(
        doctor, "docker_available", lambda: (False, "docker_unavailable: Cannot connect")
    )
    checks = _by_id(run_checks(SandboxPolicy(mode="docker")))
    assert checks["docker_daemon"]["status"] == "fail"
    assert "Cannot connect" in checks["docker_daemon"]["detail"]
    assert checks["docker_image"]["status"] == "skip"


def test_image_present_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: "/usr/bin/docker")
    monkeypatch.setattr(doctor, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(
        doctor.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    checks = _by_id(run_checks(SandboxPolicy(mode="docker")))
    assert checks["docker_image"]["status"] == "pass"


def test_missing_image_suggests_pull(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: "/usr/bin/docker")
    monkeypatch.setattr(doctor, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(
        doctor.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=1, stdout="", stderr="no such image"),
    )
    policy = SandboxPolicy(mode="docker", docker={"base_image": "python:3.11-slim"})
    checks = _by_id(run_checks(policy))
    assert checks["docker_image"]["status"] == "fail"
    assert checks["docker_image"]["fix"] == "docker pull python:3.11-slim"


def test_opensandbox_package_and_domain_states(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda _name: None)
    missing = _by_id(run_checks(SandboxPolicy(mode="local")))
    assert missing["osb_package"]["status"] == "fail"
    assert missing["osb_package"]["fix"]
    # 不使用该模式时，空 domain 是 skip 而不是失败
    assert missing["osb_domain"]["status"] == "skip"

    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda _name: object())
    configured = _by_id(run_checks(SandboxPolicy(mode="opensandbox")))
    assert configured["osb_package"]["status"] == "pass"
    assert configured["osb_domain"]["status"] == "fail"
    assert configured["osb_domain"]["fix"]
