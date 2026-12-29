# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
"""HTTP/SSE runner for the Brewfather MCP server."""

import argparse

import uvicorn


def run_http_server(
    host: str = "127.0.0.1", port: int = 8000, log_level: str = "INFO"
) -> None:
    from brewfather_mcp.server import mcp

    # Keep the SDK's loopback Host/Origin checks even when Docker listens on
    # all interfaces inside its network namespace. SSE URLs contain session IDs.
    uvicorn.run(
        mcp.sse_app(),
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


if __name__ == "__main__":
    main()
