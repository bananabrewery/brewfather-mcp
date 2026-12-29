# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
import asyncio
import typing
from collections.abc import Awaitable, Coroutine, Iterable
from datetime import UTC, datetime
from itertools import batched

from pydantic import RootModel

if typing.TYPE_CHECKING:
    from brewfather_mcp.types import (
        InventoryItem,
    )

AnyType = str | int | float
AnyDict = dict[str, str | int | float | None]
AnyDictList = list[AnyDict]


def inventory_datetime(value: object) -> datetime | None:
    """Parse inventory dates once with the same UTC rules for reports and details."""
    if isinstance(value, dict):
        value = value.get("_seconds", value.get("seconds"))
    try:
        if isinstance(value, str):
            value = value.strip()
            if not value.isdecimal():
                return datetime.fromisoformat(value)
        if isinstance(value, (int, float, str)) and not isinstance(value, bool):
            timestamp = float(value)
            if timestamp > 0:
                if timestamp >= 10**11:
                    timestamp /= 1000
                return datetime.fromtimestamp(timestamp, UTC)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def convert_timestamp_to_iso8601(value: object) -> str | None:
    """Retain the precision and offset of valid ISO strings, including date-only inputs."""
    parsed = inventory_datetime(value)
    if parsed is None:
        return None
    if isinstance(value, str) and not value.strip().isdecimal():
        return value.strip()
    return parsed.isoformat()


async def parallel[T](calls: Iterable[Awaitable[T]]) -> list[T]:
    """Preserve input order and finish cancelling sibling reads before propagating a failure."""
    tasks = [asyncio.ensure_future(call) for call in calls]
    try:
        return await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def get_in_batches[TReturn: "InventoryItem", TIterable: "InventoryItem"](
    batch_size: int,
    async_fn: typing.Callable[[str], Coroutine[typing.Any, typing.Any, TReturn]],
    main_iterable: RootModel[list[TIterable]],
) -> list[TReturn]:
    """Auxiliary function to execute function in async batches."""
    detail_results: list[TReturn] = []
    detail_tasks = (async_fn(data.id) for data in main_iterable.root)
    batches = batched(detail_tasks, batch_size)
    for batch in batches:
        detail_results.extend(await parallel(batch))

    return detail_results


def empty_if_null(s: AnyType | None) -> str:
    return "" if s is None else str(s)
