import json

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from brewfather_mcp import server
from brewfather_mcp.api import BASE_URL, BrewfatherClient

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def client(monkeypatch):
    client = BrewfatherClient()
    monkeypatch.setattr(server, "brewfather_client", client)
    return client


async def call(name, **kwargs):
    result = await server.mcp.call_tool(name, kwargs)
    return result.content[0].text


RESOURCES = [
    ("list_batches", "get_batch_detail", "batches", "batch_id"),
    ("list_recipes", "get_recipe_detail", "recipes", "recipe_id"),
    ("list_fermentables", "get_fermentable_detail", "inventory/fermentables", "identifier"),
    ("list_hops", "get_hop_detail", "inventory/hops", "identifier"),
    ("list_yeasts", "get_yeast_detail", "inventory/yeasts", "identifier"),
    ("list_misc_items", "get_misc_detail", "inventory/miscs", "item_id"),
]


@pytest.mark.parametrize("tool,detail,path,key", RESOURCES)
async def test_projections(tool, detail, path, key, respx_mock):
    row = {"_id": "abc", "nested": {"value": 0}, "unknown": None}
    listing = respx_mock.get(f"{BASE_URL}/{path}").respond(200, json=[row])
    record = respx_mock.get(f"{BASE_URL}/{path}/abc").respond(200, json=row)
    fields = ["nested.value", "unknown"]
    data = await call(tool, include=fields, order_by="name", order_by_direction="desc", limit=3)
    assert json.loads(data) == [row]
    params = listing.calls.last.request.url.params
    assert params["order_by"] == "name" and params["order_by_direction"] == "desc"
    assert params["include"] == "nested.value,unknown" and params["limit"] == "3"
    assert json.loads(await call(detail, **{key: "abc"}, include="nested.value, unknown")) == row
    assert dict(record.calls.last.request.url.params) == {"include": "nested.value,unknown"}
    assert json.loads(await call(tool, complete=True)) == [row]
    params = listing.calls.last.request.url.params
    assert params["complete"] == "true" and "include" not in params
    assert ("inventory_exists" in params) == path.startswith("inventory/")


async def test_batch_filters_persist_across_pages(respx_mock):
    rows = [{"_id": f"a+{n}", "recipe": {"mash": {"name": "A"}}} for n in range(52)]
    route = respx_mock.get(f"{BASE_URL}/batches").mock(side_effect=[
        httpx.Response(200, json=rows[:50]), httpx.Response(200, json=rows[50:]),
    ])
    result = await call("list_batches", status="Fermenting", order_by="brewDate",
                        order_by_direction="desc", start_after="a/b", limit=52, include=["recipe.mash"])
    assert json.loads(result) == rows
    for request, cursor, size in zip(route.calls, ["a/b", "a+49"], ["50", "2"], strict=True):
        assert dict(request.request.url.params) == {
            "limit": size, "start_after": cursor, "status": "Fermenting", "order_by": "brewDate",
            "order_by_direction": "desc", "include": "recipe.mash",
        }


async def test_inventory_filters(respx_mock):
    row = {"_id": "a", "name": "Salt", "inventory": -1, "unit": "g"}
    route = respx_mock.get(f"{BASE_URL}/inventory/miscs").respond(200, json=[row])
    result = await call("list_misc_items", inventory_negative=True)
    assert "-1.0 g" in result
    params = route.calls.last.request.url.params
    assert params["inventory_negative"] == "true" and params.get("inventory_exists") != "true"
    await call("list_misc_items", inventory_exists=False)
    assert route.calls.last.request.url.params["inventory_exists"] == "false"


async def test_zero_filter_skips_nonmatching_pages(respx_mock):
    rows = [{"_id": str(n), "inventory": n + 1} for n in range(50)]
    out = {"_id": "zero", "inventory": 0}
    route = respx_mock.get(f"{BASE_URL}/inventory/hops").mock(side_effect=[
        httpx.Response(200, json=rows),
        httpx.Response(200, json=[{"_id": "null", "inventory": None}, out]),
    ])
    result = await call("list_hops", inventory_zero=True, complete=True, limit=1)
    assert json.loads(result) == [out]
    params = route.calls.last.request.url.params
    assert "inventory_zero" not in params and params["start_after"] == "49"


@pytest.mark.parametrize("name,params", [
    ("list_recipes", {"include": ["name"], "complete": True}),
    ("list_batches", {"status": "Invalid"}),
    ("list_hops", {"limit": -1}),
    ("list_batches", {"limit": True}),
    ("list_hops", {"inventory_zero": 1}),
    ("list_recipes", {"complete": "yes"}),
    ("get_batch_readings", {"batch_id": "b", "start_time": True}),
    ("get_batch_readings", {"batch_id": "b", "end_time": "invalid"}),
    ("get_batch_readings_summary", {"batch_id": "b", "limit": True}),
    ("analyze_fermentation", {"batch_id": "b", "end_time": False}),
    ("inventory_expiration_report", {"as_of": 0}),
    ("analyze_brewing_history", {"start_date": "20261229"}),
    ("analyze_brewing_history", {"end_date": "0"}),
    ("inventory_summary", {"limit": 0}),
    ("get_batch_readings_summary", {"batch_id": "b", "limit": 0}),
    ("list_batches", {"order_by_direction": "backwards"}),
    ("list_hops", {"inventory_exists": True, "inventory_negative": True}),
    ("list_yeasts", {"inventory_zero": True, "inventory_negative": True}),
    ("get_batch_detail", {"batch_id": "b", "include": ["bad..path"]}),
    ("get_batch_readings", {"batch_id": "b", "start_time": 10, "end_time": 5}),
    ("get_batch_readings", {"batch_id": "b", "start_time": "2026-01-01"}),
    ("get_batch_readings", {"batch_id": "b", "limit": 0}),
])
async def test_invalid_queries(name, params, respx_mock):
    with pytest.raises(ToolError):
        await call(name, **params)
    assert not respx_mock.calls


async def test_empty_batch_patch_never_sent(client, respx_mock):
    with pytest.raises(ValueError, match="No update parameters"):
        await client.update_batch_detail("b", {})
    assert not respx_mock.calls


async def test_update_batch_explicit_null_and_omissions(respx_mock):
    route = respx_mock.patch(f"{BASE_URL}/batches/b").respond(200, text="Updated")
    changes = {"measuredFg": None, "measuredMashPh": 0, "measuredBatchSize": 0,
               "carbonationTemp": -50, "measuredOg": 1.9, "status": "Fermenting"}
    await call("update_batch", batch_id="b", **changes)
    assert json.loads(route.calls.last.request.content) == changes
    await call("update_batch", batch_id="b", measuredOg=None)
    assert json.loads(route.calls.last.request.content) == {"measuredOg": None}
    await call("update_batch", batch_id="b")
    assert route.call_count == 2


@pytest.mark.parametrize("patch", [
    {"carbonationTemp": -50.1}, {"measuredMashPh": -0.1},
    {"status": "Unknown"}, {"status": None}, {"measuredMashPh": 14.1},
    {"measuredFirstWortGravity": 0}, {"measuredPostBoilGravity": 2},
    {"measuredPreBoilGravity": 0.099}, {"measuredOg": True}, {"measuredFg": -1},
    {"measuredKettleSize": -1}, {"measuredBoilSize": -1}, {"measuredBatchSize": -1},
    {"measuredFermenterTopUp": -1}, {"measuredBottlingSize": -1}, {"carbonationTemp": 101},
])
async def test_invalid_batch_updates(client, patch, respx_mock):
    with pytest.raises(ToolError):
        await call("update_batch", batch_id="b", **patch)
    with pytest.raises(ValidationError):
        await client.update_batch_detail("b", patch)
    assert not respx_mock.calls


async def test_readings_original_fields_and_filters(respx_mock):
    rows = [
        {"time": 3000, "id": "A", "type": "tilt", "temp": 0, "custom": {"k": 1}, "sg": None},
        {"time": 2000, "deviceId": "A", "type": "tilt", "temp": 5},
        {"time": 1500, "id": "A", "type": "manual"},
        {"time": 2500, "id": "B", "type": "tilt"},
        {"time": 1000, "id": "A", "type": "tilt"},
    ]
    route = respx_mock.get(f"{BASE_URL}/batches/b/readings").respond(200, json=rows)
    assert json.loads(await call("get_batch_readings", batch_id="b")) == sorted(rows, key=lambda x: x["time"])
    filters = dict(batch_id="b", start_time="1970-01-01T00:00:01.500Z", end_time=3000,
                   device_id="A", reading_type="tilt")
    assert json.loads(await call("get_batch_readings", **filters)) == [rows[1], rows[0]]
    assert json.loads(await call("get_batch_readings", limit=1, **filters)) == [rows[0]]
    assert "Matching readings: 2" in await call("get_batch_readings_summary", **filters)
    window = await server.get_batch_readings("b", start_time="2000", end_time="2500")
    assert json.loads(window) == [rows[1], rows[3]]
    assert all(not call.request.url.params for call in route.calls)


@pytest.mark.parametrize("last", [{"_id": "0"}, {"_id": "49"}, {}, {"_id": None}])
async def test_bad_cursor_on_last_page(client, respx_mock, last):
    rows = [{"_id": str(i)} for i in range(50)]
    respx_mock.get(f"{BASE_URL}/recipes").mock(side_effect=[
        httpx.Response(200, json=rows), httpx.Response(200, json=[last]),
    ])
    with pytest.raises(ToolError, match="pagination ID"):
        await call("list_recipes", limit=51, complete=True)
    assert len(respx_mock.calls) == 2


async def test_zero_filter_excludes_boolean(client, respx_mock):
    rows = [{"_id": "n", "inventory": False}, {"_id": "y", "inventory": 0.0}]
    respx_mock.get(f"{BASE_URL}/inventory/hops").respond(200, json=rows)
    assert json.loads(await call("list_hops", inventory_zero=True, complete=True)) == [rows[1]]


async def test_validation_does_not_echo_private_data(client, respx_mock):
    respx_mock.get(f"{BASE_URL}/recipes/r").respond(200, json={"_id": "r", "notes": "private text"})
    with pytest.raises(ToolError, match="name") as error:
        await call("get_recipe_detail", recipe_id="r")
    assert "private text" not in str(error.value)


async def test_direct_inventory_summary_without_progress_receiver(respx_mock):
    route = respx_mock.get(url__startswith=f"{BASE_URL}/inventory/").respond(200, json=[])
    summary = await call("inventory_summary")
    assert summary.count("No positive stock") == 4 and route.call_count == 4
