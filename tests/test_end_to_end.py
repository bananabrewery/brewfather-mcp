"""Contracts from MCP arguments through HTTP and back to the formatted output."""

import asyncio
import json
import os
import runpy
import sys
import tomllib
from importlib import metadata
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from mcp import StdioServerParameters
from mcp.client import Client
from mcp.server.mcpserver.exceptions import ToolError

from brewfather_mcp import http_runner, main, server
from brewfather_mcp.api import BASE_URL, BrewfatherClient
from brewfather_mcp.transport import RateLimitError


@pytest.fixture
def client(monkeypatch):
    client = BrewfatherClient()
    monkeypatch.setattr(server, "brewfather_client", client)
    return client


def test_http_entry_point(monkeypatch):
    run = Mock()
    monkeypatch.setattr(http_runner.uvicorn, "run", run)
    monkeypatch.setattr(sys, "argv", ["http_runner.py"])
    runpy.run_path("src/http_runner.py", run_name="__main__")
    assert run.call_args.kwargs["host"] == "127.0.0.1"
    assert run.call_args.kwargs["port"] == 8000
    assert not run.call_args.kwargs["access_log"]
    http_runner.run_http_server(port=9876, log_level="WARNING")
    assert run.call_args.kwargs["port"] == 9876
    assert run.call_args.kwargs["log_level"] == "warning"


@pytest.mark.asyncio
async def test_sse_keeps_loopback_checks_inside_docker(monkeypatch):
    monkeypatch.setenv("BREWFATHER_MCP_PUBLISHED_IP", "127.0.0.1")
    run = Mock()
    monkeypatch.setattr(http_runner.uvicorn, "run", run)
    http_runner.run_http_server(host="0.0.0.0", port=8765)
    # The SDK sends the rejection before raising to abort the SSE connection.
    transport = httpx.ASGITransport(app=run.call_args.args[0], raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost:8765") as http:
        assert (await http.get("/sse", headers={"Host": "external.invalid"})).status_code == 421
        assert (await http.get("/sse", headers={"Origin": "https://external.invalid"})).status_code == 403
        assert (await http.post("/messages/", json={}, headers={"Origin": "https://external.invalid"})).status_code == 403


def test_stdio_debug(monkeypatch, capsys):
    monkeypatch.setenv("BREWFATHER_MCP_DEBUG", "0")
    monkeypatch.setattr(sys, "argv", ["brewfather-mcp", "--debug"])
    run = AsyncMock()
    monkeypatch.setattr(server.mcp, "run_stdio_async", run)
    main.main()
    assert os.environ["BREWFATHER_MCP_DEBUG"] == "1"
    assert not capsys.readouterr().out
    run.assert_awaited_once()


def test_stdio_entry_point_defaults_to_no_capture(monkeypatch, capsys):
    monkeypatch.delenv("BREWFATHER_MCP_DEBUG", raising=False)
    monkeypatch.setattr(sys, "argv", ["brewfather-mcp"])
    run = AsyncMock()
    monkeypatch.setattr(server.mcp, "run_stdio_async", run)
    runpy.run_path(main.__file__, run_name="__main__")
    run.assert_awaited_once()
    assert "BREWFATHER_MCP_DEBUG" not in os.environ
    assert capsys.readouterr().out == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_stdio_session(mode):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "brewfather_mcp.main"],
        cwd="src",
        env={
            k: v
            for k, v in os.environ.items()
            if k.startswith(("BREWFATHER_", "PYTHON_DOTENV_"))
        },
    )
    async with asyncio.timeout(20), Client(params, mode=mode) as session:
        tools = (await session.list_tools()).tools
        assert len(tools) == 46
        if mode == "legacy":
            assert session.session.initialize_result.server_info.version == server.server_version()
        read_tools = {t.name for t in tools if t.annotations and t.annotations.read_only_hint}
        assert len(read_tools) == 31
        assert all(not name.startswith(("create_", "update_", "delete_")) for name in read_tools)
        assert {t.name for t in tools if t.output_schema} == server.STRUCTURED_TOOLS
        result = await session.call_tool("list_inventory_categories", {})
        assert not result.is_error and "Hops" in result.content[0].text
        prompt = await session.get_prompt("suggest_beer_styles")
        assert [m.role for m in prompt.messages] == ["assistant", "user"]


RECIPE = {
    "_id": "r",
    "name": "Sample",
    "boilTime": 60.5,
    "style": {"name": "IPA", "category": "Pale", "styleGuide": "BJCP"},
    "hops": [{"name": "A", "amount": 1.5, "time": 0}],
    "fermentables": [{"name": "Malt", "amount": 3, "use": "Mash", "time": 60}],
    "miscs": [{"name": "Salt"}],
    "yeasts": None,
    "mash": {
        "name": "Single",
        "steps": [{"type": "Infusion", "stepTemp": 65, "stepTime": 50, "rampTime": 0}],
    },
    "boilSteps": [{"time": 0, "name": "Cool"}],
    "_created": {"_seconds": 1700000000, "_nanoseconds": 0},
    "water": {
        "mashPh": 5.2,
        "acidPhAdjustment": 0,
        "mashAdjustments": {"calciumChloride": 1},
    },
    "abv": 5,
    "og": 1.05,
    "fg": 1.01,
    "preBoilGravity": 1.04,
    "postBoilGravity": 1.05,
    "boilSize": 25,
    "batchSize": 20,
    "attenuation": 80,
    "efficiency": 73,
    "mashEfficiency": 77,
}
BATCH = {
    "_id": "b",
    "name": "Sample",
    "recipe": RECIPE,
    "measuredMashPh": 5.3,
    "measuredOg": 1.06,
    "measuredFg": 1.015,
    "measuredAbv": 6,
    "measuredPreBoilGravity": 1.04,
    "measuredPostBoilGravity": 1.06,
    "measuredFirstWortGravity": 1.07,
    "measuredBoilSize": 24,
    "measuredKettleSize": 21,
    "measuredBatchSize": 19,
    "measuredFermenterTopUp": 0,
    "measuredBottlingSize": 18,
    "measuredAttenuation": 81,
    "measuredEfficiency": 75,
    "measuredMashEfficiency": 79,
    "measuredKettleEfficiency": 82,
    "measuredConversionEfficiency": 95,
    "measuredBottlingTemp": 0,
    "notes": [{"note": "Test note", "timestamp": 1700000000000, "type": "manual"}],
    "measurementDevices": [{"name": "Thermometer"}],
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path,listing,detail,key,record,expected",
    [
        (
            "recipes",
            "list_recipes",
            "get_recipe_detail",
            "recipe_id",
            RECIPE,
            [
                "60.5 minutes",
                "Category: Pale",
                "Style Guide: BJCP",
                "3.0 kg",
                "1.5 g",
                "50 min",
                "CaCl2: 1.0g",
            ],
        ),
        (
            "batches",
            "list_batches",
            "get_batch_detail",
            "batch_id",
            BATCH,
            [
                "Measured OG: 1.06 (+0.010)",
                "Thermometer",
                "Test note",
                "Batch Size: 19.0L (-1.00L)",
                "Bottling temperature: 0.0°C",
            ],
        ),
        (
            "inventory/fermentables",
            "list_fermentables",
            "get_fermentable_detail",
            "identifier",
            {"_id": "f", "name": "Sample", "inventory": 1.25},
            ["1.25 kg"],
        ),
        (
            "inventory/hops",
            "list_hops",
            "get_hop_detail",
            "identifier",
            {
                "_id": "h",
                "name": "Sample",
                "inventory": 20,
                "use": "Dry Hop",
                "time": 2,
            },
            ["20.0 g", "2 days"],
        ),
        (
            "inventory/yeasts",
            "list_yeasts",
            "get_yeast_detail",
            "identifier",
            {"_id": "y", "name": "Sample", "unit": "pkg", "inventory": 1, "minTemp": 0},
            ["1.0 pkg", "0.0°C"],
        ),
        (
            "inventory/miscs",
            "list_misc_items",
            "get_misc_detail",
            "item_id",
            {"_id": "m", "name": "Sample", "unit": "mg", "inventory": 5},
            ["5.0 mg"],
        ),
    ],
)
async def test_formatted_resources(
    client, respx_mock, path, listing, detail, key, record, expected
):
    url = f"{BASE_URL}/{path}"
    respx_mock.get(url).respond(200, json=[record])
    respx_mock.get(f"{url}/{record['_id']}").respond(200, json=record)
    async with Client(server.mcp) as session:
        result = await session.call_tool(listing, {})
        assert not result.is_error and "Sample" in result.content[0].text
        result = await session.call_tool(detail, {key: record["_id"]})
        assert not result.is_error, result.content
        assert all(part in result.content[0].text for part in expected), result.content
    assert len(respx_mock.calls) == 2


@pytest.mark.asyncio
async def test_structured_wire_contract(client, respx_mock):
    route = respx_mock.get(f"{BASE_URL}/recipes/r").respond(200, json={"_id": "r", "name": "Sample"})
    outputs = []
    for mode in ("legacy", "auto"):
        async with Client(server.mcp, mode=mode) as session:
            tools = (await session.list_tools()).tools
            schema = next(t for t in tools if t.name == "analyze_recipe").model_dump(by_alias=True)
            assert schema["inputSchema"]["required"] == ["recipe_id"]
            assert schema["outputSchema"]["type"] == "object"
            assert schema["annotations"]["readOnlyHint"]
            result = await session.call_tool("analyze_recipe", {"recipe_id": "r"})
            wire = result.model_dump(by_alias=True)
            assert not wire["isError"]
            assert wire["structuredContent"] == json.loads(wire["content"][0]["text"])
            outputs.append(wire["structuredContent"])
    assert outputs[0] == outputs[1]
    assert route.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_write_guard_before_sdk_conversion(client, respx_mock, mode):
    async with Client(server.mcp, mode=mode) as session:
        for name, args in [
            ("update_batch", {"batch_id": "b", "measuredFg": "null"}),
            (
                "update_batch",
                {"batch_id": "b", "measuredOG": 1.01, "status": "Completed"},
            ),
            (
                "update_recipe",
                {
                    "recipe_id": "r",
                    "changes": {"hops": []},
                    "replace_ingredients": "yes",
                },
            ),
            (
                "update_recipe",
                {"recipe_id": "r", "changes": {"hops": []}, "replace_ingredients": 1},
            ),
            ("delete_recipe", {"recipe_id": "r"}),
        ]:
            assert (await session.call_tool(name, args)).is_error
        assert not respx_mock.calls
        route = respx_mock.patch(f"{BASE_URL}/batches/b").respond(200, text="Updated")
        result = await session.call_tool(
            "update_batch", {"batch_id": "b", "measuredFg": None}
        )
        assert not result.is_error
        assert json.loads(route.calls.last.request.content) == {"measuredFg": None}


@pytest.mark.asyncio
async def test_parallel_inventory_is_ordered(client, respx_mock):
    started = set()
    ready = asyncio.Event()

    async def fetch(request):
        started.add(request.url.path)
        if len(started) == 4:
            ready.set()
        await ready.wait()
        return httpx.Response(200, json=[])

    respx_mock.get(url__startswith=f"{BASE_URL}/inventory/").mock(side_effect=fetch)
    async with asyncio.timeout(5), client.transport.session():
        result = await server.inventory_summary(AsyncMock())
    assert len(respx_mock.calls) == 4
    assert (
        result.index("Fermentables")
        < result.index("Hops")
        < result.index("Yeasts")
        < result.index("Miscellaneous")
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [401, 403, 429])
async def test_summary_stops_on_global_errors(client, respx_mock, code):
    respx_mock.get(url__startswith=f"{BASE_URL}/inventory/").respond(code)
    with pytest.raises(RateLimitError if code == 429 else httpx.HTTPStatusError):
        await server.inventory_summary(AsyncMock())


@pytest.mark.asyncio
async def test_tracker_and_sensors(client, respx_mock):
    url = f"{BASE_URL}/batches/b"
    stage = {
        "name": "Mash",
        "type": "tracker",
        "duration": 3600,
        "position": 1,
        "step": 0,
        "paused": True,
        "steps": [
            {
                "type": "mash",
                "time": 60,
                "value": 65,
                "description": "Hold",
                "tooltip": "Rest",
            },
            {"type": "event", "name": "Add hops", "time": 0},
        ],
    }
    respx_mock.get(url + "/brewtracker").mock(
        side_effect=[
            httpx.Response(200, json={}),
            httpx.Response(200, json={"stages": [stage], "active": True}),
            httpx.Response(
                200,
                json={"stages": [dict(stage, steps=[])], "completed": True, "stage": 1},
            ),
        ]
    )
    assert "No brewtracker" in await server.get_batch_brewtracker("b")
    text = await server.get_batch_brewtracker("b")
    assert all(
        x in text for x in ["60 min", "PAUSED", "1 min", "65.0°C", "Hold", "Rest"]
    )
    assert "Add hops @ 0 min\n" in text
    assert text.count("📝") == text.count("💡") == 1
    text = await server.get_batch_brewtracker("b")
    assert "1/0" not in text and "Stage 2 of 1" not in text
    reading = {
        "time": 100000,
        "type": "tilt",
        "deviceId": "D1",
        "id": "Tilt",
        "temp": 20,
        "sg": 1.06,
        "ph": 5,
        "battery": 4,
        "target_temp": 0,
        "rssi": -60,
        "angle": 0,
        "comment": "testing",
        "pressure": 0,
    }
    respx_mock.get(url + "/readings/last").mock(
        side_effect=[httpx.Response(200, json=reading), httpx.Response(404)]
    )
    text = await server.get_batch_last_reading("b")
    assert all(
        x in text for x in ["Device ID: D1", "1.0600", "0.0°C", "testing", "-60.0 dBm"]
    )
    assert "No reading" in await server.get_batch_last_reading("b")
    rows = [
        reading,
        dict(reading, time=200000),
        dict(reading, time=300000, sg=1.01, temp=22),
    ]
    respx_mock.get(url + "/readings").mock(
        side_effect=[
            httpx.Response(200, json=rows),
            httpx.Response(
                200, json=rows + [dict(reading, time=400000, deviceId="D2")]
            ),
            httpx.Response(200, json=[]),
        ]
    )
    text = await server.get_batch_readings_summary("b")
    assert "Falling" in text and "Rising" in text
    text = await server.get_batch_readings_summary("b")
    assert "Multiple sources" in text and "TREND" not in text
    assert "No matching" in await server.get_batch_readings_summary("b")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,key",
    [
        ("get_batch_readings", "batch_id"),
        ("get_batch_last_reading", "batch_id"),
        ("get_batch_brewtracker", "batch_id"),
        ("get_recipe_detail", "recipe_id"),
        ("get_hop_detail", "identifier"),
        ("get_fermentable_detail", "identifier"),
        ("get_yeast_detail", "identifier"),
    ],
)
async def test_malformed_ids_never_sent(client, respx_mock, name, key):
    for value in ["", "a/b", "a?b", "..", "  ", "a#b", "a%2fb"]:
        with pytest.raises(ToolError, match="Invalid resource ID"):
            await server.mcp.call_tool(name, {key: value})
    assert not respx_mock.calls


@pytest.mark.asyncio
async def test_measurements_without_recipe_targets(client, respx_mock):
    batch = dict(BATCH, recipe={"_id": "r", "name": "Untargeted"})
    respx_mock.get(f"{BASE_URL}/batches/b").respond(200, json=batch)
    text = await server.read_batch_detail("b")
    lines = set(text.splitlines())
    assert {
        "- Mash pH: 5.3",
        "- Pre-Boil Gravity: 1.04",
        "- Boil Size: 24.0L",
        "- Post-Boil Gravity: 1.06",
        "- Measured OG: 1.06",
        "- Batch Size: 19.0L",
        "- Measured FG: 1.015",
        "- Measured ABV: 6.0%",
        "- Measured Attenuation: 81.0%",
        "- Overall Efficiency: 75.0%",
        "- Mash Efficiency: 79.0%",
    } <= lines
    assert "Recipe: Untargeted" in text


@pytest.mark.asyncio
async def test_last_reading_only_handles_not_found_as_missing(client, respx_mock):
    url = f"{BASE_URL}/batches/b/readings/last"
    respx_mock.get(url).mock(
        side_effect=[
            httpx.Response(200, json={"type": "manual", "time": 1000, "ph": 4.2}),
            httpx.Response(403),
        ]
    )
    text = await server.get_batch_last_reading("b")
    assert "pH: 4.2" in text
    assert "Temperature:" not in text and "Battery" not in text
    with pytest.raises(httpx.HTTPStatusError) as error:
        await server.get_batch_last_reading("b")
    assert error.value.response.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "data,expected,absent",
    [
        ([{"ph": 5}, {"temp": 10, "sg": 1.05}, {"ph": 4}], "pH 4", "TREND ANALYSIS"),
        ([{"sg": 1.05}, {}, {"sg": 1.01}], "Falling (-0.0400)", "Temperature:"),
        ([{"temp": 20}, {}, {"temp": 20.5}], "Stable (+0.5°C)", "Specific Gravity:"),
    ],
)
async def test_summary_only_compares_present_endpoints(
    client, respx_mock, data, expected, absent
):
    rows = [
        dict(values, time=i * 1000, type="manual") for i, values in enumerate(data, 1)
    ]
    respx_mock.get(f"{BASE_URL}/batches/b/readings").respond(200, json=rows)
    summary = await server.get_batch_readings_summary("b")
    assert expected in summary and absent not in summary


@pytest.mark.asyncio
async def test_batch_estimates_and_measurements_are_distinct(client, respx_mock):
    base = {
        "_id": "b",
        "recipe": {"_id": "r", "name": "IPA", "fg": 1.010, "og": 1.055},
        "estimatedOg": 1.050,
        "estimatedFg": 1.014,
    }
    respx_mock.get(f"{BASE_URL}/batches/b").mock(
        side_effect=[
            httpx.Response(200, json=base),
            httpx.Response(
                200, json={**base, "measuredOg": 1.052, "measuredFg": 1.012}
            ),
        ]
    )
    client.transport.cache.ttl = 0
    before = await server.read_batch_detail("b")
    assert (
        "Original Gravity (OG): 1.05 (target)" in before
        and "Final Gravity (FG): 1.014 (target)" in before
    )
    assert "Measured OG:" not in before
    after = await server.read_batch_detail("b")
    assert (
        "Measured OG: 1.052 (+0.002)" in after
        and "Measured FG: 1.012 (-0.002)" in after
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "data,expected",
    [
        ([(0, 1.01), (0, 1.01), (1, 1.03)], None),
        ([(0, 1.01), (0, 1.04), (1, 1.02), (2, 1.03)], None),
        ([(0, 1.01), (1, 1.011), (2, 1.012)], "Stable (+0.0020)"),
        ([(0, 1.01), (1, 1.011), (2, 1.013)], "Rising (+0.0030)"),
    ],
)
async def test_summary_requires_distinct_times_and_honors_tolerance(
    client, respx_mock, data, expected
):
    rows = [{"type": "manual", "time": t * 1000, "sg": sg} for t, sg in data]
    respx_mock.get(f"{BASE_URL}/batches/b/readings").respond(200, json=rows)
    summary = await server.get_batch_readings_summary("b")
    if expected is None:
        assert "TREND ANALYSIS" not in summary
    else:
        assert expected in summary


@pytest.mark.asyncio
async def test_same_text_in_different_identifier_fields_is_not_one_sensor(
    client, respx_mock
):
    rows = [
        {"type": "tilt", "time": i, "sg": 1.03, "deviceId" if i else "name": "A"}
        for i in range(3)
    ]
    respx_mock.get(f"{BASE_URL}/batches/b/readings").respond(200, json=rows)
    summary = await server.get_batch_readings_summary("b")
    assert "Multiple sources" in summary and "TREND ANALYSIS" not in summary


@pytest.mark.asyncio
async def test_read_filter_typo_never_runs_unfiltered(client, respx_mock):
    with pytest.raises(ToolError, match="Unknown argument"):
        await server.mcp.call_tool("list_hops", {"inventory_zer0": True})
    assert not respx_mock.calls


@pytest.mark.asyncio
async def test_anonymous_sensor_summary_shows_readings_without_trends(
    client, respx_mock
):
    rows = [{"type": "tilt", "time": i, "sg": 1.02} for i in range(3)]
    respx_mock.get(f"{BASE_URL}/batches/b/readings").respond(200, json=rows)
    summary = await server.get_batch_readings_summary("b")
    assert (
        "SG 1.0200" in summary
        and "Unidentified sensor" in summary
        and "TREND ANALYSIS" not in summary
    )


@pytest.mark.asyncio
async def test_batch_detail_agrees_with_history_on_abv_and_recipe_id(client, respx_mock):
    base = dict(BATCH, status="Completed", estimatedAbv=5.5, abv=4, recipeId="original")
    respx_mock.get(f"{BASE_URL}/batches/b").respond(200, json=base)
    respx_mock.get(f"{BASE_URL}/batches/c").respond(
        200, json=dict(base, _id="c", measuredAbv=None)
    )
    report = await server.compare_batches("b", "c")
    delta = report.first.metrics["abv_pct"].deviation
    detail = await server.read_batch_detail("b")
    assert f"Measured ABV: 6.0% ({delta:+.2f} pp)" in detail
    assert f"Recipe ID: {report.first.recipe_id}" in detail
    assert "ABV: 5.5% (target)" in await server.read_batch_detail("c")


@pytest.mark.asyncio
async def test_summary_does_not_hide_conflict_at_limit(client, respx_mock):
    rows = [
        {"type": "manual", "time": t, "sg": sg, "temp": temp}
        for t, sg, temp in [(0, 1.05, 18), (0, 1.01, 18), (1, 1.01, 19), (2, 1.01, 20)]
    ]
    respx_mock.get(f"{BASE_URL}/batches/b/readings").respond(200, json=rows)
    summary = await server.get_batch_readings_summary("b", limit=3)
    assert "Specific Gravity:" not in summary
    assert "Rising (+2.0°C)" in summary and "Showing latest 3 readings" in summary


@pytest.mark.asyncio
async def test_legacy_addition_days_agree_across_views(client, respx_mock):
    legacy = dict(name="A", time=2, timeIsDays=True, use="Mash", amount=1)
    explicit = dict(legacy, name="B", timeUnit="min")
    respx_mock.get(f"{BASE_URL}/recipes/r").respond(
        200, json=dict(RECIPE, hops=[legacy, explicit], fermentables=[legacy])
    )
    report = await server.analyze_recipe("r")
    assert [line.time_unit for line in report.additions[:3]] == ["days", "days", "min"]
    text = await server.read_recipe_detail("r")
    assert text.count("for 2 days") == 2 and "for 2 min" in text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fields",
    [
        {"measuredOg": True},
        {"estimatedAbv": False},
        {"recipe": dict(RECIPE, efficiency=True)},
    ],
)
async def test_batch_detail_rejects_boolean_measurements(client, respx_mock, fields):
    respx_mock.get(f"{BASE_URL}/batches/b").respond(200, json={**BATCH, **fields})
    with pytest.raises(ToolError, match="Invalid data for get_batch_detail"):
        await server.mcp.call_tool("get_batch_detail", {"batch_id": "b"})


@pytest.mark.asyncio
@pytest.mark.parametrize("failure, expected", [
    (httpx.ReadTimeout("private"), "before retrying a write"),
    (ValueError("private"), "Error executing tool"),
])
async def test_upstream_exception_text_is_private(client, respx_mock, failure, expected, caplog):
    respx_mock.get(f"{BASE_URL}/recipes").mock(side_effect=failure)
    async with Client(server.mcp) as session:
        result = await session.call_tool("list_recipes", {})
    assert result.is_error and expected in result.content[0].text
    assert "private" not in result.content[0].text + caplog.text


def test_version_in_source_and_installed_package(monkeypatch):
    expected = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
    monkeypatch.setattr(metadata, "version", Mock(side_effect=metadata.PackageNotFoundError))
    assert server.server_version() == expected
    monkeypatch.setattr(metadata, "version", Mock(return_value="2.1.3"))
    assert server.server_version() == "2.1.3"
