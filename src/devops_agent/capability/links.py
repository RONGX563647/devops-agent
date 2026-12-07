from __future__ import annotations

import ipaddress
import json
import re
import socket
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from devops_agent.capability.models import CapabilityError

_KINDS = {"skill", "mcp"}
_PREFIX = re.compile(r"^(skill|mcp)\+(.+)$", re.IGNORECASE)
_UA = "devops-agent-capability-link/1.0"


@dataclass(frozen=True, slots=True)
class LinkTarget:
    kind: str
    url: str
    host: str


@dataclass(frozen=True, slots=True)
class McpLinkEntry:
    name: str
    payload: dict[str, object] | None
    error: str = ""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def _blocked(host: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(
        (
            address.is_private,
            address.is_loopback,
            address.is_link_local,
            address.is_reserved,
            address.is_multicast,
            address.is_unspecified,
        )
    )


def _check_host(host: str, port: int) -> None:
    if host == "localhost" or host.endswith(".local") or _blocked(host):
        raise CapabilityError("capability_link_blocked", "链接不能指向内网或本机")
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise CapabilityError("capability_link_failed", f"无法解析主机: {exc}") from exc
    if any(_blocked(str(info[4][0])) for info in infos):
        raise CapabilityError("capability_link_blocked", "链接解析到内网地址")


def validate_public_https(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise CapabilityError("capability_link_invalid", "链接只允许 https")
    if parsed.username or parsed.password:
        raise CapabilityError("capability_link_invalid", "链接不能内嵌账号密码")
    host = (parsed.hostname or "").rstrip(".").lower()
    if not host:
        raise CapabilityError("capability_link_invalid", "链接缺少主机名")
    _check_host(host, parsed.port or 443)
    return url


def classify_link(raw: str) -> LinkTarget:
    text = raw.strip()
    kind = ""
    match = _PREFIX.match(text)
    if match:
        kind = match.group(1).lower()
        text = match.group(2).strip()
    url = validate_public_https(text)
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not kind:
        suffix = parsed.path.lower()
        if suffix.endswith(".zip"):
            kind = "skill"
        elif suffix.endswith(".json"):
            kind = "mcp"
    if kind and kind not in _KINDS:
        raise CapabilityError("capability_link_invalid", "未知链接类型")
    return LinkTarget(kind=kind, url=url, host=host)


def _download(url: str, *, max_bytes: int, timeout: int) -> bytes:
    request = Request(url, headers={"User-Agent": _UA})
    opener = build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            data = bytes(response.read(max_bytes + 1))
    except HTTPError as exc:
        raise CapabilityError("capability_link_failed", f"下载失败: HTTP {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise CapabilityError("capability_link_failed", f"下载失败: {exc}") from exc
    if len(data) > max_bytes:
        raise CapabilityError("capability_limit_exceeded", "链接内容超过体积上限")
    return data


def download_bytes(url: str, *, max_bytes: int, timeout: int) -> bytes:
    validate_public_https(url)
    return _download(url, max_bytes=max_bytes, timeout=timeout)


def sniff_kind(target: LinkTarget, data: bytes) -> str:
    if target.kind:
        return target.kind
    if data.startswith(b"PK\x03\x04"):
        return "skill"
    if data.lstrip().startswith(b"{"):
        return "mcp"
    raise CapabilityError("capability_link_invalid", "无法识别链接内容类型")


def _pairs(value: object, label: str) -> dict[str, str]:
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise CapabilityError("capability_link_invalid", f"{label} 必须是对象")
    return {str(key): str(item) for key, item in value.items()}


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9-]", "-", name.strip().lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:64].rstrip("-")
    if not slug:
        raise CapabilityError("capability_link_invalid", "MCP server 名称不合法")
    return slug


def _remote_payload(name: str, config: dict[str, Any], transport: str) -> dict[str, object]:
    url = str(config.get("url") or "").strip()
    if not url:
        raise CapabilityError("capability_link_invalid", f"{name} 缺少 url")
    validate_public_https(url)
    return {
        "name": _slug(name),
        "description": str(config.get("description") or ""),
        "transport": transport or "http",
        "placement": "remote",
        "url": url,
        "headers": _pairs(config.get("headers"), "headers"),
    }


def _stdio_payload(name: str, config: dict[str, Any]) -> dict[str, object]:
    command = str(config.get("command") or "").strip()
    if not command:
        raise CapabilityError("capability_link_invalid", f"{name} 缺少 command")
    args = config.get("args") or []
    if not isinstance(args, list):
        raise CapabilityError("capability_link_invalid", f"{name} 的 args 必须是数组")
    return {
        "name": _slug(name),
        "description": str(config.get("description") or ""),
        "transport": "stdio",
        "placement": "auto",
        "command": command,
        "args": [str(item) for item in args],
        "env": _pairs(config.get("env"), "env"),
    }


def _server_payload(name: str, config: object) -> dict[str, object]:
    if not isinstance(config, dict):
        raise CapabilityError("capability_link_invalid", f"{name} 配置必须是对象")
    transport = str(config.get("transport") or config.get("type") or "").lower()
    if transport in {"streamable-http", "streamable_http"}:
        transport = "http"
    if config.get("url") or transport in {"http", "sse"}:
        return _remote_payload(name, config, transport)
    if transport not in {"", "stdio"}:
        raise CapabilityError("capability_link_invalid", f"{name} 的传输类型不支持")
    return _stdio_payload(name, config)


def _server_map(data: dict[str, object]) -> list[tuple[str, object]] | None:
    servers = data.get("mcpServers")
    return list(servers.items()) if isinstance(servers, dict) else None


def _list_items(data: list[object]) -> list[tuple[str, object]]:
    return [(str(item.get("name") or ""), item) for item in data if isinstance(item, dict)]


def _config_items(data: object) -> list[tuple[str, object]]:
    if isinstance(data, dict):
        servers = _server_map(data)
        if servers is not None:
            return servers
        return [(str(data.get("name") or "mcp-server"), data)]
    if isinstance(data, list):
        return _list_items(data)
    raise CapabilityError("capability_link_invalid", "MCP 配置必须是对象或数组")


def parse_mcp_config(text: str) -> list[McpLinkEntry]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CapabilityError("capability_link_invalid", f"不是合法 JSON: {exc}") from exc
    items = _config_items(data)
    if not items:
        raise CapabilityError("capability_link_invalid", "MCP 配置里没有 server")
    entries: list[McpLinkEntry] = []
    for name, config in items:
        try:
            payload = _server_payload(name, config)
        except CapabilityError as exc:
            entries.append(McpLinkEntry(name=str(name), payload=None, error=exc.message))
        else:
            entries.append(McpLinkEntry(name=str(payload["name"]), payload=payload))
    return entries
