"""Measure request counts and elapsed time with synthetic inventory pages."""

import asyncio
import json
import os
from statistics import median
from time import perf_counter

import httpx
import respx

from brewfather_mcp.api import BASE_URL, BrewfatherClient
from brewfather_mcp.ingredients import IngredientIndex
from brewfather_mcp.inventory import (
    get_fermentables_summary,
    get_hops_summary,
    get_miscs_summary,
    get_yeast_summary,
)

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
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
