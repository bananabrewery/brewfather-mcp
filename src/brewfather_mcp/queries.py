"""Brewfather v2 query parameters and strict batch write schema."""

import re
from dataclasses import dataclass, fields
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, TypedDict
from urllib.parse import urlencode

from pydantic import BeforeValidator, ConfigDict, Field, TypeAdapter, with_config

from .errors import InvalidData

DEFAULT_LIST_LIMIT = 100
API_PAGE_SIZE = 50


def _calendar_date(value):
    # Pydantic otherwise interprets numbers and numeric strings as Unix times.
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected YYYY-MM-DD")
    return value


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]


class OrderByDirection(StrEnum):
    ASCENDING = "asc"
    DESCENDING = "desc"


# Response enums tolerate future values. Requests must use known statuses.
Status = Literal["Planning", "Brewing", "Fermenting", "Conditioning", "Completed", "Archived"]
Fields = list[str] | str
ResourceId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")]
Gravity = Annotated[float, Field(ge=0.1, le=1.9, allow_inf_nan=False, strict=True)]
Volume = Annotated[float, Field(ge=0, allow_inf_nan=False, strict=True)]
MashPh = Annotated[float, Field(ge=0, le=14, strict=True)]
CarbonationTemp = Annotated[float, Field(ge=-50, le=100, strict=True)]


@with_config(ConfigDict(extra="forbid"))
class BatchPatch(TypedDict, total=False):
    status: Status
    measuredMashPh: MashPh | None
    measuredBoilSize: Volume | None
    measuredFirstWortGravity: Gravity | None
    measuredPreBoilGravity: Gravity | None
    measuredPostBoilGravity: Gravity | None
    measuredKettleSize: Volume | None
    measuredOg: Gravity | None
    measuredFermenterTopUp: Volume | None
    measuredBatchSize: Volume | None
    measuredFg: Gravity | None
    measuredBottlingSize: Volume | None
    carbonationTemp: CarbonationTemp | None


batch_patch = TypeAdapter(BatchPatch)
status_value = TypeAdapter(Status)


def field_names(include: Fields) -> str:
    fields = include.split(",") if isinstance(include, str) else include
    names = [name.strip() for name in fields]
    if not names or any(not part.isidentifier() for name in names for part in name.split(".")):
        raise InvalidData("include must contain field names such as recipe.mash")
    return ",".join(dict.fromkeys(names))


@dataclass
class ListQueryParams:
    include: Fields | None = None
    inventory_negative: bool | None = None
    complete: bool | None = None
    inventory_exists: bool | None = None
    limit: int = DEFAULT_LIST_LIMIT
    start_after: str | None = None
    order_by: str | None = None
    order_by_direction: OrderByDirection | None = None
    status: Status | None = None
    inventory_zero: bool = False  # Local filter, never sent to Brewfather.

    def __post_init__(self):
        if self.limit < 1:
            raise InvalidData("limit must be positive")
        if self.complete and self.include is not None:
            raise InvalidData("Choose complete or include, not both")
        if self.include is not None:
            self.include = field_names(self.include)
        if self.order_by is not None:
            self.order_by = field_names([self.order_by])
        if self.order_by_direction is not None:
            self.order_by_direction = OrderByDirection(self.order_by_direction)
        if self.status is not None:
            self.status = status_value.validate_python(self.status)
        if sum(bool(flag) for flag in (self.inventory_exists, self.inventory_negative, self.inventory_zero)) > 1:
            raise InvalidData("Select only one inventory filter")

    def as_query_param_str(self) -> str:
        return urlencode({
            key: str(value).lower() if isinstance(value, bool) else value
            for key in _QUERY_FIELDS
            if (value := getattr(self, key)) is not None
        })


# Query values are scalars after validation. Avoid recursively copying every
# parameter for both the cache lookup and each page sent to Brewfather.
_QUERY_FIELDS = tuple(f.name for f in fields(ListQueryParams) if f.name != "inventory_zero")
