"""Network policy shared by Streamable HTTP and SSE. Stdio does not use it."""

import os
import re
import secrets
from dataclasses import dataclass, field
from ipaddress import IPv6Address, ip_address

from mcp.server.transport_security import (
    TransportSecurityMiddleware,
    TransportSecuritySettings,
)
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

_LOOPBACK = ("127.0.0.1", "localhost", "[::1]")
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_AUTHORITY = re.compile(rf"({_LABEL}(?:\.{_LABEL})*|\[[a-f0-9:.]+\])(?::([0-9]{{1,5}}))?")


def _entries(name: str) -> list[str]:
    value = os.getenv(name, "")
    if not value:
        return []
    entries = [item.strip().lower() for item in value.split(",")]
    if not all(entries):
        raise ValueError(f"{name} contains an empty entry")
    return entries


def _authority(value: str) -> tuple[str, str | None]:
    match = _AUTHORITY.fullmatch(value)
    if not match or (match[2] and not 1 <= int(match[2]) <= 65535):
        raise ValueError("Expected a hostname or IP with an optional port, without paths or wildcards")
    host = match[1]
    if host.startswith("["):
        IPv6Address(host[1:-1])
    return host, match[2]


@dataclass(frozen=True)
class HTTPSettings:
    host: str
    security: TransportSecuritySettings
    token: str = field(repr=False)

    @classmethod
    def from_env(cls, host: str | None = None) -> "HTTPSettings":
        host = host or os.getenv("BREWFATHER_MCP_BIND_IP") or "127.0.0.1"
        # Compose binds the NAS address on the host. Its internal listener
        # must still use 0.0.0.0. A standalone --host 0.0.0.0 is non-local.
        published = os.getenv("BREWFATHER_MCP_PUBLISHED_IP", host) if host == "0.0.0.0" else host
        address = ip_address("127.0.0.1" if published == "localhost" else published)
        remote = not address.is_loopback
        local = list(_LOOPBACK)
        binding = f"[{address}]" if address.version == 6 else str(address)
        if address.is_loopback and binding not in local:
            local.append(binding)
        hosts = _entries("BREWFATHER_MCP_ALLOWED_HOSTS")
        if not hosts:
            hosts = local.copy()
            if remote and not address.is_unspecified:
                hosts.append(binding)

        allowed_hosts = []
        for value in hosts:
            name, port = _authority(value)
            remote |= name not in local
            allowed_hosts.append(value)
            if not port:
                allowed_hosts.append(f"{name}:*")

        origins = _entries("BREWFATHER_MCP_ALLOWED_ORIGINS")
        for value in origins:
            scheme, _, authority = value.partition("://")
            if scheme not in ("http", "https"):
                raise ValueError("BREWFATHER_MCP_ALLOWED_ORIGINS expects http:// or https:// origins")
            name, _ = _authority(authority)
            remote |= name not in local
        if not origins:
            origins = [f"http://{name}:*" for name in local]

        token = os.getenv("BREWFATHER_MCP_BEARER_TOKEN", "")
        if remote and not token:
            raise ValueError("BREWFATHER_MCP_BEARER_TOKEN is required for non-loopback HTTP access")
        if token and (
            not re.fullmatch(r"[a-zA-Z0-9._~+/-]{32,}=*", token) or token == os.getenv("BREWFATHER_API_KEY")
        ):
            raise ValueError(
                "BREWFATHER_MCP_BEARER_TOKEN must be an independent token of at least 32 characters"
            )

        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=allowed_hosts, allowed_origins=origins
        )
        return cls(host=host, security=security, token=token)


class ValidateHTTPHeaders:
    """Apply the SDK policy before Starlette redirects or reads a request body."""

    def __init__(self, app: ASGIApp, security: TransportSecuritySettings):
        self.app = app
        self.policy = TransportSecurityMiddleware(security)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            error = await self.policy.validate_request(Request(scope))
            if error is not None:
                await error(scope, receive, send)
                return
        await self.app(scope, receive, send)


class BearerAuth:
    """Authenticate before any routing, session creation or request body parsing."""

    def __init__(self, app: ASGIApp, settings: HTTPSettings):
        self.app = app
        self._token = settings.token.encode("ascii")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = scope["headers"]
            values = [value for key, value in headers if key.lower() == b"authorization"]
            scheme, _, supplied = values[0].partition(b" ") if len(values) == 1 else (b"", b"", b"")
            if scheme.lower() != b"bearer" or not secrets.compare_digest(supplied.lstrip(b" "), self._token):
                response = PlainTextResponse(
                    "Unauthorized",
                    status_code=401,
                    headers={
                        "WWW-Authenticate": 'Bearer realm="brewfather-mcp"',
                        "Cache-Control": "no-store",
                    },
                )
                await response(scope, receive, send)
                return
            # The MCP handlers and Brewfather client have no use for this credential.
            scope = {**scope, "headers": [(k, v) for k, v in headers if k.lower() != b"authorization"]}
        await self.app(scope, receive, send)
