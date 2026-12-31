"""HTTP policy shared by all sessions of a Brewfather client."""

import asyncio
import math
import os
import time
from collections import deque
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timezone
from email.utils import parsedate_to_datetime
from enum import StrEnum

import httpx

from .cache import ReadCache
from .errors import AccessDenied, OperationFailed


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


class RateLimitError(OperationFailed):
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


def _setting(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
        if minimum <= value <= maximum:
            return value
    except ValueError:
        pass
    raise ValueError(f"{name} must be an integer between {minimum} and {maximum}")


class RequestBudgetError(OperationFailed):
    """One tool exhausted its own allowance, independently of the hourly limit."""


@dataclass
class _Budget:
    remaining: int


class BrewfatherTransport:
    HOURLY_LIMIT = 500
    MAX_RETRY_WAIT = 5

    def __init__(self, auth: httpx.BasicAuth):
        self.mode = AccessMode.from_env()
        self.auth = auth
        self.cache = ReadCache(
            _setting("BREWFATHER_MCP_CACHE_TTL_SECONDS", 30, 0, 3600),
            local_errors=(RequestBudgetError,),
        )
        self.request_budget = _setting("BREWFATHER_MCP_REQUEST_BUDGET", 20, 1, self.HOURLY_LIMIT)
        self._budget = ContextVar[_Budget | None]("brewfather_budget", default=None)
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

    @contextmanager
    def tool_call(self, pool: httpx.AsyncClient | None = None):
        # asyncio tasks inherit a reference to the same counter. Never reset
        # an outer allowance when a tool calls another tool.
        if self._budget.get() is not None:
            yield
            return
        token = self._budget.set(_Budget(self.request_budget))
        binding = self._client.set(pool) if pool is not None else None
        try:
            yield
        finally:
            if binding is not None:
                self._client.reset(binding)
            self._budget.reset(token)

    def _reserve(self):
        # No await between checking and reserving on the server's event loop.
        now = time.monotonic()
        while self._requests and self._requests[0] <= now - 3600:
            self._requests.popleft()
        if len(self._requests) >= self.HOURLY_LIMIT:
            self._blocked_until = max(self._blocked_until, self._requests[0] + 3600)
        if now < self._blocked_until:
            raise RateLimitError(self._blocked_until - now)
        budget = self._budget.get()
        if budget is not None:
            if not budget.remaining:
                raise RequestBudgetError(
                    f"Tool request budget of {self.request_budget} exhausted. "
                    "Narrow the query or adjust BREWFATHER_MCP_REQUEST_BUDGET."
                )
            budget.remaining -= 1
        self._requests.append(now)

    def require(self, method: str) -> None:
        if not self.mode.allows(method):
            raise AccessDenied(f"{method} is disabled in {self.mode} mode")

    async def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        self.require(method)
        async with self.session() as client:
            can_retry = method == "GET"
            while True:
                self._reserve()
                if method == "GET":
                    response = await client.request(method, url, **kwargs)
                else:
                    # A timed-out write may have reached Brewfather. Invalidate
                    # on both sides, including reads started while it was in flight.
                    self.cache.clear()
                    try:
                        response = await client.request(method, url, **kwargs)
                    finally:
                        self.cache.clear()
                if response.status_code in (401, 403):
                    self.cache.clear()
                if response.status_code != 429:
                    return response.raise_for_status()
                delay = retry_delay(response.headers.get("Retry-After"))
                # Another in-flight request may already have set a longer
                # cooldown. Report and honor the same deadline on every path.
                now = time.monotonic()
                # Preserve the supplied delay when it wins. Subtracting now
                # again can turn a five-second retry into 5.000000000000001.
                deadline = now + delay
                if self._blocked_until > deadline:
                    delay = self._blocked_until - now
                else:
                    self._blocked_until = deadline
                if not can_retry or delay > self.MAX_RETRY_WAIT:
                    raise RateLimitError(delay)
                can_retry = False
                await asyncio.sleep(delay)
