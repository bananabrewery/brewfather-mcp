import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from brewfather_mcp import server
from brewfather_mcp.api import BASE_URL, BrewfatherClient

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def client(monkeypatch):
    monkeypatch.setattr(server, "brewfather_client", BrewfatherClient())


async def call(tool, **params):
    result = await server.mcp.call_tool(tool, params)
    return result.content[0].text


def body(route):
    return json.loads(route.calls.last.request.content)


CATEGORIES = [
    ("hop", "hops", {"alpha": 5.5, "year": 2026}),
    ("fermentable", "fermentables", {"supplier": "Supplier", "yield": 80.5}),
    ("yeast", "yeasts", {"form": "Slurry", "laboratory": None}),
    ("misc", "miscs", {"time": 0, "use": "Boil", "unit": "mg"}),
]


@pytest.mark.parametrize("kind,path,fields", CATEGORIES)
async def test_item_creation_and_edit(kind, path, fields, respx_mock):
    url = f"{BASE_URL}/inventory/{path}"
    post = respx_mock.post(url).respond(201, json={"id": "item-1"})
    patch = respx_mock.patch(f"{url}/item-1").respond(200, text="Updated")
    item = {"name": "Test", "inventory": 0, **fields}
    result = await call(f"create_{kind}", item={**item, "_id": "old", "_rev": "r", "createdAt": "old"})
    assert json.loads(result) == {"id": "item-1"}
    assert body(post) == item
    changes = {**fields, "inventory_adjust": -2.25}
    await call(f"update_{kind}", item_id="item-1", changes={**changes, "updatedAt": "ignored"})
    assert body(patch) == changes
    assert len(respx_mock.calls) == 2


@pytest.mark.parametrize("kind,path,fields", CATEGORIES)
async def test_stock_updates(kind, path, fields, respx_mock):
    patch = respx_mock.patch(f"{BASE_URL}/inventory/{path}/i").respond(200, text="Updated")
    for value in (10, -2.5):
        result = await call(f"update_{kind}_inventory", item_id="i", inventory_adjust=value)
        assert "adjusted by" in result
        assert body(patch) == {"inventory_adjust": value}
    await call(f"update_{kind}_inventory", item_id="i", inventory_amount=0)
    assert body(patch) == {"inventory": 0}
    assert len(respx_mock.calls) == 3


async def test_recipe_create_and_copy(respx_mock):
    url = f"{BASE_URL}/recipes"
    old = {"_id": "old", "_versionNumber": 1, "name": "Old", "data": {"calculated": 1},
           "createdAt": "yesterday", "updatedAt": "today"}
    fields = {"batchSize": 20, "hops": [{"_id": "link", "name": "Hop", "amount": 30}],
              "mash": {"steps": [{"stepTemp": 65}]}}
    respx_mock.get(f"{url}/old").respond(200, json=old | fields)
    post = respx_mock.post(url).respond(201, json={"id": "new"})
    result = await call("create_recipe", recipe=old | fields)
    assert json.loads(result) == {"id": "new"}
    assert body(post) == {"name": "Old", **fields}
    await call("create_recipe", recipe={"name": "Copy"}, source_recipe_id="old")
    assert body(post) == {"name": "Copy", **fields}


async def test_recipe_append_preserves_fields(respx_mock):
    url = f"{BASE_URL}/recipes/one"
    existing = {"_id": "original", "name": "A", "custom": {"year": 2025}}
    respx_mock.get(url).respond(200, json={"_id": "one", "name": "Keep", "hops": [existing]})
    patch = respx_mock.patch(url).respond(200, text="Updated")
    additions = {"hops": [{"name": "B", "amount": 30, "use": "Dry Hop", "timeUnit": "days"}],
                 "miscs": [{"name": "C"}]}
    await call("update_recipe", recipe_id="one", changes={"author": None, "_rev": "old"},
               append_ingredients=additions)
    assert body(patch) == {"author": None, "hops": [existing, *additions["hops"]],
                           "miscs": additions["miscs"]}
    assert len(respx_mock.calls) == 2


async def test_explicit_replacement_and_partial_patch(respx_mock):
    route = respx_mock.patch(f"{BASE_URL}/recipes/r").respond(200, text="Updated")
    await call("update_recipe", recipe_id="r", changes={"notes": "", "boilTime": 0})
    assert body(route) == {"notes": "", "boilTime": 0}
    await call("update_recipe", recipe_id="r", changes={"hops": []}, replace_ingredients=True)
    assert body(route) == {"hops": []}
    assert len(respx_mock.calls) == 2


@pytest.mark.parametrize("tool,args", [
    ("create_recipe", {"recipe": {"name": "  "}}),
    ("create_recipe", {"recipe": {"name": "IPA", "batchSize": 0.1}}),
    ("create_recipe", {"recipe": {"name": "IPA", "efficiency": 101}}),
    ("create_recipe", {"recipe": {"name": "IPA", "efficiency": 34.99}}),
    ("create_recipe", {"recipe": {"name": "IPA", "mashEfficiency": -1}}),
    ("create_recipe", {"recipe": {"name": "IPA", "boilTime": -1}}),
    ("create_recipe", {"recipe": {"name": "IPA", "boilSize": -1}}),
    ("create_recipe", {"recipe": {"name": "IPA", "type": "Unknown"}}),
    ("update_recipe", {"recipe_id": "id", "changes": {"hops": []}}),
    ("update_recipe", {"recipe_id": "id", "changes": {"miscs": None}}),
    ("update_recipe", {"recipe_id": "id", "changes": {"_rev": "r", "data": {}}}),
    ("update_recipe", {"recipe_id": "id", "append_ingredients": {"hops": [{}]}}),
    ("update_recipe", {"recipe_id": "id", "append_ingredients": {"unknown": []}}),
    ("update_recipe", {"recipe_id": "id", "changes": {"yeasts": []}, "replace_ingredients": True,
                       "append_ingredients": {"yeasts": [{"name": "Y"}]}}),
    ("create_hop", {"item": {"name": "Citra", "inventory_adjust": 5}}),
    ("create_yeast", {"item": {"name": "Y", "inventory": True}}),
    ("create_misc", {"item": {"inventory": 10}}),
    ("create_misc", {"item": {}}),
    ("create_fermentable", {"item": {"name": "Malt", "color": -1}}),
    ("create_yeast", {"item": {"name": "Ale", "attenuation": 101}}),
    ("create_hop", {"item": {"name": "Citra", "alpha": -1}}),
    ("update_hop", {"item_id": "x", "changes": {"_id": "y", "updatedAt": "ignored"}}),
    ("update_hop", {"item_id": "../x", "changes": {"inventory": 0}}),
    ("update_hop", {"item_id": "x", "changes": {"inventory": 0, "inventory_adjust": 1}}),
    ("update_misc", {"item_id": "x", "changes": {"inventory": "1kg"}}),
    ("update_hop_inventory", {"item_id": "x", "inventory_amount": "1_2"}),
    ("update_hop", {"item_id": "x", "changes": {"inventory_adjust": "2_0"}}),
    ("create_hop", {"item": {"name": "Citra", "inventory": "1__0"}}),
    ("update_misc", {"item_id": "x", "changes": {"inventory_adjust": "NaN"}}),
    ("update_yeast_inventory", {"item_id": "x", "inventory_amount": 1, "inventory_adjust": 1}),
    ("update_hop_inventory", {"item_id": "x", "inventory_adjust": "Infinity"}),
    ("update_fermentable_inventory", {"item_id": "x"}),
])
async def test_invalid_input_never_sent(tool, args, respx_mock):
    with pytest.raises(ToolError):
        await call(tool, **args)
    assert not respx_mock.calls


@pytest.mark.parametrize("response", [{"_id": "wrong"}, {"_id": "r", "hops": "bad"}])
async def test_failed_snapshot_never_writes(response, respx_mock):
    respx_mock.get(f"{BASE_URL}/recipes/r").respond(200, json=response)
    with pytest.raises(ToolError):
        await call("update_recipe", recipe_id="r", append_ingredients={"hops": [{"name": "A"}]})
    assert len(respx_mock.calls) == 1


async def test_create_without_id(respx_mock):
    route = respx_mock.post(f"{BASE_URL}/recipes").respond(201, json={})
    with pytest.raises(ToolError, match="before retrying"):
        await call("create_recipe", recipe={"name": "Test"})
    assert route.call_count == 1


async def test_post_rate_limit_no_retry(respx_mock):
    route = respx_mock.post(f"{BASE_URL}/recipes").respond(429, headers={"Retry-After": "0"})
    with pytest.raises(ToolError, match="rate limit"):
        await call("create_recipe", recipe={"name": "Test"})
    assert route.call_count == 1


async def test_append_after_clearing_list(respx_mock):
    url = f"{BASE_URL}/recipes/r"
    respx_mock.get(url).respond(200, json={"_id": "r", "hops": None})
    patch = respx_mock.patch(url).respond(200, text="Updated")
    additions = {"hops": [{"name": "Citra", "amount": 25}]}
    await call("update_recipe", recipe_id="r", append_ingredients=additions)
    assert body(patch) == additions


@pytest.mark.parametrize(
    "invalid",
    [
        {"amount": -0.1},
        {"time": -1},
        {"timeUnit": "hours"},
        {"alpha": 100.1},
        {"name": "   "},
    ],
)
async def test_invalid_ingredient_rejected_before_read_or_write(invalid, respx_mock):
    additions = {"hops": [{"name": "Citra", **invalid}]}
    with pytest.raises(ToolError):
        await call("update_recipe", recipe_id="r", append_ingredients=additions)
    assert not respx_mock.calls


async def test_recipe_limits_preserve_zero_and_fractional_values(respx_mock):
    route = respx_mock.post(f"{BASE_URL}/recipes").respond(201, json={"id": "r"})
    recipe = {
        "name": "Small",
        "batchSize": 0.5,
        "efficiency": 35,
        "boilTime": 0,
        "mashEfficiency": 100,
        "hops": [{"name": "A", "time": 0, "amount": 0.1, "alpha": 0}],
    }
    await call("create_recipe", recipe=recipe)
    assert body(route) == recipe


@pytest.mark.parametrize("quantity, expected", [("0", 0), (" -0.5 ", -0.5), ("+.5", 0.5), ("1.5e2", 150)])
async def test_valid_stock_strings(quantity, expected, respx_mock):
    route = respx_mock.patch(f"{BASE_URL}/inventory/hops/i").respond(200, text="Updated")
    await call("update_hop_inventory", item_id="i", inventory_adjust=quantity)
    assert body(route) == {"inventory_adjust": expected}
