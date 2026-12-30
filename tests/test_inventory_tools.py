"""End-to-end read-only contracts, from a real MCP session to fake v2 responses."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from mcp.client import Client

from brewfather_mcp import server
from brewfather_mcp.api import BASE_URL, BrewfatherClient
from brewfather_mcp.queries import ListQueryParams
from brewfather_mcp.stock import best_before_date
from brewfather_mcp.transport import AccessMode

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    # Keep the MCP session's cancel scope in one task across setup and teardown.
    return "asyncio"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("BREWFATHER_MCP_MODE", "readonly")
    client = BrewfatherClient()
    monkeypatch.setattr(server, "brewfather_client", client)
    return client


@pytest.fixture
async def session(client, respx_mock):
    async with Client(server.mcp) as connection:
        yield connection
    assert all(call.request.method == "GET" for call in respx_mock.calls)


async def call(session, tool, **params):
    result = await session.call_tool(tool, params)
    assert not result.is_error, result.content
    assert result.structured_content == json.loads(result.content[0].text)
    return result.structured_content


def recipe(router, key, **groups):
    return router.get(f"{BASE_URL}/recipes/{key}").respond(
        200, json={"_id": key, "name": key, **groups}
    )


def inventory(router, kind, *rows):
    return router.get(f"{BASE_URL}/inventory/{kind}").respond(200, json=rows)


async def test_read_tools_advertise_structured_contract(session):
    tools = (await session.list_tools()).tools
    planning = [t for t in tools if t.name in server.INVENTORY_TOOLS]
    assert len(planning) == 5
    for tool in planning:
        assert tool.output_schema["type"] == "object"
        assert tool.annotations.read_only_hint and not tool.annotations.destructive_hint


async def test_shared_stock_charged_once(session, respx_mock):
    a = recipe(
        respx_mock,
        "ipa",
        hops=[
            {"_id": "a", "name": "Citra", "amount": 30, "use": "Boil"},
            {"name": "CITRA", "amount": 35, "use": "Dry Hop"},
        ],
    )
    b = recipe(respx_mock, "pale", hops=[{"name": "Citra", "amount": 40}])
    hops = inventory(respx_mock, "hops", {"_id": "a", "name": "Citra", "inventory": 50})
    check = await call(session, "check_recipe_inventory", recipe_id="ipa")
    assert check["brewable"] is False
    assert check["requirements"][0]["to_buy"] == "15"
    double = await call(session, "check_recipe_inventory", recipe_id="ipa", batches=2)
    assert double["requirements"][0]["to_buy"] == "80"
    basket = await call(
        session, "generate_shopping_list", recipe_ids=["ipa", "pale", "ipa"]
    )
    assert basket["complete"] and not basket["review"]
    assert [r["batches"] for r in basket["recipes"]] == [2, 1]
    (line,) = basket["items"]
    assert line["by_recipe"] == {"ipa": "130", "pale": "40"}
    assert line["to_buy"] == "120" and line["required"] == "170" and line["unit"] == "g"
    assert a.call_count == b.call_count == hops.call_count == 1
    assert hops.calls.last.request.url.params["inventory_exists"] == "false"
    assert len(respx_mock.calls) == 3


async def test_multiple_units_zero_stock_and_negative_balance(session, respx_mock):
    recipe(
        respx_mock,
        "r",
        fermentables=[{"name": "Malt", "amount": 2.5}],
        hops=[{"name": "Citra", "amount": 30}],
        yeasts=[{"name": "Ale", "amount": 1, "unit": "pkg"}],
        miscs=[
            {"name": "Salt", "amount": 500, "unit": "mg"},
            {"name": "Salt", "amount": 0.2, "unit": "g"},
        ],
    )
    inventory(
        respx_mock, "fermentables", {"name": "Malt", "_id": "x", "inventory": 1.5}
    )
    inventory(respx_mock, "hops", {"name": "Citra", "_id": "x", "inventory": -8})
    inventory(
        respx_mock, "yeasts", {"name": "Ale", "_id": "x", "inventory": 0, "unit": "pkg"}
    )
    inventory(
        respx_mock, "miscs", {"name": "Salt", "_id": "x", "inventory": 0.6, "unit": "g"}
    )
    result = await call(session, "generate_shopping_list", recipe_ids=["r"])
    assert result["complete"]
    assert {
        row["category"]: (Decimal(row["to_buy"]), row["unit"])
        for row in result["items"]
    } == {
        "fermentables": (1, "kg"),
        "hops": (30, "g"),
        "yeasts": (1, "pkg"),
        "miscs": (Decimal("0.1"), "g"),
    }
    assert len(respx_mock.calls) == 5


async def test_unstocked_additions_combined_without_merging_varieties(
    session, respx_mock
):
    recipe(
        respx_mock,
        "a",
        miscs=[{"name": "Salt", "amount": 1, "unit": "g"}],
        hops=[{"name": "Citra", "amount": 5, "year": 2024}],
    )
    recipe(
        respx_mock,
        "b",
        miscs=[{"name": "SALT", "amount": 250, "unit": "mg"}],
        hops=[{"name": "Citra", "amount": 5, "year": 2025}],
    )
    inventory(respx_mock, "miscs")
    inventory(respx_mock, "hops")
    result = await call(session, "generate_shopping_list", recipe_ids=["a", "b"])
    assert len(result["items"]) == 3
    assert all(r["item_id"] is None for r in result["items"])
    salts = [row for row in result["items"] if row["category"] == "miscs"]
    assert len(salts) == 1 and Decimal(salts[0]["to_buy"]) == Decimal("1.25")
    assert salts[0]["unit"] == "g"
    assert {
        row["attributes"]["year"]
        for row in result["items"]
        if row["category"] == "hops"
    } == {2024, 2025}


async def test_uncertain_stock_never_becomes_confirmed_shopping(session, respx_mock):
    recipe(
        respx_mock,
        "r",
        hops=[
            {"name": "Citra", "amount": 20},
            {"name": "Cascade", "amount": 5, "_id": "old"},
            {"name": "Other", "amount": 3},
            {"name": "Untracked", "amount": None},
            {"name": "Expired", "amount": 1},
            {"name": "Zero", "amount": 0},
        ],
        yeasts=[{"name": "Ale", "unit": "pkg", "amount": 0.5}],
        miscs=[{"name": "Custom", "amount": 1}],
    )
    inventory(
        respx_mock,
        "hops",
        {"name": "Citra", "year": 2024, "_id": "a", "inventory": 25},
        {"name": "Citra", "year": 2025, "_id": "b", "inventory": 30},
        {"name": "Cascade", "_id": "c", "inventory": 10},
        {"name": "Other", "_id": "d", "inventory": None},
        {"name": "Expired", "_id": "e", "inventory": 5, "bestBeforeDate": "2000-01-01"},
    )
    inventory(
        respx_mock, "yeasts", {"name": "Ale", "_id": "y", "inventory": 5, "unit": "g"}
    )
    inventory(respx_mock, "miscs")
    result = await call(session, "check_recipe_inventory", recipe_id="r")
    assert result["brewable"] is None
    issues = result["review"]
    assert sorted(i["reason"] for i in issues) == sorted(
        [
            "ambiguous",
            "conflict",
            "unknown_stock",
            "missing_amount",
            "past_best_before",
            "incompatible_unit",
            "incompatible_unit",
        ]
    )
    assert [c["attributes"]["year"] for c in issues[0]["candidates"]] == [2024, 2025]
    assert issues[1]["requested_id"] == "old"
    assert len(result["requirements"]) == 1
    shopping = await call(session, "generate_shopping_list", recipe_ids=["r"])
    assert not shopping["complete"] and not shopping["items"]
    assert shopping["review"] == issues


async def test_empty_recipes_are_not_brewable(session, respx_mock):
    recipe(respx_mock, "empty", miscs=None, hops=[{"name": "Zero", "amount": 0}])
    check = await call(session, "check_recipe_inventory", recipe_id="empty")
    assert check["brewable"] is None and check["review"][0]["reason"] == "empty_recipe"
    assert len(respx_mock.calls) == 1


async def test_search_independent_recipes_and_cursor(session, respx_mock):
    def row(key, amount):
        return {"_id": key, "name": key, "hops": [{"name": "Citra", "amount": amount}]}

    listing = respx_mock.get(f"{BASE_URL}/recipes").mock(
        side_effect=[
            httpx.Response(
                200, json=[row("a", 30), row("b", 30), row("c", 60), row("d", None)]
            ),
            httpx.Response(200, json=[row("e", 40)]),
        ]
    )
    inventory(respx_mock, "hops", {"name": "Citra", "_id": "h", "inventory": 40})
    page = await call(session, "find_brewable_recipes", limit=4)
    assert [r["recipe_id"] for r in page["brewable"]] == ["a", "b"]
    assert page["short"][0]["recipe_id"] == "c"
    assert page["needs_review"][0]["review_reasons"] == ["missing_amount"]
    assert page["scanned"] == 4 and page["next_start_after"] == "d"
    next_page = await call(
        session, "find_brewable_recipes", start_after=page["next_start_after"]
    )
    assert (
        next_page["next_start_after"] is None
        and next_page["brewable"][0]["recipe_id"] == "e"
    )
    params = listing.calls.last.request.url.params
    assert params["start_after"] == "d"
    assert set(params["include"].split(",")) == {
        "hops",
        "fermentables",
        "yeasts",
        "miscs",
    }
    assert len(respx_mock.calls) == 3


async def test_large_recipe_page_has_no_per_recipe_requests(session, respx_mock):
    recipes = [
        {"_id": str(i), "name": "Ale", "hops": [{"name": "Citra", "amount": 50}]}
        for i in range(100)
    ]
    respx_mock.get(f"{BASE_URL}/recipes").mock(
        side_effect=[
            httpx.Response(200, json=recipes[:50]),
            httpx.Response(200, json=recipes[50:]),
        ]
    )
    rows = [{"_id": str(i), "name": "Hops", "inventory": 1} for i in range(100)]
    hops = respx_mock.get(f"{BASE_URL}/inventory/hops").mock(
        side_effect=[
            httpx.Response(200, json=rows[:50]),
            httpx.Response(200, json=rows[50:]),
            httpx.Response(
                200, json=[{"_id": "last", "name": "Citra", "inventory": 50}]
            ),
        ]
    )
    for _ in range(2):
        result = await call(session, "find_brewable_recipes", limit=100)
        assert len(result["brewable"]) == 100
    assert hops.calls.last.request.url.params["start_after"] == "99"
    assert len(respx_mock.calls) == 5


async def test_inventory_failure_cannot_create_a_false_shortage(session, respx_mock):
    recipe(respx_mock, "r", hops=[{"name": "Citra", "amount": 30}])
    respx_mock.get(f"{BASE_URL}/inventory/hops").respond(403)
    result = await session.call_tool("generate_shopping_list", {"recipe_ids": ["r"]})
    assert (
        result.is_error
        and result.structured_content is None
        and "403" in result.content[0].text
    )


async def test_budget_fails_closed_even_when_last_page_is_full(
    session, respx_mock, client
):
    client.transport.request_budget = 2
    recipe(respx_mock, "r", hops=[{"name": "Citra", "amount": 30}])
    inventory(
        respx_mock, "hops", *[{"_id": str(i), "name": "Other"} for i in range(50)]
    )
    result = await session.call_tool("check_recipe_inventory", {"recipe_id": "r"})
    assert result.is_error and "budget" in result.content[0].text
    assert len(respx_mock.calls) == 2


async def test_expiry_report_boundaries_and_dates(session, respx_mock):
    as_of = date(2026, 1, 1)
    timestamp = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp())
    dates = [
        "2026-02-01",
        "2026-01-31",
        timestamp * 1000,
        None,
        "2025-12-30",
        "invalid",
    ]
    route = inventory(
        respx_mock,
        "hops",
        *[
            {"_id": str(i), "name": f"Hop {i}", "inventory": 1, "bestBeforeDate": value}
            for i, value in enumerate(dates)
        ],
        {
            "_id": "ignored",
            "name": "Zero",
            "inventory": 0,
            "bestBeforeDate": "2020-01-01",
        },
    )
    result = await call(
        session, "inventory_expiration_report", category="hops", as_of=as_of.isoformat()
    )
    assert result["positive_items"] == 6 and result["later_count"] == 1
    assert len(result["unknown_dates"]) == 2
    assert [(row["status"], row["days_remaining"]) for row in result["entries"]] == [
        ("past_best_before", -2),
        ("today", 0),
        ("upcoming", 30),
    ]
    params = route.calls.last.request.url.params
    assert (
        params["inventory_exists"] == "true" and "bestBeforeDate" in params["include"]
    )
    result = await call(
        session,
        "inventory_expiration_report",
        category="hops",
        as_of="2026-01-01",
        days=0,
    )
    assert len(result["entries"]) == 2 and route.call_count == 1


@pytest.mark.parametrize(
    "value",
    [
        1767225600,
        "1767225600000",
        {"_seconds": 1767225600},
        {"seconds": 1767225600},
        "2026-01-01T22:00:00-05:00",
    ],
)
async def test_supported_dates(value):
    assert best_before_date(value) == date(2026, 1, 1)


@pytest.mark.parametrize(
    "value", [None, 0, False, {}, [], {"seconds": True}, "not a date", 10**30]
)
async def test_unknown_dates(value):
    assert best_before_date(value) is None


async def test_complete_value_and_category_totals(session, respx_mock):
    for kind, qty, cost in [
        ("hops", 100, 0.025),
        ("fermentables", 1.25, 2.50),
        ("miscs", 1, 0),
        ("yeasts", 0.5, 4),
    ]:
        inventory(
            respx_mock,
            kind,
            {
                "_id": "x",
                "name": "Test",
                "unit": "pkg",
                "inventory": qty,
                "costPerAmount": cost,
            },
        )
    result = await call(session, "inventory_valuation")
    assert (
        result["priced_items"] == result["positive_items"] == 4
        and not result["unpriced"]
    )
    assert Decimal(result["total_value"]) == Decimal("7.625")
    assert Decimal(result["known_value_by_category"]["hops"]) == Decimal("2.50")
    assert result["currency"] is None
    report = await call(session, "inventory_expiration_report")
    assert len(report["unknown_dates"]) == 4
    assert len(respx_mock.calls) == 4


async def test_valuation_reveals_partial_totals(session, respx_mock):
    rows = [
        {
            "_id": str(i),
            "name": "Y",
            "unit": "pkg",
            "inventory": 1,
            "costPerAmount": price,
        }
        for i, price in enumerate([3, None, -2, "oops", "NaN", False])
    ]
    inventory(
        respx_mock,
        "yeasts",
        *rows,
        {"_id": "a", "name": "A", "inventory": 1, "costPerAmount": 2},
        {"_id": "b", "name": "B", "inventory": -2, "costPerAmount": 4},
    )
    result = await call(session, "inventory_valuation", category="yeasts")
    assert result["total_value"] is None and result["known_value"] == "3"
    assert result["positive_items"] == 7 and result["priced_items"] == 1
    assert [i["reason"] for i in result["unpriced"]] == ["missing_cost"] + [
        "invalid_cost"
    ] * 4 + ["missing_unit"]


@pytest.mark.parametrize(
    "tool,args",
    [
        ("check_recipe_inventory", {"recipe_id": "../a"}),
        ("check_recipe_inventory", {"recipe_id": "r", "batches": True}),
        ("check_recipe_inventory", {"recipe_id": "r", "batches": 0}),
        ("check_recipe_inventory", {"recipe_id": "r", "batches": 101}),
        ("generate_shopping_list", {"recipe_ids": ["r"] * 101}),
        ("generate_shopping_list", {"recipe_ids": ["ok", "bad/path"]}),
        ("generate_shopping_list", {"recipe_ids": []}),
        ("generate_shopping_list", {"recipe_ids": ["r"], "multiplier": 2}),
        ("inventory_valuation", {"category": "unknown"}),
        ("inventory_expiration_report", {"days": -1}),
        ("inventory_expiration_report", {"days": 3651}),
        ("find_brewable_recipes", {"start_after": "bad/id"}),
        ("inventory_expiration_report", {"as_of": "2026-02-31"}),
        ("find_brewable_recipes", {"limit": 101}),
        ("find_brewable_recipes", {"limit": 0}),
    ],
)
async def test_invalid_args_never_reach_api(session, respx_mock, tool, args):
    result = await session.call_tool(tool, args)
    assert result.is_error
    assert not respx_mock.calls


async def test_exact_balance_after_converting_repeated_additions(session, respx_mock):
    recipe(
        respx_mock,
        "r",
        miscs=[
            {"name": "Salt", "amount": 10, "unit": "g"},
            {"name": "Salt", "amount": 18.349523125, "unit": "g"},
        ],
    )
    inventory(
        respx_mock, "miscs", {"name": "Salt", "_id": "s", "inventory": 3, "unit": "oz"}
    )
    result = await call(session, "check_recipe_inventory", recipe_id="r", batches=3)
    assert result["brewable"]
    (line,) = result["requirements"]
    assert Decimal(line["by_recipe"]["r"]) == Decimal(line["required"]) == 3
    assert Decimal(line["to_buy"]) == 0


async def test_invalid_stock_is_not_cached(session, respx_mock):
    recipe(respx_mock, "r", hops=[{"name": "Citra", "amount": 30}])
    route = respx_mock.get(f"{BASE_URL}/inventory/hops").mock(
        side_effect=[
            httpx.Response(
                200, json=[{"_id": "a", "name": "Citra", "inventory": "private"}]
            ),
            httpx.Response(200, json=[{"_id": "a", "name": "Citra", "inventory": 30}]),
        ]
    )
    bad = await session.call_tool("check_recipe_inventory", {"recipe_id": "r"})
    assert bad.is_error and "private" not in bad.content[0].text
    good = await call(session, "check_recipe_inventory", recipe_id="r")
    assert good["brewable"] and route.call_count == 2


async def test_inventory_edit_refreshes_cached_plan(client, respx_mock):
    client.transport.mode = AccessMode.READWRITE
    recipe(respx_mock, "r", hops=[{"name": "Citra", "amount": 30}])
    hops = respx_mock.get(f"{BASE_URL}/inventory/hops").mock(
        side_effect=[
            httpx.Response(200, json=[{"_id": "h", "name": "Citra", "inventory": 20}]),
            httpx.Response(200, json=[{"_id": "h", "name": "Citra", "inventory": 30}]),
        ]
    )
    write = respx_mock.patch(f"{BASE_URL}/inventory/hops/h").respond(
        200, text="Updated"
    )
    async with Client(server.mcp) as conn:
        before = await call(conn, "generate_shopping_list", recipe_ids=["r"])
        assert before["items"][0]["to_buy"] == "10"
        edit = await conn.call_tool(
            "update_hop_inventory", {"item_id": "h", "inventory_adjust": 10}
        )
        assert not edit.is_error
        after = await call(conn, "generate_shopping_list", recipe_ids=["r"])
        assert after["complete"] and not after["items"]
    assert write.call_count == 1 and hops.call_count == 2


async def test_known_shortage_and_unknowns_stay_visible_together(session, respx_mock):
    recipe(
        respx_mock,
        "r",
        hops=[{"name": "Cascade", "amount": 30}, {"name": "Citra", "amount": 10}],
    )
    inventory(respx_mock, "hops", {"_id": "h", "name": "Citra", "inventory": None})
    check = await call(session, "check_recipe_inventory", recipe_id="r")
    assert check["brewable"] is False
    shopping = await call(session, "generate_shopping_list", recipe_ids=["r"])
    assert (
        not shopping["complete"] and shopping["review"][0]["reason"] == "unknown_stock"
    )
    (line,) = shopping["items"]
    assert line["name"] == "Cascade" and line["to_buy"] == "30"


async def test_volume_shortage_in_recorded_stock_unit(session, respx_mock):
    recipe(
        respx_mock,
        "r",
        miscs=[
            {"name": "Juice", "amount": 750, "unit": "ml"},
            {"name": "Juice", "amount": 0.5, "unit": "l"},
        ],
    )
    inventory(
        respx_mock,
        "miscs",
        {"_id": "juice", "name": "Juice", "inventory": 1, "unit": "l"},
    )
    shopping = await call(session, "generate_shopping_list", recipe_ids=["r"])
    (line,) = shopping["items"]
    assert line["unit"] == "l"
    assert Decimal(line["to_buy"]) == Decimal("0.25")
    assert Decimal(line["by_recipe"]["r"]) == Decimal("1.25")


async def test_cached_single_page_cannot_truncate_a_report(session, client, respx_mock):
    first = [
        {"_id": str(i), "name": "Hops", "inventory": 1, "costPerAmount": 1}
        for i in range(50)
    ]
    last = [{"_id": "last", "name": "Citra", "inventory": 1, "costPerAmount": 5}]
    route = respx_mock.get(f"{BASE_URL}/inventory/hops").mock(
        side_effect=[
            httpx.Response(200, json=first),
            httpx.Response(200, json=first),
            httpx.Response(200, json=last),
        ]
    )
    params = ListQueryParams(
        limit=50, inventory_exists=True, include="unit,bestBeforeDate,costPerAmount"
    )
    assert await client.get_list_records("inventory/hops", params) == first
    report = await call(session, "inventory_valuation", category="hops")
    assert report["total_value"] == "55" and report["positive_items"] == 51
    assert route.calls[0].request.url == route.calls[1].request.url
    assert route.call_count == 3


async def test_planning_accepts_maximum_batch_count(session, respx_mock):
    detail = recipe(respx_mock, "r", hops=[{"name": "Citra", "amount": 10}])
    stock = inventory(
        respx_mock, "hops", {"_id": "h", "name": "Citra", "inventory": 900}
    )
    check = await call(session, "check_recipe_inventory", recipe_id="r", batches=100)
    shopping = await call(session, "generate_shopping_list", recipe_ids=["r"] * 100)
    assert shopping["items"] == check["requirements"]
    assert shopping["items"][0]["to_buy"] == "100"
    assert detail.call_count == stock.call_count == 1


async def test_search_defers_candidate_details_until_stock_check(
    session, respx_mock, monkeypatch
):
    from brewfather_mcp import planning

    rows = [
        {"_id": str(i), "name": "Ale", "hops": [{"name": "Citra", "amount": 30}]}
        for i in range(25)
    ]
    respx_mock.get(f"{BASE_URL}/recipes").respond(200, json=rows)
    recipe(respx_mock, "0", hops=rows[0]["hops"])
    inventory(
        respx_mock,
        "hops",
        *[{"_id": str(i), "name": "Citra", "inventory": 20} for i in range(10)],
    )
    with monkeypatch.context() as scoped:
        scoped.setattr(
            planning,
            "_candidates",
            lambda *_: pytest.fail("Unexpected lot expansion during search"),
        )
        result = await call(session, "find_brewable_recipes")
        assert len(result["needs_review"]) == 25
        assert all(r["review_reasons"] == ["ambiguous"] for r in result["needs_review"])
    full = await call(session, "check_recipe_inventory", recipe_id="0")
    assert len(full["review"][0]["candidates"]) == 10
    assert len(respx_mock.calls) == 3


async def test_planning_and_pricing_reuse_the_same_stock(session, respx_mock):
    recipe(respx_mock, "r", hops=[{"name": "Citra", "amount": 10}])
    stock = inventory(
        respx_mock, "hops", {"_id": "h", "name": "Citra", "inventory": 15, "costPerAmount": 2}
    )
    plan = await call(session, "check_recipe_inventory", recipe_id="r")
    assert plan["brewable"]
    cost = await call(session, "estimate_recipe_cost", recipe_id="r", price_source="inventory")
    assert Decimal(cost["total_cost"]) == 20
    assert stock.call_count == 1
    assert "costPerAmount" in stock.calls.last.request.url.params["include"]


async def test_malformed_price_is_not_a_valuation(session, respx_mock):
    inventory(respx_mock, "hops", {"_id": "h", "name": "Citra", "inventory": 1, "costPerAmount": "1_2"})
    result = await call(session, "inventory_valuation", category="hops")
    assert result["total_value"] is None
    assert result["unpriced"][0]["reason"] == "invalid_cost"
