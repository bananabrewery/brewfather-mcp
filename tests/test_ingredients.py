import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from brewfather_mcp.ingredients import IngredientIndex
from brewfather_mcp.types import (
    FermentableList,
    HopList,
    MiscList,
    RecipeDetail,
    YeastList,
)
from brewfather_mcp.units import UnitError, convert_amount


@pytest.mark.parametrize(
    "value,source,target,expected",
    [
        (1000, "mg", "g", "1"),
        (1.25, "kg", "g", "1250"),
        (0.25, "g", "mg", "250"),
        (1, "lb", "oz", "16"),
        (1, "oz", "g", "28.349523125"),
        (-10, "g", "kg", "-0.01"),
        (Decimal("0.12"), " L ", "ml", "120"),
        (Decimal("1.23456789012345678901234567895"), "g", "g", "1.23456789012345678901234567895"),
        (250, "ML", "l", "0.25"),
        (0, "items", "items", "0"),
        (50, "billion cells", "billion cells", "50"),
        (1.5, "pkg", "pkg", "1.5"),
        (2, "drops", "drops", "2"),
        (2, "cup", "cup", "2"),
    ],
)
def test_unit_conversions(value, source, target, expected):
    assert convert_amount(value, source, target) == Decimal(expected)


@pytest.mark.parametrize(
    "source,target",
    [
        (None, None),
        ("pkg", "g"),
        ("ml", "g"),
        ("items", "drops"),
        ("gal", "l"),
        ("oz", "ml"),
        ("unknown", "unknown"),
        ("tsp", "ml"),
        ("billion cells", "pkg"),
        ("g", None),
    ],
)
def test_no_guessed_conversions(source, target):
    with pytest.raises(UnitError):
        convert_amount(0, source, target)


@pytest.mark.parametrize(
    "value", [True, "1g", float("nan"), float("inf"), Decimal("-Infinity")]
)
def test_invalid_amount(value):
    with pytest.raises(ValueError):
        convert_amount(value, "g", "g")


def test_match_real_models_and_serialize():
    stock = {
        "fermentables": FermentableList.model_validate(
            [
                {"_id": "a", "name": "Pale Malt", "inventory": 0, "supplier": "X"},
                {"_id": "b", "name": "Pale Malt", "inventory": 8, "supplier": "Y"},
            ]
        ).root,
        "hops": HopList.model_validate(
            [
                {"_id": "a", "name": "Citra", "inventory": 15, "year": 2024},
                {"_id": "b", "name": "Citra", "inventory": 20, "year": 2025},
            ]
        ).root,
        "yeasts": YeastList.model_validate(
            [
                {
                    "_id": "c",
                    "name": "Ale",
                    "inventory": 1,
                    "unit": "pkg",
                    "productId": "US-05",
                },
                {
                    "_id": "d",
                    "name": "Ale",
                    "inventory": 3,
                    "unit": "pkg",
                    "productId": "S-04",
                },
            ]
        ).root,
        "miscs": MiscList.model_validate(
            [{"_id": "e", "name": "Salt", "inventory": -1, "unit": "g"}]
        ).root,
    }
    recipe = RecipeDetail.model_validate(
        {
            "_id": "recipe",
            "name": "Test",
            "fermentables": [{"name": " PALE   malt ", "amount": 4.5, "supplier": "x"}],
            "hops": [
                {"name": "citra", "year": 2025, "amount": 25},
                {"_id": "a", "name": "Citra", "amount": 0},
            ],
            "yeasts": [
                {"name": "Ale", "productId": "us-05", "unit": "pkg", "amount": 0.5}
            ],
            "miscs": [{"name": "Salt", "unit": "mg", "amount": 1200}],
        }
    )
    matches = IngredientIndex(stock).match_recipe(recipe)
    assert [m.status for m in matches] == ["name", "name", "id", "name", "name"]
    assert [m.candidate_ids for m in matches] == [
        ("a",),
        ("b",),
        ("a",),
        ("e",),
        ("c",),
    ]
    assert [m.inventory_unit for m in matches] == ["kg", "g", "g", "g", "pkg"]
    assert [m.available for m in matches] == [0, 20, 15, -1, 1]
    assert [m.required for m in matches] == [
        Decimal("4.5"),
        25,
        0,
        Decimal("1.2"),
        Decimal("0.5"),
    ]
    assert Decimal(json.loads(matches[3].model_dump_json())["required"]) == Decimal(
        "1.2"
    )
    assert stock["hops"][0].inventory == 15


@pytest.mark.parametrize(
    "addition,status,candidates",
    [
        ({"name": "Citra"}, "ambiguous", ("a", "b")),
        ({"name": "Citra", "year": 2025}, "ambiguous", ("a", "b")),
        ({"name": "Citra", "type": "Pellet"}, "name", ("a",)),
        ({"name": "Citra", "type": "Extract"}, "conflict", ("a", "b")),
        ({"name": "Citra", "_id": "a", "type": "Whole"}, "conflict", ("a",)),
        ({"name": "Cascade", "_id": "a"}, "conflict", ("a",)),
        ({"name": "Citra", "_id": "gone"}, "conflict", ("a", "b")),
        ({"name": "Cascade", "_id": "gone"}, "missing", ()),
        ({"name": "Citr"}, "missing", ()),
    ],
)
def test_safe_match(addition, status, candidates):
    index = IngredientIndex(
        {
            "hops": [
                {"_id": "a", "name": "Citra", "type": "Pellet"},
                {"_id": "b", "name": "Citra", "type": "Whole"},
            ]
        }
    )
    result = index.match("hops", addition)
    assert result.status == status
    assert result.candidate_ids == candidates
    assert result.required is result.available is None
    if status == "name":
        assert result.issue == "missing_amount"


def test_unit_conflicts_and_unicode():
    index = IngredientIndex(
        {"miscs": [{"name": "Café", "_id": "a", "unit": "ml", "inventory": 20}]}
    )
    result = index.match("miscs", {"name": "CAFE\u0301", "unit": "g", "amount": 2})
    assert (
        result.status == "name"
        and result.issue == "incompatible_unit"
        and result.required is None
    )
    assert index.match("yeasts", {"name": "Café"}).status == "missing"


def test_snapshot_validation():
    row = {"_id": "x", "name": "Malt"}
    for rows in [[row, row], [{"name": "Custom"}]]:
        with pytest.raises(ValueError, match="inventory ID"):
            IngredientIndex({"fermentables": rows})
    index = IngredientIndex({"fermentables": [row]})
    for addition in [
        {"name": "  "},
        {"name": "Malt", "amount": -1},
        {"name": "Malt", "amount": True},
    ]:
        with pytest.raises(ValidationError):
            index.match("fermentables", addition)
