"""Deployment settings and the public MCP HTTP boundary."""

import asyncio
import secrets
from unittest.mock import Mock

import httpx2
import pytest
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from brewfather_mcp import http_runner
from brewfather_mcp.http_security import BearerAuth, HTTPSettings, ValidateHTTPHeaders

NAS = "192.0.2.10"
URL = f"http://{NAS}:8765"
TOKEN = secrets.token_urlsafe(32)


@pytest.fixture
def nas(monkeypatch):
    monkeypatch.setenv("BREWFATHER_MCP_BIND_IP", NAS)
    monkeypatch.setenv("BREWFATHER_MCP_ALLOWED_HOSTS", f"{NAS}, localhost, 127.0.0.1")
    monkeypatch.setenv("BREWFATHER_MCP_ALLOWED_ORIGINS", f"{URL}, https://brew.example")
    monkeypatch.setenv("BREWFATHER_MCP_BEARER_TOKEN", TOKEN)
    return http_runner.create_app()


@pytest.mark.parametrize(
    "setting,value",
    [
        ("BIND_IP", NAS),
        ("BIND_IP", "0.0.0.0"),
        ("BIND_IP", "::"),
        ("ALLOWED_HOSTS", "brew.example"),
        ("ALLOWED_ORIGINS", "https://brew.example"),
    ],
)
def test_nonlocal_requires_auth_before_listening(monkeypatch, setting, value):
    monkeypatch.setenv("BREWFATHER_MCP_" + setting, value)
    run = Mock()
    monkeypatch.setattr(http_runner.uvicorn, "run", run)
    with pytest.raises(ValueError, match="BEARER_TOKEN"):
        http_runner.run_http_server()
    run.assert_not_called()


def test_compose_uses_published_address(monkeypatch):
    monkeypatch.setenv("BREWFATHER_MCP_PUBLISHED_IP", NAS)
    with pytest.raises(ValueError, match="BEARER_TOKEN"):
        HTTPSettings.from_env("0.0.0.0")
    monkeypatch.setenv("BREWFATHER_MCP_BEARER_TOKEN", TOKEN)
    settings = HTTPSettings.from_env("0.0.0.0")
    assert settings.host == "0.0.0.0"
    assert NAS + ":*" in settings.security.allowed_hosts
    assert settings.security.enable_dns_rebinding_protection
    assert TOKEN not in repr(settings)


def test_native_bind_and_override(monkeypatch):
    run = Mock()
    monkeypatch.setattr(http_runner.uvicorn, "run", run)
    monkeypatch.setenv("BREWFATHER_MCP_BIND_IP", NAS)
    monkeypatch.setenv("BREWFATHER_MCP_BEARER_TOKEN", TOKEN)
    http_runner.run_http_server()
    assert run.call_args.kwargs["host"] == NAS
    http_runner.run_http_server(host="localhost")
    assert run.call_args.kwargs["host"] == "localhost"
    assert "[2001:db8::1]:*" in HTTPSettings.from_env("2001:db8::1").security.allowed_hosts


def test_secondary_loopback_binding_is_reachable_without_a_token():
    settings = HTTPSettings.from_env("127.0.0.2")
    assert not settings.token
    assert "127.0.0.2:*" in settings.security.allowed_hosts
    assert "http://127.0.0.2:*" in settings.security.allowed_origins
    assert "127.0.0.3:*" not in settings.security.allowed_hosts


@pytest.mark.parametrize(
    "setting,value",
    [
        ("BIND_IP", "not-an-address"),
        ("ALLOWED_HOSTS", "*"),
        ("ALLOWED_HOSTS", "192.0.2.1:0"),
        ("ALLOWED_HOSTS", "nas:65536"),
        ("ALLOWED_HOSTS", "https://nas"),
        ("ALLOWED_HOSTS", "host, ,nas"),
        ("ALLOWED_HOSTS", "[bad]:80"),
        ("ALLOWED_HOSTS", "[192.0.2.1]:8765"),
        ("ALLOWED_ORIGINS", "http://*"),
        ("ALLOWED_ORIGINS", "https://host/path"),
        ("ALLOWED_ORIGINS", "http://user:pass@nas"),
        ("ALLOWED_ORIGINS", "file://local"),
        ("ALLOWED_ORIGINS", "null"),
        ("BEARER_TOKEN", "too-short"),
        ("BEARER_TOKEN", " " * 35),
        ("BEARER_TOKEN", TOKEN + "\n"),
    ],
)
def test_invalid_settings_stop_startup(monkeypatch, setting, value):
    monkeypatch.setenv("BREWFATHER_MCP_" + setting, value)
    with pytest.raises(ValueError) as error:
        HTTPSettings.from_env()
    assert TOKEN not in str(error.value)


def test_reject_reused_api_key(monkeypatch):
    monkeypatch.setenv("BREWFATHER_API_KEY", TOKEN)
    monkeypatch.setenv("BREWFATHER_MCP_BEARER_TOKEN", TOKEN)
    with pytest.raises(ValueError, match="independent") as error:
        HTTPSettings.from_env()
    assert TOKEN not in str(error.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/sse"),
        ("POST", "/messages/"),
        ("POST", "/messages"),
        ("GET", "/mcp"),
        ("POST", "/mcp"),
        ("DELETE", "/mcp"),
    ],
)
async def test_auth_covers_all_routes(nas, method, path, caplog):
    valid = ("Authorization", f"Bearer {TOKEN}")
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=nas), base_url=URL) as http:
        for headers in [
            [],
            [("Authorization", "Bearer wrong")],
            [("Authorization", f"Basic {TOKEN}")],
            [valid, valid],
            [("Authorization", "Bearer")],
            [("Authorization", "Bearer " + TOKEN.swapcase())],
        ]:
            response = await http.request(method, path, headers=headers, params={"access_token": "ignored"})
            assert response.status_code == 401
            assert response.headers["www-authenticate"].startswith("Bearer ")
            assert response.headers["cache-control"] == "no-store"
            assert TOKEN not in response.text + caplog.text
            assert "mcp-session-id" not in response.headers


@pytest.mark.asyncio
async def test_auth_strips_token_and_passes_lifespan(nas):
    scopes = []

    async def record(scope, receive, send):
        scopes.append(scope)

    assert TOKEN not in repr(nas.user_middleware)
    settings = HTTPSettings.from_env()
    app = BearerAuth(ValidateHTTPHeaders(record, settings.security), settings)
    await app({"type": "lifespan"}, None, None)
    await app(
        {
            "type": "http",
            "headers": [
                (b"authorization", ("bEaReR " + TOKEN).encode()),
                (b"host", NAS.encode()),
            ],
        },
        None,
        None,
    )
    assert scopes == [{"type": "lifespan"}, {"type": "http", "headers": [(b"host", NAS.encode())]}]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["legacy", "auto"])
async def test_nas_calls_with_and_without_origin(nas, mode):
    async with (
        asyncio.timeout(10),
        nas.router.lifespan_context(nas),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=nas), headers={"Authorization": f"Bearer {TOKEN}"}
        ) as http,
    ):
        async with Client(streamable_http_client(URL + "/mcp", http_client=http), mode=mode) as client:
            assert len((await client.list_tools()).tools) == 46
            http.headers["Origin"] = URL
            result = await client.call_tool("list_inventory_categories", {})
            assert not result.is_error and "Hops" in result.content[0].text
            http.headers["Origin"] = "https://brew.example"
            assert len((await client.list_prompts()).prompts) == 5


@pytest.mark.asyncio
async def test_auth_does_not_replace_host_and_origin_checks(nas):
    async with (
        nas.router.lifespan_context(nas),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=nas),
            base_url=URL,
            headers={"Authorization": f"Bearer {TOKEN}"},
        ) as http,
    ):
        for name, value, code in [("Host", "other.invalid", 421), ("Origin", "https://other.invalid", 403)]:
            headers = {name: value}
            assert (await http.get("/sse", headers=headers)).status_code == code
            assert (await http.post("/messages/", json={}, headers=headers)).status_code == code
            assert (await http.post("/mcp", json={}, headers=headers)).status_code == code


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/mcp/", "/messages", "/sse/"])
async def test_validate_before_redirect(nas, path, caplog):
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=nas), base_url=URL) as http:
        rejected = {"Host": "private-host.invalid"}
        assert (await http.get(path, headers=rejected)).status_code == 401
        http.headers["Authorization"] = f"Bearer {TOKEN}"
        response = await http.get(path, headers=rejected)
        assert response.status_code == 421 and "location" not in response.headers
        invalid = await http.get(path, headers={"Origin": "https://private-origin.invalid"})
        assert invalid.status_code == 403 and "location" not in invalid.headers
        assert "private-host" not in caplog.text and "private-origin" not in caplog.text
        assert (await http.get(path)).status_code == 307


@pytest.mark.asyncio
async def test_bad_origin_rejected_before_body_and_session_creation(nas):
    async def unread_body():
        pytest.fail("The body must not be read before checking the origin")
        yield b""

    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=nas), base_url=URL) as http:
        http.headers["Authorization"] = f"Bearer {TOKEN}"
        for path in ("/mcp", "/messages/"):
            result = await http.post(path, headers={"Origin": "null"}, content=unread_body())
            assert result.status_code == 403
            assert "mcp-session-id" not in result.headers


@pytest.mark.asyncio
async def test_proxy_host_and_port_are_exact(monkeypatch):
    monkeypatch.setenv("BREWFATHER_MCP_ALLOWED_HOSTS", "brew.example:8443, [::1]:8765")
    monkeypatch.setenv("BREWFATHER_MCP_ALLOWED_ORIGINS", "https://brew.example:8443")
    monkeypatch.setenv("BREWFATHER_MCP_BEARER_TOKEN", TOKEN)
    app = http_runner.create_app()
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as http,
    ):
        url = "https://brew.example:8443/mcp"
        assert (await http.get(url)).status_code == 401
        http.headers["Authorization"] = f"Bearer {TOKEN}"
        http.headers["Origin"] = "https://brew.example:8443"
        assert (await http.post(url, headers={"Host": "brew.example:8888"}, json={})).status_code == 421
        async with Client(streamable_http_client(url, http_client=http)) as client:
            assert len((await client.list_tools()).tools) == 46
