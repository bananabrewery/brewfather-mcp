"""Analysis through MCP, with no external account or write permissions."""

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest
from mcp.client import Client

from brewfather_mcp import server
from brewfather_mcp.api import BASE_URL, BrewfatherClient

pytestmark = pytest.mark.anyio
HOUR = 3_600_000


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


async def call(session, tool, **params):
    result = await session.call_tool(tool, params)
    assert not result.is_error, result.content
    assert result.structured_content == json.loads(result.content[0].text)
    return result.structured_content


def recipe(router, key="r", **data):
    return router.get(f"{BASE_URL}/recipes/{key}").respond(
        200, json={"_id": key, "name": key, **data}
    )


def stock(router, category, rows):
    return router.get(f"{BASE_URL}/inventory/{category}").respond(200, json=rows)


async def test_analysis_contract(session):
    tools = [
        t for t in (await session.list_tools()).tools if t.name in server.ANALYSIS_TOOLS
    ]
    assert len(tools) == 8
    assert all(
        t.output_schema
        and t.annotations.read_only_hint
        and not t.annotations.destructive_hint
        for t in tools
    )


async def test_recipe_issues_use_embedded_ranges_and_units(session, respx_mock):
    route = recipe(
        respx_mock,
        batchSize=20,
        boilTime=60,
        og=1.04,
        fg=1.05,
        ibu=5,
        style={"name": "IPA", "ibuMin": 20, "fgMax": 1.02, "ogMin": 1.04},
        hops=[
            {
                "name": "Citra",
                "amount": 30,
                "time": 1,
                "timeUnit": "days",
                "use": "Boil",
                "alpha": 120,
            },
            {"name": "Mosaic", "amount": 25, "time": 60, "use": "Boil"},
            {
                "name": "Mosaic",
                "amount": 0,
                "time": 3,
                "timeUnit": "days",
                "use": "Dry Hop",
            },
        ],
        yeasts=[{"name": "Ale"}],
    )
    result = await call(session, "analyze_recipe", recipe_id="r")
    assert result["style"] == "IPA"
    assert (
        result["additions"][1]["index"] == 1 and result["additions"][1]["unit"] == "g"
    )
    assert {(i["field"], i["reason"]) for i in result["issues"]} == {
        ("fg", "above_og"),
        ("fg", "outside_saved_style"),
        ("ibu", "outside_saved_style"),
        ("hops[0]", "longer_than_boil"),
        ("hops[0]", "invalid_alpha"),
        ("hops[2]", "missing_or_nonpositive_amount"),
        ("yeasts[0]", "missing_or_nonpositive_amount"),
        ("yeasts[0]", "missing_unit"),
    }
    assert "style" in route.calls.last.request.url.params["include"]


async def test_empty_recipe_and_scaling_preconditions(session, respx_mock):
    route = recipe(respx_mock, batchSize=0, hops=None)
    issues = (await call(session, "analyze_recipe", recipe_id="r"))["issues"]
    assert {i["reason"] for i in issues} == {
        "empty_recipe",
        "missing_or_invalid_volume",
    }
    result = await session.call_tool(
        "scale_recipe", {"recipe_id": "r", "target_batch_size_l": 2}
    )
    assert result.is_error and "batchSize" in result.content[0].text
    assert (await call(session, "estimate_recipe_cost", recipe_id="r"))[
        "total_cost"
    ] is None
    assert route.call_count == 1


async def test_linear_preview_preserves_schedule_and_unknowns(session, respx_mock):
    route = recipe(
        respx_mock,
        batchSize=20,
        fermentables=[{"name": "Malt", "amount": 4}],
        hops=[{"name": "A", "amount": 12.5, "time": 45, "use": "Boil", "temp": 100}],
        miscs=[
            {"name": "Salt", "amount": 1},
            {"name": "Custom", "unit": "g", "amount": -2},
        ],
        yeasts=[{"name": "Ale", "unit": "pkg", "amount": 1}],
    )
    result = await call(session, "scale_recipe", recipe_id="r", target_batch_size_l=10)
    assert Decimal(result["factor"]) == Decimal("0.5")
    malt, hop, salt, custom, yeast = result["additions"]
    assert Decimal(malt["scaled_amount"]) == 2 and malt["original"]["unit"] == "kg"
    assert Decimal(hop["scaled_amount"]) == Decimal("6.25")
    assert hop["original"]["time"] == "45" and hop["original"]["temp_c"] == "100"
    assert salt["scaled_amount"] is custom["scaled_amount"] is None
    assert (
        Decimal(yeast["scaled_amount"]) == Decimal("0.5")
        and yeast["review"] == "fractional_count"
    )
    source = await call(session, "analyze_recipe", recipe_id="r")
    assert source["additions"][0]["amount"] == "4" and route.call_count == 1


async def test_compare_additions_reordered_and_equivalent(session, respx_mock):
    a = {"name": "Citra", "amount": 10, "time": 10}
    b = dict(a, amount=20)
    unknown = {"name": "Other", "unit": "scoop", "amount": 1}
    recipe(
        respx_mock,
        "a",
        batchSize=10,
        abv=5.1,
        hops=[a, b, dict(b, time=60)],
        miscs=[{"name": "Salt", "unit": "mg", "amount": 1000}, unknown],
    )
    recipe(
        respx_mock,
        "b",
        batchSize=20,
        abv=5.3,
        ibu=40,
        hops=[b, dict(a, amount=12), dict(b, time=40)],
        miscs=[{"name": "SALT", "unit": "g", "amount": 1}, unknown],
    )
    data = await call(session, "compare_recipes", recipe_id="a", other_recipe_id="b")
    assert data["delta"]["batch_size"] == "10" and data["delta"]["abv"] == "0.2"
    assert data["delta"]["ibu"] is None
    change, removed, added = data["changes"]
    assert change["before"]["amount"] == "10" and change["after"]["amount"] == "12"
    assert removed["after"] is None and removed["before"]["time"] == "60"
    assert added["before"] is None and added["after"]["time"] == "40"
    assert len(respx_mock.calls) == 2


async def test_cost_sources_and_conversions(session, respx_mock):
    detail = recipe(
        respx_mock,
        batchSize=20,
        hops=[
            {"name": "Citra", "amount": 50, "costPerAmount": 0.02},
            {"name": "Optional", "amount": 0},
        ],
        miscs=[{"name": "Salt", "unit": "mg", "amount": 250, "costPerAmount": 0}],
    )
    saved = await call(session, "estimate_recipe_cost", recipe_id="r")
    assert Decimal(saved["total_cost"]) == 1 and Decimal(
        saved["cost_per_liter"]
    ) == Decimal("0.05")
    assert len(saved["lines"]) == 2 and len(respx_mock.calls) == 1
    route = stock(
        respx_mock,
        "hops",
        [{"_id": "h", "name": "Citra", "inventory": 0, "costPerAmount": 0.03}],
    )
    stock(
        respx_mock,
        "miscs",
        [{"_id": "m", "name": "Salt", "unit": "g", "costPerAmount": 2}],
    )
    live = await call(
        session, "estimate_recipe_cost", recipe_id="r", price_source="inventory"
    )
    assert Decimal(live["total_cost"]) == 2 and Decimal(
        live["by_category"]["miscs"]
    ) == Decimal("0.5")
    assert (
        Decimal(live["lines"][1]["priced_quantity"]) == Decimal("0.25")
        and live["lines"][1]["price_unit"] == "g"
    )
    assert "costPerAmount" in route.calls.last.request.url.params["include"]
    assert live["currency"] is None and detail.call_count == 1


async def test_incomplete_costs_are_explicit(session, respx_mock):
    recipe(
        respx_mock,
        batchSize=10,
        hops=[
            {"name": "A", "amount": 1, "costPerAmount": 3},
            {"name": "B", "amount": 1},
            {"name": "C", "amount": 1, "costPerAmount": -1},
            {"name": "D"},
        ],
        yeasts=[{"name": "Y", "unit": "pkg", "amount": 1}],
    )
    stock(
        respx_mock,
        "hops",
        [
            {"_id": str(i), "name": name, "costPerAmount": 1}
            for i, name in enumerate("ACC")
        ],
    )
    stock(
        respx_mock,
        "yeasts",
        [{"_id": "y", "name": "Y", "unit": "g", "costPerAmount": 1}],
    )
    saved = await call(session, "estimate_recipe_cost", recipe_id="r")
    live = await call(
        session, "estimate_recipe_cost", recipe_id="r", price_source="inventory"
    )
    for result in (saved, live):
        assert result["total_cost"] is result["cost_per_liter"] is None
    assert saved["known_cost"] == "3" and live["known_cost"] == "1"
    assert [l["reason"] for l in live["lines"]] == [
        None,
        "missing",
        "ambiguous",
        "missing_or_invalid_amount",
        "incompatible_unit",
    ]


async def test_substitute_other_lots_listed_and_requested(session, respx_mock):
    recipe(
        respx_mock,
        hops=[
            {
                "_id": "a",
                "name": "A",
                "amount": 20,
                "alpha": 10,
                "use": "Boil",
                "substitutes": "B, C",
            }
        ],
    )

    def hop(key, name, amount=50, **extra):
        return {"_id": key, "name": name, "inventory": amount, **extra}

    stock(
        respx_mock,
        "hops",
        [
            hop("a", "A", substitutes=["D"]),
            hop("b", "B", alpha=5),
            hop("c", "C", bestBeforeDate="2001-01-01"),
            hop("d", "D", 5),
            hop("e", "E", alpha=0),
            hop("f", "Unlisted"),
            hop("g", "A"),
            hop("h", "A", 0),
        ],
    )
    data = await call(
        session,
        "suggest_ingredient_substitutions",
        recipe_id="r",
        category="hops",
        ingredient_index=0,
        candidate_names=[" e "],
    )
    assert data["eligible_count"] == 4
    other, b, e, d = data["alternatives"]
    assert other["item_id"] == "g" and other["basis"] == "same_name"
    assert b["required"] == "40" and b["adjustment"] == "equal_alpha_mass"
    assert e["basis"] == "requested" and e["adjustment"] == "same_quantity"
    assert d["name"] == "D" and not d["sufficient_for_addition"]


async def test_substitution_uses_compatible_units_only(session, respx_mock):
    recipe(respx_mock, miscs=[{"name": "A", "unit": "g", "amount": 2}])
    stock(
        respx_mock,
        "miscs",
        [{"_id": u, "name": "B", "inventory": 3000, "unit": u} for u in ("ml", "mg")],
    )
    result = await call(
        session,
        "suggest_ingredient_substitutions",
        recipe_id="r",
        category="miscs",
        ingredient_index=0,
        candidate_names=["B"],
    )
    (alternative,) = result["alternatives"]
    assert alternative["unit"] == "mg" and Decimal(alternative["required"]) == 2000


@pytest.mark.parametrize("index", [0, 1])
async def test_no_inventory_read_for_bad_addition(session, respx_mock, index):
    recipe(respx_mock, hops=[{"name": "A"}])
    result = await session.call_tool(
        "suggest_ingredient_substitutions",
        {"recipe_id": "r", "category": "hops", "ingredient_index": index},
    )
    assert result.is_error and len(respx_mock.calls) == 1


def batch(router, rows, **reference):
    base = f"{BASE_URL}/batches/b"
    router.get(base).respond(200, json={"_id": "b", **reference})
    return router.get(base + "/readings").respond(200, json=rows)


def reading(hour, sg, device="A", **extra):
    return {"time": hour * HOUR, "type": "tilt", "deviceId": device, "sg": sg, **extra}


async def test_devices_analyzed_independently_and_fresh(session, respx_mock):
    rows = [reading(t, 1.010, temp=20) for t in (0, 12, 24, 36, 48)]
    rows[2]["sg"] = 1.011
    rows += [rows[2], reading(60, 1.08)]
    rows += [reading(t, 1.05 - t / 2000, "B") for t in (0, 12, 24, 36, 48)]
    rows.append({"time": 48 * HOUR, "type": "manual", "ph": 4.3})
    live = batch(
        respx_mock, list(reversed(rows)), measuredOg=1.05, recipe={"fg": 1.012}
    )
    report = await call(
        session, "analyze_fermentation", batch_id="b", end_time=48 * HOUR
    )
    streams = {s["source"]: s for s in report["streams"]}
    assert len(streams) == 3
    a, b = streams["A"], streams["B"]
    assert a["readings"] == 6 and a["gravity"]["samples"] == 5
    assert a["stability"]["stable"] is True and a["stability"]["range_sg"] == 0.001
    assert a["apparent_attenuation_pct"] == 80 and a["sg_above_target"] == -0.002
    assert a["temperature_c"]["change"] == 0
    assert b["stability"]["stable"] is False
    assert b["gravity"]["average_change_per_day"] == -0.012
    assert (
        streams[None]["ph"]["latest"] == 4.3
        and streams[None]["stability"]["reason"] == "no_sg"
    )
    filtered = await call(
        session,
        "analyze_fermentation",
        batch_id="b",
        device_id="A",
        reading_type="tilt",
        start_time=12 * HOUR,
        end_time="1970-01-03T00:00:00Z",
        window_hours=36,
        sg_tolerance=0,
    )
    (only,) = filtered["streams"]
    assert only["source"] == "A" and only["stability"]["stable"] is False
    assert live.call_count == 2 and len(respx_mock.calls) == 3


@pytest.mark.parametrize(
    "times,reason",
    [
        ([0, 12, 24], "stale"),
        ([12, 24, 36, 48], "insufficient_span"),
        ([0, 48], "too_few_samples"),
        ([0, 12, 36, 48], "gap"),
        ([0, 12, 24, 36, 48, 48], "conflicting_or_invalid_sg"),
    ],
)
async def test_stability_unknown_for_unreliable_series(
    session, respx_mock, times, reason
):
    rows = [reading(t, 1.01) for t in times]
    if times[-1] == times[-2]:
        rows[-1]["sg"] = 1.020
    batch(respx_mock, rows, og=1.05, fg=1.012)
    report = await call(
        session, "analyze_fermentation", batch_id="b", end_time=48 * HOUR
    )
    (stream,) = report["streams"]
    assert (
        stream["stability"]["stable"] is None
        and stream["stability"]["reason"] == reason
    )
    assert stream["apparent_attenuation_pct"] is None
    assert report["target_fg"] == 1.012


async def test_sensor_anomalies_and_conflicts(session, respx_mock):
    rows = [
        reading(0, 1.02, temp=19),
        reading(1, 1.03, temp=22),
        reading(2, 1.04, temp=23),
        reading(2, 1.04, temp=22),
        reading(3, 0),
    ]
    batch(respx_mock, rows, measuredOg=1.03)
    report = await call(
        session, "analyze_fermentation", batch_id="b", end_time=3 * HOUR, window_hours=2
    )
    (stream,) = report["streams"]
    alerts = {a["reason"]: a["count"] for a in stream["alerts"]}
    assert alerts == {
        "sg_rise": 2,
        "sg_jump": 2,
        "temperature_jump": 1,
        "conflicting_or_invalid_temp": 1,
        "conflicting_or_invalid_sg": 1,
        "sg_above_measured_og": 1,
    }
    assert (
        stream["stability"]["stable"] is None
        and stream["temperature_c"]["samples"] == 2
    )
    assert stream["gravity"]["latest"] == 1.04 and stream["sg_above_target"] is None


async def test_empty_and_sparse_readings(session, respx_mock):
    batch(
        respx_mock,
        [{"type": "manual", "id": "M", "time": HOUR, "sg": 1.01}],
        measuredOg=1,
    )
    report = await call(
        session, "analyze_fermentation", batch_id="b", device_id="no-match"
    )
    assert report["streams"] == []
    report = await call(
        session, "analyze_fermentation", batch_id="b", device_id="M", end_time=HOUR
    )
    (item,) = report["streams"]
    assert (
        item["gravity"]["change"] is None and item["apparent_attenuation_pct"] is None
    )


async def test_failed_inventory_read_never_yields_estimate(session, respx_mock):
    recipe(respx_mock, hops=[{"name": "Citra", "amount": 2, "costPerAmount": 1}])
    respx_mock.get(f"{BASE_URL}/inventory/hops").respond(403)
    result = await session.call_tool(
        "estimate_recipe_cost", {"recipe_id": "r", "price_source": "inventory"}
    )
    assert (
        result.is_error
        and result.structured_content is None
        and "403" in result.content[0].text
    )


@pytest.mark.parametrize(
    "tool,args",
    [
        ("analyze_recipe", {"recipe_id": "../r"}),
        ("analyze_recipe", {"recipe_id": "r", "save": True}),
        ("compare_recipes", {"recipe_id": "r", "other_recipe_id": "a/b"}),
        ("scale_recipe", {"recipe_id": "r", "target_batch_size_l": True}),
        ("scale_recipe", {"recipe_id": "r", "target_batch_size_l": 0.49}),
        ("estimate_recipe_cost", {"recipe_id": "r", "price_source": "mixed"}),
        (
            "suggest_ingredient_substitutions",
            {"recipe_id": "r", "category": "hops", "ingredient_index": -1},
        ),
        ("analyze_fermentation", {"batch_id": "b", "start_time": 100, "end_time": 0}),
        ("analyze_fermentation", {"batch_id": "b", "end_time": "2026-01-02"}),
        ("analyze_fermentation", {"batch_id": "b", "window_hours": 0}),
        ("analyze_fermentation", {"batch_id": "b", "max_gap_hours": 0}),
        ("analyze_fermentation", {"batch_id": "b", "sg_tolerance": -1}),
    ],
)
async def test_invalid_args_before_http(session, respx_mock, tool, args):
    result = await session.call_tool(tool, args)
    assert result.is_error and not respx_mock.calls


async def test_anonymous_stream_cannot_confirm_stability(session, respx_mock):
    batch(
        respx_mock,
        [{"type": "tilt", "time": t * HOUR, "sg": 1.02, "ph": 19} for t in (0, 1, 2)],
    )
    report = await call(
        session, "analyze_fermentation", batch_id="b", end_time=2 * HOUR, window_hours=2
    )
    (item,) = report["streams"]
    assert item["ph"] is None
    assert item["stability"]["reason"] == "unidentified_sensor"
    assert item["stability"]["stable"] is None
    assert {a["reason"] for a in item["alerts"]} == {
        "unidentified_sensor",
        "conflicting_or_invalid_ph",
    }


async def test_invalid_times_and_efficiency(session, respx_mock):
    recipe(
        respx_mock,
        batchSize=10,
        efficiency=105,
        boilTime=-2,
        hops=[{"name": "Citra", "time": -1, "amount": 5}],
    )
    result = await call(session, "analyze_recipe", recipe_id="r")
    assert {i["field"] for i in result["issues"]} == {
        "efficiency",
        "boil_time",
        "hops[0]",
    }


async def test_old_sg_drop_outside_the_window_is_ignored(session, respx_mock):
    rows = [reading(t, 1.012 if t else 1.06) for t in (0, 12, 24, 36, 48, 60)]
    batch(respx_mock, rows, measuredOg=1.06, fg=1.012)
    report = await call(
        session, "analyze_fermentation", batch_id="b", end_time=60 * HOUR
    )
    (stream,) = report["streams"]
    assert stream["stability"]["stable"] and stream["stability"]["samples"] == 5
    assert stream["gravity"]["samples"] == 6 and stream["gravity"]["change"] == -0.048


@pytest.mark.parametrize(
    "fields,expected,source",
    [
        (
            {"estimatedFg": 1.014, "fg": 1.011, "recipe": {"fg": 1.01}},
            1.014,
            "estimatedFg",
        ),
        ({"estimatedFg": 0, "fg": 1.011}, 1.011, "fg"),
        ({"estimatedFg": None, "recipe": {"fg": 1.01}}, 1.01, "recipe.fg"),
        ({"measuredFg": 1.02, "estimatedFg": 0}, None, None),
    ],
)
async def test_batch_fg_reference_precedence(
    session, respx_mock, fields, expected, source
):
    batch(respx_mock, [reading(1, 1.012)], **fields)
    report = await call(session, "analyze_fermentation", batch_id="b", end_time=HOUR)
    assert report["target_fg"] == expected and report["target_fg_source"] == source
    delta = report["streams"][0]["sg_above_target"]
    if expected is None:
        assert delta is None
    else:
        assert delta == pytest.approx(1.012 - expected)
    request = next(
        c.request for c in respx_mock.calls if c.request.url.path.endswith("/batches/b")
    )
    assert "estimatedFg" in request.url.params["include"].split(",")


async def test_repeated_conflicting_samples_never_revive_a_timestamp(
    session, respx_mock
):
    batch(
        respx_mock,
        [
            reading(1, 1.045),
            reading(1, 1.043),
            reading(1, 1.045),
            reading(2, 0),
            reading(2, 1.02),
            reading(3, 1.01),
        ],
    )
    report = await call(
        session, "analyze_fermentation", batch_id="b", end_time=3 * HOUR
    )
    (stream,) = report["streams"]
    assert (
        stream["gravity"]["samples"] == 1 and stream["gravity"]["first_ms"] == 3 * HOUR
    )
    assert stream["alerts"] == [
        {"reason": "conflicting_or_invalid_sg", "count": 2, "latest_ms": 2 * HOUR}
    ]


async def test_legacy_time_is_days_is_not_compared_as_minutes(session, respx_mock):
    item = {"name": "Orange", "amount": 1, "unit": "g", "time": 1, "use": "Boil"}
    recipe(
        respx_mock, "a", batchSize=20, boilTime=60, miscs=[dict(item, timeIsDays=True)]
    )
    recipe(respx_mock, "b", batchSize=20, boilTime=60, miscs=[item])
    result = await call(session, "analyze_recipe", recipe_id="a")
    assert result["additions"][0]["time_unit"] == "days"
    assert result["issues"][0]["reason"] == "longer_than_boil"
    diff = await call(session, "compare_recipes", recipe_id="a", other_recipe_id="b")
    assert len(diff["changes"]) == 2


async def test_equivalent_dry_hop_units_do_not_create_recipe_changes(
    session, respx_mock
):
    hop = {"name": "A", "amount": 2, "use": "Dry Hop", "time": 1}
    recipe(respx_mock, "a", hops=[hop])
    recipe(respx_mock, "b", hops=[dict(hop, timeUnit="day")])
    result = await call(session, "compare_recipes", recipe_id="a", other_recipe_id="b")
    assert not result["changes"]


async def test_blank_device_ids_cannot_establish_stability(session, respx_mock):
    rows = [reading(t, 1.010, device="  ") for t in (0, 12, 24, 36, 48)]
    batch(respx_mock, rows, measuredOg=1.05)
    result = await call(session, "analyze_fermentation", batch_id="b", end_time=48*HOUR)
    (stream,) = result["streams"]
    assert stream["source"] is None
    assert stream["stability"]["reason"] == "unidentified_sensor"


async def test_sensor_boolean_is_not_a_measurement(session, respx_mock):
    batch(respx_mock, [reading(1, True)])
    result = await session.call_tool("analyze_fermentation", {"batch_id":"b"})
    assert result.is_error and "sg" in result.content[0].text


@pytest.mark.parametrize("reference", [{"estimatedFg": True}, {"recipe": {"fg": True}}, {"measuredOg": False}])
async def test_boolean_reference_never_becomes_a_gravity(session, respx_mock, reference):
    batch(respx_mock, [reading(1, 1.01)], **reference)
    result = await session.call_tool("analyze_fermentation", {"batch_id": "b"})
    assert result.is_error and "Invalid data" in result.content[0].text


async def test_temperature_jump_at_exact_decimal_boundary(session, respx_mock):
    rows = [reading(0, 1.01, temp=1.1), reading(1, 1.01, temp=4.1), reading(2, 1.01, temp=7.099)]
    batch(respx_mock, rows)
    report = await call(session, "analyze_fermentation", batch_id="b", end_time=2 * HOUR)
    jumps = [a for a in report["streams"][0]["alerts"] if a["reason"] == "temperature_jump"]
    assert jumps == [{"reason": "temperature_jump", "count": 1, "latest_ms": HOUR}]


def worked_example(heading):
    page = Path(__file__).resolve().parents[1] / "docs" / "examples.md"
    section = page.read_text(encoding="utf-8").split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]
    arguments, expected = re.findall(r"```json\n(.*?)\n```", section, re.DOTALL)
    return json.loads(arguments), json.loads(expected)


async def test_documented_shopping_list(session, respx_mock):
    arguments, expected = worked_example("Buy for three brews in one trip")
    for key, grams in (("ipa", 65), ("pale", 40)):
        recipe(respx_mock, key, hops=[{"name": "Citra", "amount": grams}])
    stock(respx_mock, "hops", [{"_id": "citra", "name": "Citra", "inventory": 80}])

    result = await call(session, "generate_shopping_list", **arguments)
    item, = result["items"]
    shown, = expected["items"]
    assert {key: item[key] for key in shown} == shown
    assert result["review"] == expected["review"] == []
    assert result["complete"] is expected["complete"] is True


async def test_documented_gravity_window(session, respx_mock):
    arguments, expected = worked_example("Check a fermentation with missing readings")
    rows = [
        reading(hour, 1.013 if hour == 0 else 1.012, device)
        for hour in (0, 12, 24, 36, 48)
        for device in ("A", "B")
        if (hour, device) != (24, "B")
    ]
    key = arguments["batch_id"]
    base = f"{BASE_URL}/batches/{key}"
    respx_mock.get(base).respond(
        200, json={"_id": key, "measuredOg": 1.06, "recipe": {"fg": 1.012}}
    )
    respx_mock.get(base + "/readings").respond(200, json=rows)
    result = await call(session, "analyze_fermentation", **arguments, end_time=48 * HOUR)
    streams = {stream["source"]: stream for stream in result["streams"]}
    assert set(streams) == {row["source"] for row in expected} == {"A", "B"}
    for row in expected:
        stream = streams[row["source"]]
        assert stream["apparent_attenuation_pct"] == 80
        shown = row["stability"]
        assert {k: stream["stability"][k] for k in shown} == shown
