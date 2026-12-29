from dataclasses import asdict, dataclass, replace
from pydantic import RootModel
from enum import StrEnum
import os
import httpx
import urllib.parse
from .transport import BrewfatherTransport
from .types import (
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
    BatchDetail,
    BatchList,
)
from .types.brewtracker import BrewTrackerStatus, BatchReadingsList, LastReading

BASE_URL: str = "https://api.brewfather.app/v2"

class OrderByDirection(StrEnum):
    ASCENDING = "asc"
    DESCENDING = "desc"

DEFAULT_LIST_LIMIT = 100
API_PAGE_SIZE = 50


@dataclass
class ListQueryParams:
    include: str | None = None
    inventory_negative: bool | None = None
    complete: bool | None = None
    inventory_exists: bool | None = None
    limit: int = DEFAULT_LIST_LIMIT
    start_after: str | None = None
    order_by: str | None = None
    order_by_direction: OrderByDirection | None = None

    def as_query_param_str(self) -> str:
        return urllib.parse.urlencode({
            key: str(value).lower() if isinstance(value, bool) else value
            for key, value in asdict(self).items()
            if value is not None
        })


class BrewfatherClient:
    """Client for interacting with the Brewfather API."""

    def __init__(self):
        user_id = os.getenv("BREWFATHER_API_USER_ID")
        api_key = os.getenv("BREWFATHER_API_KEY")

        if not user_id or not api_key:
            raise ValueError(
                "Missing Brewfather credentials in the environment variables: BREWFATHER_API_USER_ID or BREWFATHER_API_KEY"
            )

        self.transport = BrewfatherTransport(httpx.BasicAuth(user_id, api_key))

    async def _make_request(self, url: str) -> str:
        response = await self.transport.request("GET", url)
        # Write response to a file for debugging when debug mode is enabled
        if os.getenv("BREWFATHER_MCP_DEBUG"):
            debug_dir = os.path.join(os.path.dirname(__file__), "..", "..", "debug")
            os.makedirs(debug_dir, exist_ok=True)
            debug_filename = url[len(BASE_URL) + 1:].split('?')[0].replace("/", "_").replace(":", "_") + ".json"
            debug_path = os.path.join(debug_dir, debug_filename)
            with open(debug_path, "w") as debug_file:
                debug_file.write(response.text)
        return response.text

    async def _make_patch_request(self, url: str, data: dict) -> None:
        response = await self.transport.request("PATCH", url, json=data)
        if response.text.strip().strip('"') == "Nothing to update":
            raise ValueError("Brewfather did not apply any changes")

    def _build_url(
        self,
        endpoint: str,
        id: str | None = None,
        query_params: ListQueryParams | None = None,
    ) -> str:
        """Build a URL for the Brewfather API.

        Args:
            endpoint: The API endpoint (e.g., 'recipes', 'batches', 'inventory/fermentables')
            id: Optional ID for detail endpoints
            query_params: Optional query parameters
        """
        url = f"{BASE_URL}/{endpoint}"
        if id:
            url = f"{url}/{id}"
        if query_params:
            url += f"?{query_params.as_query_param_str()}"
        return url

    async def _get_list[T: RootModel](
        self, endpoint: str, model: type[T], query_params: ListQueryParams | None
    ) -> T:
        params = query_params or ListQueryParams()
        if params.limit < 1:
            raise ValueError("limit must be positive")

        items = []
        cursor = params.start_after
        seen = {cursor}
        while len(items) < params.limit:
            size = min(API_PAGE_SIZE, params.limit - len(items))
            page = replace(params, limit=size, start_after=cursor)
            url = self._build_url(endpoint, query_params=page)
            rows = model.model_validate_json(await self._make_request(url)).root
            items.extend(rows[:size])
            if len(rows) < size or len(items) == params.limit:
                break
            cursor = rows[-1].id
            if not cursor or cursor in seen:
                raise ValueError(f"Invalid pagination cursor for {endpoint}")
            seen.add(cursor)
        return model.model_validate(items)

    # Inventory endpoints
    async def get_fermentables_list(
        self, query_params: ListQueryParams | None = None
    ) -> FermentableList:
        return await self._get_list(f"inventory/{InventoryCategory.FERMENTABLES}", FermentableList, query_params)

    async def get_fermentable_detail(self, id: str) -> FermentableDetail:
        url = self._build_url(
            f"inventory/{InventoryCategory.FERMENTABLES}", id=id
        )
        json_response = await self._make_request(url)
        return FermentableDetail.model_validate_json(json_response)

    async def update_fermentable_inventory(self, id: str, inventory: float) -> None:
        url = self._build_url(
            f"inventory/{InventoryCategory.FERMENTABLES}", id=id
        )
        await self._make_patch_request(url, {"inventory": inventory})

    # Batch endpoints
    async def get_batches_list(
        self, query_params: ListQueryParams | None = None
    ) -> BatchList:
        return await self._get_list("batches", BatchList, query_params)

    async def get_batch_detail(self, id: str) -> BatchDetail:
        url = self._build_url("batches", id=id)
        json_response = await self._make_request(url)
        return BatchDetail.model_validate_json(json_response)

    async def update_batch_detail(self, id: str, data: dict) -> None:
        url = self._build_url("batches", id=id)
        await self._make_patch_request(url, data)

    # Recipe endpoints
    async def get_recipes_list(
        self, query_params: ListQueryParams | None = None
    ) -> RecipeList:
        return await self._get_list("recipes", RecipeList, query_params)

    async def get_recipe_detail(self, id: str) -> RecipeDetail:
        url = self._build_url("recipes", id=id)
        json_response = await self._make_request(url)
        return RecipeDetail.model_validate_json(json_response)

    # Add similar patterns for other inventory types (hops, yeasts, miscs)...
    async def get_hops_list(
        self, query_params: ListQueryParams | None = None
    ) -> HopList:
        return await self._get_list(f"inventory/{InventoryCategory.HOPS}", HopList, query_params)
    
    async def get_hop_detail(self, id: str) -> HopDetail:
        url = self._build_url(
            f"inventory/{InventoryCategory.HOPS}", id=id
        )
        json_response = await self._make_request(url)
        return HopDetail.model_validate_json(json_response)
    
    async def update_hop_inventory(self, id: str, inventory: float) -> None:
        url = self._build_url(
            f"inventory/{InventoryCategory.HOPS}", id=id
        )
        await self._make_patch_request(url, {"inventory": inventory})

    async def get_yeasts_list(
        self, query_params: ListQueryParams | None = None
    ) -> YeastList:
        return await self._get_list(f"inventory/{InventoryCategory.YEASTS}", YeastList, query_params)
    
    async def get_yeast_detail(self, id: str) -> YeastDetail:
        url = self._build_url(
            f"inventory/{InventoryCategory.YEASTS}", id=id
        )
        json_response = await self._make_request(url)
        return YeastDetail.model_validate_json(json_response)
    
    async def update_yeast_inventory(self, id: str, inventory: float) -> None:
        url = self._build_url(
            f"inventory/{InventoryCategory.YEASTS}", id=id
        )
        await self._make_patch_request(url, {"inventory": inventory})

    async def get_miscs_list(
        self, query_params: ListQueryParams | None = None
    ) -> MiscList:
        return await self._get_list(f"inventory/{InventoryCategory.MISCS}", MiscList, query_params)

    async def get_misc_detail(self, id: str) -> MiscDetail:
        url = self._build_url(
            f"inventory/{InventoryCategory.MISCS}", id=id
        )
        json_response = await self._make_request(url)
        return MiscDetail.model_validate_json(json_response)
    
    async def update_misc_inventory(self, id: str, inventory: float) -> None:
        url = self._build_url(
            f"inventory/{InventoryCategory.MISCS}", id=id
        )
        await self._make_patch_request(url, {"inventory": inventory})

    # Brewtracker endpoints
    async def get_batch_brewtracker(self, batch_id: str) -> BrewTrackerStatus:
        """Get brewtracker status for a batch"""
        url = self._build_url("batches", id=f"{batch_id}/brewtracker")
        json_response = await self._make_request(url)
        return BrewTrackerStatus.model_validate_json(json_response)
    
    async def get_batch_readings(self, batch_id: str) -> BatchReadingsList:
        """Get all readings for a batch"""
        url = self._build_url("batches", id=f"{batch_id}/readings")
        json_response = await self._make_request(url)
        return BatchReadingsList.model_validate_json(json_response)
    
    async def get_batch_last_reading(self, batch_id: str) -> LastReading:
        """Get last reading for a batch"""
        url = self._build_url("batches", id=f"{batch_id}/readings/last")
        json_response = await self._make_request(url)
        return LastReading.model_validate_json(json_response)
