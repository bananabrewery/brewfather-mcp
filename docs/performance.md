# Performance and API usage

[← Documentation](README.md) · [Request settings](../README.md#optional-cache-and-request-settings) · [Cache behavior](architecture.md#cache-and-concurrency) · [Run the benchmarks](#reproducing-the-measurements)

## Inventory requests

![One 40-item summary dropped from 44 to 4 requests. Seven 400-item summaries used 56 requests without caching and 8 with caching.](assets/charts/requests.svg)

**Two different savings** · Selecting fields cuts requests by 91% for the 40-item example. Reusing the first result cuts requests by 86% across seven 400-item summaries within the cache lifetime. Each percentage uses its own baseline.

For 10 positive balances per category across four categories, the [original summary](https://github.com/brewfather/brewfather-mcp/blob/cc9188a471ba300d29a28917b5885cbad6940a4a/src/brewfather_mcp/inventory.py) uses one list request per category and one detail request per item. That gives 4 + 40 = **44 requests**. This edition includes the required fields in each list request. The [request-count tests](../tests/test_api_v2.py) check these cases with an empty cache and simulated responses.

| Items per category | Total items | Requests for one summary |
| ---: | ---: | ---: |
| 10 | 40 | 4 |
| 100 | 400 | 8 |

`inventory_summary` reads categories in parallel and stops at the per-category limit. Planning and history sometimes need every page. For example, exactly 100 matching rows require three requests for an exhaustive scan, including the final empty page. The default request budget is 20 attempts per tool call. See [HTTP limits](architecture.md#http-limits).

In a separate local experiment with four empty categories and a simulated 50 ms delay per category, the median over seven runs was 204.5 ms sequentially and 53.0 ms concurrently. Production latency depends on the network and API.

## Reproducing the measurements

Run these commands from the repository root with Python 3.13 and uv. The [benchmark script](../scripts/benchmark.py) uses dummy credentials, simulated HTTP and in-memory records.

```bash
uv sync --locked
PYTHONPATH=src uv run --locked python scripts/benchmark.py
```

### Development measurements

![One 20,000-reading stream. Median time fell from 89.89 to 50.48 ms and peak traced allocations from 9.78 to 4.08 MiB.](assets/charts/sensors.svg)

The chart compares the sensor algorithm before and after the original optimization. The [SDK review](#mcp-2x-review) below uses a later baseline.

CI checks request counts, ingredient identities and calculation results. Timings are informational. The script measures the current checkout. The table records the development baselines and subsequent measurements on macOS with Python 3.13.

| Workload | Local observation |
| --- | --- |
| Seven inventory summaries with four categories and two pages each | 56 requests with caching disabled, 8 with a 30-second lifetime |
| 1,000 exact-name matches against a prebuilt 1,000-item index | All matched the intended ID |
| One stream of 20,000 readings with SG, pH and temperature | Median 89.89 ms before, 50.48 ms after. Peak traced allocations fell from 9.78 to 4.08 MiB. |
| 100 checks with two ambiguous additions and 100 same-name lots | Median 77.97 ms before, 31.46 ms after. The search omits candidate details. |
| 900 completed batches with six metrics, grouped by month | Median 22.43 ms before, 18.05 ms after. Peak traced allocations fell from 4.07 to 1.97 MiB. |

For the last three rows, each median covers five runs on prebuilt inputs. Python allocation tracing runs separately. The figures exclude HTTP, MCP transport and input parsing. Runtime varies by machine and dataset.

- Sensor processing sorts once per stream, then scans each metric in time order. The earlier implementation grouped readings into sets for every timestamp.
- Recipe search defers candidate details until a full stock check. The earlier search built the list of candidate lots for every ambiguous match.
- History uses slotted data classes for individual observations and validates the public result at the report boundary.

## MCP 2.x review

These measurements compare the first SDK 2.4.1 migration commit (`ff30276`) with the reviewed implementation on the same Intel Mac with Python 3.13. Each column gives the median of three alternating benchmark runs. The inputs are synthetic. Timings vary with machine load.

| Workload | Initial migration | Reviewed |
| --- | ---: | ---: |
| 20,000 readings, peak traced allocations | 4.08 MiB | 1.57 MiB |
| 20,000 readings, processing time | 46.82 ms | 45.91 ms |
| 100 checks with two ambiguous additions and 100 same-name lots | 29.18 ms | 18.01 ms |
| 1,000 exact-name matches | 13.65 ms | 11.90 ms |

Each sensor stream now sorts its private group in place and releases one metric’s samples before processing the next. Name-only additions can reuse the candidate list without comparing attributes for every lot. An ambiguous match still requires review.

Stock checks, shopping lists, inventory-based pricing and substitutions request a common set of inventory fields. With caching enabled, checking one hop-only recipe and then pricing it requires just one inventory GET when its stock fits on a single short page. The two recipe projections remain separate. [The regression test](../tests/test_inventory_tools.py) counts inventory calls independently of timing.

## Choosing a cache lifetime

Use a short lifetime if you often edit data in Brewfather while planning. Set `BREWFATHER_MCP_CACHE_TTL_SECONDS=0` to disable reuse across successive calls. Identical concurrent reads still share work. Sensor history and pre-write checks always use fresh requests. The server downloads the entire readings history before applying local filters, so use `get_batch_last_reading` if you only need one reading.

---

[Cache behavior →](architecture.md#cache-and-concurrency) · [All guides](README.md)
