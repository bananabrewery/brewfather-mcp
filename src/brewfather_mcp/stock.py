"""Read-only inventory snapshots and date/cost reports for recorded stock."""

from collections.abc import Iterable
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import cached_property
from typing import Literal

from pydantic import BaseModel

from .api import BrewfatherClient
from .ingredients import IngredientIndex, StockItem
from .types.inventory import InventoryCategory
from .units import ingredient_unit
from .utils import inventory_datetime, parallel


class StockReference(BaseModel):
    category: InventoryCategory
    item_id: str
    name: str
    quantity: Decimal
    unit: str | None


_FIELDS = {
    InventoryCategory.FERMENTABLES: "supplier,origin",
    InventoryCategory.HOPS: "year,origin",
    InventoryCategory.MISCS: "unit",
    InventoryCategory.YEASTS: "unit,laboratory,productId,form",
}


class InventorySnapshot:
    def __init__(self, rows: dict[InventoryCategory, list[StockItem]]):
        self.rows = rows
        self.by_id = {
            (kind, item.id): item for kind, group in rows.items() for item in group
        }

    @cached_property
    def index(self) -> IngredientIndex:
        return IngredientIndex(self.rows)

    @classmethod
    async def load(
        cls,
        client: BrewfatherClient,
        categories: Iterable[InventoryCategory],
        *,
        positive_only: bool,
    ) -> "InventorySnapshot":
        kinds = list(dict.fromkeys(categories))

        # Planning, costing and substitutions share the same validated pages.
        async def fetch(kind: InventoryCategory) -> list[StockItem]:
            return await client.get_inventory_snapshot(
                kind,
                "unit,bestBeforeDate,costPerAmount"
                if positive_only
                else f"{_FIELDS[kind]},bestBeforeDate,costPerAmount,substitutes",
                positive_only=positive_only,
            )

        groups = await parallel(fetch(kind) for kind in kinds)
        return cls(dict(zip(kinds, groups, strict=True)))

    def positive(self):
        for (kind, item_id), item in self.by_id.items():
            if item.inventory is not None and item.inventory > 0:
                yield (
                    StockReference(
                        category=kind,
                        item_id=item_id,
                        name=item.name,
                        quantity=item.inventory,
                        unit=ingredient_unit(kind, item.unit),
                    ),
                    item,
                )


def best_before_date(value: object) -> date | None:
    """Read calendar dates as recorded and Unix timestamps as UTC dates."""
    timestamp = inventory_datetime(value)
    return timestamp.date() if timestamp else None


class ExpiryEntry(StockReference):
    best_before: date
    days_remaining: int
    status: Literal["past_best_before", "today", "upcoming"]


class ExpirationReport(BaseModel):
    as_of: date
    days: int
    positive_items: int
    entries: list[ExpiryEntry]
    unknown_dates: list[StockReference]
    later_count: int


def expiration_report(
    stock: InventorySnapshot, as_of: date, days: int
) -> ExpirationReport:
    entries, unknown = [], []
    later = 0
    for ref, item in stock.positive():
        best = best_before_date(item.best_before)
        if best is None:
            unknown.append(ref)
            continue
        remaining = (best - as_of).days
        if remaining > days:
            later += 1
            continue
        entries.append(
            ExpiryEntry(
                **ref.model_dump(),
                best_before=best,
                days_remaining=remaining,
                status="past_best_before"
                if remaining < 0
                else "today"
                if remaining == 0
                else "upcoming",
            )
        )
    entries.sort(key=lambda row: (row.best_before, row.name.casefold(), row.item_id))
    return ExpirationReport(
        as_of=as_of,
        days=days,
        positive_items=len(entries) + len(unknown) + later,
        entries=entries,
        unknown_dates=unknown,
        later_count=later,
    )


class UnpricedItem(StockReference):
    reason: Literal["missing_cost", "invalid_cost", "missing_unit"]


class Valuation(BaseModel):
    positive_items: int
    priced_items: int
    known_value: Decimal
    total_value: Decimal | None
    known_value_by_category: dict[InventoryCategory, Decimal]
    unpriced: list[UnpricedItem]
    currency: str | None = None


def unit_price(cost: object, unit: str | None) -> tuple[Decimal | None, str | None]:
    if not unit:
        return None, "missing_unit"
    if cost is None or cost == "":
        return None, "missing_cost"
    if isinstance(cost, str) and "_" in cost:
        return None, "invalid_cost"
    try:
        price = Decimal(str(cost))
    except InvalidOperation:
        return None, "invalid_cost"
    if not price.is_finite() or price < 0:
        return None, "invalid_cost"
    return price, None


def valuation(stock: InventorySnapshot) -> Valuation:
    subtotals = dict.fromkeys(stock.rows, Decimal(0))
    unpriced = []
    priced = 0
    for ref, item in stock.positive():
        price, reason = unit_price(item.cost, ref.unit)
        if price is not None:
            subtotals[ref.category] += price * ref.quantity
            priced += 1
            continue
        unpriced.append(UnpricedItem(**ref.model_dump(), reason=reason))
    known = sum(subtotals.values(), Decimal(0))
    return Valuation(
        positive_items=priced + len(unpriced),
        priced_items=priced,
        known_value=known,
        total_value=None if unpriced else known,
        known_value_by_category=subtotals,
        unpriced=unpriced,
    )
