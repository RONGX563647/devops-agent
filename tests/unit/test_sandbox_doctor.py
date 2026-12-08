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

    assert missing["osb_domain"]["status"] == "skip"

    assert missing["osb_endpoint"]["status"] == "skip"

    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda _name: object())
    configured = _by_id(run_checks(SandboxPolicy(mode="opensandbox")))
    assert configured["osb_package"]["status"] == "pass"
    assert configured["osb_domain"]["status"] == "fail"
    assert configured["osb_domain"]["fix"]


@pytest.mark.parametrize("mode", ["local", "docker"])
def test_opensandbox_endpoint_skipped_outside_opensandbox_mode(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda _name: object())

    def unexpected(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("非 OpenSandbox 模式不应探测服务端")

    monkeypatch.setattr(doctor.httpx, "Client", unexpected)
    policy = SandboxPolicy(
        mode=mode,
        opensandbox={"domain": "127.0.0.1:8080", "protocol": "http"},
    )
    checks = _by_id(run_checks(policy))
    assert checks["osb_endpoint"]["status"] == "skip"
    assert mode in checks["osb_endpoint"]["detail"]


def test_opensandbox_endpoint_reports_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda _name: object())

    def boom(*_args: object, **_kwargs: object) -> object:
        raise doctor.httpx.ConnectError("All connection attempts failed")

    monkeypatch.setattr(doctor.httpx, "Client", boom)
    policy = SandboxPolicy(
        mode="opensandbox",
        opensandbox={"domain": "127.0.0.1:8080", "protocol": "http"},
    )
    checks = _by_id(run_checks(policy))
    assert checks["osb_endpoint"]["status"] == "fail"
    assert "All connection attempts failed" in checks["osb_endpoint"]["detail"]
    assert "opensandbox-server" in checks["osb_endpoint"]["fix"]


def test_opensandbox_endpoint_reports_port_taken_by_another_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda _name: object())

    class _Response:
        status_code = 404
        text = "<html><head><title>WordPress</title></head></html>"

    class _Client:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def __enter__(self) -> _Client:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def get(self, url: str) -> _Response:
            assert url.endswith("/health")
            return _Response()

    monkeypatch.setattr(doctor.httpx, "Client", _Client)
    policy = SandboxPolicy(
        mode="opensandbox",
        opensandbox={"domain": "127.0.0.1:8080", "protocol": "http"},
    )
    checks = _by_id(run_checks(policy))
    assert checks["osb_endpoint"]["status"] == "fail"
    assert "不是 OpenSandbox" in checks["osb_endpoint"]["detail"]
    assert "占用" in checks["osb_endpoint"]["fix"]


def test_opensandbox_endpoint_reports_healthy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    monkeypatch.setattr(doctor.importlib.util, "find_spec", lambda _name: object())

    class _Response:
        status_code = 200
        text = '{"status":"healthy"}'

    class _Client:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def __enter__(self) -> _Client:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def get(self, url: str) -> _Response:
            assert url.endswith("/health")
            return _Response()

    monkeypatch.setattr(doctor.httpx, "Client", _Client)
    policy = SandboxPolicy(
        mode="opensandbox",
        opensandbox={"domain": "127.0.0.1:8080", "protocol": "http"},
    )
    checks = _by_id(run_checks(policy))
    assert checks["osb_endpoint"]["status"] == "pass"
