from __future__ import annotations

import ipaddress
import socket
import ssl
import urllib.parse
import urllib.request
from typing import Any, Final

from devops_agent.config import InputPolicy, load_input

_TEXTUAL_PREFIXES: Final = ("text/", "application/json", "application/xml", "application/xhtml+xml")
_TEXTUAL_HINTS: Final = ("javascript", "x-www-form-urlencoded")


def reason_of(reason: object) -> str:
    if isinstance(reason, socket.gaierror):
        return "DNS 解析失败"
    if isinstance(reason, ssl.SSLError):
        return "TLS 握手失败"
    if isinstance(reason, TimeoutError):
        return "连接超时"
    return " ".join(str(reason).split())[:80]


def is_textual(content_type: str) -> bool:
    if not content_type:
        return True
    head = content_type.split(";")[0].strip().lower()
    if head.startswith(_TEXTUAL_PREFIXES):
        return True
    return any(hint in head for hint in _TEXTUAL_HINTS)


def is_blocked(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return any(
        (
            not address.is_global,
            address.is_private,
            address.is_loopback,
            address.is_link_local,
            address.is_reserved,
            address.is_multicast,
        )
    )


def resolve_addresses(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"DNS 解析失败：{host}") from exc
    return [str(info[4][0]) for info in infos]


def split_url(url: str) -> tuple[str, str, int]:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ValueError(f"仅支持 http/https，收到 {parts.scheme or '空 scheme'}")
    host = parts.hostname
    if not host:
        raise ValueError("URL 缺少主机名")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return parts.scheme, host, port


def guard_host(host: str, port: int, policy: InputPolicy) -> None:
    if policy.allowed_ports and port not in policy.allowed_ports:
        raise ValueError(f"端口 {port} 不在允许列表 {sorted(policy.allowed_ports)}")
    lowered = host.lower()
    if lowered in {item.lower() for item in policy.denied_hosts}:
        raise ValueError(f"域名被拒绝：{host}")
    allowed = {item.lower() for item in policy.allowed_hosts}
    if allowed and lowered not in allowed:
        raise ValueError(f"域名不在允许列表：{host}")


def guard_address(host: str, port: int, policy: InputPolicy) -> None:
    if policy.allow_private_addresses:
        return
    for raw in resolve_addresses(host, port):
        address = ipaddress.ip_address(raw)
        if is_blocked(address):
            raise ValueError(f"拒绝访问非公网地址：{address}")


def guard_url(url: str, policy: InputPolicy) -> None:
    _scheme, host, port = split_url(url)
    guard_host(host, port, policy)
    guard_address(host, port, policy)


class GuardedRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, policy: InputPolicy) -> None:
        self._policy = policy
        self._hops = 0

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        self._hops += 1
        if self._hops > self._policy.max_redirects:
            raise ValueError(f"重定向超过 {self._policy.max_redirects} 跳，已停止")
        guard_url(newurl, self._policy)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_text(url: str) -> str:
    policy = load_input()
    guard_url(url, policy)
    opener = urllib.request.build_opener(GuardedRedirect(policy))
    request = urllib.request.Request(url, headers={"User-Agent": "devops-agent/0.1"})
    with opener.open(request, timeout=policy.fetch_timeout_seconds) as resp:  # noqa: S310
        content_type = (resp.headers.get("Content-Type") or "").strip().lower()
        raw: bytes = resp.read(policy.fetch_max_bytes)
    if not is_textual(content_type):
        raise ValueError(f"非文本内容（{content_type.split(';')[0]}）")
    return raw.decode("utf-8", errors="replace")
