from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from devops_agent.workflow.runner import LocalProbeRunner, probe_allowed


class _OkHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class _FlakyHandler(BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self) -> None:  # noqa: N802
        type(self).hits += 1
        code = 503 if type(self).hits < 2 else 200
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture()
def server() -> Iterator[str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _OkHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = httpd.server_address[0], httpd.server_address[1]
        yield f"http://{host}:{port}/health"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


@pytest.fixture()
def flaky_server() -> Iterator[str]:
    _FlakyHandler.hits = 0
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FlakyHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = httpd.server_address[0], httpd.server_address[1]
        yield f"http://{host}:{port}/health"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def test_probe_allowed_only_for_local_hosts() -> None:
    assert probe_allowed("http://127.0.0.1:8080/health") is True
    assert probe_allowed("http://localhost:8080/health") is True
    assert probe_allowed("http://example.com/health") is False
    assert probe_allowed("https://127.0.0.1:8080/health") is False
    assert probe_allowed("file:///etc/passwd") is False


def test_remote_host_rejected_without_network_call() -> None:
    report = LocalProbeRunner().verify("http://example.com/health")
    assert report["ok"] is False
    assert report["note"] == "probe_target_not_allowed"
    assert report["status_code"] is None
    assert report["attempts"] == 0


def test_local_server_probe_succeeds(server: str) -> None:
    report = LocalProbeRunner().verify(server, attempts=3, timeout_s=2.0)
    assert report["ok"] is True
    assert report["attempts"] == 1
    assert report["status_code"] == 200


def test_retry_counts_attempts_until_ok(flaky_server: str) -> None:
    report = LocalProbeRunner().verify(flaky_server, attempts=3, timeout_s=2.0)
    assert report["ok"] is True
    assert report["attempts"] == 2
    assert report["status_code"] == 200
    assert _FlakyHandler.hits == 2


def test_attempts_exhausted_reports_failure(flaky_server: str) -> None:
    report = LocalProbeRunner().verify(flaky_server, attempts=1, timeout_s=2.0)
    assert report["ok"] is False
    assert report["attempts"] == 1
    assert report["status_code"] == 503


def test_connection_refused_returns_false_not_raise() -> None:
    report = LocalProbeRunner().verify("http://127.0.0.1:1/health", attempts=1, timeout_s=0.2)
    assert report["ok"] is False
    assert report["status_code"] is None
    assert str(report["note"]).startswith("probe_failed:")
