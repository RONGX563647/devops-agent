"""能力链接导入（SPEC-0025）—— 只接受 HTTPS，下载与解析都不执行内容。

链接形如 `skill+https://…zip`、`mcp+https://…json`；普通 HTTPS 按内容识别。
安全边界：

- 只允许 https，拒绝带凭据的 URL、私网/回环/链路本地地址（防 SSRF）；
- 不跟随重定向，避免「公网 302 到内网」；
- 下载体积受 `max_bytes` 限制，解析后交给既有导入校验（zip-slip / SKILL.md）；
- MCP 配置里的远程 URL 同样过公网校验，stdio 命令由 `allow_local_exec` 决定。
"""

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
    """一次链接导入的目标；`kind` 为空表示按内容识别。"""

    kind: str
    url: str
    host: str


@dataclass(frozen=True, slots=True)
class McpLinkEntry:
    """MCP 配置里的一个 server；`error` 非空时只跳过该项。"""

    name: str
    payload: dict[str, object] | None
    error: str = ""


class _NoRedirect(HTTPRedirectHandler):
    """禁止重定向：公网 URL 302 到内网是 SSRF 的常见绕过。"""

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
    """私网 / 回环 / 链路本地 / 保留 / 组播地址一律拒绝。"""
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
    """拒绝本机名与解析到内网的主机（含 DNS rebinding 的常见结果）。"""
    if host == "localhost" or host.endswith(".local") or _blocked(host):
        raise CapabilityError("capability_link_blocked", "链接不能指向内网或本机")
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise CapabilityError("capability_link_failed", f"无法解析主机: {exc}") from exc
    if any(_blocked(str(info[4][0])) for info in infos):
        raise CapabilityError("capability_link_blocked", "链接解析到内网地址")


def validate_public_https(url: str) -> str:
    """校验并返回 HTTPS URL；任何非公网目标都抛 `capability_link_blocked`。"""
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
    """解析 `skill+` / `mcp+` 前缀与 URL；未声明类型时按扩展名给提示。"""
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
    """下载链接内容；DNS 与 HTTP 都是阻塞调用，调用方放线程里跑。"""
    validate_public_https(url)
    return _download(url, max_bytes=max_bytes, timeout=timeout)


def sniff_kind(target: LinkTarget, data: bytes) -> str:
    """没写前缀时按内容识别：zip 魔数或 JSON 对象。"""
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
    """远程 MCP：必须有 https URL，并过公网校验。"""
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
    """本地 stdio：只收敛参数，能否执行由 `allow_local_exec` 决定。"""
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
    """把 Claude Desktop 风格的 server 配置收敛成 McpBody 字段。"""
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


def _config_items(data: object) -> list[tuple[str, object]]:
    """接受 mcpServers 映射、server 数组或单个 server 对象。"""
    if isinstance(data, dict) and isinstance(data.get("mcpServers"), dict):
        return list(data["mcpServers"].items())
    if isinstance(data, list):
        return [(str(item.get("name") or ""), item) for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        return [(str(data.get("name") or "mcp-server"), data)]
    raise CapabilityError("capability_link_invalid", "MCP 配置必须是对象或数组")


def parse_mcp_config(text: str) -> list[McpLinkEntry]:
    """解析 `{"mcpServers": {...}}`、单个 server 或 server 数组。"""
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
