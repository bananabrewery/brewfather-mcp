from datetime import date
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from brewfather_mcp import server
from brewfather_mcp.api import BASE_URL, BrewfatherClient
from brewfather_mcp.formatter import format_recipe_details
from brewfather_mcp.types import Batch, BatchDetail, Hop, RecipeDetail, YeastDetail
from brewfather_mcp.types.batch import BatchMeasurement, BatchStatus
from brewfather_mcp.types.brewtracker import (
    BatchReadingsList,
    BrewTrackerStep,
    LastReading,
)
from brewfather_mcp.types.inventory import InventoryCategory


@pytest.fixture
def client(monkeypatch):
    client = BrewfatherClient()
    monkeypatch.setattr(server, "brewfather_client", client)
    return client


def test_recipe_units_and_tags():
    recipe = RecipeDetail.model_validate({
        "_id": "r", "name": "IPA", "tags": ["old", {"display": "IPA", "value": "ipa"}],
        "hops": [
            {"name": "Citra", "type": "Pellet", "alpha": 5, "amount": 30,
             "use": "Dry Hop", "time": 3, "timeUnit": "days"},
            {"name": "Other", "type": "Whole", "alpha": 0, "amount": 2,
             "use": "Mash", "time": 0, "temp": 0},
        ],
        "yeasts": [{"name": "Y", "type": "Ale", "form": "Slurry", "amount": 20, "unit": "ml"}],
        "miscs": [{"name": "Salt", "type": "Flavor", "amount": 0, "unit": "mg",
                   "use": "Flameout", "time": 1, "timeUnit": "day"}],
        "fermentation": {"name": "Test", "steps": [
            {"type": "Tertiary", "stepTime": 1.5, "stepTemp": 0, "actualTime": 48},
            {"type": "Carbonation", "stepTime": 1, "stepTemp": 10},
        ]},
        "water": {"mashPh": None, "source": {"name": "test", "calcium": None}},
    })
    text = format_recipe_details(recipe)
    assert "Tags: old, IPA" in text
    assert "Dry Hop for 3 days" in text and "100°C" not in text
    assert "Mash for 0 min @ 0°C" in text
    assert "20.0 ml" in text and "0.0 mg - Flameout @ 1 day" in text
    assert "1.5 days (48 h from start)" in text


def test_extended_types():
    batch = Batch.model_validate({"_id": "b", "name": None, "batchNo": None, "status": "Future"})
    assert batch.name is batch.batch_no is None and batch.status == "Future"
    assert Hop.model_validate({"_id": "h", "type": "Pellet", "name": "A", "alpha": 1,
                               "use": "UnknownUse"}).use == "UnknownUse"
    yeast = YeastDetail.model_validate({"_id": "y", "name": "A", "type": "Ale", "laboratory": None,
                                        "bestBeforeDate": "2027-01-01", "form": "Slurry"})
    assert yeast.best_before_date == "2027-01-01"
    old = BatchMeasurement(type="Volume", time="2025-01-01T00:00:00Z", unit="L", value=0)
    assert old.time.year == 2025 and old.unit == "L"


@pytest.mark.asyncio
async def test_measured_values(client, monkeypatch):
    batch = BatchDetail.model_validate({
        "_id": "b", "batchNo": 0, "name": None,
        "recipe": {"_id": "r", "name": "IPA", "water": {"mashPh": 5.2}},
        "measuredMashPh": 5.1, "measuredAbv": 0, "abv": 5,
        "carbonationType": "Keg (Force Quick)", "carbonationTemp": 0,
        "measurements": [{"type": "Gravity", "timestamp": 1700000000000, "text": "reading",
                          "value": "1.045", "spesificMeasurement": "OriginalGravity"}],
    })
    monkeypatch.setattr(client, "get_batch_detail", AsyncMock(return_value=batch))
    text = await server.read_batch_detail("b")
    assert "OriginalGravity: 1.045 [" in text and "(reading)" in text
    assert "Batch Number: 0" in text and "ABV: 0.0%" in text
    assert "Mash pH: 5.1 (-0.10)" in text and "0.0°C" in text


@pytest.mark.asyncio
async def test_sensor_units_and_order(client, monkeypatch):
    data = {"type": "iSpindel", "battery": 4.082, "time": 10000, "temp": 0}
    monkeypatch.setattr(client, "get_batch_last_reading", AsyncMock(return_value=LastReading(**data)))
    readings = BatchReadingsList.model_validate([data, {"time": 1, "type": "manual", "temp": 10}])
    monkeypatch.setattr(client, "get_batch_readings", AsyncMock(return_value=readings))
    for text in [await server.get_batch_last_reading("b"), await server.get_batch_readings_summary("b", 1)]:
        assert "4.082" in text and "%" not in text and "10.0°C" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize("size,expected", [(10, 4), (100, 8)])
async def test_summary_calls(client, respx_mock, size, expected):
    def page(request):
        params = request.url.params
        assert params["inventory_exists"] == "true"
        assert "include" in params
        start = int(params["start_after"]) + 1 if "start_after" in params else 0
        return httpx.Response(200, json=[
            {"_id": str(i), "name": f"Ingredient {i}", "type": "Other", "inventory": 2,
             "alpha": 3, "unit": "ml", "bestBeforeDate": 1700000000000}
            for i in range(start, min(start + int(params["limit"]), size))
        ])

    for category in ("fermentables", "hops", "yeasts", "miscs"):
        respx_mock.get(f"{BASE_URL}/inventory/{category}").mock(side_effect=page)
    text = await server.inventory_summary(AsyncMock())
    assert len(respx_mock.calls) == expected
    assert text.count(f"Name: Ingredient {size - 1}\n") == 4
    assert "2.0 ml" in text and "2023-" in text
    assert ("Limit of 100" in text) == (size == 100)


@pytest.mark.asyncio
async def test_summary_partial_failure(client, respx_mock):
    for category in ("fermentables", "yeasts", "miscs"):
        respx_mock.get(f"{BASE_URL}/inventory/{category}").respond(200, json=[])
    respx_mock.get(f"{BASE_URL}/inventory/hops").respond(503)
    text = await server.inventory_summary(AsyncMock())
    assert "Hops: unavailable (HTTP 503)" in text
    assert text.count("No positive stock") == 3


def test_response_models_reject_invalid_required_fields():
    with pytest.raises(ValueError):
        BatchStatus(42)
    with pytest.raises(ValidationError, match="recipe"):
        BatchDetail.model_validate({"_id": "b", "recipe": None})
    with pytest.raises(ValidationError, match="time"):
        BrewTrackerStep.model_validate({"type": "event"})


def test_recipe_with_partial_schedules_and_calculations():
    recipe = RecipeDetail.model_validate(
        {
            "_id": "r",
            "name": "IPA",
            "rbRatio": 0,
            "fermentables": [{"name": "Malt", "amount": 2}],
            "hops": [{"name": "Citra", "amount": 20}],
            "mash": {
                "name": "Mash",
                "steps": [{"type": "Infusion", "stepTemp": 65, "stepTime": 30}],
            },
            "fermentation": {
                "name": "Cool",
                "steps": [
                    {"type": "Cold Crash", "stepTime": 2, "stepTemp": 4, "ramp": 0.5}
                ],
            },
        }
    )
    text = format_recipe_details(recipe)
    assert "Malt: 2.0 kg (N/A) - N/A\n" in text
    assert "Citra: 20.0 g (N/A AA) - N/A\n" in text
    assert "65.0°C for 30 min\n" in text
    assert "4.0°C for 2 days (ramp: 0.5 days)" in text
    assert "RB Ratio: 0.0" in text
    assert all(
        label not in text
        for label in ["Water Profile:", "Total Gravity:", "Extra Gravity:"]
    )


def test_empty_water_adjustments_do_not_invent_salt_amounts():
    recipe = RecipeDetail.model_validate(
        {"_id": "r", "name": "Pale", "water": {"mashAdjustments": {}}}
    )
    text = format_recipe_details(recipe)
    assert "Water Profile:" in text and "Mash Adjustments" not in text


@pytest.mark.asyncio
async def test_summary_separates_invalid_records_and_unreachable_categories(
    client, respx_mock, caplog
):
    base = f"{BASE_URL}/inventory"
    respx_mock.get(f"{base}/fermentables").respond(
        200, json=[{"_id": "m", "name": "Malt", "inventory": 2}]
    )
    respx_mock.get(f"{base}/hops").respond(
        200, json=[{"_id": "h", "name": "private name", "inventory": "bad"}]
    )
    respx_mock.get(f"{base}/yeasts").mock(
        side_effect=httpx.ReadTimeout("private timeout")
    )
    respx_mock.get(f"{base}/miscs").respond(200, json=[])
    text = await server.inventory_summary(AsyncMock())
    assert "Name: Malt" in text and "2.0 kg" in text
    assert "Hops: unavailable (invalid API response)" in text
    assert "Yeasts: unavailable (request failed)" in text
    assert text.count("No positive stock") == 1
    assert "private" not in text + caplog.text


@pytest.mark.asyncio
async def test_inventory_detail_and_expiration_use_the_same_day(client, respx_mock):
    item = {
        "_id": "h",
        "name": "Citra",
        "inventory": 10,
        "bestBeforeDate": {"_seconds": 1767223800},
        "manufacturingDate": {"seconds": 1735689600},
    }
    respx_mock.get(f"{BASE_URL}/inventory/hops/h").respond(200, json=item)
    respx_mock.get(f"{BASE_URL}/inventory/hops").respond(200, json=[item])
    detail = await server.read_hops_detail("h")
    assert "Best Before Date: 2025-12-31T23:30:00+00:00" in detail
    assert "Manufacturing Date: 2025-01-01T00:00:00+00:00" in detail
    summary = await server.inventory_expiration_report(category=InventoryCategory.HOPS, as_of=date(2025, 12, 31))
    assert summary.entries[0].status == "today"


@pytest.mark.parametrize("kind", ["Fermentables", "Hops", "Miscs", "Yeasts"])
@pytest.mark.parametrize("checked", [True, 2, 0.5])
def test_batch_ingredient_tracking(kind, checked):
    addition = {
        "name": "Ingredient", "checked": checked, "removedFromInventory": True,
        "removedAmount": 0.5, "removedUnit": "kg", "inventoryUnit": "g",
    }
    batch = BatchDetail.model_validate({
        "_id": "b", "recipe": {"_id": "r", "name": "IPA"}, f"batch{kind}": [addition]
    })
    item = getattr(batch, f"batch_{kind.lower()}")[0]
    assert item.checked == checked and type(item.checked) is type(checked)
    assert item.removed_from_inventory and item.removed_amount == 0.5
    assert item.removed_unit == "kg" and item.inventory_unit == "g"


@pytest.mark.parametrize("invalid", [True, False, "NaN", "inf", "1_2"])
def test_invalid_stock_or_recipe_amount_is_never_displayed(invalid):
    with pytest.raises(ValidationError):
        Hop.model_validate({"_id": "h", "name": "Hop", "inventory": invalid})
    with pytest.raises(ValidationError):
        RecipeDetail.model_validate({"_id": "r", "name": "Recipe", "hops": [{"name": "Hop", "amount": invalid}]})
