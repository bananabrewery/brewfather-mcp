from unittest.mock import AsyncMock

import httpx
import pytest

from brewfather_mcp import server
from brewfather_mcp.api import BASE_URL, BrewfatherClient
from brewfather_mcp.formatter import format_recipe_details
from brewfather_mcp.types import Batch, BatchDetail, Hop, RecipeDetail, YeastDetail
from brewfather_mcp.types.batch import BatchMeasurement
from brewfather_mcp.types.brewtracker import BatchReadingsList, LastReading


@pytest.fixture
def client(monkeypatch):
    client = BrewfatherClient()
    monkeypatch.setattr(server, "brewfather_client", client)
    monkeypatch.setattr(server.mcp, "get_context", lambda: AsyncMock())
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
    text = await server.inventory_summary()
    assert len(respx_mock.calls) == expected
    assert text.count(f"Name: Ingredient {size - 1}\n") == 4
    assert "2.0 ml" in text and "2023-" in text
    assert ("Limit of 100" in text) == (size == 100)


@pytest.mark.asyncio
async def test_summary_partial_failure(client, respx_mock):
    for category in ("fermentables", "yeasts", "miscs"):
        respx_mock.get(f"{BASE_URL}/inventory/{category}").respond(200, json=[])
    respx_mock.get(f"{BASE_URL}/inventory/hops").respond(503)
    text = await server.inventory_summary()
    assert "Hops: unavailable (HTTP 503)" in text
    assert text.count("No positive stock") == 3
