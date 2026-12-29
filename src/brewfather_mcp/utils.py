import asyncio
from collections.abc import Coroutine
import typing
from datetime import datetime
from itertools import batched

from pydantic import RootModel

if typing.TYPE_CHECKING:
    from brewfather_mcp.types import (
        InventoryItem,
    )

AnyType = str | int | float
AnyDict = dict[str, str | int | float | None]
AnyDictList = list[AnyDict]


def convert_timestamp_to_iso8601(value: int | float | str | None) -> str | None:
    """Preserve ISO dates and accept Unix timestamps in seconds or milliseconds."""
    if value is None or value == "":
        return None
    if isinstance(value, str) and not value.isdecimal():
        return value
    timestamp = float(value)
    if abs(timestamp) >= 10**11:
        timestamp /= 1000
    return datetime.fromtimestamp(timestamp).isoformat()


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
        detail_results.extend(await asyncio.gather(*batch))

    return detail_results


def empty_if_null(s: AnyType | None) -> str:
    if s is None:
        return ""
    else:
        return s
