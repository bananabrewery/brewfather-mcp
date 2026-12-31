"""Exercise the actual SDK client and HTTP routes without opening sockets."""

import asyncio
import contextvars
import json
import logging
from contextlib import asynccontextmanager
from unittest.mock import Mock

import httpx
import httpx2
import pytest
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

import http_runner
from brewfather_mcp import deletions, http_sessions, server
from brewfather_mcp.api import BASE_URL, BrewfatherClient

pytestmark = pytest.mark.asyncio
URL = "http://127.0.0.1:8765/mcp"


@asynccontextmanager
async def connect(app, mode="auto", url=URL):
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as http:
        async with Client(streamable_http_client(url, http_client=http), mode=mode) as session:
            yield session, http


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_streamable_http(mode):
    app = http_runner.create_app()
    async with asyncio.timeout(10), app.router.lifespan_context(app), connect(app, mode) as (session, http):
        tools = (await session.list_tools()).tools
        assert len(tools) == 46
        assert {t.name for t in tools if t.output_schema} == server.STRUCTURED_TOOLS
        assert len((await session.list_prompts()).prompts) == 5
        result = await session.call_tool("list_inventory_categories", {})
        assert not result.is_error and "Hops" in result.content[0].text
        assert not http.cookies


@pytest.fixture
def full_app(monkeypatch, respx_mock):
    monkeypatch.setenv("BREWFATHER_MCP_MODE", "full")
    client = BrewfatherClient()
    monkeypatch.setattr(server, "brewfather_client", client)
    mcp = server.BrewfatherMCP("http-deletion-test", lifespan=server.lifespan)
    deletions.register_delete_tools(mcp, client.transport.mode)
    monkeypatch.setattr(server, "mcp", mcp)
    url = f"{BASE_URL}/recipes/r"
    respx_mock.get(url).respond(200, json={"_id": "r"})
    respx_mock.delete(url).respond(200, text="Deleted")
    return http_runner.create_app()


async def preview(session):
    result = await session.call_tool("delete_recipe", {"recipe_id": "r"})
    assert not result.is_error, result.content
    token = json.loads(result.content[0].text)["confirmation_token"]
    return {"recipe_id": "r", "confirm": True, "confirmation_token": token}


@pytest.mark.parametrize("scheme", ["http", "https"])
async def test_preview_cookie_transport_security(full_app, scheme):
    async with (
        asyncio.timeout(10),
        full_app.router.lifespan_context(full_app),
        connect(full_app, url=URL.replace("http:", scheme + ":")) as (session, http),
    ):
        args = await preview(session)
        cookie, = http.cookies.jar
        assert cookie.secure == (scheme == "https")
        assert cookie.path == "/mcp" and cookie.has_nonstandard_attr("HttpOnly")
        assert not (await session.call_tool("delete_recipe", args)).is_error


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_http_confirmation_isolation(full_app, respx_mock, mode):
    async with (
        asyncio.timeout(10),
        full_app.router.lifespan_context(full_app),
        connect(full_app, mode) as (first, http),
        connect(full_app, mode) as (second, _),
    ):
        old = await preview(first)
        assert bool(http.cookies) == (mode == "auto")
        args = await preview(first)
        assert (await first.call_tool("delete_recipe", old)).is_error
        assert (await second.call_tool("delete_recipe", args)).is_error
        other = await preview(second)
        assert (await second.call_tool("delete_recipe", args)).is_error
        assert not (await first.call_tool("delete_recipe", args)).is_error
        assert (await first.call_tool("delete_recipe", args)).is_error
        assert not (await second.call_tool("delete_recipe", other)).is_error
    assert [c.request.method for c in respx_mock.calls] == ["GET"] * 4 + ["DELETE", "GET", "DELETE"]


async def test_http_preview_cleanup(full_app, monkeypatch, respx_mock):
    clock = Mock()
    clock.monotonic.return_value = 10
    monkeypatch.setattr(http_sessions, "time", clock)
    monkeypatch.setattr(http_sessions.HTTPDeletionSessions, "MAX_SESSIONS", 1)
    async with (
        asyncio.timeout(10),
        full_app.router.lifespan_context(full_app),
        connect(full_app) as (first, _),
        connect(full_app) as (second, _),
    ):
        args = await preview(first)
        other = await preview(second)
        assert (await first.call_tool("delete_recipe", args)).is_error
        clock.monotonic.return_value += deletions.CONFIRMATION_SECONDS
        assert (await second.call_tool("delete_recipe", other)).is_error
    assert len(respx_mock.calls) == 2


@pytest.mark.parametrize("version", ["2025-11-25", "2026-07-28"])
async def test_http_loopback_checks(version):
    app = http_runner.create_app()
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as http,
    ):
        headers = {"MCP-Protocol-Version": version, "Accept": "application/json, text/event-stream"}
        for name, value, status in [
            ("Host", "external.invalid", 421),
            ("Origin", "https://external.invalid", 403),
        ]:
            response = await http.post(URL, headers={**headers, name: value}, json={})
            assert response.status_code == status


async def test_modern_http_requires_server_issued_cookie(full_app, respx_mock):
    async with (
        asyncio.timeout(10),
        full_app.router.lifespan_context(full_app),
        connect(full_app) as (first, http),
        connect(full_app) as (second, other),
    ):
        # Supplying the same arbitrary IDs must not bind independent clients.
        for client in (http, other):
            client.headers["Mcp-Session-Id"] = "unverified"
            client.cookies.set("brewfather_preview", "unverified", domain="127.0.0.1", path="/mcp")
        args = await preview(first)
        assert http.cookies["brewfather_preview"] != "unverified"
        assert (await second.call_tool("delete_recipe", args)).is_error
        http.cookies.clear()
        assert (await first.call_tool("delete_recipe", args)).is_error
    assert len(respx_mock.calls) == 1


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_http_uses_lifespan_pool_across_tasks(monkeypatch, respx_mock, mode):
    # Uvicorn runs requests in tasks that do not inherit lifespan context variables.
    client = BrewfatherClient()
    monkeypatch.setattr(server, "brewfather_client", client)
    app = http_runner.create_app()
    pools = []

    async def record_pool(request):
        pools.append(client.transport._client.get())
        return httpx.Response(200, json=[])

    respx_mock.get(f"{BASE_URL}/recipes").mock(side_effect=record_pool)

    async def read():
        async with connect(app, mode) as (session, _):
            for limit in (1, 2):
                result = await session.call_tool("list_recipes", {"limit": limit})
                assert not result.is_error, result.content

    async with asyncio.timeout(10), app.router.lifespan_context(app):
        pool = client.transport._client.get()
        await asyncio.create_task(read(), context=contextvars.Context())
        assert pools == [pool, pool]
        assert not pool.is_closed
    assert pool.is_closed


async def test_http_preview_gets_full_window_after_slow_read(full_app, respx_mock, monkeypatch):
    clock = Mock()
    clock.monotonic.return_value = 10
    monkeypatch.setattr(http_sessions, "time", clock)
    monkeypatch.setattr(deletions, "time", clock)

    async def slow_read(request):
        clock.monotonic.return_value += 4
        return httpx.Response(200, json={"_id": "r"})

    respx_mock.get(f"{BASE_URL}/recipes/r").mock(
        side_effect=[slow_read, httpx.Response(200, json={"_id": "r"})]
    )
    async with (
        asyncio.timeout(10),
        full_app.router.lifespan_context(full_app),
        connect(full_app) as (first, _),
    ):
        args = await preview(first)
        clock.monotonic.return_value += deletions.CONFIRMATION_SECONDS - 1
        result = await first.call_tool("delete_recipe", args)
        assert not result.is_error, result.content


async def test_evicted_confirmation_cannot_finish(full_app, respx_mock, monkeypatch):
    monkeypatch.setattr(http_sessions.HTTPDeletionSessions, "MAX_SESSIONS", 1)
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_recheck(request):
        started.set()
        await release.wait()
        return httpx.Response(200, json={"_id": "r"})

    respx_mock.get(f"{BASE_URL}/recipes/r").mock(
        side_effect=[
            httpx.Response(200, json={"_id": "r"}),
            slow_recheck,
            httpx.Response(200, json={"_id": "r"}),
        ]
    )
    async with (
        asyncio.timeout(10),
        full_app.router.lifespan_context(full_app),
        connect(full_app) as (first, _),
        connect(full_app) as (second, _),
    ):
        args = await preview(first)
        confirmation = asyncio.create_task(first.call_tool("delete_recipe", args))
        await started.wait()
        await preview(second)
        release.set()
        assert (await confirmation).is_error
    assert all(call.request.method == "GET" for call in respx_mock.calls)


async def test_http_transport_logs_omit_session_and_validation_data(full_app, caplog):
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=full_app)) as http:
        result = await http.post("http://127.0.0.1:8765/messages/?session_id=private-session", json={})
        assert result.status_code == 400
    assert "private-session" not in caplog.text
    try:
        raise ValueError("private-body")
    except ValueError:
        logging.getLogger("mcp.server.sse").exception("Failed to parse message")
    assert "Failed to parse message" in caplog.text
    assert "private-body" not in caplog.text
