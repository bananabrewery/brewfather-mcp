import asyncio
import json
from unittest.mock import Mock

import httpx
import pytest
from mcp.client import Client

from brewfather_mcp import deletions, server
from brewfather_mcp.api import BASE_URL, BrewfatherClient
from brewfather_mcp.deletions import DeletionSession, Resource, register_delete_tools
from brewfather_mcp.transport import RateLimitError

pytestmark = pytest.mark.asyncio


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("BREWFATHER_MCP_MODE", "full")
    client = BrewfatherClient()
    monkeypatch.setattr(server, "brewfather_client", client)
    return client


@pytest.fixture
def app(client):
    app = server.BrewfatherMCP("deletion-test", lifespan=server.lifespan)
    register_delete_tools(app, client.transport.mode)
    return app


@pytest.mark.parametrize("mode", ["readonly", "readwrite"])
async def test_blocked_before_http(mode, monkeypatch, respx_mock):
    monkeypatch.setenv("BREWFATHER_MCP_MODE", mode)
    client = BrewfatherClient()
    with pytest.raises(PermissionError):
        await DeletionSession(client).run(Resource.RECIPE, "r")
    with pytest.raises(PermissionError):
        await client.transport.request("DELETE", f"{BASE_URL}/recipes/r")
    assert not respx_mock.calls


@pytest.mark.parametrize("tool,key,path", [
    ("delete_batch", "batch_id", "batches"),
    ("delete_recipe", "recipe_id", "recipes"),
    ("delete_fermentable", "item_id", "inventory/fermentables"),
    ("delete_hop", "item_id", "inventory/hops"),
    ("delete_yeast", "item_id", "inventory/yeasts"),
    ("delete_misc", "item_id", "inventory/miscs"),
])
async def test_mcp_two_step_delete(app, respx_mock, tool, key, path):
    url = f"{BASE_URL}/{path}/item-1"
    respx_mock.get(url).respond(200, json={"_id": "item-1", "name": "Example", "notes": "private"})
    delete = respx_mock.delete(url).respond(200, text="Deleted")
    async with Client(app) as session:
        args = {key: "item-1"}
        response = await session.call_tool(tool, args)
        assert not response.is_error, response.content
        preview = json.loads(response.content[0].text)
        assert preview["status"] == "confirmation_required"
        assert preview["id"] == "item-1"
        assert preview["preview"]["name"] == "Example"
        assert "notes" not in preview["preview"]
        assert not delete.called
        args.update(confirm=True, confirmation_token=preview["confirmation_token"])
        response = await session.call_tool(tool, args)
        assert not response.is_error
        assert json.loads(response.content[0].text)["status"] == "deleted"
        assert (await session.call_tool(tool, args)).is_error
    assert [c.request.method for c in respx_mock.calls] == ["GET", "GET", "DELETE"]
    assert not delete.calls.last.request.content


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_confirmation_does_not_cross_connections(app, respx_mock, mode):
    respx_mock.get(f"{BASE_URL}/batches/b").respond(200, json={"_id": "b"})
    async with Client(app, mode=mode) as first:
        preview = await first.call_tool("delete_batch", {"batch_id": "b"})
        token = json.loads(preview.content[0].text)["confirmation_token"]
        async with Client(app, mode=mode) as second:
            result = await second.call_tool("delete_batch", {
                "batch_id": "b", "confirm": True, "confirmation_token": token,
            })
            assert result.is_error and "this session" in result.content[0].text
            assert token not in result.content[0].text
    assert len(respx_mock.calls) == 1


async def test_confirmation_binding_and_expiry(client, respx_mock, monkeypatch):
    clock = Mock()
    clock.monotonic.return_value = 10
    monkeypatch.setattr(deletions, "time", clock)
    session = DeletionSession(client)
    respx_mock.get(f"{BASE_URL}/recipes/r").respond(200, json={"_id": "r"})
    preview = await session.run(Resource.RECIPE, "r")
    token = preview["confirmation_token"]
    for resource, identifier, flag, supplied in [
        (Resource.RECIPE, "r", True, None),
        (Resource.RECIPE, "r", False, token),
        (Resource.RECIPE, "r", True, "wrong"),
        (Resource.RECIPE, "another", True, token),
        (Resource.BATCH, "r", True, token),
    ]:
        with pytest.raises(ValueError):
            await session.run(resource, identifier, flag, supplied)
    new = await session.run(Resource.RECIPE, "r")
    with pytest.raises(ValueError, match="Invalid"):
        await session.run(Resource.RECIPE, "r", True, token)
    clock.monotonic.return_value += new["expires_in_seconds"]
    with pytest.raises(ValueError, match="expired"):
        await session.run(Resource.RECIPE, "r", True, new["confirmation_token"])
    assert len(respx_mock.calls) == 2


@pytest.mark.parametrize("identifier", ["", " ", "a/b", "..", "r?x=1", "a%2fb", "a#frag"])
async def test_invalid_id(client, respx_mock, identifier):
    with pytest.raises(ValueError, match="ID"):
        await DeletionSession(client).run(Resource.RECIPE, identifier)
    assert not respx_mock.calls


async def test_mismatched_response(client, respx_mock):
    respx_mock.get(f"{BASE_URL}/recipes/r").respond(200, json={"_id": "other"})
    with pytest.raises(ValueError, match="ID"):
        await DeletionSession(client).run(Resource.RECIPE, "r")


async def test_changed_resource(client, respx_mock):
    session = DeletionSession(client)
    respx_mock.get(f"{BASE_URL}/recipes/r").mock(side_effect=[
        httpx.Response(200, json={"_id": "r", "_rev": "1"}),
        httpx.Response(200, json={"_id": "r", "_rev": "2"}),
    ])
    preview = await session.run(Resource.RECIPE, "r")
    with pytest.raises(ValueError, match="changed"):
        await session.run(Resource.RECIPE, "r", True, preview["confirmation_token"])
    assert all(c.request.method == "GET" for c in respx_mock.calls)


@pytest.mark.parametrize("status,error", [
    (403, PermissionError), (404, httpx.HTTPStatusError), (429, RateLimitError),
    (500, httpx.HTTPStatusError), (200, RuntimeError),
])
async def test_error_consumes_token_without_retry(client, respx_mock, status, error):
    session = DeletionSession(client)
    url = f"{BASE_URL}/inventory/hops/h"
    respx_mock.get(url).respond(200, json={"_id": "h"})
    delete = respx_mock.delete(url).respond(status, text="Unexpected", headers={"Retry-After": "0"})
    preview = await session.run(Resource.HOP, "h")
    with pytest.raises(error) as exc:
        await session.run(Resource.HOP, "h", True, preview["confirmation_token"])
    if status == 403:
        assert "inventory.delete" in str(exc.value)
    with pytest.raises(ValueError, match="Invalid"):
        await session.run(Resource.HOP, "h", True, preview["confirmation_token"])
    assert delete.call_count == 1


async def test_simultaneous_confirmations(client, respx_mock):
    session = DeletionSession(client)
    url = f"{BASE_URL}/recipes/r"
    respx_mock.get(url).respond(200, json={"_id": "r"})
    delete = respx_mock.delete(url).respond(200, text="Deleted")
    preview = await session.run(Resource.RECIPE, "r")
    results = await asyncio.gather(*(
        session.run(Resource.RECIPE, "r", True, preview["confirmation_token"]) for _ in range(2)
    ), return_exceptions=True)
    assert sum(isinstance(result, ValueError) for result in results) == 1
    assert delete.call_count == 1


async def test_slow_preview_cannot_replace_newer_token(client, monkeypatch, respx_mock):
    session = DeletionSession(client)
    started, release = asyncio.Event(), asyncio.Event()

    async def snapshot(url, resource_id):
        if resource_id == "old":
            started.set()
            await release.wait()
        return {"_id": resource_id, "recipe": {"name": "New recipe"}}

    monkeypatch.setattr(session, "_snapshot", snapshot)
    async with asyncio.timeout(5):
        old = asyncio.create_task(session.run(Resource.BATCH, "old"))
        await started.wait()
        preview = await session.run(Resource.BATCH, "new")
        release.set()
        with pytest.raises(ValueError, match="superseded"):
            await old

    assert preview["preview"]["recipe_name"] == "New recipe"
    respx_mock.delete(f"{BASE_URL}/batches/new").respond(200, text="Deleted")
    result = await session.run(Resource.BATCH, "new", True, preview["confirmation_token"])
    assert result["status"] == "deleted"
    assert len(respx_mock.calls) == 1


async def test_new_preview_cancels_confirmation_during_recheck(client, respx_mock):
    session = DeletionSession(client)
    started, release = asyncio.Event(), asyncio.Event()
    url = f"{BASE_URL}/recipes/old"
    original = {"_id": "old"}

    async def delayed_recheck(request):
        started.set()
        await release.wait()
        return httpx.Response(200, json=original)

    respx_mock.get(url).mock(side_effect=[httpx.Response(200, json=original), delayed_recheck])
    respx_mock.get(f"{BASE_URL}/recipes/new").respond(200, json={"_id": "new"})
    respx_mock.delete(url).respond(200, text="Deleted")
    old = await session.run(Resource.RECIPE, "old")
    async with asyncio.timeout(5):
        confirmation = asyncio.create_task(
            session.run(Resource.RECIPE, "old", True, old["confirmation_token"])
        )
        await started.wait()
        preview = await session.run(Resource.RECIPE, "new")
        release.set()
        with pytest.raises(ValueError, match="superseded"):
            await confirmation
    assert all(call.request.method == "GET" for call in respx_mock.calls)
    respx_mock.delete(f"{BASE_URL}/recipes/new").respond(200, text="Deleted")
    result = await session.run(Resource.RECIPE, "new", True, preview["confirmation_token"])
    assert result["id"] == "new"


async def test_preview_detects_json_type_change(client, respx_mock):
    session = DeletionSession(client)
    url = f"{BASE_URL}/recipes/r"
    respx_mock.get(url).mock(side_effect=[
        httpx.Response(200, json={"_id": "r", "hops": [{"amount": 1}]}),
        httpx.Response(200, json={"_id": "r", "hops": [{"amount": True}]}),
    ])
    delete = respx_mock.delete(url).respond(200, text="Deleted")
    preview = await session.run(Resource.RECIPE, "r")
    with pytest.raises(ValueError, match="changed"):
        await session.run(Resource.RECIPE, "r", True, preview["confirmation_token"])
    assert not delete.called


async def test_update_finishes_before_delete_recheck(client, respx_mock):
    started, release = asyncio.Event(), asyncio.Event()
    url = f"{BASE_URL}/recipes/r"
    record = {"_id": "r", "name": "Original"}

    async def update(request):
        started.set()
        await release.wait()
        record["name"] = "Updated"
        return httpx.Response(200, text="Updated")

    respx_mock.get(url).mock(side_effect=lambda request: httpx.Response(200, json=record))
    respx_mock.patch(url).mock(side_effect=update)
    delete = respx_mock.delete(url).respond(200, text="Deleted")
    session = DeletionSession(client)
    args = await session.run(Resource.RECIPE, "r")
    async with asyncio.timeout(5):
        edit = asyncio.create_task(client.update_recipe("r", {"name": "Updated"}))
        await started.wait()
        confirmation = asyncio.create_task(session.run(Resource.RECIPE, "r", True, args["confirmation_token"]))
        await asyncio.sleep(0)
        release.set()
        await edit
        with pytest.raises(ValueError, match="changed"):
            await confirmation
    assert not delete.called


@pytest.mark.parametrize("resource", [Resource.RECIPE, Resource.BATCH, Resource.HOP])
async def test_edits_wait_for_same_record_only(client, resource, respx_mock):
    base = f"{BASE_URL}/{resource}"
    for record_id in ["r", "other"]:
        respx_mock.patch(f"{base}/{record_id}").respond(200, text="Updated")

    async def update(record_id):
        if resource == Resource.RECIPE:
            await client.update_recipe(record_id, {"name": "New"})
        elif resource == Resource.BATCH:
            await client.update_batch_detail(record_id, {"status": "Completed"})
        else:
            await client.update_hop_inventory(record_id, 5)

    async with asyncio.timeout(5):
        async with client.edit_lock(f"{base}/r"):
            waiting = asyncio.create_task(update("r"))
            await asyncio.sleep(0)
            await update("other")
            assert not waiting.done()
        await waiting
    assert [call.request.url.path.rsplit("/", 1)[-1] for call in respx_mock.calls] == ["other", "r"]
