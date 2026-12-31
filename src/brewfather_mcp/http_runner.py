# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
"""Serve Streamable HTTP at /mcp and legacy SSE at /sse."""

import argparse
import logging

import uvicorn
from dotenv import load_dotenv
from starlette.applications import Starlette

from brewfather_mcp.http_security import BearerAuth, HTTPSettings, ValidateHTTPHeaders


def _private_transport_log(record: logging.LogRecord) -> bool:
    # SDK warnings can include session IDs. Parsing exceptions can contain
    # rejected message bodies, even when Uvicorn access logging is off.
    if record.name == "mcp.server.transport_security" and record.args:
        # A misconfigured client can put credentials in the rejected header.
        record.msg = "Invalid HTTP request header (details omitted)"
        record.args = ()
    elif "session" in record.getMessage().lower():
        record.msg = "MCP session event (details omitted)"
        record.args = ()
    record.exc_info = record.exc_text = None
    return True


def create_app(settings: HTTPSettings | None = None) -> Starlette:
    from brewfather_mcp.http_sessions import HTTPDeletionSessions
    from brewfather_mcp.server import brewfather_client, mcp

    for module in ("sse", "streamable_http", "streamable_http_manager", "transport_security"):
        logger = logging.getLogger(f"mcp.server.{module}")
        logger.setLevel(logging.WARNING)
        logger.addFilter(_private_transport_log)

    # Keep the Streamable HTTP app's lifespan so the SDK starts and stops
    # its session manager. SSE owns its lifespan per connection.
    settings = settings or HTTPSettings.from_env()
    app = mcp.streamable_http_app(transport_security=settings.security)
    app.routes.extend(mcp.sse_app(transport_security=settings.security).routes)
    if brewfather_client.transport.mode.allows("DELETE"):
        app.add_middleware(HTTPDeletionSessions, client=brewfather_client)
    # Starlette runs the last middleware added first. Authenticate before
    # returning policy errors, including for automatic slash redirects.
    app.add_middleware(ValidateHTTPHeaders, security=settings.security)
    if settings.token:
        app.add_middleware(BearerAuth, settings=settings)
    return app


def run_http_server(
    host: str | None = None, port: int = 8000, log_level: str = "INFO"
) -> None:
    load_dotenv()
    settings = HTTPSettings.from_env(host)
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=port,
        log_level=log_level.lower(),
        access_log=False,
        timeout_graceful_shutdown=5,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host", help="Override BREWFATHER_MCP_BIND_IP (default 127.0.0.1)"
    )
    parser.add_argument(
        "--port", type=int, default=8000, help="Local port (default 8000)"
    )
    parser.add_argument(
        "--log-level",
        type=str.lower,
        choices=("debug", "info", "warning", "error", "critical"),
        default="info",
    )
    run_http_server(**vars(parser.parse_args()))
