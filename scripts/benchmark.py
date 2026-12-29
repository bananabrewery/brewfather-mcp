"""Benchmark inventory requests, matching, sensors and history with synthetic data."""

import asyncio
import json
import os
import tracemalloc
from datetime import date
from statistics import median
from time import perf_counter

import httpx
import respx

from brewfather_mcp.api import BASE_URL, BrewfatherClient
from brewfather_mcp.fermentation import analyze
from brewfather_mcp.history import analyze as analyze_history
from brewfather_mcp.ingredients import IngredientIndex, RecipeNeeds, StockItem
from brewfather_mcp.inventory import (
    get_fermentables_summary,
    get_hops_summary,
    get_miscs_summary,
    get_yeast_summary,
)
from brewfather_mcp.planning import evaluate
from brewfather_mcp.stock import InventorySnapshot
from brewfather_mcp.types.analysis import BatchReference
from brewfather_mcp.types.brewtracker import BatchReading
from brewfather_mcp.types.history import HistoricalBatch
from brewfather_mcp.types.inventory import InventoryCategory

REPETITIONS = 7
DELAY = 0.02


async def page(request: httpx.Request) -> httpx.Response:
    await asyncio.sleep(DELAY)
    start = int(request.url.params.get("start_after", "-1")) + 1
    return httpx.Response(
        200,
        json=[
            {"_id": str(i), "name": f"Ingredient {i}", "inventory": 2, "unit": "pkg"}
            for i in range(start, min(start + int(request.url.params["limit"]), 100))
        ],
    )


async def inventory(ttl: int) -> dict:
    os.environ["BREWFATHER_MCP_CACHE_TTL_SECONDS"] = str(ttl)
    client = BrewfatherClient()
    fetches = (
        get_fermentables_summary,
        get_hops_summary,
        get_yeast_summary,
        get_miscs_summary,
    )
    elapsed = []
    calls = []
    async with respx.mock() as router, client.transport.session():
        route = router.get(url__startswith=f"{BASE_URL}/inventory/").mock(
            side_effect=page
        )
        for _ in range(REPETITIONS):
            before = route.call_count
            start = perf_counter()
            with client.transport.tool_call():
                result = await asyncio.gather(
                    *(fetch(client, 100) for fetch in fetches)
                )
            elapsed.append((perf_counter() - start) * 1000)
            calls.append(route.call_count - before)
            assert all(len(group) == 100 for group in result)
    assert calls == ([8] + [0] * (REPETITIONS - 1) if ttl else [8] * REPETITIONS)
    return {
        "requests": calls,
        "first_ms": round(elapsed[0], 2),
        "repeat_median_ms": round(median(elapsed[1:]), 2),
    }


def matching() -> dict:
    rows = [{"_id": str(i), "name": f"Item {i}", "inventory": i} for i in range(1000)]
    index = IngredientIndex({"hops": rows})
    additions = [{"name": row["name"], "amount": 1} for row in rows]
    elapsed = []
    for _ in range(REPETITIONS):
        start = perf_counter()
        results = [index.match("hops", item) for item in additions]
        elapsed.append((perf_counter() - start) * 1000)
        assert all(m.candidate_ids == (str(i),) for i, m in enumerate(results))
    return {"matches": len(rows), "median_ms": round(median(elapsed), 2)}


def measure(operation) -> dict:
    """Track allocations on a separate run so tracing does not distort the median."""
    elapsed = []
    for _ in range(5):
        start = perf_counter()
        operation()
        elapsed.append((perf_counter() - start) * 1000)
    tracemalloc.start()
    try:
        operation()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return {
        "median_ms": round(median(elapsed), 2),
        "peak_mib": round(peak / 1024**2, 2),
    }


def sensors() -> dict:
    rows = [
        BatchReading(
            time=i * 60_000, type="tilt", id="meter", sg=1.012, temp=20, ph=4.2
        )
        for i in range(20_000)
    ]
    batch = BatchReference(_id="b", measuredOg=1.05)

    def run():
        (stream,) = analyze(batch, rows, rows[-1].time, 48, 12, 0.001).streams
        assert stream.stability.stable and stream.gravity.samples == len(rows)
        assert stream.apparent_attenuation_pct == 76

    return {"readings": len(rows), **measure(run)}


def ambiguous_search() -> dict:
    stock = InventorySnapshot(
        {
            InventoryCategory.HOPS: [
                StockItem(_id=str(i), name="Citra", inventory=12) for i in range(100)
            ]
        }
    )
    recipe = RecipeNeeds(_id="r", name="r", hops=[{"name": "Citra", "amount": 30}] * 2)

    def run():
        for _ in range(100):
            check = evaluate(
                stock, [recipe], {"r": 1}, date.today(), include_candidates=False
            )
            assert check.brewable is None and len(check.review) == 2
            assert all(
                issue.reason == "ambiguous" and not issue.candidates
                for issue in check.review
            )

    return {"checks": 100, "lots": 100, **measure(run)}


def history() -> dict:
    batches = [
        HistoricalBatch.model_validate(
            {
                "_id": str(i),
                "status": "Completed",
                "brewDate": 1704067200000 + i * 86400000,
                "measuredEfficiency": 72 if i % 2 else 68,
                "measuredMashEfficiency": 80,
                "measuredOg": 1.05,
                "measuredFg": 1.01,
                "measuredAbv": 5,
                "measuredBatchSize": 20,
                "recipe": {
                    "efficiency": 70,
                    "mashEfficiency": 80,
                    "og": 1.05,
                    "fg": 1.01,
                    "abv": 5,
                    "batchSize": 21,
                },
            }
        )
        for i in range(900)
    ]

    def run():
        report = analyze_history(batches, None, None, None, False, "month")
        assert report.overall.measured_volume_l == 18000
        assert sum(period.batches for period in report.periods) == 900
        efficiency = report.overall.metrics["efficiency_pct"]
        assert efficiency.mean_deviation == 0
        assert efficiency.mean_absolute_deviation_from_target == 2

    return {"batches": len(batches), **measure(run)}


async def main():
    os.environ.update(
        BREWFATHER_API_USER_ID="test",
        BREWFATHER_API_KEY="test",
        BREWFATHER_MCP_MODE="readonly",
        BREWFATHER_MCP_DEBUG="0",
        BREWFATHER_MCP_REQUEST_BUDGET="20",
    )
    print(
        json.dumps(
            {
                "uncached": await inventory(0),
                "cached": await inventory(30),
                "index": matching(),
                "sensors": sensors(),
                "history": history(),
                "ambiguous_search": ambiguous_search(),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
