import asyncio
import json
import os
import subprocess
import sys
from email.utils import formatdate
from pathlib import Path
from types import SimpleNamespace

import httpx
import jsonschema
import pytest

from brewfather_mcp import api, server
from brewfather_mcp.api import BASE_URL, BrewfatherClient
from brewfather_mcp.transport import AccessMode, RateLimitError, retry_delay


@pytest.mark.parametrize("mode, count", [("readonly", 31), ("readwrite", 46), ("full", 52)])
def test_registered_tools(mode, count, documented_calls):
    # Import in a clean process so registration happens with the requested mode.
    script = """
import asyncio
import json
from brewfather_mcp.server import mcp
async def check():
    tools = {tool.name: tool.input_schema for tool in await mcp.list_tools()}
    prompts = [prompt.name for prompt in await mcp.list_prompts()]
    print(json.dumps([tools, prompts]))
asyncio.run(check())
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        env={**os.environ, "PYTHONPATH": "src", "BREWFATHER_MCP_MODE": mode},
        check=True, capture_output=True, text=True, timeout=20,
    )
    schemas, prompts = json.loads(result.stdout)
    names = set(schemas)
    assert len(names) == count
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
    assert any(line.startswith(f"| `{mode}`") and f"| {count} |" in line for line in readme.splitlines())
    assert names <= documented_calls.keys()
    if mode == "full":
        assert documented_calls.keys() == names | set(prompts)
        for name, schema in schemas.items():
            jsonschema.validate(documented_calls[name], schema)
    assert server.ANALYSIS_TOOLS <= names
    assert {"inventory_summary", "check_recipe_inventory", "find_brewable_recipes",
            "generate_shopping_list", "inventory_expiration_report", "inventory_valuation"} <= names
    deletes = {name for name in names if name.startswith("delete_")}
    expected = {"delete_recipe", "delete_batch", "delete_fermentable", "delete_hop", "delete_yeast", "delete_misc"}
    assert deletes == (expected if mode == "full" else set())
    writes = {name for name in names if name.startswith(("create_", "update_"))}
    assert len(writes) == (0 if mode == "readonly" else 15)


@pytest.mark.asyncio
async def test_readonly_skips_write_registration(monkeypatch):
    monkeypatch.setattr(server.brewfather_client.transport, "mode", AccessMode.READONLY)

    @server.write_tool()
    async def blocked_write():
        return "blocked"

    assert blocked_write.__name__ not in {tool.name for tool in await server.mcp.list_tools()}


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
    assert retry_delay("Thu, 01 Jan 1970 00:17:00") == 20
    assert retry_delay("9" * 400) == 60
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
async def test_second_429_stops_get_retries(respx_mock):
    route = respx_mock.get(f"{BASE_URL}/recipes").respond(429, headers={"Retry-After": "0"})
    with pytest.raises(RateLimitError):
        await BrewfatherClient().get_recipes_list()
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
async def test_long_cooldown_shared_by_endpoints(respx_mock, monkeypatch):
    # (8.02 + 120) - 8.02 rounds to slightly more than 120.
    clock = SimpleNamespace(monotonic=lambda: 8.02)
    monkeypatch.setattr("brewfather_mcp.transport.time", clock)
    client = BrewfatherClient()
    respx_mock.get(f"{BASE_URL}/recipes").respond(429, headers={"Retry-After": "120"})
    with pytest.raises(RateLimitError, match="120 seconds"):
        await client.get_recipes_list()
    with pytest.raises(RateLimitError):
        await client.get_batches_list()
    assert len(respx_mock.calls) == 1


@pytest.mark.asyncio
async def test_retry_at_five_second_boundary(respx_mock, monkeypatch):
    clock = SimpleNamespace(now=3.05, monotonic=lambda: clock.now)

    async def sleep(seconds):
        assert seconds == 5
        clock.now += seconds

    monkeypatch.setattr("brewfather_mcp.transport.time", clock)
    monkeypatch.setattr("brewfather_mcp.transport.asyncio", SimpleNamespace(sleep=sleep))
    route = respx_mock.get(f"{BASE_URL}/recipes").mock(side_effect=[
        httpx.Response(429, headers={"Retry-After": "5"}),
        httpx.Response(200, json=[]),
    ])
    await BrewfatherClient().get_recipes_list()
    assert route.call_count == 2


@pytest.mark.asyncio
async def test_overlapping_429s_use_longest_remaining_cooldown(respx_mock):
    client = BrewfatherClient()
    started = asyncio.Event()
    release = asyncio.Event()

    async def delayed_patch(request):
        started.set()
        await release.wait()
        return httpx.Response(429, headers={"Retry-After": "1"})

    respx_mock.patch(f"{BASE_URL}/batches/id").mock(side_effect=delayed_patch)
    respx_mock.get(f"{BASE_URL}/recipes").respond(429, headers={"Retry-After": "120"})
    async with asyncio.timeout(5), client.transport.session():
        patch = asyncio.create_task(client.update_batch_detail("id", {"measuredOg": 1.05}))
        await started.wait()
        with pytest.raises(RateLimitError):
            await client.get_recipes_list()
        release.set()
        with pytest.raises(RateLimitError) as error:
            await patch
        assert 115 <= error.value.retry_after <= 120
    assert len(respx_mock.calls) == 2


@pytest.mark.asyncio
async def test_sliding_window(monkeypatch, respx_mock):
    client = BrewfatherClient()
    client.transport.cache.ttl = 0  # Exercise the HTTP limiter on every call.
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


@pytest.mark.parametrize("variable", ["BREWFATHER_API_USER_ID", "BREWFATHER_API_KEY"])
def test_missing_credentials(monkeypatch, variable):
    monkeypatch.setenv(variable, "  ")
    with pytest.raises(ValueError, match="Missing Brewfather"):
        BrewfatherClient()


@pytest.mark.asyncio
async def test_stdio_captures_go_to_project_root(monkeypatch, tmp_path, respx_mock):
    src = tmp_path / "src"
    src.mkdir()
    monkeypatch.chdir(src)
    monkeypatch.setattr(api, "__file__", str(src / "brewfather_mcp" / "api.py"))
    monkeypatch.setenv("BREWFATHER_MCP_DEBUG", "1")
    respx_mock.get(f"{BASE_URL}/recipes").respond(200, json=[])
    await BrewfatherClient().get_recipes_list()
    (capture,) = (tmp_path / "debug").glob("recipes-*.json")
    assert capture.read_bytes() == b"[]"
    assert not (src / "debug").exists()


@pytest.mark.asyncio
async def test_debug_is_opt_in_and_never_overwrites(monkeypatch, tmp_path, respx_mock):
    monkeypatch.chdir(tmp_path)
    respx_mock.get(f"{BASE_URL}/recipes").respond(200, json=[])
    client = BrewfatherClient()
    await client.get_recipes_list()
    folder = tmp_path / "debug"
    assert not folder.exists()
    monkeypatch.setenv("BREWFATHER_MCP_DEBUG", "1")
    for _ in range(2):
        await client.get_recipes_list()
    files = list(folder.glob("recipes-*.json"))
    assert len(files) == 2
    assert all(f.read_text() == "[]" and not f.stat().st_mode & 0o077 for f in files)
    def read_only_folder(*args):
        raise PermissionError()

    monkeypatch.setattr("brewfather_mcp.api._capture", read_only_folder)
    assert not (await client.get_recipes_list()).root


@pytest.mark.asyncio
@pytest.mark.parametrize("code,text", [(200, "not updated"), (200, ""), (202, "Updated")])
async def test_unexpected_patch_is_not_success(respx_mock, code, text):
    route = respx_mock.patch(f"{BASE_URL}/inventory/hops/h").respond(code, text=text)
    with pytest.raises(RuntimeError, match="before retrying"):
        await BrewfatherClient().update_hop_inventory("h", inventory_adjust=-5)
    assert route.call_count == 1


@pytest.mark.asyncio
async def test_ambiguous_creation(respx_mock):
    route = respx_mock.post(f"{BASE_URL}/recipes").respond(201, text="not JSON")
    with pytest.raises(ValueError, match="before retrying"):
        await BrewfatherClient().create_recipe({"name": "A"})
    assert route.call_count == 1
