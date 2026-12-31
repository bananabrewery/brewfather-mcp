# Brewfather MCP · Banana Brewery edition

**Plan your next brew, price the ingredients and learn from your last batch.** Connect your AI assistant to Brewfather through the Model Context Protocol (MCP). The server does the calculations using your saved recipes, inventory and measurements.

[Quick start](#quick-start) · [Docker](#docker-compose) · [NAS and servers](docs/network-deployment.md) · [Desktop setup](#stdio-with-a-desktop-client) · [Examples](docs/examples.md) · [All tools](docs/tools.md) · [Full comparison](CHANGELOG.md#what-this-edition-adds) · [Verification](CONTRIBUTING.md#verification)

> **“I want to brew my IPA and pale ale this weekend. What do I need to buy?”**
>
> Suppose the IPA needs 65 g of Citra and the pale ale needs 40 g. You have 80 g. Either recipe fits on its own. Together they need 105 g, so **buy 25 g of Citra**. The [shopping list](docs/tools.md#planning-and-inventory-reports) counts shared stock once and flags uncertain matches for review.

Try these questions in [read-only mode](#mcp-permissions). No stock or recipe changes are needed.

| Ask your assistant | What you get |
| --- | --- |
| “Which recipes can I brew before my hops pass their best-before dates?” | [Recipes grouped by availability](docs/tools.md#planning-and-inventory-reports), dated lots and any stock that needs checking. |
| “Scale my IPA to 15 L. Will I need a whole pack of yeast?” | [A preview of the new quantities](docs/tools.md#recipe-analysis) with fractional packs flagged for review. |
| “What does my house lager cost per liter at current inventory prices?” | [Ingredient costs](docs/tools.md#recipe-analysis) by addition and category. If prices are missing, you see the known subtotal and the gaps. |
| “Has gravity stayed within 0.001 SG for 48 hours?” | [A separate answer for each sensor](docs/tools.md#fermentation-analysis), including gaps, stale readings and conflicting samples. |
| “Do I keep missing my efficiency target?” | [Monthly or yearly results](docs/tools.md#brewing-history) with sample counts, signed differences and absolute deviations. |

## Why choose this edition?

Banana Brewery independently maintains this [fork of Brewfather’s MCP server](https://github.com/brewfather/brewfather-mcp). It keeps all 22 upstream tool names and adds **30 tools and four prompts**. This edition supports Streamable HTTP, SSE and stdio.

| Capability | Brewfather fork | Banana Brewery |
| --- | --- | --- |
| MCP catalog | 22 tools, 1 prompt | **31 read-only tools**, 46 in the default mode, 52 in full mode, 5 prompts |
| Inventory | Browse stock, see a summary and set quantities | Check recipes against stock, combine shopping lists, value stock, review dates and apply signed adjustments |
| Recipes | List and inspect recipes | Compare, diagnose, scale, cost, suggest substitutions, create, copy and edit |
| Batches | Track brew day, update measurements and summarize readings | Filter raw readings, assess stability by device, compare batches and track performance over time |
| Permissions | Brewfather API key scopes | API scopes plus a local permission ceiling and two-step deletion in full mode |
| Running the server | Python with uv or uvx | Python with uv or a [Docker Compose setup](#docker-compose) bound to localhost by default, with optional authenticated LAN access |

**44 API calls down to 4 for a 40-item inventory.** With 10 items in each of four categories, the [original summary](https://github.com/brewfather/brewfather-mcp/blob/cc9188a471ba300d29a28917b5885cbad6940a4a/src/brewfather_mcp/inventory.py) makes 4 list requests plus 40 detail requests. This edition requests the fields it needs on each page. The [same example takes 4 requests](docs/performance.md#inventory-requests) with an empty cache.

**Tested on macOS and Linux.** CI requires 100% statement and branch coverage under `src/`. You can [run the suite](CONTRIBUTING.md#verification) without a Brewfather account.

[See every addition and the comparison baseline](CHANGELOG.md#what-this-edition-adds) or [start with read-only access](#configure-brewfather).

## Quick start

> [!WARNING]
> **Use this MCP server at your own risk.** An AI assistant can change or delete real Brewfather data if you grant it access. Start with [`readonly`](#mcp-permissions), back up your data before enabling writes and review each proposed change. See the [disclaimer](#disclaimer).

You need a Brewfather account with API access and an MCP client. Choose one of the following setups and run the remaining commands in the directory you create.

**Deploying on a NAS or server?** Follow the [network deployment guide](docs/network-deployment.md) to run Brewfather MCP with Docker Compose or Python, configure Bearer authentication and connect through an HTTPS reverse proxy or a private network.

**Docker Compose with the prebuilt image** requires Docker with Compose v2. From **Assets** in the [latest release](https://github.com/bananabrewery/brewfather-mcp/releases/latest), download these two files into the same empty directory.

1. [`docker-compose.yaml`](https://github.com/bananabrewery/brewfather-mcp/releases/latest/download/docker-compose.yaml) defines the service and pins the Docker image to that release. Keep this filename.
2. [`.env.example`](https://github.com/bananabrewery/brewfather-mcp/releases/latest/download/env.example) is the configuration template. GitHub lists it as `.env.example` but downloads it as `env.example`. Save it as `.env.example` **with the leading dot**.

You can also run these commands to download both files with the correct names.

```bash
mkdir brewfather-mcp-docker && cd brewfather-mcp-docker &&
  curl -fsSL https://github.com/bananabrewery/brewfather-mcp/releases/latest/download/docker-compose.yaml -o docker-compose.yaml &&
  curl -fsSL https://github.com/bananabrewery/brewfather-mcp/releases/latest/download/env.example -o .env.example
```

Next, [copy `.env.example` to `.env` and add your credentials](#configure-brewfather), then [start Compose](#docker-compose).

**For local Python, stdio or building from source**, clone the repository.

```bash
git clone https://github.com/bananabrewery/brewfather-mcp.git
cd brewfather-mcp
```

**Upgrading to 1.3.0?** Stdio and default loopback clients can keep their settings. Replace the old Compose file when updating the image. Non-loopback HTTP deployments now require a separate bearer token. See the [upgrade and rollback guide](CHANGELOG.md#upgrade-to-130).

**Switching from the original server?** Keep the two checkouts separate. Point your client at this checkout or its HTTP address and disable the old entry to avoid duplicate tool names. You can reuse the same API environment variable names. Start with `readonly`, reconnect and [check the connection](#check-the-connection).

| Use case | Requirements | Client connection |
| --- | --- | --- |
| [Local development](#local-http-with-uv) | [uv](https://docs.astral.sh/uv/) | Streamable HTTP at `http://127.0.0.1:8000/mcp` or SSE at `/sse` |
| [Background service](#docker-compose) | Docker with Compose v2 | Streamable HTTP at `http://127.0.0.1:8765/mcp` or SSE at `/sse` |
| [Client-managed process](#stdio-with-a-desktop-client) | uv and an MCP client with stdio support | The client launches the server directly |

### Configure Brewfather

Complete these steps once for local HTTP, Docker Compose or stdio.

1. Follow Brewfather’s [Create API Keys guide](https://docs.brewfather.app/api#create-api-keys) to get your User ID and API Key. Choose read-only permissions if you only plan to query data.
2. In your setup directory, copy [`.env.example`](.env.example) to `.env`. The `-n` flag preserves an existing `.env`.

   ```bash
   cp -n .env.example .env
   ```

3. Open `.env` in your editor, fill in the credentials and choose a permission mode. Keep real credentials out of `.env.example`.

   ```dotenv
   BREWFATHER_API_USER_ID=your-api-user-id
   BREWFATHER_API_KEY=your-api-key
   BREWFATHER_MCP_MODE=readonly
   ```

This example starts with read access. The supplied `.env.example` and the server default to `readwrite`, so **change the mode to `readonly`** if you only want analysis. Keep `.env` private. Local Python processes load it at startup. Compose passes its values into the container at creation time. The image does not contain your credentials.

> **HTTP defaults to localhost.** Set `BREWFATHER_MCP_BEARER_TOKEN` to require authentication on every HTTP request. Non-loopback bindings, hosts or origins require a token. For network access, follow the [HTTPS setup instructions](docs/network-deployment.md#recommended-setup-with-https). All clients share the configured Brewfather account.

### MCP permissions

`BREWFATHER_MCP_MODE` limits which tools are registered and which HTTP methods the server may send. It applies to all three transports. The [Brewfather API key scopes](https://docs.brewfather.app/api#scopes) still apply.

| Mode | Available tools | Behavior |
| --- | ---: | --- |
| `readonly` | 31 | Read tools only. Use this for analysis. |
| `readwrite` (default) | 46 | Read data, create and edit recipes and ingredients, and update batches and stock. Deletion is blocked. |
| `full` | 52 | Adds six [two-step deletion tools](docs/tools.md#deleting-a-record). |

For deletion over Streamable HTTP, keep the same [session or HTTP cookies](docs/architecture.md#sdk-and-session-lifetime) between preview and confirmation.

For all read tools, use `recipes.read`, `batches.read` and `inventory.read`. Grant `recipes.write` for recipe changes, `inventory.write` for ingredient and stock changes, and `batches.write` for batch updates. Copying recipes and appending ingredients also require `recipes.read`. Only enable delete scopes for resources you intend to delete. An invalid mode prevents startup.

After changing the mode, restart the local process or run `docker compose up -d --force-recreate`. Reconnect your MCP client to refresh its tool list.

### Optional cache and request settings

Existing `.env` files work unchanged. The defaults below apply to all three transports. To override them, add the variables to `.env` and restart the process or recreate the Compose container.

| Variable | Default | Accepted values | Effect |
| --- | ---: | --- | --- |
| `BREWFATHER_MCP_CACHE_TTL_SECONDS` | 30 | 0–3600 | Seconds to reuse identical recipe, batch and inventory reads. Set to 0 for fresh sequential reads. |
| `BREWFATHER_MCP_REQUEST_BUDGET` | 20 | 1–500 | Maximum HTTP attempts per tool invocation, including pages, retries and parallel categories. |

Use whole numbers. Invalid settings prevent startup. Keep at least 8 attempts for the default inventory summary with four full categories, plus headroom for retries. Copying, appending and confirming deletion can each require two requests.

Changes made in the Brewfather app or a different process may take up to the configured interval to appear. If you frequently edit in the app while using the MCP, consider a shorter interval or 0. See [HTTP limits](docs/architecture.md#http-limits) for cache exclusions and quota behavior.

### Local HTTP with uv

Use uv 0.14.0 to match CI. The project selects Python 3.13 via `.python-version`. uv manages the virtual environment in `.venv` and installs the dependencies pinned in `uv.lock`. No manual activation is needed.

```bash
uv sync --locked
uv run --locked python src/http_runner.py --host 127.0.0.1 --port 8000
```

Leave this terminal open. Choose **Streamable HTTP** at `http://127.0.0.1:8000/mcp` or **SSE** at `http://127.0.0.1:8000/sse`. [Check the connection](#check-the-connection) from another terminal.

If you installed the [1.3.0 wheel](https://github.com/bananabrewery/brewfather-mcp/releases/tag/v1.3.0), set the Brewfather environment variables and run `brewfather-mcp-http` for the same HTTP service. The `brewfather-mcp` command still uses stdio.

Disconnect the client and press **Ctrl+C** to stop. The runner listens on loopback by default and gives open connections five seconds to finish on shutdown. Restart the server after changing the code or `.env`.

### Docker Compose

Start Docker Desktop or the Docker daemon. With the [release files](#quick-start) and your configured `.env`, pull the image for your platform and start the service.

```bash
docker compose pull
docker compose up -d
docker compose ps
```

The [GHCR image](https://github.com/bananabrewery/brewfather-mcp/pkgs/container/brewfather-mcp) supports Linux on AMD64 and ARM64. The tag `ghcr.io/bananabrewery/brewfather-mcp:1.3.0` pins this release. Tags `1.3`, `1` and `latest` follow newer stable releases in their respective series. To upgrade a pinned installation, download the new Compose file, keep your `.env`, then repeat the commands above.

**Building from a clone** uses the repository's `docker-compose.yaml` and `Dockerfile`. Use these commands for local development.

```bash
docker compose up -d --build
docker compose ps
```

Choose **Streamable HTTP** at `http://127.0.0.1:8765/mcp` or **SSE** at `http://127.0.0.1:8765/sse`. Compose publishes the port on loopback by default. The process listens on all interfaces inside the container. For a LAN address or reverse proxy, configure [the binding, token and allowed headers](docs/network-deployment.md). The container runs in the background with the `unless-stopped` restart policy.

| Task | Command |
| --- | --- |
| Follow logs (Ctrl+C exits the log viewer) | `docker compose logs -f --tail=100 brewfather-mcp` |
| Stop and keep the container | `docker compose stop` |
| Start the stopped container | `docker compose start` |
| Apply changes to `.env` | `docker compose up -d --force-recreate` |
| Rebuild after source changes (clone only) | `docker compose up -d --build` |
| Stop and remove the container and Compose network | `docker compose down` |

### Check the connection

With a token configured, follow the [authenticated connection check](docs/network-deployment.md#check-the-connection). The examples below use the default local configuration.

For **Streamable HTTP**, send an initialization request in a second terminal. Use port `8765` for Docker.

```bash
curl -i http://127.0.0.1:8000/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"check","version":"1"}}}'
```

Expect HTTP `200` with `serverInfo` in the response. This handshake opens an isolated session. Your MCP client will establish its own.

For **SSE**, run the command for your setup.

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

## Documentation

| I want to… | Start here |
| --- | --- |
| Ask my assistant about a brew | [Worked examples](docs/examples.md) and [five guided prompts](docs/tools.md#brewing-assistant-prompts) |
| Look up an argument, permission or JSON example | [All 52 tools](docs/tools.md) |
| Check a calculation or understand a warning | [Ingredient matching, recipe math, fermentation and history](docs/brewing-analysis.md) |
| Understand what leaves my machine | [Architecture, API access, caching and write safeguards](docs/architecture.md) |
| Check API usage, timing or memory | [Performance and reproducible benchmarks](docs/performance.md) |
| Compare with the Brewfather fork | [Full list of additions and changes](CHANGELOG.md#what-this-edition-adds) |
| Report a bug or contribute code | [Contributing and running the tests](CONTRIBUTING.md) |

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Missing credentials at startup | Check both values in the repository's `.env`. Restart the local process or recreate the container. |
| Brewfather returns 401 or 403 | Verify the API User ID, key and permissions. Locally, exported shell variables take precedence over `.env`. |
| Connection refused or 404 | Match Streamable HTTP with `/mcp` and SSE with `/sse`. Check the port and image version. For Docker, inspect `docker compose ps` and the logs. |
| Tool missing after an update | Rebuild Compose with `docker compose up -d --build` or restart the local runner. Reconnect the client and check its permission mode. |
| Request budget exhausted | Check the number of recipe IDs, categories, pages and retries. See [request settings](#optional-cache-and-request-settings) before raising the limit. |
| Historical gravity appears stale | Supply the historical `end_time` with its timezone and check the sensor interval against `max_gap_hours`. |
| Port already in use | Change the local `--port` or the host port in Compose, e.g. `127.0.0.1:8766:8765`. Run `docker compose up -d` after editing Compose and update your client URL. |
| Installation builds `cryptography` from source | Some platforms, including Intel Macs, may need a Rust toolchain, a C compiler and OpenSSL development files. Docker Compose is also supported. |
| An editable install cannot import `brewfather_mcp` | Python can skip hidden `.pth` files on macOS. Use the source commands above, or `uv run --locked --no-editable brewfather-mcp` from the repository root for stdio. |
| HTTP rejects the Host or Origin | Use the default loopback URL or check the [allowed hosts and origins](docs/network-deployment.md#client-configuration). |
| Desktop client cannot start the process | Check both absolute paths and confirm the directory ends in `/src`. |

## Disclaimer

You are responsible for the permissions you grant, the actions you authorize and the backups you keep. Software bugs, API failures and mistakes by AI assistants can cause incorrect calculations, unintended inventory adjustments, or permanent changes to recipes and batches.

Except where applicable law requires otherwise or a written agreement provides otherwise, this software is provided **as is, without warranties of any kind**. Banana Brewery, the maintainers and contributors accept no liability for damages arising from using or being unable to use this software, including malfunctions, downtime, and loss, corruption or deletion of data. See sections 7 and 8 of the [Apache License 2.0](LICENSE).

## License

This edition and its modifications are distributed under the [Apache License 2.0](LICENSE).

Banana Brewery modified [brewfather/brewfather-mcp](https://github.com/brewfather/brewfather-mcp), a fork of [mindsocket/brewfather-mcp](https://github.com/mindsocket/brewfather-mcp), which in turn forked [renanvieira/brewfather-mcp](https://github.com/renanvieira/brewfather-mcp). We thank all upstream contributors. This is an independently maintained community edition. No upstream endorsement is implied.

See [NOTICE](NOTICE) for attribution and the [changelog](CHANGELOG.md#what-this-edition-adds) for the changes in this fork.
