"""Bounded read-through cache for one Brewfather client on one event loop."""

import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field


@dataclass
class _Flight:
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    data: bytes | None = None
    error: Exception | None = None


class ReadCache:
    MAX_ENTRIES = 128
    MAX_BYTES = 8 * 1024 * 1024

    def __init__(self, ttl: int, local_errors: tuple[type[Exception], ...] = ()):
        self.ttl = ttl
        self._local_errors = local_errors
        self._entries: OrderedDict[str, tuple[float, bytes, int]] = OrderedDict()
        self._size = 0
        self._pending: dict[str, _Flight] = {}

    def clear(self) -> None:
        self._entries.clear()
        self._size = 0
        # Detach older requests. They can finish for their original callers,
        # but cannot populate the cache or attract new readers after a write.
        self._pending.clear()

    def _remove(self, key: str) -> None:
        _, _, size = self._entries.pop(key)
        self._size -= size

    def _store(self, key: str, data: bytes) -> None:
        # A long projection or cursor can dwarf an empty JSON response.
        size = len(key.encode()) + len(data)
        if not self.ttl or size > self.MAX_BYTES:
            return
        while (
            len(self._entries) >= self.MAX_ENTRIES
            or self._size + size > self.MAX_BYTES
        ):
            self._remove(next(iter(self._entries)))
        self._entries[key] = (time.monotonic() + self.ttl, data, size)
        self._size += size

    async def read[T](
        self,
        key: str,
        fetch: Callable[[], Awaitable[bytes]],
        parse: Callable[[bytes], T],
    ) -> T:
        # Store immutable JSON only. Each caller gets its own dicts/models.
        while True:
            if key in self._entries:
                expires, data, _ = self._entries[key]
                if time.monotonic() < expires:
                    self._entries.move_to_end(key)
                    return parse(data)
                self._remove(key)

            current = self._pending.get(key)
            if current is None:
                break
            await current.ready.wait()
            if current.error is not None:
                raise current.error
            if current.data is not None:
                return parse(current.data)
            # Retry on our own session if the owner was cancelled or exhausted
            # its per-tool allowance. No tasks outlive their HTTP pools.

        flight = self._pending[key] = _Flight()
        try:
            data = await fetch()
            value = parse(data)
            if self._pending.get(key) is flight:
                self._store(key, data)
            flight.data = data
            return value
        except Exception as exc:
            if not isinstance(exc, self._local_errors):
                flight.error = exc
            raise
        finally:
            if self._pending.get(key) is flight:
                del self._pending[key]
            flight.ready.set()
