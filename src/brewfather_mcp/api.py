import asyncio
import logging
import os
import re
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode

import httpx
from pydantic import RootModel, TypeAdapter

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
from .types.brewtracker import BatchReadingsList, BrewTrackerStatus, LastReading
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


def detail_url(endpoint: str, id: str) -> str:
    if not isinstance(id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", id):
        raise ValueError("Invalid resource ID")
    return f"{BASE_URL}/{endpoint}/{id}"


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
        # Serialize recipe read/modify/write sequences across local MCP sessions.
        self._recipe_edits = asyncio.Lock()

    async def _make_request(self, url: str) -> str:
        response = await self.transport.request("GET", url)
        if os.getenv("BREWFATHER_MCP_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}:
            try:
                await asyncio.to_thread(_capture, url, response.content)
            except OSError:
                logging.getLogger(__name__).warning("Could not save debug response")
        return response.text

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
        raise ValueError("Unexpected creation response. Check Brewfather before retrying to avoid duplicates.")

    async def _make_patch_request(self, url: str, data: dict) -> None:
        response = await self.transport.request("PATCH", url, json=data)
        message = response.text.strip()
        if message in ("Nothing to update", '"Nothing to update"'):
            raise ValueError("Brewfather did not apply any changes")
        if response.status_code != 200 or message not in ("Updated", '"Updated"'):
            raise RuntimeError("Unexpected update response. Check Brewfather before retrying.")

    async def get_selected_detail(self, endpoint: str, item_id: str, include: Fields) -> dict:
        """A projection may omit fields required by the full detail models."""
        url = detail_url(endpoint, id=item_id)
        query = urlencode({"include": field_names(include)})
        return _record.validate_json(await self._make_request(f"{url}?{query}"))

    async def get_list_records(self, endpoint: str, params: ListQueryParams) -> list[dict]:
        """Keep all returned fields, including nested data unknown to the summary models."""
        items = []
        cursor = params.start_after
        seen = {cursor}
        while len(items) < params.limit:
            size = API_PAGE_SIZE if params.inventory_zero else min(API_PAGE_SIZE, params.limit - len(items))
            page = replace(params, limit=size, start_after=cursor)
            url = f"{BASE_URL}/{endpoint}?{page.as_query_param_str()}"
            rows = _rows.validate_json(await self._make_request(url))
            for row in rows:
                row_id = row.get("_id")
                if not isinstance(row_id, str) or not row_id or row_id in seen:
                    raise ValueError(f"Missing or repeated pagination ID for {endpoint}")
                seen.add(row_id)
                stock = row.get("inventory")
                if params.inventory_zero and (isinstance(stock, bool) or stock != 0):
                    continue
                items.append(row)
                if len(items) == params.limit:
                    return items
            if len(rows) < size:
                break
            # Advance by the last API row, even when the local filter matched nothing.
            cursor = rows[-1]["_id"]
        return items

    async def _get_list[T: RootModel](
        self, endpoint: str, model: type[T], query_params: ListQueryParams | None
    ) -> T:
        rows = await self.get_list_records(endpoint, query_params or ListQueryParams())
        return model.model_validate(rows)

    async def create_inventory_item(self, category: InventoryCategory, item: dict) -> str:
        payload = inventory_payload(item, create=True)
        return await self._create(f"inventory/{InventoryCategory(category)}", payload)

    async def update_inventory_item(self, category: InventoryCategory, item_id: str, changes: dict) -> None:
        payload = inventory_payload(changes, create=False)
        url = detail_url(f"inventory/{InventoryCategory(category)}", id=item_id)
        await self._make_patch_request(url, payload)

    # Inventory endpoints
    async def get_fermentables_list(
        self, query_params: ListQueryParams | None = None
    ) -> FermentableList:
        return await self._get_list(f"inventory/{InventoryCategory.FERMENTABLES}", FermentableList, query_params)

    async def get_fermentable_detail(self, id: str) -> FermentableDetail:
        url = detail_url(
            f"inventory/{InventoryCategory.FERMENTABLES}", id=id
        )
        json_response = await self._make_request(url)
        return FermentableDetail.model_validate_json(json_response)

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
        url = detail_url("batches", id=id)
        json_response = await self._make_request(url)
        return BatchDetail.model_validate_json(json_response)

    async def update_batch_detail(self, id: str, data: dict) -> None:
        payload = batch_patch.validate_python(data)
        if not payload:
            raise ValueError("No update parameters provided")
        url = detail_url("batches", id=id)
        await self._make_patch_request(url, payload)

    # Recipe endpoints
    async def get_recipes_list(
        self, query_params: ListQueryParams | None = None
    ) -> RecipeList:
        return await self._get_list("recipes", RecipeList, query_params)

    async def get_recipe_detail(self, id: str) -> RecipeDetail:
        url = detail_url("recipes", id=id)
        json_response = await self._make_request(url)
        return RecipeDetail.model_validate_json(json_response)

    async def _recipe_snapshot(self, recipe_id: str) -> dict:
        # Keep the original ingredient objects. The display model drops unknown fields.
        url = detail_url("recipes", id=recipe_id)
        record = _record.validate_json(await self._make_request(url))
        if record.get("_id") != recipe_id:
            raise ValueError("Recipe response did not match the requested ID")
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
        async with self._recipe_edits:
            if additions:
                original = await self._recipe_snapshot(recipe_id)
                for key, items in additions.items():
                    existing = original.get(key)
                    if existing is None:
                        existing = []
                    if not isinstance(existing, list):
                        raise ValueError(f"Cannot safely append to {key}")
                    patch[key] = existing + items
            await self._make_patch_request(url, patch)

    # Other inventory categories
    async def get_hops_list(
        self, query_params: ListQueryParams | None = None
    ) -> HopList:
        return await self._get_list(f"inventory/{InventoryCategory.HOPS}", HopList, query_params)
    
    async def get_hop_detail(self, id: str) -> HopDetail:
        url = detail_url(
            f"inventory/{InventoryCategory.HOPS}", id=id
        )
        json_response = await self._make_request(url)
        return HopDetail.model_validate_json(json_response)
    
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
        url = detail_url(
            f"inventory/{InventoryCategory.YEASTS}", id=id
        )
        json_response = await self._make_request(url)
        return YeastDetail.model_validate_json(json_response)
    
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
        url = detail_url(
            f"inventory/{InventoryCategory.MISCS}", id=id
        )
        json_response = await self._make_request(url)
        return MiscDetail.model_validate_json(json_response)
    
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
