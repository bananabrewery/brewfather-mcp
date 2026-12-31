"""Start the image's HTTP runner and exercise MCP without calling Brewfather."""

import asyncio
import os
import secrets
import socket
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import httpx2
from mcp import ClientSession
from mcp.client import Client
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client


async def check_tools(session):
    tools = (await session.list_tools()).tools
    assert len(tools) == 31
    structured = [tool for tool in tools if tool.output_schema]
    assert len(structured) == 13
    assert all(tool.annotations.read_only_hint and not tool.annotations.destructive_hint for tool in tools)
    assert len((await session.list_prompts()).prompts) == 5
    prompt = await session.get_prompt("plan_brew_day", {"recipe_id": "test"})
    assert "check_recipe_inventory" in prompt.messages[-1].content.text
    result = await session.call_tool("list_inventory_categories", {})
    assert not result.is_error and "Fermentables" in result.content[0].text


async def check(version, token):
    base = "http://127.0.0.1:8765"
    headers = {"Host": "nas.example:8765", "Origin": "http://nas.example:8765"}
    async with httpx2.AsyncClient(base_url=base, headers=headers) as client:
        for path in ("/sse", "/mcp", "/messages/"):
            assert (await client.get(path)).status_code == 401
    headers["Authorization"] = f"Bearer {token}"
    async with asyncio.timeout(60):
        async with (
            sse_client(base + "/sse", headers=headers) as streams,
            ClientSession(*streams) as sse,
            httpx2.AsyncClient(headers=headers) as client,
        ):
            assert (await sse.initialize()).server_info.version == version
            await check_tools(sse)
            for mode in ("auto", "legacy"):
                transport = streamable_http_client(base + "/mcp", http_client=client)
                async with Client(transport, mode=mode) as http:
                    await check_tools(http)
                    if mode == "legacy":
                        assert http.session.initialize_result.server_info.version == version
            # The original SSE connection must still work after closing both HTTP clients.
            assert len((await sse.list_tools()).tools) == 31
            print("Bearer authentication, SSE, Streamable HTTP, prompts and local tool calls passed.")


def main():
    token = secrets.token_urlsafe(32)
    env = dict(
        os.environ,
        BREWFATHER_API_USER_ID="test",
        BREWFATHER_API_KEY="test",
        BREWFATHER_MCP_MODE="readonly",
        PYTHON_DOTENV_DISABLED="1",
        BREWFATHER_MCP_PUBLISHED_IP="192.0.2.10",
        BREWFATHER_MCP_ALLOWED_HOSTS="nas.example:8765",
        BREWFATHER_MCP_ALLOWED_ORIGINS="http://nas.example:8765",
        BREWFATHER_MCP_BEARER_TOKEN=token,
    )
    with subprocess.Popen(
        [sys.executable, "src/http_runner.py", "--host", "0.0.0.0", "--port", "8765"],
        env=env,
    ) as process:
        try:
            # Cross-architecture emulation can take over a minute to import
            # the SDK. Native runs still proceed as soon as the port opens.
            deadline = time.monotonic() + 150
            while True:
                try:
                    with socket.create_connection(("127.0.0.1", 8765), timeout=1):
                        break
                except OSError:
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise
                    time.sleep(0.1)
            version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
            asyncio.run(check(version, token))
        finally:
            process.terminate()
            try:
                process.wait(timeout=9)
            except subprocess.TimeoutExpired:
                process.kill()
                raise


if __name__ == "__main__":
    main()
