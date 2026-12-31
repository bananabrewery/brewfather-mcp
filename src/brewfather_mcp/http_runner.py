# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
"""Serve Streamable HTTP at /mcp and legacy SSE at /sse."""

import argparse
import logging

import uvicorn
from starlette.applications import Starlette


def _private_transport_log(record: logging.LogRecord) -> bool:
    # SDK warnings can include session IDs. Parsing exceptions can contain
    # rejected message bodies, even when Uvicorn access logging is off.
    if "session" in record.getMessage().lower():
        record.msg = "MCP session event (details omitted)"
        record.args = ()
    record.exc_info = record.exc_text = None
    return True


def create_app() -> Starlette:
    from brewfather_mcp.http_sessions import HTTPDeletionSessions
    from brewfather_mcp.server import brewfather_client, mcp

    for module in ("sse", "streamable_http", "streamable_http_manager"):
        logger = logging.getLogger(f"mcp.server.{module}")
        logger.setLevel(logging.WARNING)
        logger.addFilter(_private_transport_log)

    # Keep the Streamable HTTP app's lifespan so the SDK starts and stops
    # its session manager. SSE owns its lifespan per connection.
    app = mcp.streamable_http_app()
    app.routes.extend(mcp.sse_app().routes)
    if brewfather_client.transport.mode.allows("DELETE"):
        app.add_middleware(HTTPDeletionSessions, client=brewfather_client)
    return app


def run_http_server(
    host: str = "127.0.0.1", port: int = 8000, log_level: str = "INFO"
) -> None:
    # Keep the SDK's loopback Host/Origin checks even when Docker listens on
    # all interfaces inside its network namespace. SSE URLs contain session IDs.
    uvicorn.run(
        create_app(),
        host=host,
        port=port,
        log_level=log_level.lower(),
        access_log=False,
        timeout_graceful_shutdown=5,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host", default="127.0.0.1", help="Bind address (default 127.0.0.1)"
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
