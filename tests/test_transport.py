import os
import subprocess
import sys
from email.utils import formatdate

import httpx
import pytest

from brewfather_mcp.api import BASE_URL, BrewfatherClient
from brewfather_mcp.transport import AccessMode, RateLimitError, retry_delay


@pytest.mark.parametrize("mode, count", [("readonly", 18), ("readwrite", 33), ("full", 39)])
def test_registered_tools(mode, count):
    # Import in a clean process so registration happens with the requested mode.
    script = """
import asyncio
from brewfather_mcp.server import mcp
async def check():
    for tool in await mcp.list_tools():
        print(tool.name)
asyncio.run(check())
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        env={**os.environ, "PYTHONPATH": "src", "BREWFATHER_MCP_MODE": mode},
        check=True, capture_output=True, text=True, timeout=20,
    )
    names = set(result.stdout.splitlines())
    assert len(names) == count
    assert "inventory_summary" in names
    deletes = {name for name in names if name.startswith("delete_")}
    expected = {"delete_recipe", "delete_batch", "delete_fermentable", "delete_hop", "delete_yeast", "delete_misc"}
    assert deletes == (expected if mode == "full" else set())
    writes = {name for name in names if name.startswith(("create_", "update_"))}
    assert len(writes) == (0 if mode == "readonly" else 15)


def test_modes(monkeypatch):
    monkeypatch.delenv("BREWFATHER_MCP_MODE")
    assert AccessMode.from_env() == AccessMode.READWRITE
    assert not AccessMode.READWRITE.allows("DELETE")
    assert AccessMode.FULL.allows("DELETE")
    monkeypatch.setenv("BREWFATHER_MCP_MODE", "typo")
    with pytest.raises(ValueError, match="BREWFATHER_MCP_MODE"):
        BrewfatherClient()


@pytest.mark.asyncio
async def test_readonly_blocks_requests(monkeypatch, respx_mock):
    monkeypatch.setenv("BREWFATHER_MCP_MODE", "readonly")
    client = BrewfatherClient()
    with pytest.raises(PermissionError):
        await client.update_hop_inventory("hop", 10)
    with pytest.raises(PermissionError):
        await client.update_batch_detail("batch", {"status": "Completed"})
    with pytest.raises(PermissionError):
        await client.create_recipe({"name": "Test"}, source_recipe_id="r")
    with pytest.raises(PermissionError):
        await client.update_recipe("recipe", append_ingredients={"hops": [{"name": "Hop"}]})
    with pytest.raises(PermissionError):
        await client.create_inventory_item("hops", {"name": "Test"})
    with pytest.raises(PermissionError):
        await client.update_hop_inventory("hop", inventory_adjust=-5)
    assert not respx_mock.calls


def test_retry_delay(monkeypatch):
    monkeypatch.setattr("time.time", lambda: 1000)
    assert retry_delay(formatdate(1020, usegmt=True)) == 20
    assert retry_delay("13") == 13
    assert retry_delay("invalid") == retry_delay(None) == 60


@pytest.mark.asyncio
async def test_retry_get_once(respx_mock):
    client = BrewfatherClient()
    route = respx_mock.get(f"{BASE_URL}/recipes").mock(side_effect=[
        httpx.Response(429, headers={"Retry-After": "0"}),
        httpx.Response(200, json=[]),
    ])
    async with client.transport.session() as pool:
        async with client.transport.session() as reused:
            assert reused is pool
        assert not (await client.get_recipes_list()).root
    assert pool.is_closed
    assert route.call_count == 2


@pytest.mark.asyncio
async def test_no_retry_patch(respx_mock):
    route = respx_mock.patch(f"{BASE_URL}/batches/id").respond(
        429, headers={"Retry-After": "0"}
    )
    with pytest.raises(RateLimitError):
        await BrewfatherClient().update_batch_detail("id", {"measuredOg": 1.05})
    assert route.call_count == 1


@pytest.mark.asyncio
async def test_long_cooldown_shared_by_endpoints(respx_mock):
    client = BrewfatherClient()
    respx_mock.get(f"{BASE_URL}/recipes").respond(429, headers={"Retry-After": "120"})
    with pytest.raises(RateLimitError, match="120 seconds"):
        await client.get_recipes_list()
    with pytest.raises(RateLimitError):
        await client.get_batches_list()
    assert len(respx_mock.calls) == 1


@pytest.mark.asyncio
async def test_sliding_window(monkeypatch, respx_mock):
    client = BrewfatherClient()
    client.transport.HOURLY_LIMIT = 2
    # Patch the module reference only, leaving the event loop clock alone.
    clock = type("Clock", (), {"now": 0, "monotonic": lambda self: self.now})()
    monkeypatch.setattr("brewfather_mcp.transport.time", clock)
    route = respx_mock.get(f"{BASE_URL}/recipes").respond(200, json=[])
    await client.get_recipes_list()
    clock.now = 30
    await client.get_recipes_list()
    with pytest.raises(RateLimitError, match="3570 seconds"):
        await client.get_recipes_list()
    clock.now = 3600
    await client.get_recipes_list()
    assert route.call_count == 3


@pytest.mark.asyncio
async def test_noop_patch(respx_mock):
    respx_mock.patch(f"{BASE_URL}/inventory/hops/h").respond(200, text="Nothing to update")
    with pytest.raises(ValueError, match="did not apply"):
        await BrewfatherClient().update_hop_inventory("h", 10)
