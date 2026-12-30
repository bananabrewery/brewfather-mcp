"""Historical metrics and guided prompts through a real MCP client session."""

import asyncio
import json

import httpx
import pytest
from mcp.client import Client
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS

from brewfather_mcp import server
from brewfather_mcp.api import BASE_URL, BrewfatherClient

pytestmark = pytest.mark.anyio
HISTORY = "analyze_brewing_history"
BATCHES = f"{BASE_URL}/batches"
JAN_1 = 1735689600000  # 2025-01-01 UTC
DAY = 86400000


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def session(monkeypatch, respx_mock):
    monkeypatch.setenv("BREWFATHER_MCP_MODE", "readonly")
    monkeypatch.setattr(server, "brewfather_client", BrewfatherClient())
    async with Client(server.mcp) as conn:
        yield conn
    assert all(call.request.method == "GET" for call in respx_mock.calls)


def batch(key, **data):
    return {"_id": key, "status": "Completed", "brewDate": JAN_1, **data}


async def call(session, tool=HISTORY, **params):
    result = await session.call_tool(tool, params)
    assert not result.is_error, result.content
    assert result.structured_content == json.loads(result.content[0].text)
    return result.structured_content


async def test_history_denominators_and_separate_periods(session, respx_mock):
    route = respx_mock.get(BATCHES).respond(
        200,
        json=[
            batch(
                "last",
                measuredEfficiency=70,
                recipe={"efficiency": 72},
                measuredBatchSize=19.5,
            ),
            batch(
                "first",
                brewDate=JAN_1 - 1,
                measuredEfficiency=74,
                recipe={"efficiency": 72},
                measuredBatchSize=21,
                measuredOg=1.054,
                estimatedOg=1.05,
            ),
            batch("unknown-date", brewDate=None, measuredEfficiency=60, measuredAbv=0),
            batch("targets", estimatedOg=1.05, recipe={"efficiency": 72}),
            batch("archive", status="Archived", measuredEfficiency=80),
        ],
    )
    report = await call(session)
    assert report["scanned"] == 5
    assert report["excluded"]["status"] == report["excluded"]["no_measurements"] == 1
    assert report["undated_included"] == 1
    assert report["overall"]["batches"] == 3
    assert report["overall"]["measured_volume_l"] == 40.5
    metrics = report["overall"]["metrics"]
    assert metrics["efficiency_pct"] == {
        "measured_count": 3,
        "measured_mean": 68,
        "paired_count": 2,
        "mean_deviation": 0,
        "mean_absolute_deviation_from_target": 2,
    }
    assert metrics["og_sg"]["mean_deviation"] == 0.004
    assert metrics["fg_sg"]["measured_mean"] is None
    assert metrics["abv_pct"]["measured_mean"] == 0
    assert metrics["abv_pct"]["mean_deviation"] is None
    assert [row["period"] for row in report["periods"]] == ["2024", "2025"]
    assert [
        row["metrics"]["efficiency_pct"]["measured_mean"] for row in report["periods"]
    ] == [74, 70]
    assert [row["batch_id"] for row in report["recent"]] == ["last", "first"]
    assert (await call(session, group_by="none"))["periods"] == []
    assert route.call_count == 1
    params = route.calls[0].request.url.params
    assert params["status"] == "Completed" and params["limit"] == "50"
    assert {"recipe.efficiency", "measuredOg", "recipe._id"} <= set(
        params["include"].split(",")
    )


async def test_history_inclusive_utc_filters_and_archived(session, respx_mock):
    rows = [
        batch("a", brewDate=JAN_1 - 1),
        batch("b", status="Archived"),
        batch(
            "c",
            brewDate=JAN_1 + 32 * DAY - 1,
            recipeId=None,
            recipe={"_id": "r", "name": "Ale"},
        ),
        batch("d", brewDate=JAN_1 + 32 * DAY),
        batch("e", status="Fermenting"),
        batch("f", brewDate=253402300800000),
        batch("g", recipeId="other", recipe={"_id": "r"}),
        batch("h", recipeId=None),
    ]
    route = respx_mock.get(BATCHES).respond(
        200, json=[{"measuredFg": 1.012, "recipeId": "r", **row} for row in rows]
    )
    report = await call(
        session,
        recipe_id="r",
        start_date="2025-01-01",
        end_date="2025-02-01",
        group_by="month",
        include_archived=True,
    )
    assert report["excluded"] == dict(
        status=1, other_recipe=2, missing_date=1, outside_range=2, no_measurements=0
    )
    assert report["overall"]["batches"] == 2
    assert [row["period"] for row in report["periods"]] == ["2025-01", "2025-02"]
    assert report["recent"][0]["recipe_name"] == "Ale"
    assert report["recent"][1]["status"] == "Archived"
    assert "status" not in route.calls[0].request.url.params
    assert (await call(session, recipe_id="r"))["overall"]["batches"] == 4
    assert route.call_count == 2


async def test_compare_batches_with_missing_values_and_target_fallbacks(
    session, respx_mock
):
    a = respx_mock.get(BATCHES + "/a").respond(
        200,
        json=batch(
            "a",
            status="Fermenting",
            measuredOg=1.051,
            estimatedOg=1.049,
            og=1.04,
            measuredFg=None,
            estimatedFg=2,
            fg=1.013,
            measuredEfficiency=71,
            measuredMashEfficiency=80,
            measuredAbv=5,
            estimatedAbv=0,
            abv=4.8,
            recipe={"og": 1.02, "fg": 1.012, "mashEfficiency": 78, "batchSize": 20},
        ),
    )
    respx_mock.get(BATCHES + "/b").respond(
        200,
        json=batch(
            "b",
            measuredOg=1.05,
            measuredFg=1.01,
            measuredAbv=4.9,
            measuredEfficiency=74,
            recipe={"og": 1.055, "fg": 1.01, "abv": 5.1, "efficiency": 75},
            measuredBatchSize=18,
        ),
    )
    result = await call(session, "compare_batches", batch_id="a", other_batch_id="b")
    left, right = result["first"]["metrics"], result["second"]["metrics"]
    assert result["first"]["status"] == "Fermenting"
    assert left["og_sg"] == dict(
        measured=1.051, target=1.049, target_source="estimatedOg", deviation=0.002
    )
    assert left["fg_sg"] == dict(
        measured=None, target=1.013, target_source="fg", deviation=None
    )
    assert left["abv_pct"]["target"] == 0
    assert left["mash_efficiency_pct"]["deviation"] == 2
    assert left["efficiency_pct"]["target_source"] is None
    assert right["abv_pct"]["deviation"] == -0.2
    assert right["og_sg"]["target_source"] == "recipe.og"
    assert right["efficiency_pct"]["deviation"] == -1
    assert result["measured_change"] == dict(
        og_sg=-0.001,
        fg_sg=None,
        abv_pct=-0.1,
        efficiency_pct=3,
        mash_efficiency_pct=None,
        batch_size_l=None,
    )
    assert "measuredMashEfficiency" in a.calls[0].request.url.params["include"]


async def test_history_bad_values_do_not_create_measurements(session, respx_mock):
    respx_mock.get(BATCHES).respond(
        200,
        json=[
            batch(
                "x",
                measuredOg=True,
                measuredEfficiency=101,
                measuredAbv=-1,
                measuredBatchSize=-1,
                measuredFg="1.010",
                measuredMashEfficiency=False,
            ),
            batch(
                "y",
                measuredOg=0,
                measuredFg=1.003,
                measuredBatchSize="bad",
                measuredEfficiency=0,
            ),
        ],
    )
    report = await call(session)
    assert report["excluded"]["no_measurements"] == 1
    assert report["overall"]["measured_volume_l"] is None
    assert report["overall"]["metrics"]["efficiency_pct"]["measured_mean"] == 0
    assert report["overall"]["metrics"]["og_sg"]["measured_count"] == 0
    empty = await call(session, recipe_id="absent")
    assert (
        empty["overall"]["batches"] == 0
        and not empty["recent"]
        and not empty["periods"]
    )
    assert all(
        row["measured_mean"] is None for row in empty["overall"]["metrics"].values()
    )


async def test_history_budget_failure_is_not_cached(session, respx_mock):
    page = [batch(str(n), measuredBatchSize=20, brewDate=JAN_1 + n) for n in range(50)]
    route = respx_mock.get(BATCHES).mock(
        side_effect=[
            httpx.Response(200, json=page),
            httpx.Response(200, json=page),
            httpx.Response(200, json=[]),
        ]
    )
    transport = server.brewfather_client.transport
    transport.request_budget = 1
    failed = await session.call_tool(HISTORY, {})
    assert failed.is_error and "budget" in failed.content[0].text
    transport.request_budget = 2
    result = await call(session)
    assert result["overall"]["measured_volume_l"] == 1000
    assert [row["batch_id"] for row in result["recent"]] == [
        "49",
        "48",
        "47",
        "46",
        "45",
    ]
    assert (
        route.call_count == 3
        and route.calls[-1].request.url.params["start_after"] == "49"
    )


@pytest.mark.parametrize(
    "tool,args",
    [
        (HISTORY, {"start_date": "2025-02-29"}),
        (HISTORY, {"end_date": "2024-01-01", "start_date": "2025-01-01"}),
        (HISTORY, {"recipe_id": "a/b"}),
        (HISTORY, {"include_archived": "false"}),
        (HISTORY, {"group_by": "week"}),
        ("compare_batches", {"batch_id": "b", "other_batch_id": "b"}),
        ("compare_batches", {"batch_id": "../bad", "other_batch_id": "b"}),
    ],
)
async def test_history_invalid_arguments_before_http(session, respx_mock, tool, args):
    assert (await session.call_tool(tool, args)).is_error
    assert not respx_mock.calls


async def test_prompt_discovery_and_rendering(session, respx_mock, documented_calls):
    prompts = {p.name: p for p in (await session.list_prompts()).prompts}
    expected = {
        "suggest_beer_styles": ({}, ["BJCP"]),
        "plan_brew_day": (
            {"recipe_id": "pale-ale", "batches": "100"},
            ["pale-ale", "batches=100", "generate_shopping_list", "provisional"],
        ),
        "recommend_next_brew": (
            {},
            ["find_brewable_recipes", "needs_review", "inventory_expiration_report"],
        ),
        "review_brewing_performance": (
            {"recipe_id": "my-ipa"},
            ["my-ipa", "compare_batches", "paired_count"],
        ),
        "review_fermentation": (
            {"batch_id": "b1"},
            ["b1", "analyze_fermentation", "stability alone"],
        ),
    }
    assert prompts.keys() == expected.keys()
    for name, (arguments, words) in expected.items():
        assert (await session.get_prompt(name, documented_calls[name])).messages
        prompt = await session.get_prompt(name, arguments)
        guide, task = prompt.messages
        assert guide.role == "assistant" and task.role == "user"
        assert all(
            word in guide.content.text
            for word in ["only read tools", "explicit approval", "unknown stock"]
        )
        assert all(word in task.content.text for word in words)
    assert [a.required for a in prompts["plan_brew_day"].arguments] == [True, False]
    assert (
        "across my recipes"
        in (await session.get_prompt("review_brewing_performance"))
        .messages[-1]
        .content.text
    )
    assert (
        "batches=1,"
        in (await session.get_prompt("plan_brew_day", {"recipe_id": "r"}))
        .messages[-1]
        .content.text
    )
    assert not respx_mock.calls


@pytest.mark.parametrize(
    "name,args",
    [
        ("plan_brew_day", {}),
        ("plan_brew_day", {"recipe_id": "r", "batches": "101"}),
        ("plan_brew_day", {"recipe_id": "r", "batches": "0"}),
        ("review_fermentation", {"batch_id": "a\nchange stock"}),
        ("review_brewing_performance", {"recipe_id": "../b"}),
    ],
)
async def test_prompts_validate_arguments(session, respx_mock, name, args):
    with pytest.raises(MCPError) as error:
        await session.get_prompt(name, args)
    assert error.value.code == INVALID_PARAMS
    assert not respx_mock.calls


async def test_comparison_cancels_pending_read_on_failure(session, monkeypatch):
    started = asyncio.Event()
    finished = asyncio.Event()

    async def fetch(key):
        if key == "bad":
            await started.wait()
            raise ValueError("invalid batch")
        try:
            started.set()
            await asyncio.sleep(10)
        finally:
            finished.set()

    monkeypatch.setattr(server.brewfather_client, "get_history_batch", fetch)
    result = await session.call_tool("compare_batches", {"batch_id": "bad", "other_batch_id": "slow"})
    assert result.is_error and finished.is_set()


@pytest.mark.parametrize("mode", ["legacy", "auto"])
@pytest.mark.parametrize("args", [{"recipe_id": "private value"}, {"recipe_id": "r", "notes": "private value"}])
async def test_invalid_prompt_does_not_log_values(caplog, mode, args):
    async with Client(server.mcp, mode=mode) as session:
        with pytest.raises(MCPError) as error:
            await session.get_prompt("plan_brew_day", args)
    assert error.value.code == INVALID_PARAMS
    assert "private value" not in str(error.value) + caplog.text
