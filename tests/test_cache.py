import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from brewfather_mcp import server
from brewfather_mcp.api import BASE_URL, BrewfatherClient
from brewfather_mcp.cache import ReadCache
from brewfather_mcp.deletions import DeletionSession, Resource
from brewfather_mcp.queries import ListQueryParams
from brewfather_mcp.transport import RequestBudgetError

pytestmark = pytest.mark.asyncio


@pytest.fixture
def client(monkeypatch):
    client = BrewfatherClient()
    monkeypatch.setattr(server, "brewfather_client", client)
    return client


@pytest.mark.parametrize(
    "key,bad",
    [
        ("CACHE_TTL_SECONDS", "-1"),
        ("CACHE_TTL_SECONDS", "3601"),
        ("CACHE_TTL_SECONDS", "nan"),
        ("REQUEST_BUDGET", "0"),
        ("REQUEST_BUDGET", "1.5"),
        ("REQUEST_BUDGET", "501"),
    ],
)
async def test_invalid_settings(monkeypatch, key, bad):
    monkeypatch.setenv("BREWFATHER_MCP_" + key, bad)
    with pytest.raises(ValueError, match=key):
        BrewfatherClient()


async def test_ttl_is_absolute_and_results_are_private(client, monkeypatch, respx_mock):
    clock = SimpleNamespace(now=1)
    monkeypatch.setattr(
        "brewfather_mcp.cache.time", SimpleNamespace(monotonic=lambda: clock.now)
    )
    route = respx_mock.get(f"{BASE_URL}/recipes/r").respond(
        200, json={"_id": "r", "name": "Real"}
    )
    first = await client.get_recipe_detail("r")
    first.name = "Edited"
    clock.now = 30
    assert (await client.get_recipe_detail("r")).name == "Real"
    assert route.call_count == 1
    clock.now = 31
    await client.get_recipe_detail("r")
    await BrewfatherClient().get_recipe_detail("r")
    assert route.call_count == 3


async def test_lru_byte_and_count_limits():
    cache = ReadCache(30)
    cache.MAX_ENTRIES = 2
    cache.MAX_BYTES = 10  # Each key and the matching response count toward the limit.
    fetch = AsyncMock()

    async def read(key):
        fetch.return_value = key.encode()
        return await cache.read(key, fetch, bytes.decode)

    for key in ["a", "b", "a", "c", "a", "b"]:
        assert await read(key) == key
    assert fetch.await_count == 4
    for key in ["12345", "12345", "123456", "123456", "12345", "b"]:
        assert await read(key) == key
    assert fetch.await_count == 8


async def test_long_keys_count_toward_cache_budget():
    cache = ReadCache(30)
    cache.MAX_BYTES = 10
    fetch = AsyncMock(return_value=b"[]")
    for key in ["a", "123456789", "123456789", "a"]:
        assert await cache.read(key, fetch, json.loads) == []
    assert fetch.await_count == 3


async def test_limited_list_cannot_satisfy_an_exhaustive_scan(client, respx_mock):
    rows = [{"_id": "a"}, {"_id": "b"}]
    route = respx_mock.get(f"{BASE_URL}/recipes").mock(
        side_effect=[httpx.Response(200, json=rows[:1]), httpx.Response(200, json=rows)]
    )
    params = ListQueryParams(limit=1)
    assert await client.get_list_records("recipes", params) == rows[:1]
    assert await client._read_list("recipes", params, json.loads, "raw", all_pages=True) == rows
    assert await client.get_list_records("recipes", params) == rows[:1]
    assert route.call_count == 2


async def test_key_separates_local_filters_and_projections(client, respx_mock):
    rows = [{"_id": "h", "inventory": 3, "custom": [0]}, {"_id": "z", "inventory": 0}]
    route = respx_mock.get(f"{BASE_URL}/inventory/hops").respond(200, json=rows)
    params = ListQueryParams(complete=True)

    async def read():
        return await client.get_list_records("inventory/hops", params)

    first = await read()
    first[0]["custom"].append(1)
    assert await read() == rows
    params.inventory_zero = True
    assert await read() == [rows[1]]
    assert route.call_count == 2
    detail = respx_mock.get(f"{BASE_URL}/inventory/hops/h").respond(200, json=rows[0])
    for include in ("name", "inventory", "name"):
        await client.get_selected_detail("inventory/hops", "h", include)
    assert detail.call_count == 2


async def test_only_complete_validated_results_are_cached(client, respx_mock):
    url = f"{BASE_URL}/recipes"
    page = [{"_id": str(i), "name": "Recipe"} for i in range(50)]
    route = respx_mock.get(url).mock(
        side_effect=[
            httpx.Response(200, json=page),
            httpx.Response(503),
            httpx.Response(200, json=page),
            httpx.Response(200, json=[{"_id": "b"}]),
            httpx.Response(200, json=page),
            httpx.Response(200, json=[{"_id": "b", "name": "Last"}]),
        ]
    )
    with pytest.raises(httpx.HTTPStatusError):
        await client.get_recipes_list()
    with pytest.raises(ValidationError):
        await client.get_recipes_list()
    for _ in range(2):
        result = await client.get_recipes_list()
        assert result.root[-1].name == "Last"
    assert route.call_count == 6


async def test_simultaneous_reads_share_one_request_even_without_storage(
    monkeypatch, respx_mock
):
    monkeypatch.setenv("BREWFATHER_MCP_CACHE_TTL_SECONDS", "0")
    client = BrewfatherClient()

    async def fetch(request):
        await asyncio.sleep(0)
        return httpx.Response(200, json=[{"_id": "r", "name": "Test"}])

    route = respx_mock.get(f"{BASE_URL}/recipes").mock(side_effect=fetch)
    results = await asyncio.gather(*(client.get_recipes_list() for _ in range(10)))
    assert route.call_count == 1
    assert len({id(r.root[0]) for r in results}) == 10
    await client.get_recipes_list()
    assert route.call_count == 2


async def test_waiters_share_errors_without_caching():
    cache = ReadCache(30)

    async def fail():
        await asyncio.sleep(0)
        raise ValueError("unavailable")

    fetch = AsyncMock(side_effect=fail)
    results = await asyncio.gather(
        *(cache.read("x", fetch, bytes.decode) for _ in range(2)),
        return_exceptions=True,
    )
    assert all(isinstance(e, ValueError) for e in results)
    assert fetch.await_count == 1
    assert (
        await cache.read("x", AsyncMock(return_value=b"ready"), bytes.decode) == "ready"
    )


@pytest.mark.parametrize("cancel_owner", [False, True])
async def test_cancellation_does_not_strand_waiters(cancel_owner):
    cache = ReadCache(30)
    ready = asyncio.Event()
    release = asyncio.Event()

    async def fetch():
        ready.set()
        await release.wait()
        return b"done"

    async with asyncio.timeout(3):
        first = asyncio.create_task(cache.read("x", fetch, bytes.decode))
        await ready.wait()
        second = asyncio.create_task(cache.read("x", fetch, bytes.decode))
        await asyncio.sleep(0)
        cancelled, remaining = (first, second) if cancel_owner else (second, first)
        cancelled.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        release.set()
        assert await remaining == "done"


async def test_read_started_before_write_cannot_repopulate_cache(client, respx_mock):
    started, release = asyncio.Event(), asyncio.Event()

    async def fetch(request):
        if not started.is_set():
            started.set()
            await release.wait()
            return httpx.Response(200, json={"_id": "r", "name": "before"})
        return httpx.Response(200, json={"_id": "r", "name": "after"})

    url = f"{BASE_URL}/recipes/r"
    route = respx_mock.get(url).mock(side_effect=fetch)
    respx_mock.patch(url).respond(200, text="Updated")
    async with asyncio.timeout(5):
        old = asyncio.create_task(client.get_recipe_detail("r"))
        await started.wait()
        await client.update_recipe("r", {"name": "after"})
        assert (await client.get_recipe_detail("r")).name == "after"
        release.set()
        assert (await old).name == "before"
        assert (await client.get_recipe_detail("r")).name == "after"
    assert route.call_count == 2


async def test_append_and_copy_read_fresh_and_invalidate(client, respx_mock):
    url = f"{BASE_URL}/recipes/r"
    old = {"_id": "r", "name": "Test", "hops": []}
    current = dict(old, hops=[{"name": "Fresh"}])
    route = respx_mock.get(url).mock(
        side_effect=[
            httpx.Response(200, json=row) for row in [old, current, old, current, old]
        ]
    )
    post = respx_mock.post(f"{BASE_URL}/recipes").respond(201, json={"id": "copy"})
    patch = respx_mock.patch(url).respond(200, text="Updated")
    await client.get_recipe_detail("r")
    await client.create_recipe({"name": "Copy"}, "r")
    assert json.loads(post.calls.last.request.content)["hops"] == current["hops"]
    await client.get_recipe_detail("r")
    await client.update_recipe("r", append_ingredients={"hops": [{"name": "New"}]})
    assert json.loads(patch.calls.last.request.content)["hops"] == [
        {"name": "Fresh"},
        {"name": "New"},
    ]
    await client.get_recipe_detail("r")
    assert route.call_count == 5


async def test_preview_and_recheck_always_go_to_network(monkeypatch, respx_mock):
    monkeypatch.setenv("BREWFATHER_MCP_MODE", "full")
    client = BrewfatherClient()
    url = f"{BASE_URL}/inventory/hops/h"
    route = respx_mock.get(url).respond(200, json={"_id": "h", "name": "Test"})
    respx_mock.delete(url).respond(200, text="Deleted")
    session = DeletionSession(client)
    await client.get_hop_detail("h")
    preview = await session.run(Resource.HOP, "h")
    await session.run(Resource.HOP, "h", True, preview["confirmation_token"])
    await client.get_hop_detail("h")
    assert route.call_count == 4


async def test_timeout_invalidates_lists(client, respx_mock):
    url = f"{BASE_URL}/inventory/hops"
    route = respx_mock.get(url).respond(200, json=[])
    respx_mock.patch(url + "/h").mock(side_effect=httpx.ReadTimeout("uncertain"))
    await client.get_hops_list()
    with pytest.raises(httpx.ReadTimeout):
        await client.update_hop_inventory("h", inventory_adjust=-10)
    await client.get_hops_list()
    assert route.call_count == 2


async def test_budget_counts_attempts_and_resets_after_error(client, respx_mock):
    client.transport.request_budget = 1
    route = respx_mock.get(f"{BASE_URL}/recipes").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, json=[]),
        ]
    )
    with pytest.raises(ToolError, match="budget"):
        await server.mcp.call_tool("list_recipes", {})
    assert route.call_count == 1
    await server.mcp.call_tool("list_recipes", {})
    assert route.call_count == 2
    respx_mock.get(f"{BASE_URL}/batches").respond(200, json=[])
    with client.transport.tool_call():
        await client.get_recipes_list()
        with client.transport.tool_call():
            await client.get_batches_list()
        with pytest.raises(RequestBudgetError):
            await client.get_batches_list(ListQueryParams(limit=5))


async def test_inventory_parallelism_cannot_bypass_budget(client, respx_mock):
    client.transport.request_budget = 2
    route = respx_mock.get(url__startswith=f"{BASE_URL}/inventory/").respond(
        200, json=[]
    )
    with pytest.raises(ToolError, match="budget"):
        await server.mcp.call_tool("inventory_summary", {})
    assert route.call_count == 2


async def test_independent_simultaneous_tool_calls(client, respx_mock):
    client.transport.request_budget = 1
    route = respx_mock.get(f"{BASE_URL}/recipes").respond(200, json=[])
    await asyncio.gather(
        *(server.mcp.call_tool("list_recipes", {"limit": n}) for n in (1, 2, 3))
    )
    assert route.call_count == 3


@pytest.mark.parametrize("status", [401, 403])
async def test_auth_failure_drops_stored_records(client, respx_mock, status):
    route = respx_mock.get(f"{BASE_URL}/recipes").respond(200, json=[])
    respx_mock.get(f"{BASE_URL}/batches").respond(status)
    await client.get_recipes_list()
    with pytest.raises(httpx.HTTPStatusError):
        await client.get_batches_list()
    await client.get_recipes_list()
    assert route.call_count == 2


async def test_wrong_detail_id_is_not_cached(client, respx_mock):
    route = respx_mock.get(f"{BASE_URL}/recipes/r").mock(
        side_effect=[
            httpx.Response(200, json={"_id": "wrong", "name": "Test"}),
            httpx.Response(200, json={"_id": "r", "name": "Correct"}),
        ]
    )
    with pytest.raises(ValueError, match="requested ID"):
        await client.get_recipe_detail("r")
    assert (await client.get_recipe_detail("r")).name == "Correct"
    assert route.call_count == 2


async def test_debug_details_do_not_use_cache(
    client, monkeypatch, tmp_path, respx_mock
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BREWFATHER_MCP_DEBUG", "true")
    route = respx_mock.get(f"{BASE_URL}/recipes/r").respond(
        200, json={"_id": "r", "name": "Test"}
    )
    for _ in range(2):
        await client.get_recipe_detail("r")
    assert route.call_count == 2
    assert len(list((tmp_path / "debug").glob("*.json"))) == 2


async def test_concurrent_reader_has_its_own_budget(client, respx_mock):
    client.transport.request_budget = 2
    started, release = asyncio.Event(), asyncio.Event()
    respx_mock.get(f"{BASE_URL}/batches").respond(200, json=[])

    async def pages(request):
        if request.url.params.get("start_after"):
            return httpx.Response(200, json=[])
        started.set()
        await release.wait()
        return httpx.Response(
            200, json=[{"_id": str(n), "name": "A"} for n in range(50)]
        )

    route = respx_mock.get(f"{BASE_URL}/recipes").mock(side_effect=pages)

    async def call(first):
        with client.transport.tool_call():
            if first:
                await client.get_batches_list()
            return await client.get_recipes_list()

    async with asyncio.timeout(5):
        owner = asyncio.create_task(call(True))
        await started.wait()
        follower = asyncio.create_task(call(False))
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(RequestBudgetError):
            await owner
        assert len((await follower).root) == 50
    assert route.call_count == 3


async def test_summary_does_not_spend_quota_twice(client, respx_mock):
    # Exercise the actual MCPServer session and the transport context it owns.
    from mcp.client import Client

    route = respx_mock.get(url__startswith=f"{BASE_URL}/inventory/").respond(
        200, json=[]
    )
    client.transport.request_budget = 4
    async with Client(server.mcp) as session:
        for _ in range(2):
            result = await session.call_tool("inventory_summary", {})
            assert (
                not result.is_error
                and result.content[0].text.count("No positive stock") == 4
            )
        assert route.call_count == 4
        client.transport.request_budget = 3
        result = await session.call_tool("inventory_summary", {"limit": 1})
        assert result.is_error and "budget" in result.content[0].text
        assert route.call_count == 7


async def test_raw_recipe_fields_are_cached_separately_from_typed_reads(client, respx_mock):
    fields = "fermentables,hops,miscs,yeasts"
    route = respx_mock.get(f"{BASE_URL}/recipes/r").mock(
        side_effect=[
            httpx.Response(200, json={"_id": "r", "name": "Ale", "hops": "invalid"}),
            httpx.Response(200, json={"_id": "r", "name": "Ale", "hops": []}),
        ]
    )
    raw = await client.get_selected_detail("recipes", "r", fields)
    assert raw["hops"] == "invalid"
    assert (await client.get_recipe_needs("r")).hops == []
    assert (await client.get_recipe_needs("r")).hops == []
    assert route.calls[0].request.url == route.calls[1].request.url
    assert route.call_count == 2
