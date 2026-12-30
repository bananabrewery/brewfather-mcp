"""Brewfather ingredient quantities. Conversion never infers density or pack size."""

from decimal import Decimal

from .types.inventory import InventoryCategory

FERMENTABLE_UNIT = "kg"
HOP_UNIT = "g"

# Factors in grams or millilitres. An ounce is mass, never a fluid ounce.
_MASS = {
    "mg": Decimal("0.001"),
    "g": Decimal(1),
    "kg": Decimal(1000),
    "oz": Decimal("28.349523125"),
    "lb": Decimal("453.59237"),
}
_VOLUME = {"ml": Decimal(1), "l": Decimal(1000)}
# The API labels don't specify whether these are US, imperial or metric.
# They are comparable to themselves without choosing a convention.
_SAME_ONLY = {
    "pkg",
    "items",
    "drops",
    "billion cells",
    "tsp",
    "tbsp",
    "cup",
    "pt",
    "qt",
    "gal",
}


class UnitError(ValueError):
    """The quantities cannot safely be compared with the given information."""


def ingredient_unit(
    category: InventoryCategory, configured: str | None = None
) -> str | None:
    if category == InventoryCategory.FERMENTABLES:
        return FERMENTABLE_UNIT
    if category == InventoryCategory.HOPS:
        return HOP_UNIT
    return configured.strip().casefold() if configured and configured.strip() else None


def convert_amount(
    amount: Decimal | float | int, source: str | None, target: str | None
) -> Decimal:
    """Convert without rounding for display. Signed inventory balances are valid."""
    if isinstance(amount, bool) or not isinstance(amount, (Decimal, float, int)):
        raise ValueError("Amount must be a finite number")
    value = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    if not value.is_finite():
        raise ValueError("Amount must be a finite number")
    src, dst = ((u or "").strip().casefold() for u in (source, target))
    # A same-unit conversion must not round a Decimal to the current
    # arithmetic precision. Unknown units still require review.
    if src == dst and (src in _SAME_ONLY or src in _MASS or src in _VOLUME):
        return value
    for factors in (_MASS, _VOLUME):
        if src in factors and dst in factors:
            return value * factors[src] / factors[dst]
    raise UnitError(f"Unknown or incompatible ingredient units: {source!r}, {target!r}")


def base_unit(unit: str | None) -> str:
    """Choose an additive unit without recurring conversion factors."""
    if unit in _MASS:
        return "g"
    if unit in _VOLUME:
        return "ml"
    if unit in _SAME_ONLY:
        return unit
    raise UnitError(f"Unknown ingredient unit: {unit!r}")


def addition_time_unit(
    unit: str | None, use: str | None, is_days: bool | None = False
) -> str:
    """Explicit units take precedence over the legacy day flag and use defaults."""
    return unit or ("days" if is_days or use == "Dry Hop" else "min")
