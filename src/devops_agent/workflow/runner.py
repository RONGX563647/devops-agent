from __future__ import annotations

import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Protocol

_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

_ALLOWED_SCHEMES = frozenset({"http"})


def probe_allowed(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in _ALLOWED_SCHEMES:
        return False
    return (parsed.hostname or "") in _ALLOWED_HOSTS


class DeploymentRunner(Protocol):
    def verify(self, url: str, *, attempts: int = 3, timeout_s: float = 2.0) -> dict[str, Any]: ...


def _status_code(error: urllib.error.HTTPError) -> int:
    return int(error.code)


class LocalProbeRunner:
    def __init__(self, *, interval_s: float = 0.0) -> None:
        self._interval_s = interval_s

    def verify(self, url: str, *, attempts: int = 3, timeout_s: float = 2.0) -> dict[str, Any]:
        if not probe_allowed(url):
            return {
                "ok": False,
                "attempts": 0,
                "status_code": None,
                "note": "probe_target_not_allowed",
            }
        return self._probe(url, max(1, attempts), timeout_s)

    def _probe(self, url: str, attempts: int, timeout_s: float) -> dict[str, Any]:
        last_code: int | None = None
        note = ""
        for index in range(1, attempts + 1):
            ok, last_code, note = self._once(url, timeout_s)
            if ok:
                return {"ok": True, "attempts": index, "status_code": last_code, "note": ""}
            if index < attempts and self._interval_s:
                time.sleep(self._interval_s)
        return {"ok": False, "attempts": attempts, "status_code": last_code, "note": note}

    def _once(self, url: str, timeout_s: float) -> tuple[bool, int | None, str]:
        request = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                code = int(response.status)
                return 200 <= code < 300, code, "" if code < 300 else f"http_{code}"
        except urllib.error.HTTPError as exc:
            return False, _status_code(exc), f"http_{_status_code(exc)}"
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return False, None, f"probe_failed:{type(exc).__name__}"


__all__ = ["DeploymentRunner", "LocalProbeRunner", "probe_allowed"]
