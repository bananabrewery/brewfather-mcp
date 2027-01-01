![Brewfather MCP · Banana Brewery edition — Your AI-powered brewing assistant](docs/assets/branding/brewfather.svg)

[![Latest release](https://img.shields.io/github/v/release/bananabrewery/brewfather-mcp?color=C1B75E&labelColor=1B202D)](https://github.com/bananabrewery/brewfather-mcp/releases/latest)
[![CI](https://github.com/bananabrewery/brewfather-mcp/actions/workflows/python-app.yml/badge.svg?branch=main)](https://github.com/bananabrewery/brewfather-mcp/actions/workflows/python-app.yml)
[![Python 3.13 or newer](https://img.shields.io/badge/Python-3.13%2B-C1B75E?labelColor=1B202D)](pyproject.toml)
[![Docker AMD64 and ARM64](https://img.shields.io/badge/Docker-AMD64%20%7C%20ARM64-C1B75E?labelColor=1B202D)](docs/deployment.md)
[![Coverage requirement 100 percent](https://img.shields.io/badge/coverage%20gate-100%25-C1B75E?labelColor=1B202D)](CONTRIBUTING.md#verification)
[![License Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-C1B75E?labelColor=1B202D)](LICENSE)
[![Vibe coded with AI](https://img.shields.io/badge/Vibe%20coded-with%20AI-C1B75E?labelColor=1B202D)](#how-we-built-this-edition)

# Brewfather MCP · Banana Brewery edition

Plan a brew, check stock and track fermentation in the same conversation. This Model Context Protocol (MCP) server uses your Brewfather recipes, inventory and measurements to do the calculations.

**[🚀 Quick start](#quick-start) · [📚 Documentation](docs/README.md) · [💬 Examples](docs/examples.md) · [🛠 All tools](docs/tools.md) · [📦 Releases](https://github.com/bananabrewery/brewfather-mcp/releases)**

| 🛠 Tools | 💬 Guided prompts | 🔌 Transports | 🔒 Permission modes |
| :---: | :---: | :---: | :---: |
| [52](docs/tools.md) | [5](docs/prompts.md) | [3](docs/clients.md) | [3](#mcp-permissions) |

## One shopping trip, two brews

> **You** · I want to brew my IPA and pale ale this weekend. What do I need to buy?

**🛒 Assistant** · Buy **25 g of Citra**. Your IPA uses 65 g and your pale ale uses 40 g. You have 80 g in the freezer. Either recipe fits on its own, but both draw from the same bag.

*Illustrative response with sample data. [See how the list changes if you brew the IPA twice →](docs/examples.md#buy-for-three-brews-in-one-trip)*

## Quick start

Choose where to run the server. You need a Brewfather account with API access and an MCP client.

| 🖥 Local Python | 🐳 Docker Compose | 🌐 NAS or server |
| --- | --- | --- |
| Have your client start the server, or run it in a terminal. | Keep the service running in the background. | Connect from another device using authenticated HTTP. |
| stdio or port `8000` | Local port `8765` | HTTPS proxy or private network |
| **[Set up with uv →](docs/quick-start.md)** | **[Start Docker →](docs/deployment.md)** | **[Configure access →](docs/network-deployment.md)** |

> [!WARNING]
> The default is `readwrite`. Set `BREWFATHER_MCP_MODE=readonly` for your first session. Back up your data before enabling changes and review every proposed write. [Read the safeguards](docs/security.md).

### Configure Brewfather

[Get your User ID and API key](docs/quick-start.md#configure-brewfather) and keep them in a private `.env`. Upgrading to 1.3.0? Replace the old Compose file and configure a separate token for network access. [Upgrade and rollback instructions](CHANGELOG.md#upgrade-to-130)

### Docker Compose

[Download the matching release files](docs/deployment.md#use-the-published-image), configure `.env` and run `docker compose up -d`. Then connect to `http://127.0.0.1:8765/mcp`. [Build from source](docs/deployment.md#build-from-source) if you are working on the server.

### Local HTTP with uv

[Start the Python runner](docs/quick-start.md#local-http-with-uv) and connect to `http://127.0.0.1:8000/mcp`. For SSE, replace `/mcp` with `/sse` on the same port.

### Stdio with a desktop client

[Configure the launch command](docs/clients.md#stdio-with-a-desktop-client) to let your MCP client manage the process without opening a network port.

### Check the connection

Ask **“Use `list_inventory_categories` to show my ingredient categories.”** This checks MCP locally. Then ask for one hop with `list_hops` to test Brewfather access. [Run the connection checks](docs/clients.md#check-the-connection).

## What can I ask?

| Ask your assistant | What you get |
| --- | --- |
| “Which recipes can I brew before my hops pass their best-before dates?” | [Recipes grouped by availability](docs/tools.md#planning-and-inventory-reports), dated lots and any stock that needs checking. |
| “Scale my IPA to 15 L. Will I need a whole pack of yeast?” | [A preview of the new quantities](docs/tools.md#recipe-analysis) with fractional packs flagged for review. |
| “What does my house lager cost per liter at current inventory prices?” | [Ingredient costs](docs/tools.md#recipe-analysis) by addition and category. If prices are missing, you see the known subtotal and the gaps. |
| “Has gravity stayed within 0.001 SG for 48 hours?” | [A separate answer for each sensor](docs/tools.md#fermentation-analysis), including gaps, stale readings and conflicting samples. |
| “Do I keep missing my efficiency target?” | [Monthly or yearly results](docs/tools.md#brewing-history) with sample counts, signed differences and absolute deviations. |

## MCP permissions

`BREWFATHER_MCP_MODE` limits which tools are registered and which HTTP methods the server may send. It applies to all three transports. The [Brewfather API key scopes](https://docs.brewfather.app/api#scopes) still apply.

| Mode | Available tools | Behavior |
| --- | ---: | --- |
| `readonly` | 31 | 🟢 Read tools only. Use this for analysis. |
| `readwrite` (default) | 46 | 🟠 Read data, create and edit recipes and ingredients, and update batches and stock. Deletion is blocked. |
| `full` | 52 | 🔴 Adds six [two-step deletion tools](docs/tools.md#deleting-a-record). |

[Compare permissions and API scopes](docs/security.md) · [Preview a deletion safely](docs/tools.md#deleting-a-record)

### Optional cache and request settings

These settings are optional for all three transports. To override them, add the variables to `.env` and restart the process or recreate the Compose container.

| Variable | Default | Accepted values | Effect |
| --- | ---: | --- | --- |
| `BREWFATHER_MCP_CACHE_TTL_SECONDS` | 30 | 0–3600 | Seconds to reuse identical recipe, batch and inventory reads. Set to 0 for fresh sequential reads. |
| `BREWFATHER_MCP_REQUEST_BUDGET` | 20 | 1–500 | Maximum HTTP attempts per tool invocation, including pages, retries and parallel categories. |

Use whole numbers. Invalid settings prevent startup. Keep at least 8 attempts for the default inventory summary with four full categories, plus headroom for retries. Copying, appending and confirming deletion can each require two requests.

Changes made in the Brewfather app or a different process may take up to the configured interval to appear. If you frequently edit in the app while using the MCP, consider a shorter interval or 0. See [HTTP limits](docs/architecture.md#http-limits) for cache exclusions and quota behavior.

## Why choose this edition?

Banana Brewery independently maintains this [fork of Brewfather’s MCP server](https://github.com/brewfather/brewfather-mcp). It keeps all 22 upstream tool names and adds **30 tools and four prompts**. This edition supports Streamable HTTP, SSE and stdio.

![One inventory summary uses 4 calls instead of 44. For seven larger summaries, caching reduces the count from 56 to 8.](docs/assets/charts/requests.svg)

**44 API calls down to 4** for a 40-item inventory with ten items in each category. For repeated reads, a short cache lifetime saves additional requests. [Explore both benchmarks](docs/performance.md).

CI enforces 100% statement and branch coverage under `src/`. [Run the checks](CONTRIBUTING.md#verification).

<details>
<summary>Compare the two editions</summary>

| Capability | Brewfather fork | Banana Brewery |
| --- | --- | --- |
| MCP catalog | 22 tools, 1 prompt | **31 read-only tools**, 46 in the default mode, 52 in full mode, 5 prompts |
| Inventory | Browse stock, see a summary and set quantities | Check recipes against stock, combine shopping lists, value stock, review dates and apply signed adjustments |
| Recipes | List and inspect recipes | Compare, diagnose, scale, cost, suggest substitutions, create, copy and edit |
| Batches | Track brew day, update measurements and summarize readings | Filter raw readings, assess stability by device, compare batches and track performance over time |
| Permissions | Brewfather API key scopes | API scopes plus a local permission ceiling and two-step deletion in full mode |
| Running the server | Python with uv or uvx | Python with uv or a [Docker Compose setup](#docker-compose) bound to localhost by default, with optional authenticated LAN access |

[Full list of changes and comparison baseline](CHANGELOG.md#what-this-edition-adds)

</details>

## Documentation

[📚 Browse all guides](docs/README.md) · [🧪 Brewing calculations](docs/brewing-analysis.md) · [🏗 Architecture](docs/architecture.md) · [🔒 Security](docs/security.md) · [Contribute](CONTRIBUTING.md)

## Troubleshooting

[Diagnose connection and data issues](docs/troubleshooting.md) or go directly to [HTTP authentication](docs/network-deployment.md#check-the-connection).

## How we built this edition

At Banana Brewery, we **vibe coded** our additions to Brewfather MCP. We drew on our brewing experience and worked with AI to design tools, write and review code, build tests and document the results.

Take the [three-batch shopping list](docs/examples.md#buy-for-three-brews-in-one-trip). When two IPAs and a pale ale share one bag of Citra, an [automated test](tests/test_analysis.py) checks that the shopping list counts that bag only once. [See how we verify changes](CONTRIBUTING.md#verification).

## Disclaimer

You are responsible for the permissions you grant, the actions you authorize and the backups you keep. Software bugs, API failures and mistakes by AI assistants can cause incorrect calculations, unintended inventory adjustments, or permanent changes to recipes and batches.

Except where applicable law requires otherwise or a written agreement provides otherwise, this software is provided **as is, without warranties of any kind**. Banana Brewery, the maintainers and contributors accept no liability for damages arising from using or being unable to use this software, including malfunctions, downtime, and loss, corruption or deletion of data. See sections 7 and 8 of the [Apache License 2.0](LICENSE).

## License

This edition and its modifications are distributed under the [Apache License 2.0](LICENSE).

Banana Brewery modified [brewfather/brewfather-mcp](https://github.com/brewfather/brewfather-mcp), a fork of [mindsocket/brewfather-mcp](https://github.com/mindsocket/brewfather-mcp), which in turn forked [renanvieira/brewfather-mcp](https://github.com/renanvieira/brewfather-mcp). We thank all upstream contributors. This is an independently maintained community edition. No upstream endorsement is implied.

See [NOTICE](NOTICE) for attribution and the [changelog](CHANGELOG.md#what-this-edition-adds) for the changes in this fork.

---

**🍌 Crafted by Banana Brewery.**<br>
Vibe coded with AI. Fueled by craft beer.
