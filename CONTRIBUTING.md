# Contributing to Brewfather MCP

[Project home](README.md) · [Documentation](docs/README.md) · [Checks](#verification) · [Release process](#publishing-a-stable-version)

Bug reports, fixes, documentation and tests are welcome. Describe how to reproduce the problem, what you expected and what actually happened. Include the operating system, Python version, MCP client, transport and permission mode. Use synthetic data for examples. Remove keys, account identifiers, private notes and raw response captures.

## Local setup

Install [uv](https://docs.astral.sh/uv/) and clone your fork. Run the following commands in the repository root. CI uses uv 0.14.0 and Python 3.13. The lockfile pins the dependencies.

```bash
uv sync --locked
uv run --locked brewfather-mcp --help
uv run --locked pytest -q
```

Automated tests use dummy credentials and disable `.env` loading. You only need [Brewfather credentials](README.md#configure-brewfather) to work with a real account. Use a dedicated read-only key for manual checks.

## Where to make changes

| Change | Files and checks |
| --- | --- |
| Tool or prompt | [Server](src/brewfather_mcp/server.py), [prompts](src/brewfather_mcp/prompts.py), [tool reference](docs/tools.md) and [examples](docs/examples.md) |
| API fields and validation | [Client](src/brewfather_mcp/api.py), [models](src/brewfather_mcp/types/), [queries](src/brewfather_mcp/queries.py) and [write schemas](src/brewfather_mcp/writes.py) |
| Calculations | [Brewing analysis](docs/brewing-analysis.md), [planning tests](tests/test_inventory_tools.py), [analysis tests](tests/test_analysis.py) and [history tests](tests/test_history.py) |
| Permissions, network or caching | [Architecture](docs/architecture.md), [transport tests](tests/test_transport.py), [cache tests](tests/test_cache.py) and [deletion tests](tests/test_deletions.py) |

Add a regression test for each fix. Exercise valid and rejected inputs, missing values and permission failures. For writes, verify the exact HTTP payload and check that invalid calls send no requests. Use mocked HTTP. On MCP SDK upgrades, check the tool manager integration and argument handling before and after SDK conversion.

## Documentation

- Write in English and start with the task the reader wants to complete. Link new guides from the [field guide](docs/README.md). Preserve existing heading links when moving content.
- Use fictional brewing records, hostnames and IDs. Label illustrative assistant replies and distinguish them from actual tool results. Never include captured credentials or private records.
- In the [catalog](docs/tools.md), keep one table row per tool or prompt with its name and JSON arguments in the first two columns, each in backticks. The test suite checks those examples against the server.
- Use Mermaid for flows. Keep a text explanation and give each chart descriptive alt text. Edit [the chart source](scripts/render_docs.py), run `uv run --locked python scripts/render_docs.py` and commit the updated SVGs together.
- Use Banana Brewery navy (`#1B202D`), gold (`#C1B75E`) and red (`#B5303B`) for illustrations. Reserve red for accents and actions. The [banner](docs/assets/branding/brewfather.svg) keeps the peel and lowercase Banana Brewery lettering together in their original proportions. The project title and subtitle use outlined Poppins. Charts use Poppins with system fallbacks.
- Preview Markdown in light and dark themes. Check narrow screens, expand the examples and follow the links before submitting changes.

## Checking for secrets

Install [Gitleaks](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1) and run these checks from the repository root. The first checks staged changes before committing. The second matches CI and includes earlier commits, even if a later commit removed the secret.

```bash
gitleaks git --pre-commit --staged --config .gitleaks.toml --redact=100 --ignore-gitleaks-allow .
gitleaks git --config .gitleaks.toml --redact=100 --ignore-gitleaks-allow --log-opts="--full-history -m HEAD" .
```

The [configuration](.gitleaks.toml) extends the default rules with checks for Brewfather API keys and user IDs. CI scans the history of the checked-out revision on pushes to `main`, pull requests targeting `main`, weekly runs and manual runs. Findings fail the Gitleaks job. The job runs after a push, so a direct push can expose a secret before CI reports it. If that happens, revoke or rotate the credential immediately and contact the maintainers privately. Keep sensitive values out of issues, logs and pull requests.

## Verification

Run the following checks from the repository root. Tests set dummy credentials, disable loading `.env` and use synthetic Brewfather responses. The suite exercises the SDK’s automatic negotiation and legacy initialization over Streamable HTTP, over stdio and in memory. It checks all three permission modes, wire field names, structured results and deletion confirmation isolation. See [SDK and session lifetime](docs/architecture.md#sdk-and-session-lifetime) before changing transports.

```bash
uv sync --locked
uv run --locked ruff check
PYTHONPATH=src uv run --locked python scripts/benchmark.py
uv run --locked pytest -q -W error --cov=src --cov-branch --cov-report=term-missing --cov-fail-under=100
uv build --wheel
uv audit --locked
```

CI requires 100% statement and branch coverage under `src/`. Tests check the tool counts in each permission mode against the README and validate the JSON examples in the tool reference. Add tests for both valid inputs and rejected values when changing a schema. Coverage alone cannot verify every combination of inputs.

The audit needs internet access to check published advisories. CI also checks Compose and tests Streamable HTTP and SSE on one isolated Docker server. To repeat the Docker check locally without publishing ports, run the following commands.

```bash
docker build -t brewfather-mcp:ci .
docker run --rm --network none -i brewfather-mcp:ci python - < scripts/smoke_sse.py
```

The [CI workflow](.github/workflows/python-app.yml) also runs `bash -n scripts/analyze_ingredient_attributes.sh` and `docker compose config --quiet`. Compose needs a local `.env` file. Use `cp -n .env.example .env` to create one without replacing an existing configuration. The [performance guide](docs/performance.md) explains the benchmark output.

On macOS, if Python skips a hidden `.pth` file, run `uv sync --locked --no-editable` and use `uv run --locked --no-editable brewfather-mcp --help` to verify the installed command. Repeat the sync after editing the source. The [uv cache keys](https://docs.astral.sh/uv/concepts/cache/#dynamic-metadata) include the Python package, project metadata and files embedded in the wheel.

## Local response capture

To capture API responses locally, append `--debug` to the [stdio command](README.md#stdio-with-a-desktop-client) or start the local HTTP server with debug enabled.

```bash
BREWFATHER_MCP_DEBUG=1 uv run --locked python src/http_runner.py --host 127.0.0.1 --port 8000
```

Each captured GET response gets its own file under `debug/`, including separate pages. These files can contain private data. For an inventory of field names, run `bash scripts/analyze_ingredient_attributes.sh` with `jq` installed. Git ignores this directory. Stop the process and start it normally to disable capture.

## Pull requests and releases

- Keep changes focused. Explain the behavior change and list the checks you ran. Update the [changelog](CHANGELOG.md) for user-visible changes.
- If the tool catalog changes, update the reference examples, [mode counts](README.md#mcp-permissions) and [HTTP smoke test](scripts/smoke_sse.py). Keep examples safe to validate without calling Brewfather.
- Before a release, check the version in `pyproject.toml`, the lockfile and the changelog. Verify hosted CI on the intended revision and review open issues, pull requests and dependency alerts.
- For manual validation, compare a saved recipe and stock quantities with the app, check optional prices and dates, and inspect a known sensor stream. Reconnect clients after deployment and [check the connection](README.md#check-the-connection). Keep production smoke tests read-only.

### Publishing a stable version

The [Release workflow](.github/workflows/release.yml) runs for stable version tags, published releases and manual runs. Publish from a tested commit on `main`. Move the unreleased notes into the versioned changelog, remove preview-only branch instructions and check that `pyproject.toml`, `uv.lock` and the changelog agree. After the commit is pushed and CI passes, create and push its annotated tag. Replace the example version with the one being released.

```bash
git tag -a v1.2.3 -m "Brewfather MCP v1.2.3"
git push origin refs/tags/v1.2.3
```

The workflow checks the tagged sources, builds the Python wheel and source distribution, and runs an isolated Streamable HTTP and SSE smoke test on native AMD64 and ARM64 runners. It publishes the tested digests to GHCR using the job's temporary GitHub token. The full image version is pinned. Rolling tags follow the highest stable Git version in each minor series, major series and overall. Pre-release tags are unsupported.

GitHub releases include both Python packages, `SHA256SUMS`, a standalone `docker-compose.yaml` and `env.example` (the tagged `.env.example`). The standalone Compose file uses GHCR. The repository copy continues to build locally. For the first publication, verify the package's [visibility](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility) and test an anonymous pull.

To complete a partial release, run **Actions → Release → Run workflow** on `main` with the existing tag. The workflow preserves uploaded files and checks published Python checksums. When the original checksum file covers only the Python packages, `SHA256SUMS.docker` covers the two additional files. Verify downloaded files in their original names with `sha256sum -c SHA256SUMS` and, if present, `sha256sum -c SHA256SUMS.docker` before copying `env.example` to `.env`.
