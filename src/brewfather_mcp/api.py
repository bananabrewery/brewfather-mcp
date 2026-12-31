# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
import asyncio
import logging
import os
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from weakref import WeakValueDictionary

import httpx
from pydantic import RootModel, TypeAdapter

from .errors import InvalidData, OperationFailed
from .ingredients import RecipeNeeds, StockItem
from .queries import (
    API_PAGE_SIZE,
    Fields,
    ListQueryParams,
    batch_patch,
    field_names,
)
from .transport import BrewfatherTransport
from .types import (
    BatchDetail,
    BatchList,
    FermentableDetail,
    FermentableList,
    HopDetail,
    HopList,
    InventoryCategory,
    MiscDetail,
    MiscList,
    RecipeDetail,
    RecipeList,
    YeastDetail,
    YeastList,
)
from .types.analysis import AnalysisRecipe, BatchReference
from .types.brewtracker import BatchReadingsList, BrewTrackerStatus, LastReading
from .types.history import HISTORY_FIELDS, HistoricalBatch
from .writes import (
    inventory_payload,
    recipe_create,
    recipe_update,
    stock_change,
    writable_fields,
)

BASE_URL: str = "https://api.brewfather.app/v2"

_rows = TypeAdapter(list[dict])
_record = TypeAdapter(dict)
_stock_items = TypeAdapter(list[StockItem])
_recipe_needs = TypeAdapter(list[RecipeNeeds])
_history = TypeAdapter(list[HistoricalBatch])
_RECIPE_INGREDIENTS = ",".join(InventoryCategory)


def detail_url(endpoint: str, id: str) -> str:
    if not isinstance(id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", id):
        raise InvalidData("Invalid resource ID")
    return f"{BASE_URL}/{endpoint}/{id}"


def _debug_enabled() -> bool:
    return os.getenv("BREWFATHER_MCP_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}


def _capture(url: str, data: bytes) -> None:
    cwd = Path.cwd()
    # The documented stdio launch runs from src/. Keep captures at the repo root.
    if cwd.name == "src" and cwd == Path(__file__).resolve().parents[1]:
        cwd = cwd.parent
    directory = cwd / "debug"
    directory.mkdir(mode=0o700, exist_ok=True)
    prefix = url.removeprefix(BASE_URL + "/").partition("?")[0].replace("/", "_")
    # Keep separate pages and never overwrite a local file.
    with NamedTemporaryFile(dir=directory, prefix=prefix + "-", suffix=".json", delete=False) as out:
        out.write(data)


class BrewfatherClient:
    """Client for interacting with the Brewfather API."""

    def __init__(self):
        user_id = os.getenv("BREWFATHER_API_USER_ID")
        api_key = os.getenv("BREWFATHER_API_KEY")

        if not (user_id and user_id.strip() and api_key and api_key.strip()):
            raise ValueError(
                "Missing Brewfather credentials in the environment variables: BREWFATHER_API_USER_ID or BREWFATHER_API_KEY"
            )

        self.transport = BrewfatherTransport(httpx.BasicAuth(user_id, api_key))
        self._edits: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    def edit_lock(self, url: str) -> asyncio.Lock:
        """Serialize changes to one record across sessions, releasing unused locks."""
        return self._edits.setdefault(url, asyncio.Lock())

    async def _make_request(self, url: str) -> bytes:
        response = await self.transport.request("GET", url)
        if _debug_enabled():
            try:
                await asyncio.to_thread(_capture, url, response.content)
            except OSError:
                logging.getLogger(__name__).warning("Could not save debug response")
        return response.content

    async def _detail[T](
        self, endpoint: str, item_id: str, parse: Callable[[bytes], T], include: Fields | None = None,
        *, schema: str = "detail",
    ) -> T:
        url = detail_url(endpoint, item_id)
        if include is not None:
            url += "?" + urlencode({"include": field_names(include)})

        def validate(data: bytes) -> T:
            result = parse(data)
            # Field projections can omit the ID. A mismatched response must
            # never be served again under a different record's key.
            returned = result.get("_id", item_id) if isinstance(result, dict) else getattr(result, "id", None)
            if returned != item_id:
                raise InvalidData("Detail response did not match the requested ID")
            return result

        if _debug_enabled():
            return validate(await self._make_request(url))
        # A caller requesting raw fields can use the same URL as a typed
        # analysis. Do not let a loosely validated response poison that read.
        key = f"{schema}:{url}"
        return await self.transport.cache.read(key, lambda: self._make_request(url), validate)

    async def _create(self, endpoint: str, data: dict) -> str:
        response = await self.transport.request("POST", f"{BASE_URL}/{endpoint}", json=data)
        try:
            result = response.json()
        except ValueError:
            result = None
        if response.status_code == 201 and isinstance(result, dict):
            new_id = result.get("id") or result.get("_id")
            if isinstance(new_id, str) and new_id.strip():
                return new_id
        raise InvalidData("Unexpected creation response. Check Brewfather before retrying to avoid duplicates.")

    async def _make_patch_request(self, url: str, data: dict) -> None:
        response = await self.transport.request("PATCH", url, json=data)
        message = response.text.strip()
        if message in ("Nothing to update", '"Nothing to update"'):
            raise InvalidData("Brewfather did not apply any changes")
        if response.status_code != 200 or message not in ("Updated", '"Updated"'):
            raise OperationFailed("Unexpected update response. Check Brewfather before retrying.")

    async def get_selected_detail(self, endpoint: str, item_id: str, include: Fields) -> dict:
        """A projection may omit fields required by the full detail models."""
        return await self._detail(endpoint, item_id, _record.validate_json, include, schema="raw")

    async def get_list_records(self, endpoint: str, params: ListQueryParams) -> list[dict]:
        """Keep all returned fields, including nested data unknown to the summary models."""
        return await self._read_list(endpoint, params, _rows.validate_json, "raw")

    async def get_analysis_recipe(self, recipe_id: str) -> AnalysisRecipe:
        fields = f"{_RECIPE_INGREDIENTS},batchSize,boilTime,efficiency,og,fg,abv,ibu,color,style"
        return await self._detail("recipes", recipe_id, AnalysisRecipe.model_validate_json, fields)

    async def get_batch_reference(self, batch_id: str) -> BatchReference:
        return await self._detail(
            "batches", batch_id, BatchReference.model_validate_json, "measuredOg,estimatedFg,fg,recipe.fg"
        )

    async def get_history_batch(self, batch_id: str) -> HistoricalBatch:
        return await self._detail(
            "batches", batch_id, HistoricalBatch.model_validate_json, HISTORY_FIELDS, schema="history"
        )

    async def get_brewing_history(self, include_archived: bool) -> list[HistoricalBatch]:
        params = ListQueryParams(
            include=HISTORY_FIELDS, limit=API_PAGE_SIZE, status=None if include_archived else "Completed"
        )
        return await self._read_list(
            "batches", params, _history.validate_json, "history", all_pages=True
        )

    async def get_recipe_needs(self, recipe_id: str) -> RecipeNeeds:
        return await self._detail(
            "recipes", recipe_id, RecipeNeeds.model_validate_json, _RECIPE_INGREDIENTS
        )

    async def list_recipe_needs(self, limit: int, start_after: str | None) -> list[RecipeNeeds]:
        params = ListQueryParams(include=_RECIPE_INGREDIENTS, limit=limit, start_after=start_after)
        return await self._read_list("recipes", params, _recipe_needs.validate_json, "needs")

    async def get_inventory_snapshot(
        self, category: InventoryCategory, include: Fields, *, positive_only: bool
    ) -> list[StockItem]:
        """Exhaust inventory pages within the tool budget. Never treat a full page as the end."""
        params = ListQueryParams(limit=API_PAGE_SIZE, inventory_exists=positive_only, include=include)
        return await self._read_list(
            f"inventory/{category}", params, _stock_items.validate_json, "snapshot", all_pages=True
        )

    async def _read_list[T](
        self, endpoint: str, params: ListQueryParams, parse: Callable[[bytes], T], schema: str,
        *, all_pages: bool = False,
    ) -> T:
        # Only store complete, validated results. Avoid mixing pages from
        # different cache lifetimes. inventory_zero is absent from the API URL.
        params = replace(params)
        key = (
            f"{schema}:{endpoint}?{params.as_query_param_str()}"
            f"&local_zero={params.inventory_zero}&all_pages={all_pages}"
        )
        if _debug_enabled():
            return parse(await self._list_bytes(endpoint, params, all_pages))
        return await self.transport.cache.read(key, lambda: self._list_bytes(endpoint, params, all_pages), parse)

    async def _list_bytes(self, endpoint: str, params: ListQueryParams, all_pages: bool) -> bytes:
        items = []
        cursor = params.start_after
        seen = {cursor}
        while True:
            size = API_PAGE_SIZE if params.inventory_zero or all_pages else min(API_PAGE_SIZE, params.limit - len(items))
            page = replace(params, limit=size, start_after=cursor)
            url = f"{BASE_URL}/{endpoint}?{page.as_query_param_str()}"
            data = await self._make_request(url)
            rows = _rows.validate_json(data)
            for row in rows:
                row_id = row.get("_id")
                if not isinstance(row_id, str) or not row_id or row_id in seen:
                    raise InvalidData(f"Missing or repeated pagination ID for {endpoint}")
                seen.add(row_id)
                stock = row.get("inventory")
                if params.inventory_zero and (isinstance(stock, bool) or stock != 0):
                    continue
                items.append(row)
                if not all_pages and len(items) == params.limit:
                    break
            if len(rows) < size or (not all_pages and len(items) == params.limit):
                if cursor == params.start_after and len(rows) == len(items):
                    return data
                break
            # Advance by the last API row, even when the local filter matched nothing.
            cursor = rows[-1]["_id"]
        return _rows.dump_json(items)

    async def _get_list[T: RootModel](
        self, endpoint: str, model: type[T], query_params: ListQueryParams | None
    ) -> T:
        return await self._read_list(
            endpoint, query_params or ListQueryParams(), model.model_validate_json, model.__name__
        )

    async def create_inventory_item(self, category: InventoryCategory, item: dict) -> str:
        payload = inventory_payload(item, create=True)
        return await self._create(f"inventory/{InventoryCategory(category)}", payload)

    async def update_inventory_item(self, category: InventoryCategory, item_id: str, changes: dict) -> None:
        payload = inventory_payload(changes, create=False)
        url = detail_url(f"inventory/{InventoryCategory(category)}", id=item_id)
        async with self.edit_lock(url):
            await self._make_patch_request(url, payload)

    # Inventory endpoints
    async def get_fermentables_list(
        self, query_params: ListQueryParams | None = None
    ) -> FermentableList:
        return await self._get_list(f"inventory/{InventoryCategory.FERMENTABLES}", FermentableList, query_params)

    async def get_fermentable_detail(self, id: str) -> FermentableDetail:
        return await self._detail(f"inventory/{InventoryCategory.FERMENTABLES}", id, FermentableDetail.model_validate_json)

    async def update_fermentable_inventory(
        self, id: str, inventory: float | None = None, *, inventory_adjust: float | None = None
    ) -> None:
        await self.update_inventory_item(
            InventoryCategory.FERMENTABLES, id, stock_change(inventory, inventory_adjust)
        )

    # Batch endpoints
    async def get_batches_list(
        self, query_params: ListQueryParams | None = None
    ) -> BatchList:
        return await self._get_list("batches", BatchList, query_params)

    async def get_batch_detail(self, id: str) -> BatchDetail:
        return await self._detail("batches", id, BatchDetail.model_validate_json)

    async def update_batch_detail(self, id: str, data: dict) -> None:
        payload = batch_patch.validate_python(data)
        if not payload:
            raise InvalidData("No update parameters provided")
        url = detail_url("batches", id=id)
        async with self.edit_lock(url):
            await self._make_patch_request(url, payload)

    # Recipe endpoints
    async def get_recipes_list(
        self, query_params: ListQueryParams | None = None
    ) -> RecipeList:
        return await self._get_list("recipes", RecipeList, query_params)

    async def get_recipe_detail(self, id: str) -> RecipeDetail:
        return await self._detail("recipes", id, RecipeDetail.model_validate_json)

    async def _recipe_snapshot(self, recipe_id: str) -> dict:
        # Keep the original ingredient objects. The display model drops unknown fields.
        url = detail_url("recipes", id=recipe_id)
        record = _record.validate_json(await self._make_request(url))
        if record.get("_id") != recipe_id:
            raise InvalidData("Recipe response did not match the requested ID")
        return record

    async def create_recipe(self, recipe: dict, source_recipe_id: str | None = None) -> str:
        self.transport.require("POST")
        payload = recipe_create(recipe)
        if source_recipe_id is not None:
            source = await self._recipe_snapshot(source_recipe_id)
            payload = writable_fields(source, recipe=True) | payload
        return await self._create("recipes", payload)

    async def update_recipe(
        self, recipe_id: str, changes: dict | None = None, *,
        append_ingredients: dict | None = None, replace_ingredients: bool = False,
    ) -> None:
        self.transport.require("PATCH")
        url = detail_url("recipes", id=recipe_id)
        patch, additions = recipe_update(changes or {}, append_ingredients or {}, replace_ingredients)
        async with self.edit_lock(url):
            if additions:
                original = await self._recipe_snapshot(recipe_id)
                for key, items in additions.items():
                    existing = original.get(key)
                    if existing is None:
                        existing = []
                    if not isinstance(existing, list):
                        raise InvalidData(f"Cannot safely append to {key}")
                    patch[key] = existing + items
            await self._make_patch_request(url, patch)

    # Other inventory categories
    async def get_hops_list(
        self, query_params: ListQueryParams | None = None
    ) -> HopList:
        return await self._get_list(f"inventory/{InventoryCategory.HOPS}", HopList, query_params)
    
    async def get_hop_detail(self, id: str) -> HopDetail:
        return await self._detail(f"inventory/{InventoryCategory.HOPS}", id, HopDetail.model_validate_json)
    
    async def update_hop_inventory(
        self, id: str, inventory: float | None = None, *, inventory_adjust: float | None = None
    ) -> None:
        await self.update_inventory_item(
            InventoryCategory.HOPS, id, stock_change(inventory, inventory_adjust)
        )

    async def get_yeasts_list(
        self, query_params: ListQueryParams | None = None
    ) -> YeastList:
        return await self._get_list(f"inventory/{InventoryCategory.YEASTS}", YeastList, query_params)
    
    async def get_yeast_detail(self, id: str) -> YeastDetail:
        return await self._detail(f"inventory/{InventoryCategory.YEASTS}", id, YeastDetail.model_validate_json)
    
    async def update_yeast_inventory(
        self, id: str, inventory: float | None = None, *, inventory_adjust: float | None = None
    ) -> None:
        await self.update_inventory_item(
            InventoryCategory.YEASTS, id, stock_change(inventory, inventory_adjust)
        )

    async def get_miscs_list(
        self, query_params: ListQueryParams | None = None
    ) -> MiscList:
        return await self._get_list(f"inventory/{InventoryCategory.MISCS}", MiscList, query_params)

    async def get_misc_detail(self, id: str) -> MiscDetail:
        return await self._detail(f"inventory/{InventoryCategory.MISCS}", id, MiscDetail.model_validate_json)
    
    async def update_misc_inventory(
        self, id: str, inventory: float | None = None, *, inventory_adjust: float | None = None
    ) -> None:
        await self.update_inventory_item(
            InventoryCategory.MISCS, id, stock_change(inventory, inventory_adjust)
        )

    # Brewtracker endpoints
    async def get_batch_brewtracker(self, batch_id: str) -> BrewTrackerStatus:
        """Get brewtracker status for a batch"""
        url = detail_url("batches", id=batch_id) + "/brewtracker"
        json_response = await self._make_request(url)
        return BrewTrackerStatus.model_validate_json(json_response)
    
    async def get_batch_readings(self, batch_id: str) -> BatchReadingsList:
        """Get all readings for a batch"""
        url = detail_url("batches", id=batch_id) + "/readings"
        json_response = await self._make_request(url)
        return BatchReadingsList.model_validate_json(json_response)
    
    async def get_batch_last_reading(self, batch_id: str) -> LastReading:
        """Get last reading for a batch"""
        url = detail_url("batches", id=batch_id) + "/readings/last"
        json_response = await self._make_request(url)
        return LastReading.model_validate_json(json_response)
