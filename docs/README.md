# Brewfather MCP field guide

[← Project home](../README.md) · [What's new](../CHANGELOG.md) · [Get help](troubleshooting.md)

**What would you like to do today?** Try a [weekend shopping list](examples.md#buy-for-three-brews-in-one-trip) with sample recipes, or follow a path below to connect your account.

## Connect your brewery

| Run it here | Set it up | Connect it |
| --- | --- | --- |
| 🖥 On my computer | [Quick start with Python](quick-start.md) | [Local HTTP or stdio](clients.md) |
| 🐳 In a container | [Docker Compose](deployment.md) | [Check port 8765](clients.md#check-the-connection) |
| 🌐 On a NAS or server | [Network deployment](network-deployment.md) | [Bearer authentication](network-deployment.md#client-configuration) |

Start with [read access](security.md). If a connection fails, [identify which step failed](troubleshooting.md).

## Brew with your assistant

| Question | Worked example | Reference |
| --- | --- | --- |
| 🌾 What can I brew with what I have? | [Choose a recipe](examples.md#choose-a-recipe-for-this-weekend) | [Inventory](tools.md#inventory) |
| 🛒 How much should I buy? | [Three batches, one shopping trip](examples.md#buy-for-three-brews-in-one-trip) | [Shared stock](brewing-analysis.md#shared-stock-and-shortages) |
| 🍺 Can I scale a recipe or swap hops? | [A smaller IPA](examples.md#price-a-smaller-batch-and-consider-a-replacement) | [Recipe analysis](tools.md#recipe-analysis) |
| 🧪 Is the gravity stable? | [Check the gaps](examples.md#check-a-fermentation-with-missing-readings) | [Sensor rules](brewing-analysis.md#fermentation-analysis) |
| 📊 Why do I keep missing my target? | [Compare two batches](examples.md#investigate-a-recurring-efficiency-miss) | [History](tools.md#brewing-history) |

**[💬 Five guided prompts](prompts.md) · [🛠 All 52 tools](tools.md) · [🧮 Calculations and units](brewing-analysis.md)**

## Understand and maintain the server

| Guide | What it explains |
| --- | --- |
| 🔒 [Security and permissions](security.md) | API scopes, access modes and two-step deletion |
| 🏗 [Architecture](architecture.md) | Request flow, session isolation and cache invalidation |
| ⚡ [Performance](performance.md) | Request counts, timings, memory and reproducible benchmarks |
| 🛠 [Contributing](../CONTRIBUTING.md) | Local setup, testing, documentation and publishing |
| 📦 [Release history](../CHANGELOG.md) | Upgrades, rollback and upstream comparison |

### Reading the examples

🟢 **Read** inspects data. 🟠 **Write** changes a record. 🔴 **Delete** permanently removes a record after confirmation. 🔒 **Authentication** controls who connects. A ⚠️ **Review** flag means a person needs to check the evidence.

All sample names, IDs, prices and measurements are illustrative. The assistant's wording varies by client. Expand a tool to see its input and result.
