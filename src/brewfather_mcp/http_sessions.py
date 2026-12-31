"""Deletion confirmation state for Streamable HTTP clients."""

import secrets
import time
from collections import OrderedDict

from mcp.server.mcpserver import Context
from mcp.types.version import HANDSHAKE_PROTOCOL_VERSIONS
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .api import BrewfatherClient
from .deletions import CONFIRMATION_SECONDS, DeletionSession, Resource
from .errors import InvalidData


class HTTPDeletionSessions:
    """Keep /mcp previews separate even though the SDK shares its lifespan."""

    COOKIE = "brewfather_preview"
    MAX_SESSIONS = 128

    def __init__(self, app: ASGIApp, client: BrewfatherClient):
        self.client = client
        self.app = app
        self.sessions: OrderedDict[tuple[str, str], tuple[float, DeletionSession]] = OrderedDict()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != "/mcp":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        request.state.deletion_sessions = self

        async def send_with_cookie(message: Message) -> None:
            if message["type"] == "http.response.start" and (
                cookie := getattr(request.state, "preview_cookie", None)
            ):
                message["headers"].append((b"set-cookie", cookie))
            await send(message)

        await self.app(scope, receive, send_with_cookie)

    def _evict_oldest(self) -> None:
        _, (_, session) = self.sessions.popitem(last=False)
        session.invalidate()

    def _key(self, ctx: Context, preview: bool) -> tuple[str, str]:
        request = ctx.request_context.request
        if ctx.protocol_version in HANDSHAKE_PROTOCOL_VERSIONS:
            # Only the handshake path validates the session ID before dispatch.
            return ("session", request.headers["mcp-session-id"])

        # Modern HTTP has no MCP session. Only reuse a cookie we issued,
        # never a caller-selected value or a supplied Mcp-Session-Id.
        key = ("cookie", request.cookies.get(self.COOKIE, ""))
        if preview:
            if key not in self.sessions:
                key = ("cookie", secrets.token_urlsafe(32))
            response = Response()
            response.set_cookie(
                self.COOKIE,
                key[1],
                max_age=CONFIRMATION_SECONDS,
                path="/mcp",
                secure=request.url.scheme == "https",
                httponly=True,
                samesite="strict",
            )
            request.state.preview_cookie = response.headers["set-cookie"].encode("latin-1")
        return key

    async def run(
        self, ctx: Context, resource: Resource, target_id: str, confirm: bool, token: str | None
    ) -> dict:
        now = time.monotonic()
        while self.sessions and next(iter(self.sessions.values()))[0] <= now:
            self._evict_oldest()

        preview = not confirm and token is None
        key = self._key(ctx, preview)
        if not preview:
            if key not in self.sessions:
                raise InvalidData(
                    "No preview for this session. Keep the same MCP session or HTTP cookies and preview again."
                )
            return await self.sessions[key][1].run(resource, target_id, confirm, token)

        # Reserve before awaiting so concurrent previews share a generation
        # counter. Start the full confirmation window once the read succeeds.
        entry = self.sessions.pop(key, None)
        session = entry[1] if entry else DeletionSession(self.client)
        self.sessions[key] = (now + CONFIRMATION_SECONDS, session)
        if len(self.sessions) > self.MAX_SESSIONS:
            self._evict_oldest()
        result = await session.run(resource, target_id)
        self.sessions[key] = (time.monotonic() + CONFIRMATION_SECONDS, session)
        self.sessions.move_to_end(key)
        return result
