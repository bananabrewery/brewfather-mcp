# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
"""Source checkout entry point for the packaged HTTP runner."""

from brewfather_mcp.http_runner import create_app, main, run_http_server

__all__ = ["create_app", "main", "run_http_server"]


if __name__ == "__main__":
    main()
