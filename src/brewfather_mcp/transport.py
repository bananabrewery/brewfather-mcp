"""HTTP policy shared by all sessions of a Brewfather client."""

import asyncio
import math
import os
import time
from collections import deque
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import timezone
from email.utils import parsedate_to_datetime
from enum import StrEnum

import httpx


class AccessMode(StrEnum):
    READONLY = "readonly"
    READWRITE = "readwrite"
    FULL = "full"

    @classmethod
    def from_env(cls):
        try:
            return cls(os.getenv("BREWFATHER_MCP_MODE", "readwrite").strip().lower())
        except ValueError:
            raise ValueError("BREWFATHER_MCP_MODE must be readonly, readwrite or full") from None

    def allows(self, method: str) -> bool:
        if method == "GET":
            return True
        if method == "DELETE":
            return self == self.FULL
        return method in {"PATCH", "POST", "PUT"} and self != self.READONLY


class RateLimitError(RuntimeError):
    def __init__(self, seconds: float):
        self.retry_after = math.ceil(seconds)
        super().__init__(f"Brewfather rate limit reached. Retry in {self.retry_after} seconds.")


def retry_delay(header: str | None) -> float:
    """Parse Retry-After as either seconds or an HTTP date."""
    if header:
        try:
            if header.strip().isdecimal():
                seconds = float(header)
                if math.isfinite(seconds):
                    return seconds
            date = parsedate_to_datetime(header)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            return max(0, date.timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            pass
    return 60


class BrewfatherTransport:
    HOURLY_LIMIT = 500
    MAX_RETRY_WAIT = 5

    def __init__(self, auth: httpx.BasicAuth):
        self.mode = AccessMode.from_env()
        self.auth = auth
        self._client = ContextVar[httpx.AsyncClient | None]("brewfather_http", default=None)
        self._requests: deque[float] = deque()
        self._blocked_until = 0.0

    @asynccontextmanager
    async def session(self):
        """Reuse connections within an MCP session, even across paginated calls."""
        existing = self._client.get()
        if existing is not None:
            yield existing
            return
        async with httpx.AsyncClient(auth=self.auth) as client:
            token = self._client.set(client)
            try:
                yield client
            finally:
                self._client.reset(token)

    def _reserve(self):
        # No await between checking and reserving on the server's event loop.
        now = time.monotonic()
        while self._requests and self._requests[0] <= now - 3600:
            self._requests.popleft()
        if len(self._requests) >= self.HOURLY_LIMIT:
            self._blocked_until = max(self._blocked_until, self._requests[0] + 3600)
        if now < self._blocked_until:
            raise RateLimitError(self._blocked_until - now)
        self._requests.append(now)

    def require(self, method: str) -> None:
        if not self.mode.allows(method):
            raise PermissionError(f"{method} is disabled in {self.mode} mode")

    async def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        self.require(method)
        async with self.session() as client:
            for attempt in range(2):
                self._reserve()
                response = await client.request(method, url, **kwargs)
                if response.status_code != 429:
                    return response.raise_for_status()
                delay = retry_delay(response.headers.get("Retry-After"))
                self._blocked_until = max(self._blocked_until, time.monotonic() + delay)
                if method != "GET" or attempt or delay > self.MAX_RETRY_WAIT:
                    raise RateLimitError(delay)
                await asyncio.sleep(delay)
        raise AssertionError("unreachable")
