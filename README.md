# Brewfather MCP Server

Connect an MCP client to Brewfather to inspect inventory, recipes and batches, read sensor data and update stock or batch measurements.

## Quick start

Choose one mode. Run all shell commands from the repository root in a macOS or Linux terminal.

| Use case | Requirements | Client connection |
| --- | --- | --- |
| [Local development](#local-http-with-uv) | [uv](https://docs.astral.sh/uv/) | SSE at `http://127.0.0.1:8000/sse` |
| [Background service](#docker-compose) | Docker with Compose v2 | SSE at `http://127.0.0.1:8765/sse` |
| [Client-managed process](#stdio-with-a-desktop-client) | uv and an MCP client with stdio support | The client launches the server directly |

### Configure Brewfather

Complete these steps once for local HTTP, Docker Compose or stdio.

1. Follow Brewfather’s [Create API Keys guide](https://docs.brewfather.app/api#create-api-keys) to get your User ID and API Key. Choose read-only permissions if you only plan to query data.
2. From the repository root, copy [`.env.example`](.env.example) to `.env`. The `-n` flag preserves an existing `.env`.

   ```bash
   cp -n .env.example .env
   ```

3. Open `.env` in your editor, fill in both values and save the file. Leave `.env.example` blank.

   ```dotenv
   BREWFATHER_API_USER_ID=your-api-user-id
   BREWFATHER_API_KEY=your-api-key
   ```

Keep `.env` private. Local Python processes load it at startup. Compose passes its values into the container at creation time. The image does not contain your credentials.

> **Keep HTTP access local.** The SSE endpoint has no client authentication. Any connected client can use the permissions granted to the configured Brewfather key. The commands below restrict access to the host machine.

### Local HTTP with uv

The project selects Python 3.13 via `.python-version`. uv manages the virtual environment in `.venv` and installs the dependencies pinned in `uv.lock`. No manual activation is needed.

```bash
uv sync --locked
uv run --locked python src/http_runner.py --host 127.0.0.1 --port 8000
```

Leave this terminal open. In your MCP client, choose **SSE** and enter `http://127.0.0.1:8000/sse`. [Check the connection](#check-the-connection) from another terminal.

Disconnect the client and press **Ctrl+C** to stop. If shutdown waits for a connection, press **Ctrl+C** again. Restart the server after changing the code or `.env`. Keep `--host 127.0.0.1` because the runner defaults to all interfaces.

### Docker Compose

Start Docker Desktop or the Docker daemon. You only need Docker, Compose and the configured `.env` file for this mode.

```bash
docker compose up -d --build
docker compose ps
```

Choose **SSE** in your MCP client and enter `http://127.0.0.1:8765/sse`. Compose publishes the port on loopback only. The container runs in the background with the `unless-stopped` restart policy.

| Task | Command |
| --- | --- |
| Follow logs (Ctrl+C exits the log viewer) | `docker compose logs -f --tail=100 brewfather-mcp` |
| Stop and keep the container | `docker compose stop` |
| Start the stopped container | `docker compose start` |
| Apply changes to `.env` | `docker compose up -d --force-recreate` |
| Rebuild after code or dependency changes | `docker compose up -d --build` |
| Stop and remove the container and Compose network | `docker compose down` |

### Check the connection

Run the command for your mode in a second terminal.

```bash
# Local HTTP
curl -iN http://127.0.0.1:8000/sse

# Docker Compose
curl -iN http://127.0.0.1:8765/sse
```

Expect HTTP `200`, a `text/event-stream` content type and an `event: endpoint` message. The stream stays open until you press **Ctrl+C**. Each connection gets its own session URL. Configure the client with the original `/sse` URL.

To test MCP, ask your client to run `list_inventory_categories`. This returns a static list without contacting Brewfather. To check API access, run `list_hops` with `{"limit": 1}`. This reads inventory without changing it.

### Stdio with a desktop client

For stdio, the client manages the server process. Skip both HTTP startup commands. Run `uv sync --locked` once and use this command to launch the server manually if needed.

```bash
uv --directory src run --locked python -m brewfather_mcp.main
```

A quiet terminal is expected while the process waits for MCP messages on standard input. There is no HTTP port in this mode.

For Claude Desktop on macOS, merge the `brewfather` entry into `mcpServers` in `~/Library/Application Support/Claude/claude_desktop_config.json`. Use `command -v uv` and `pwd` from the repository root to find the absolute paths. Keep the final `/src` in the directory argument.

```json
{
  "mcpServers": {
    "brewfather": {
      "command": "/absolute/path/to/uv",
      "args": [
        "--directory",
        "/absolute/path/to/brewfather-mcp/src",
        "run",
        "--locked",
        "python",
        "-m",
        "brewfather_mcp.main"
      ]
    }
  }
}
```

Restart the desktop client after saving. Other stdio clients can use the same executable and arguments.

## MCP reference

The server exposes 22 tools and the `suggest_beer_styles` prompt. The prompt uses your inventory to suggest beer styles.

### Read tools

| Purpose | Tools |
| --- | --- |
| Inventory overview | `list_inventory_categories`, `inventory_summary` |
| Fermentables | `list_fermentables`, `get_fermentable_detail(identifier)` |
| Hops | `list_hops`, `get_hop_detail(identifier)` |
| Yeasts | `list_yeasts`, `get_yeast_detail(identifier)` |
| Miscellaneous supplies | `list_misc_items`, `get_misc_detail(item_id)` |
| Recipes | `list_recipes`, `get_recipe_detail(recipe_id)` |
| Batches | `list_batches`, `get_batch_detail(batch_id)` |
| Brewing progress | `get_batch_brewtracker(batch_id)` |
| Sensor readings | `get_batch_last_reading(batch_id)`, `get_batch_readings_summary(batch_id, limit=10)` |

The four ingredient lists, `list_recipes` and `list_batches` accept `limit` (default 100) and `start_after`. The client fetches up to 50 items per API request. To continue, pass the last item ID as `start_after`.

### Write tools

These calls change data in Brewfather. Check the target ID and values before approving a write.

- `update_batch(batch_id, ...)` updates status or measured values such as `measuredOg`, `measuredFg` and `measuredBatchSize`.
- `update_fermentable_inventory`, `update_hop_inventory`, `update_yeast_inventory` and `update_misc_inventory` take `item_id` and `inventory_amount`. Supply the new stock level as an absolute value.

## Development

Run tests locally with uv. The tests set dummy credentials, so you can run them without `.env`. Six data validation cases are skipped when the corresponding API response files are absent from `debug/`.

```bash
uv run --locked pytest -q
uv run --locked pytest --cov=brewfather_mcp
```

To capture API responses locally, append `--debug` to the stdio command or start the local HTTP server with debug enabled.

```bash
BREWFATHER_MCP_DEBUG=1 uv run --locked python src/http_runner.py --host 127.0.0.1 --port 8000
```

Responses in `debug/` can contain private data. Git ignores this directory. Stop the process and start it normally to disable capture.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Missing credentials at startup | Check both values in the repository's `.env`. Restart the local process or recreate the container. |
| Brewfather returns 401 or 403 | Verify the API User ID, key and permissions. Locally, exported shell variables take precedence over `.env`. |
| Connection refused or 404 | Check the port, the `/sse` suffix and the SSE transport. For Docker, inspect `docker compose ps` and the logs. |
| Port already in use | Change the local `--port` or the host port in Compose, e.g. `127.0.0.1:8766:8765`. Run `docker compose up -d` after editing Compose and update your client URL. |
| uv warns that it skipped the entry point | The project runs from source. Use the Python commands above. The standalone `brewfather-mcp` executable is not installed by `uv sync`. |
| Desktop client cannot start the process | Check both absolute paths and confirm the directory ends in `/src`. |

## License

[Apache License 2.0](LICENSE)
