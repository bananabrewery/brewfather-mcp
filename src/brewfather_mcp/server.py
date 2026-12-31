# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
import json
import logging
import tomllib
from bisect import bisect_left
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from importlib import metadata
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from httpx import HTTPStatusError, RequestError
from mcp import MCPError
from mcp.server.mcpserver import Context, MCPServer, Message
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import INVALID_PARAMS, TextContent, ToolAnnotations
from pydantic import Field, StrictBool, StrictInt, ValidationError

from brewfather_mcp import fermentation, history, planning, recipe_analysis, stock
from brewfather_mcp.api import BrewfatherClient
from brewfather_mcp.deletions import DeletionSession, register_delete_tools
from brewfather_mcp.errors import AccessDenied, InvalidData, OperationFailed
from brewfather_mcp.formatter import (
    display,
    duration,
    format_recipe_details,
    measurement_display,
    quantity,
)
from brewfather_mcp.inventory import (
    get_fermentables_summary,
    get_hops_summary,
    get_miscs_summary,
    get_yeast_summary,
)
from brewfather_mcp.prompts import GUIDANCE, register_prompts
from brewfather_mcp.queries import (
    DEFAULT_LIST_LIMIT,
    CalendarDate,
    CarbonationTemp,
    Fields,
    Gravity,
    ListQueryParams,
    MashPh,
    OrderByDirection,
    ResourceId,
    Status,
    Volume,
    batch_patch,
)
from brewfather_mcp.transport import RateLimitError, RequestBudgetError
from brewfather_mcp.types.brewtracker import BatchReading
from brewfather_mcp.types.inventory import InventoryCategory
from brewfather_mcp.units import FERMENTABLE_UNIT, HOP_UNIT
from brewfather_mcp.utils import parallel
from brewfather_mcp.writes import (
    Additions,
    ItemChanges,
    NewItem,
    NewRecipe,
    RecipeChanges,
    Stock,
    stock_change,
)

# HTTP request URLs and SSE session IDs should stay out of routine logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

_ = load_dotenv()

brewfather_client = BrewfatherClient()


@asynccontextmanager
async def lifespan(app):
    async with brewfather_client.transport.session() as pool:
        yield {"pool": pool, "deletions": DeletionSession(brewfather_client)}


INVENTORY_TOOLS = {
    "check_recipe_inventory", "find_brewable_recipes", "generate_shopping_list",
    "inventory_expiration_report", "inventory_valuation",
}


ANALYSIS_TOOLS = {
    "analyze_recipe", "compare_recipes", "scale_recipe", "estimate_recipe_cost",
    "suggest_ingredient_substitutions", "analyze_fermentation",
    "compare_batches", "analyze_brewing_history",
}
STRUCTURED_TOOLS = INVENTORY_TOOLS | ANALYSIS_TOOLS

_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False)


def server_version() -> str:
    """Report the application version, including in the source-only Docker image."""
    try:
        return metadata.version("brewfather-mcp")
    except metadata.PackageNotFoundError:
        project = Path(__file__).resolve().parents[2] / "pyproject.toml"
        return tomllib.loads(project.read_text(encoding="utf-8"))["project"]["version"]


class BrewfatherMCP(MCPServer):
    async def get_prompt(self, name, arguments=None, context=None):
        try:
            return await super().get_prompt(name, arguments, context)
        except ValueError as exc:
            # SDK 2.x wraps Pydantic failures in rendering errors. Without
            # this translation the dispatcher logs rejected argument values.
            cause = exc.__cause__
            while cause is not None:
                if isinstance(cause, ValidationError):
                    raise MCPError(
                        code=INVALID_PARAMS,
                        message="Invalid prompt arguments. Check IDs, batch count and argument names.",
                    ) from None
                cause = cause.__cause__
            raise

    async def call_tool(self, name, arguments, context=None):
        # MCPServer parses strings such as "null" before Pydantic validation and
        # silently drops unknown arguments. Check intent before conversion.
        arguments = arguments or {}
        tool = self._tool_manager.get_tool(name)
        if tool is None:
            raise ToolError(f"Unknown tool: {name}")
        fields = tool.parameters["properties"]
        for key, value in arguments.items():
            if key not in fields:
                raise ToolError(f"Unknown argument for {name}: {key}")
            if key in {"confirm", "replace_ingredients", "include_archived"} and type(value) is not bool:
                raise ToolError(f"{key} must be a JSON boolean")
            if isinstance(value, str) and value.strip() == "null" and fields[key].get("type") != "string":
                raise ToolError(f"Use JSON null instead of the string 'null' for {key}")
        try:
            # ASGI request tasks do not inherit the lifespan task's ContextVars.
            pool = context.request_context.lifespan_context["pool"] if context is not None else None
            with brewfather_client.transport.tool_call(pool):
                return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            # Validation errors can embed entire records, including private notes.
            cause = exc.__cause__
            if isinstance(cause, ValidationError):
                error = cause.errors(include_input=False, include_context=False)[0]
                field = ".".join(map(str, error["loc"])) or "record"
                raise ToolError(f"Invalid data for {name} at {field} ({error['type']})") from None
            if isinstance(cause, (InvalidData, OperationFailed, AccessDenied)):
                raise ToolError(str(cause)) from None
            if isinstance(cause, HTTPStatusError):
                raise ToolError(f"Brewfather returned HTTP {cause.response.status_code}") from None
            if isinstance(cause, RequestError):
                raise ToolError("Request failed. Check Brewfather before retrying a write.") from None
            # Re-raising the SDK's UnexpectedToolError logs the original traceback,
            # which may contain a private URL or a value from a Brewfather record.
            logger.error("Unexpected %s in %s", type(cause).__name__, name)
            raise ToolError(f"Error executing tool {name}") from None


mcp = BrewfatherMCP("BrewfatherMCP", version=server_version(), lifespan=lifespan)


def write_tool(*, method="PATCH", **kwargs):
    """Only register write operations when allowed by the local policy."""
    if brewfather_client.transport.mode.allows(method):
        return mcp.tool(structured_output=False, **kwargs)
    return lambda function: function


@mcp.prompt(
    name="suggest_beer_styles",
    description="Suggest BJCP styles based on the available inventory.",
)
async def styles_based_inventory_prompt() -> list[Message]:
    assistant = Message(
        content=TextContent(
            type="text",
            text="""You are an experienced homebrewer with deep knowledge of the brewing process at homebrewer level, ingredients and styles.
            Give an overview of possible styles based on available ingredients and any extra ingredients needed.
            Stay within style guidelines.
            """ + GUIDANCE,
        ),
        role="assistant",
    )
    role = "user"
    content = TextContent(
        type="text",
        text="""What are the styles I can brew with my Brewfather inventory?
        Prioritize ingredients already in stock.
        Use styles from the latest BJCP.
        """,
    )

    return [assistant, Message(content, role=role)]


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="list_inventory_categories",
    description="Lists the available inventory categories.",
)
async def inventory_categories() -> str:
    content = """
    Fermentables (Grains, Adjuncts, etc..)
    Hops
    Yeasts
    Miscellaneous
    """

    return content

def json_result(data) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _inventory_params(
    limit: int, start_after: str | None, order_by: str | None,
    order_by_direction: OrderByDirection | None, include: Fields | None, complete: bool,
    inventory_exists: bool | None, inventory_negative: bool, inventory_zero: bool,
) -> ListQueryParams:
    if inventory_exists is None:
        inventory_exists = not (inventory_negative or inventory_zero)
    return ListQueryParams(
        limit=limit, start_after=start_after, order_by=order_by,
        order_by_direction=order_by_direction, include=include, complete=complete or None,
        inventory_exists=inventory_exists, inventory_negative=inventory_negative or None,
        inventory_zero=inventory_zero,
    )


LIST_HELP = (
    " Use include (field names) or complete=true for JSON. "
    "Order with order_by and order_by_direction. Continue with start_after (last ID)."
)
STOCK_HELP = (
    " Positive stock by default. Set inventory_exists=false for all, inventory_negative=true "
    "for shortages or inventory_zero=true for zero stock (scans pages locally)."
)
DETAIL_HELP = " Use include to request selected fields as JSON."


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="list_fermentables",
    description="List all the fermentables (malts, adjuncts, grains, etc) inventory." + LIST_HELP + STOCK_HELP,
)
async def read_fermentables(
    limit: StrictInt = DEFAULT_LIST_LIMIT,
    start_after: str | None = None,
    order_by: str | None = None,
    order_by_direction: OrderByDirection | None = None,
    include: Fields | None = None,
    complete: StrictBool = False,
    inventory_exists: StrictBool | None = None,
    inventory_negative: StrictBool = False,
    inventory_zero: StrictBool = False,
) -> str:
    try:
        params = _inventory_params(
            limit, start_after, order_by, order_by_direction, include, complete,
            inventory_exists, inventory_negative, inventory_zero,
        )
        if include is not None or complete:
            return json_result(await brewfather_client.get_list_records("inventory/fermentables", params))
        data = await brewfather_client.get_fermentables_list(params)

        formatted_response: list[str] = []
        for item in data.root:
            formatted = f"""Name: {item.name}
Type: {display(item.type)}
Supplier: {item.supplier}
Quantity: {quantity(item.inventory, FERMENTABLE_UNIT)}
Identifier: {item.id}
"""

            formatted_response.append(formatted)

        return "---\n".join(formatted_response) or "No matching items found."
    except Exception:
        logger.error("Could not retrieve fermentable list")
        raise


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="get_fermentable_detail",
    description="Detailed information of the fermentable item." + DETAIL_HELP,
)
async def read_fermentable_detail(identifier: str, include: Fields | None = None) -> str:

    try:
        if include is not None:
            return json_result(await brewfather_client.get_selected_detail("inventory/fermentables", identifier, include))
        item = await brewfather_client.get_fermentable_detail(identifier)

        formatted_response = f"""Name: {item.name}
Type: {display(item.type)}
Supplier: {item.supplier}
Inventory: {quantity(item.inventory, FERMENTABLE_UNIT)}
Use: {display(item.use)}
Time: {duration(item.time, item.time_unit, item.use, item.time_is_days)}
Origin: {item.origin}
Grain Category: {item.grain_category}
Potential: {item.potential}
Potential Percentage: {item.potential_percentage}
Color: {item.color}
Moisture: {item.moisture}
Protein: {item.protein}
Diastatic Power: {item.diastatic_power}
Friability: {item.friability}
Not Fermentable: {item.not_fermentable}
Max In Batch: {item.max_in_batch}
Coarse Fine Diff: {item.coarse_fine_diff}
Percent Extract Fine-Ground Dry Basis (FGDB): {item.fgdb}
Hidden: {item.hidden}
Notes: {item.notes}
User Notes: {item.user_notes}
Used In: {item.used_in}
Substitutes: {item.substitutes}
Cost Per Amount: {item.cost_per_amount}
Best Before Date: {item.best_before_date}
Manufacturing Date: {item.manufacturing_date}
Free Amino Nitrogen (FAN): {item.fan}
Percent Coarse-Ground Dry Basic (CGDB): {item.cgdb}
Acid: {item.acid}
ID: {item.id}
"""

        return formatted_response

    except Exception:
        logger.error("Could not retrieve fermentable details")
        raise


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="list_hops",
    description="Lists all hops in inventory with their basic properties like alpha acids, quantity, and usage type." + LIST_HELP + STOCK_HELP,
)
async def read_hops(
    limit: StrictInt = DEFAULT_LIST_LIMIT,
    start_after: str | None = None,
    order_by: str | None = None,
    order_by_direction: OrderByDirection | None = None,
    include: Fields | None = None,
    complete: StrictBool = False,
    inventory_exists: StrictBool | None = None,
    inventory_negative: StrictBool = False,
    inventory_zero: StrictBool = False,
) -> str:
    try:
        params = _inventory_params(
            limit, start_after, order_by, order_by_direction, include, complete,
            inventory_exists, inventory_negative, inventory_zero,
        )
        if include is not None or complete:
            return json_result(await brewfather_client.get_list_records("inventory/hops", params))
        data = await brewfather_client.get_hops_list(params)

        formatted_response: list[str] = []
        for item in data.root:
            formatted = f"""Identifier: {item.id}
Alpha Acids (A.A): {display(item.alpha)}
Quantity: {quantity(item.inventory, "grams")}
Name: {item.name}
Type: {display(item.type)}
Use: {item.use}
"""

            formatted_response.append(formatted)

        return "---\n".join(formatted_response) or "No matching items found."
    except Exception:
        logger.error("Could not retrieve hop list")
        raise


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="get_hop_detail",
    description="Detailed information about a specific hop including origin, characteristics, oil composition, and storage details." + DETAIL_HELP,
)
async def read_hops_detail(identifier: str, include: Fields | None = None) -> str:

    try:
        if include is not None:
            return json_result(await brewfather_client.get_selected_detail("inventory/hops", identifier, include))
        item = await brewfather_client.get_hop_detail(identifier)

        formatted = f"""Name: {item.name}
Type: {display(item.type)}
Origin: {item.origin}
Use: {item.use}
Usage: {item.usage}
Alpha Acid (% A.A): {display(item.alpha)}
Beta: {item.beta}
Inventory: {quantity(item.inventory, HOP_UNIT)}
Time: {duration(item.time, item.time_unit, item.use, item.time_is_days)}
IBU: {item.ibu}
Oil: {item.oil}
Myrcene: {item.myrcene}
Caryophyllene: {item.caryophyllene}
Humulene: {item.humulene}
Cohumulone: {item.cohumulone}
Farnesene: {item.farnesene}
HSI: {item.hsi}
Year: {item.year}
Temp: {quantity(item.temp, '°C')}
Amount: {quantity(item.amount, HOP_UNIT)}
Substitutes: {item.substitutes}
Used In: {item.used_in}
Notes: {item.notes}
User Notes: {item.user_notes}
Hidden: {item.hidden}
Best Before Date: {item.best_before_date}
Manufacturing Date: {item.manufacturing_date}
Version: {item.version}
ID: {item.id}
"""
        return formatted

    except Exception:
        logger.error("Could not retrieve hop details")
        raise


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="list_yeasts",
    description="Lists all yeasts in inventory with their basic properties like attenuation, quantity, and type." + LIST_HELP + STOCK_HELP,
)
async def read_yeasts(
    limit: StrictInt = DEFAULT_LIST_LIMIT,
    start_after: str | None = None,
    order_by: str | None = None,
    order_by_direction: OrderByDirection | None = None,
    include: Fields | None = None,
    complete: StrictBool = False,
    inventory_exists: StrictBool | None = None,
    inventory_negative: StrictBool = False,
    inventory_zero: StrictBool = False,
) -> str:
    try:
        params = _inventory_params(
            limit, start_after, order_by, order_by_direction, include, complete,
            inventory_exists, inventory_negative, inventory_zero,
        )
        if include is not None or complete:
            return json_result(await brewfather_client.get_list_records("inventory/yeasts", params))
        params.include = "unit"
        data = await brewfather_client.get_yeasts_list(params)

        formatted_response: list[str] = []
        for item in data.root:
            formatted = f"""Identifier: {item.id}
Attenuation (%): {item.attenuation}
Quantity: {quantity(item.inventory, item.unit)}
Name: {item.name}
Type: {display(item.type)}
"""

            formatted_response.append(formatted)

        return "---\n".join(formatted_response) or "No matching items found."
    except Exception:
        logger.error("Could not retrieve yeast list")
        raise


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="get_yeast_detail",
    description="Detailed information about a specific yeast including manufacturer, specifications, temperature range, and storage details." + DETAIL_HELP,
)
async def read_yeasts_detail(identifier: str, include: Fields | None = None) -> str:

    try:
        if include is not None:
            return json_result(await brewfather_client.get_selected_detail("inventory/yeasts", identifier, include))
        item = await brewfather_client.get_yeast_detail(identifier)

        formatted = f"""Name: {item.name}
Type: {display(item.type)}
Form: {item.form}
Laboratory: {item.laboratory}
Product ID: {item.product_id}
Inventory: {quantity(item.inventory, item.unit)}
Amount: {quantity(item.amount, item.unit)}
Unit: {display(item.unit)}
Attenuation: {item.attenuation}
Min Attenuation: {item.min_attenuation}
Max Attenuation: {item.max_attenuation}
Flocculation: {item.flocculation}
Min Temp: {quantity(item.min_temp, '°C')}
Max Temp: {quantity(item.max_temp, '°C')}
Max ABV: {item.max_abv}
Cells Per Package: {item.cells_per_pkg}
Age Rate: {item.age_rate}
Ferments All: {item.ferments_all}
Description: {display(item.description)}
Notes: {display(item.notes)}
Best for: {display(item.best_for)}
Starter: {display(item.starter)}
User Notes: {item.user_notes}
Hidden: {item.hidden}
Best Before Date: {item.best_before_date}
Manufacturing Date: {item.manufacturing_date}
Timestamp: {item.timestamp.seconds if item.timestamp else 'N/A'}
Created: {item.created.seconds if item.created else 'N/A'}
Version: {item.version}
ID: {item.id}
Rev: {item.rev}
"""
        return formatted

    except Exception:
        logger.error("Could not retrieve yeast details")
        raise


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="inventory_summary",
    description="Summarize positive stock, up to limit items per category (default 100).",
)
async def inventory_summary(ctx: Context, limit: StrictInt = DEFAULT_LIST_LIMIT) -> str:
    if limit < 1:
        raise InvalidData("limit must be positive")
    categories = (
        ("Fermentables", get_fermentables_summary),
        ("Hops", get_hops_summary),
        ("Yeasts", get_yeast_summary),
        ("Miscellaneous Items", get_miscs_summary),
    )

    async def section(name, fetch):
        try:
            rows = await fetch(brewfather_client, limit)
        except (RateLimitError, RequestBudgetError):
            raise
        except HTTPStatusError as exc:
            code = exc.response.status_code
            if code in (401, 403):
                raise
            return f"{name}: unavailable (HTTP {code})"
        except ValidationError:
            logger.warning("Invalid response for %s", name)
            return f"{name}: unavailable (invalid API response)"
        except Exception:
            logger.error("Could not retrieve %s", name)
            return f"{name}: unavailable (request failed)"
        entries = ["\n".join(f"{key}: {value}" for key, value in row.items()) for row in rows]
        if len(rows) == limit:
            entries.append(f"Limit of {limit} reached. More items may be available.")
        return f"{name}:\n" + ("\n\n".join(entries) or "No positive stock.")

    # One task per category. Pages within a category stay sequential.
    sections = await parallel(section(*category) for category in categories)
    # Direct SDK calls have no peer to receive progress notifications.
    if ctx.protocol_version is not None:
        await ctx.report_progress(100, 100)
    return "\n---\n".join(sections)


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def check_recipe_inventory(
    recipe_id: ResourceId,
    batches: Annotated[int, Field(strict=True, ge=1, le=100)] = 1,
) -> planning.InventoryCheck:
    """Check stock for one recipe, optionally repeated. Quantities use the recorded batch size.
    True means sufficient recorded stock. Null requires review. Inspect review even for shortages.
    Never reserves stock or assesses suitability for consumption.
    """
    return await planning.plan(brewfather_client, [recipe_id] * batches)


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def find_brewable_recipes(
    limit: Annotated[int, Field(strict=True, ge=1, le=100)] = 50,
    start_after: ResourceId | None = None,
) -> planning.RecipeSearch:
    """Scan up to limit recipes, checking each independently against the same stock.
    Continue with next_start_after. Use check_recipe_inventory to explain a result.
    Recipes are alternatives. For a combined plan use generate_shopping_list.
    """
    return await planning.search(brewfather_client, limit, start_after)


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def generate_shopping_list(
    recipe_ids: Annotated[list[ResourceId], Field(min_length=1, max_length=100)],
) -> planning.ShoppingList:
    """Calculate net ingredient shortages across recipes, counting repeated IDs as extra batches.
    Review incomplete results before buying. Quantities are exact needs before pack rounding.
    Does not place orders, reserve stock or change Brewfather.
    """
    check = await planning.plan(brewfather_client, recipe_ids)
    return planning.ShoppingList(
        recipes=check.recipes, items=[row for row in check.requirements if row.to_buy > 0],
        review=check.review, complete=not check.review,
    )


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def inventory_expiration_report(
    days: Annotated[int, Field(strict=True, ge=0, le=3650)] = 30,
    category: InventoryCategory | None = None,
    as_of: CalendarDate | None = None,
) -> stock.ExpirationReport:
    """List positive stock past or approaching best-before dates, oldest first.
    The inclusive window starts on as_of (YYYY-MM-DD, default server today).
    Missing dates are separate. A best-before date alone cannot establish food safety.
    """
    snapshot = await stock.InventorySnapshot.load(
        brewfather_client, [category] if category else InventoryCategory, positive_only=True
    )
    return stock.expiration_report(snapshot, as_of or date.today(), days)


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def inventory_valuation(category: InventoryCategory | None = None) -> stock.Valuation:
    """Estimate positive stock value from costPerAmount in a single account currency.
    No exchange rates. total_value is null when any item cannot be priced.
    """
    snapshot = await stock.InventorySnapshot.load(
        brewfather_client, [category] if category else InventoryCategory, positive_only=True
    )
    return stock.valuation(snapshot)


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def analyze_recipe(recipe_id: ResourceId) -> recipe_analysis.RecipeReport:
    """Check quantities, boil times, gravity and saved style ranges. Includes zero-based ingredient indexes.
    Batch size is in liters, boil time in minutes, color in SRM and gravity in SG.
    """
    return recipe_analysis.analyze(await brewfather_client.get_analysis_recipe(recipe_id))


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def compare_recipes(recipe_id: ResourceId, other_recipe_id: ResourceId) -> recipe_analysis.Comparison:
    """Compare two saved recipes in order. Deltas are second minus first at the recorded batch sizes.
    Changes include added, removed and resized additions. Different schedules appear as removal plus addition.
    """
    left, right = await parallel(
        brewfather_client.get_analysis_recipe(key) for key in (recipe_id, other_recipe_id)
    )
    return recipe_analysis.compare(left, right)


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def scale_recipe(
    recipe_id: ResourceId,
    target_batch_size_l: Annotated[float, Field(strict=True, ge=0.5, allow_inf_nan=False)],
) -> recipe_analysis.ScalingPreview:
    """Preview proportional ingredient quantities for a new volume in liters. Never saves a recipe.
    Recheck equipment, losses, hop utilization and yeast. No rounding to packs or recalculation of IBU.
    """
    recipe = await brewfather_client.get_analysis_recipe(recipe_id)
    return recipe_analysis.scale(recipe, Decimal(str(target_batch_size_l)))


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def estimate_recipe_cost(
    recipe_id: ResourceId, price_source: recipe_analysis.PriceSource = "recipe",
) -> recipe_analysis.CostReport:
    """Estimate ingredient costs at recipe or current inventory prices, without subtracting stock.
    Missing prices leave total_cost null. known_cost covers priced lines only. Assumes one currency.
    """
    recipe = await brewfather_client.get_analysis_recipe(recipe_id)
    return await recipe_analysis.estimate(brewfather_client, recipe, price_source)


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def suggest_ingredient_substitutions(
    recipe_id: ResourceId, category: InventoryCategory,
    ingredient_index: Annotated[int, Field(strict=True, ge=0)],
    candidate_names: Annotated[list[str], Field(max_length=50)] | None = None,
    limit: Annotated[int, Field(strict=True, ge=1, le=50)] = 10,
) -> recipe_analysis.SubstitutionReport:
    """Find in-stock alternatives for one addition by zero-based category index from analyze_recipe.
    Uses other lots, listed substitutes and optional candidate names. Review suitability before use.
    Only boil hops with known alpha percentages are adjusted for equal alpha mass. Never edits the recipe.
    """
    recipe = await brewfather_client.get_analysis_recipe(recipe_id)
    return await recipe_analysis.substitutes(
        brewfather_client, recipe, category, ingredient_index, candidate_names or [], limit
    )


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="list_batches",
    description="List batches, optionally filtered by status." + LIST_HELP,
)
async def read_batches_list(
    limit: StrictInt = DEFAULT_LIST_LIMIT,
    start_after: str | None = None,
    order_by: str | None = None,
    order_by_direction: OrderByDirection | None = None,
    include: Fields | None = None,
    complete: StrictBool = False,
    status: Status | None = None,
) -> str:
    try:
        params = ListQueryParams(
            limit=limit, start_after=start_after, order_by=order_by,
            order_by_direction=order_by_direction, include=include, complete=complete or None,
            status=status,
        )
        if include is not None or complete:
            return json_result(await brewfather_client.get_list_records("batches", params))
        data = await brewfather_client.get_batches_list(params)
        formatted_response: list[str] = []
        for item in data.root:
            brew_date_str = (
                datetime.fromtimestamp(item.brew_date / 1000).strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
                if item.brew_date is not None
                else "N/A"
            )
            formatted = f"""ID: {item.id}
Name: {display(item.name)}
Batch Number: {display(item.batch_no)}
Status: {item.status or 'N/A'}
Brewer: {item.brewer or 'N/A'}
Brew Date: {brew_date_str}
Recipe Name: {display(item.recipe_name)}
"""
            formatted_response.append(formatted)
        return "---\n".join(formatted_response) if formatted_response else "No batches found."
    except Exception:
        logger.error("Error happened while fetching batches list")
        raise


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="get_batch_detail",
    description="Get detailed information for a specific batch." + DETAIL_HELP,
)
async def read_batch_detail(batch_id: str, include: Fields | None = None) -> str:
    try:
        if include is not None:
            return json_result(await brewfather_client.get_selected_detail("batches", batch_id, include))
        item = await brewfather_client.get_batch_detail(batch_id)
        _, target_og = fermentation.gravity_target(item, "og")
        _, target_fg = fermentation.gravity_target(item, "fg")
        _, target_abv = history.abv_target(item)
        brew_date_str = (
            datetime.fromtimestamp(item.brew_date / 1000).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            if item.brew_date is not None
            else "N/A"
        )
        # Format dates
        fermentation_start_str = (
            item.fermentation_start_date.astimezone().strftime("%Y-%m-%d %H:%M:%S")
            if item.fermentation_start_date
            else "N/A"
        )
        fermentation_end_str = (
            item.fermentation_end_date.astimezone().strftime("%Y-%m-%d %H:%M:%S")
            if item.fermentation_end_date
            else "N/A"
        )
        bottling_date_str = (
            item.bottling_date.astimezone().strftime("%Y-%m-%d %H:%M:%S")
            if item.bottling_date
            else "N/A"
        )
        
        formatted_response = f"""Batch Details:
==============
ID: {item.id}
Name: {display(item.name)}
Batch Number: {display(item.batch_no)}
Status: {item.status or 'N/A'}
Brewer: {item.brewer or 'N/A'}
Brewed: {'Yes' if item.brewed else 'No'}

Recipe Information:
------------------
Recipe Name: {item.recipe.name}
Recipe ID: {display(item.recipe_id or item.recipe.id)}

Schedule:
---------
Brew Date: {brew_date_str}
Fermentation Start: {fermentation_start_str}
Fermentation End: {fermentation_end_str}
Bottling Date: {bottling_date_str}

Gravity & Alcohol:
-----------------
Original Gravity (OG): {measurement_display(item.measured_og, target_og)}
Final Gravity (FG): {measurement_display(item.measured_fg, target_fg)}
ABV: {measurement_display(item.measured_abv, target_abv, "%")}

Carbonation:
-----------
Type: {item.carbonation_type or 'N/A'}
Level: {display(item.carbonation_level, item.recipe.carbonation)} volumes

Carbonation temperature: {quantity(item.carbonation_temp, '°C')}

Tags: {', '.join(map(str, item.tags)) if item.tags else 'None'}
"""
        
        # Add brew day measurements if any exist
        brew_measurements = []
        if item.measured_mash_ph is not None:
            # Mash pH target is typically from water profile
            target_ph = item.recipe.water.mash_ph if item.recipe.water else None
            if target_ph is not None:
                delta = item.measured_mash_ph - target_ph
                brew_measurements.append(f"Mash pH: {item.measured_mash_ph} ({delta:+.2f})")
            else:
                brew_measurements.append(f"Mash pH: {item.measured_mash_ph}")
        
        if item.measured_first_wort_gravity is not None:
            brew_measurements.append(f"First Wort Gravity: {item.measured_first_wort_gravity}")
        
        if item.measured_pre_boil_gravity is not None:
            # Compare to recipe pre-boil gravity
            target_pre_boil = item.recipe.pre_boil_gravity
            if target_pre_boil is not None:
                delta = item.measured_pre_boil_gravity - target_pre_boil
                brew_measurements.append(f"Pre-Boil Gravity: {item.measured_pre_boil_gravity} ({delta:+.3f})")
            else:
                brew_measurements.append(f"Pre-Boil Gravity: {item.measured_pre_boil_gravity}")
        
        if item.measured_boil_size is not None:
            # Compare to recipe boil size
            target_boil_size = item.recipe.boil_size
            if target_boil_size is not None:
                delta = item.measured_boil_size - target_boil_size
                brew_measurements.append(f"Boil Size: {item.measured_boil_size}L ({delta:+.2f}L)")
            else:
                brew_measurements.append(f"Boil Size: {item.measured_boil_size}L")
        
        if item.measured_post_boil_gravity is not None:
            # Compare to recipe post-boil gravity
            target_post_boil = item.recipe.post_boil_gravity
            if target_post_boil is not None:
                delta = item.measured_post_boil_gravity - target_post_boil
                brew_measurements.append(f"Post-Boil Gravity: {item.measured_post_boil_gravity} ({delta:+.3f})")
            else:
                brew_measurements.append(f"Post-Boil Gravity: {item.measured_post_boil_gravity}")
        
        if item.measured_kettle_size is not None:
            brew_measurements.append(f"Kettle Size: {item.measured_kettle_size}L")
        
        if item.measured_og is not None:
            if target_og is not None:
                delta = item.measured_og - target_og
                brew_measurements.append(f"Measured OG: {item.measured_og} ({delta:+.3f})")
            else:
                brew_measurements.append(f"Measured OG: {item.measured_og}")
        
        if item.measured_batch_size is not None:
            # Compare to recipe batch size
            target_batch_size = item.recipe.batch_size
            if target_batch_size is not None:
                delta = item.measured_batch_size - target_batch_size
                brew_measurements.append(f"Batch Size: {item.measured_batch_size}L ({delta:+.2f}L)")
            else:
                brew_measurements.append(f"Batch Size: {item.measured_batch_size}L")
        
        if item.measured_fermenter_top_up is not None:
            brew_measurements.append(f"Fermenter Top-Up: {item.measured_fermenter_top_up}L")
        
        if brew_measurements:
            formatted_response += "\nBrew Day Measurements:\n---------------------\n"
            for measurement in brew_measurements:
                formatted_response += f"- {measurement}\n"
        
        # Add fermentation measurements if any exist
        fermentation_measurements = []
        if item.measured_fg is not None:
            if target_fg is not None:
                delta = item.measured_fg - target_fg
                fermentation_measurements.append(f"Measured FG: {item.measured_fg} ({delta:+.3f})")
            else:
                fermentation_measurements.append(f"Measured FG: {item.measured_fg}")
        
        if item.measured_abv is not None:
            if target_abv is not None:
                delta = item.measured_abv - target_abv
                fermentation_measurements.append(f"Measured ABV: {item.measured_abv}% ({delta:+.2f} pp)")
            else:
                fermentation_measurements.append(f"Measured ABV: {item.measured_abv}%")
        
        if item.measured_attenuation is not None:
            # Compare to recipe attenuation
            target_attenuation = item.recipe.attenuation
            if target_attenuation is not None:
                delta = item.measured_attenuation - target_attenuation
                fermentation_measurements.append(f"Measured Attenuation: {item.measured_attenuation}% ({delta:+.2f} pp)")
            else:
                fermentation_measurements.append(f"Measured Attenuation: {item.measured_attenuation}%")
        
        if item.measured_bottling_size is not None:
            fermentation_measurements.append(f"Bottling Size: {item.measured_bottling_size}L")
        
        if item.measured_efficiency is not None:
            # Compare to recipe brewhouse efficiency
            target_efficiency = item.recipe.efficiency
            if target_efficiency is not None:
                delta = item.measured_efficiency - target_efficiency
                fermentation_measurements.append(f"Overall Efficiency: {item.measured_efficiency}% ({delta:+.2f} pp)")
            else:
                fermentation_measurements.append(f"Overall Efficiency: {item.measured_efficiency}%")
        
        if item.measured_mash_efficiency is not None:
            # Compare to recipe mash efficiency
            target_mash_eff = item.recipe.mash_efficiency
            if target_mash_eff is not None:
                delta = item.measured_mash_efficiency - target_mash_eff
                fermentation_measurements.append(f"Mash Efficiency: {item.measured_mash_efficiency}% ({delta:+.2f} pp)")
            else:
                fermentation_measurements.append(f"Mash Efficiency: {item.measured_mash_efficiency}%")
        
        if item.measured_kettle_efficiency is not None:
            fermentation_measurements.append(f"Kettle Efficiency: {item.measured_kettle_efficiency}%")
        
        if item.measured_conversion_efficiency is not None:
            fermentation_measurements.append(f"Conversion Efficiency: {item.measured_conversion_efficiency}%")
        
        if fermentation_measurements:
            formatted_response += "\nFermentation Measurements:\n-------------------------\n"
            for measurement in fermentation_measurements:
                formatted_response += f"- {measurement}\n"
        
        for label, value in (
            ("Batch notes", item.batch_notes),
            ("Tasting notes", item.taste_notes),
            ("Taste rating", item.taste_rating),
            ("Bottling temperature", quantity(item.measured_bottling_temp, "°C") if item.measured_bottling_temp is not None else None),
        ):
            if value is not None:
                formatted_response += f"\n{label}: {value}\n"

        if item.notes:
            formatted_response += "\nNotes:\n"
            for note in item.notes:
                note_time = datetime.fromtimestamp(note.timestamp / 1000).strftime("%Y-%m-%d %H:%M:%S")
                formatted_response += f"- [{note.type}] {note.note} ({note_time})\n"
        
        if item.measurements:
            formatted_response += "\nMeasurements:\n-------------\n"
            for measurement in item.measurements:
                meas_time = measurement.time.astimezone().strftime("%Y-%m-%d %H:%M:%S") if measurement.time else "N/A"
                comment = f" ({measurement.comment})" if measurement.comment else ""
                formatted_response += f"- {measurement.specific_measurement or measurement.type}: {measurement.value}{' ' + measurement.unit if measurement.unit else ''} [{meas_time}]{comment}\n"
        
        if item.measurement_devices:
            formatted_response += "\nMeasurement Devices:\n------------------\n"
            for device in item.measurement_devices:
                device_name = device.get('name', 'Unknown Device')
                device_type = device.get('type', 'N/A')
                formatted_response += f"- {device_name} ({device_type})\n"
        
        formatted_response += "\n\n" + "="*50 + "\n"
        formatted_response += "RECIPE DETAILS\n"
        formatted_response += "="*50 + "\n\n"
        formatted_response += format_recipe_details(item.recipe)
        
        # Add batch metadata
        formatted_response += "\n\nBatch Metadata:\n--------------\n"
        formatted_response += f"Batch ID: {item.id}\n"
        
        return formatted_response
    except Exception:
        logger.error("Error happened while fetching batch detail")
        raise


# MCPServer supplies defaults even for missing arguments. Use a factory so
# omitted values never turn into explicit JSON nulls in the PATCH body.
_OMITTED = Field(default_factory=lambda: _OMITTED)


@write_tool(
    name="update_batch",
    description=(
        "Update a batch status or measured values. Omit unchanged fields. "
        "Explicit null clears a measurement. Use liters, SG, pH and °C."
    ),
)
async def update_batch(
    batch_id: str,
    status: Status = _OMITTED,
    measuredMashPh: MashPh | None = _OMITTED,
    measuredBoilSize: Volume | None = _OMITTED,
    measuredFirstWortGravity: Gravity | None = _OMITTED,
    measuredPreBoilGravity: Gravity | None = _OMITTED,
    measuredPostBoilGravity: Gravity | None = _OMITTED,
    measuredKettleSize: Volume | None = _OMITTED,
    measuredOg: Gravity | None = _OMITTED,
    measuredFermenterTopUp: Volume | None = _OMITTED,
    measuredBatchSize: Volume | None = _OMITTED,
    measuredFg: Gravity | None = _OMITTED,
    measuredBottlingSize: Volume | None = _OMITTED,
    carbonationTemp: CarbonationTemp | None = _OMITTED,
) -> str:
    fields = {
        "status": status,
        "measuredMashPh": measuredMashPh,
        "measuredBoilSize": measuredBoilSize,
        "measuredFirstWortGravity": measuredFirstWortGravity,
        "measuredPreBoilGravity": measuredPreBoilGravity,
        "measuredPostBoilGravity": measuredPostBoilGravity,
        "measuredKettleSize": measuredKettleSize,
        "measuredOg": measuredOg,
        "measuredFermenterTopUp": measuredFermenterTopUp,
        "measuredBatchSize": measuredBatchSize,
        "measuredFg": measuredFg,
        "measuredBottlingSize": measuredBottlingSize,
        "carbonationTemp": carbonationTemp,
    }
    update_data = batch_patch.validate_python({
        key: value for key, value in fields.items() if value is not _OMITTED
    })
    if not update_data:
        return "No update parameters provided."

    try:
        await brewfather_client.update_batch_detail(batch_id, update_data)
        return f"Batch {batch_id} updated successfully."
    except Exception:
        logger.error("Error updating batch")
        raise


# Recipe Endpoints
@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="list_recipes",
    description="Lists all recipes." + LIST_HELP,
)
async def read_recipes_list(
    limit: StrictInt = DEFAULT_LIST_LIMIT,
    start_after: str | None = None,
    order_by: str | None = None,
    order_by_direction: OrderByDirection | None = None,
    include: Fields | None = None,
    complete: StrictBool = False,
) -> str:
    try:
        params = ListQueryParams(
            limit=limit, start_after=start_after, order_by=order_by,
            order_by_direction=order_by_direction, include=include, complete=complete or None,
        )
        if include is not None or complete:
            return json_result(await brewfather_client.get_list_records("recipes", params))
        data = await brewfather_client.get_recipes_list(params)
        formatted_response: list[str] = []
        for item in data.root:
            formatted = f"""ID: {item.id}
Name: {item.name}
Author: {item.author or 'N/A'}
Style: {item.style.name if item.style else 'N/A'}
Type: {item.type or 'N/A'}
"""
            formatted_response.append(formatted)
        return "---\n".join(formatted_response) if formatted_response else "No recipes found."
    except Exception:
        logger.error("Error happened while fetching recipes list")
        raise


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="get_recipe_detail",
    description="Get detailed information for a specific recipe including ingredients, process details and specifications." + DETAIL_HELP,
)
async def read_recipe_detail(recipe_id: str, include: Fields | None = None) -> str:
    try:
        if include is not None:
            return json_result(await brewfather_client.get_selected_detail("recipes", recipe_id, include))
        item = await brewfather_client.get_recipe_detail(recipe_id)
        return format_recipe_details(item)
    except Exception:
        logger.error("Error happened while fetching recipe detail")
        raise


# Miscellaneous Inventory Endpoints
@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="list_misc_items",
    description="Lists all miscellaneous inventory items." + LIST_HELP + STOCK_HELP,
)
async def read_miscs_list(
    limit: StrictInt = DEFAULT_LIST_LIMIT,
    start_after: str | None = None,
    order_by: str | None = None,
    order_by_direction: OrderByDirection | None = None,
    include: Fields | None = None,
    complete: StrictBool = False,
    inventory_exists: StrictBool | None = None,
    inventory_negative: StrictBool = False,
    inventory_zero: StrictBool = False,
) -> str:
    try:
        params = _inventory_params(
            limit, start_after, order_by, order_by_direction, include, complete,
            inventory_exists, inventory_negative, inventory_zero,
        )
        if include is not None or complete:
            return json_result(await brewfather_client.get_list_records("inventory/miscs", params))
        params.include = "unit,notes"
        data = await brewfather_client.get_miscs_list(params)

        formatted_response: list[str] = []
        for item in data.root:
            formatted = f"""ID: {item.id}
Name: {item.name}
Type: {item.type or 'N/A'}
Inventory: {quantity(item.inventory, item.unit)}
Notes: {item.notes or 'N/A'}
"""
            formatted_response.append(formatted)
        return "---\n".join(formatted_response) if formatted_response else "No miscellaneous items found."
    except Exception:
        logger.error("Error happened while fetching miscellaneous inventory list")
        raise


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="get_misc_detail",
    description="Get detailed information for a specific miscellaneous inventory item." + DETAIL_HELP,
)
async def read_misc_detail(item_id: str, include: Fields | None = None) -> str:
    try:
        if include is not None:
            return json_result(await brewfather_client.get_selected_detail("inventory/miscs", item_id, include))
        item = await brewfather_client.get_misc_detail(item_id)
        formatted_response = f"""ID: {item.id}
Name: {item.name}
Type: {item.type or 'N/A'}
Inventory: {quantity(item.inventory, item.unit)}
Use: {display(item.use)}
Time: {duration(item.time, item.time_unit, item.use, item.time_is_days)}
Notes: {item.notes or 'N/A'}
"""
        return formatted_response
    except Exception:
        logger.error("Error happened while fetching miscellaneous item detail")
        raise


@write_tool(
    name="create_recipe", method="POST",
    description=(
        "Create an independent recipe. Supply recipe.name and optional Brewfather v2 fields "
        "(liters, kg of fermentables, grams of hops, °C, SG). Pass source_recipe_id to copy "
        "a recipe with top-level overrides. Returns the new ID."
    ),
)
async def create_recipe(recipe: NewRecipe, source_recipe_id: str | None = None) -> str:
    new_id = await brewfather_client.create_recipe(recipe, source_recipe_id)
    return json_result({"id": new_id})


@write_tool(
    name="update_recipe",
    description=(
        "Edit the working recipe. changes replaces the supplied top-level fields, including "
        "whole nested objects. Use append_ingredients to add ingredients without losing existing "
        "ones. Replacing or clearing ingredient lists in changes requires replace_ingredients=true."
    ),
)
async def update_recipe(
    recipe_id: str, changes: RecipeChanges | None = None,
    append_ingredients: Additions | None = None, replace_ingredients: bool = False,
) -> str:
    await brewfather_client.update_recipe(
        recipe_id, changes, append_ingredients=append_ingredients,
        replace_ingredients=replace_ingredients,
    )
    return f"Recipe {recipe_id} updated successfully."


def _register_item_tools(kind: str, category: InventoryCategory, unit: str, examples: str):
    """Expose the same create and partial-update contract for all four inventory types."""
    @write_tool(
        name=f"create_{kind}", method="POST",
        description=(
            f"Create a {kind} inventory item. Supply item.name and optional v2 fields "
            f"such as {examples}. Initial inventory is in {unit}. Returns the new ID."
        ),
    )
    async def create(item: NewItem) -> str:
        new_id = await brewfather_client.create_inventory_item(category, item)
        return json_result({"id": new_id})

    @write_tool(
        name=f"update_{kind}",
        description=(
            f"Edit a {kind} by ID. Provide only changed v2 fields such as {examples}. "
            f"Optionally set inventory or add a signed inventory_adjust in {unit}, never both."
        ),
    )
    async def update(item_id: str, changes: ItemChanges) -> str:
        await brewfather_client.update_inventory_item(category, item_id, changes)
        return f"{kind.title()} {item_id} updated successfully."


_register_item_tools("fermentable", InventoryCategory.FERMENTABLES, FERMENTABLE_UNIT, "type, color, supplier")
_register_item_tools("hop", InventoryCategory.HOPS, "grams", "alpha, year, origin, use")
_register_item_tools("yeast", InventoryCategory.YEASTS, "the configured unit", "form, laboratory, attenuation")
_register_item_tools("misc", InventoryCategory.MISCS, "the configured unit", "type, use, unit, time")


async def _write_stock(update, label, unit, item_id, inventory_amount, inventory_adjust):
    change = stock_change(inventory_amount, inventory_adjust)
    try:
        if "inventory_adjust" in change:
            await update(item_id, inventory_adjust=inventory_adjust)
            return f"{label} inventory for item {item_id} adjusted by {inventory_adjust:+} {unit}."
        await update(item_id, inventory_amount)
        return f"{label} inventory for item {item_id} updated to {inventory_amount} {unit}."
    except Exception:
        logger.error("Error updating %s inventory", label.lower())
        raise


STOCK_WRITE_HELP = (
    " Supply exactly one of inventory_amount (absolute new stock) or inventory_adjust "
    "(signed change, positive adds and negative subtracts)."
)


@write_tool(
    name="update_fermentable_inventory",
    description="Update fermentable stock in kg." + STOCK_WRITE_HELP,
)
async def update_fermentable_inventory_tool(
    item_id: str, inventory_amount: Stock | None = None, inventory_adjust: Stock | None = None,
) -> str:
    return await _write_stock(
        brewfather_client.update_fermentable_inventory, "Fermentable", FERMENTABLE_UNIT,
        item_id, inventory_amount, inventory_adjust,
    )


@write_tool(
    name="update_hop_inventory",
    description="Update hop stock in grams." + STOCK_WRITE_HELP,
)
async def update_hop_inventory_tool(
    item_id: str, inventory_amount: Stock | None = None, inventory_adjust: Stock | None = None,
) -> str:
    return await _write_stock(
        brewfather_client.update_hop_inventory, "Hop", "grams",
        item_id, inventory_amount, inventory_adjust,
    )


@write_tool(
    name="update_yeast_inventory",
    description="Update yeast stock in the item's configured unit. Check get_yeast_detail first." + STOCK_WRITE_HELP,
)
async def update_yeast_inventory_tool(
    item_id: str, inventory_amount: Stock | None = None, inventory_adjust: Stock | None = None,
) -> str:
    return await _write_stock(
        brewfather_client.update_yeast_inventory, "Yeast", "in the item's configured unit",
        item_id, inventory_amount, inventory_adjust,
    )


@write_tool(
    name="update_misc_inventory",
    description="Update misc stock in the item's configured unit. Check get_misc_detail first." + STOCK_WRITE_HELP,
)
async def update_misc_inventory_tool(
    item_id: str, inventory_amount: Stock | None = None, inventory_adjust: Stock | None = None,
) -> str:
    return await _write_stock(
        brewfather_client.update_misc_inventory, "Miscellaneous", "in the item's configured unit",
        item_id, inventory_amount, inventory_adjust,
    )


# Brewtracker endpoints - Enhanced brewing information
@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="get_batch_brewtracker",
    description="Get detailed brewing process guidance and timeline for a batch",
)
async def get_batch_brewtracker(batch_id: str) -> str:
    """Get brewtracker status with step-by-step brewing guidance"""
    try:
        tracker = await brewfather_client.get_batch_brewtracker(batch_id)
        
        # Handle case where no brewtracker data exists
        if not tracker.stages:
            return f"No brewtracker data available for batch {batch_id}. This batch may not have brewing process tracking enabled."
        
        stage_number = str(tracker.stage + 1) if 0 <= tracker.stage < len(tracker.stages) else "N/A"
        status = "UNKNOWN" if tracker.active is None else ("ACTIVE" if tracker.active else "INACTIVE")
        formatted_response = f"""BREWING PROCESS TRACKER: {tracker.name or batch_id}
{'='*60}

Status: {status} | Stage {stage_number} of {len(tracker.stages)}
Completed: {'Yes' if tracker.completed else 'No'} | Notifications: {'On' if tracker.notify else 'Off'}

"""
        
        for i, stage in enumerate(tracker.stages):
            done = tracker.completed or i < tracker.stage
            active = i == tracker.stage and tracker.active and not done
            status_icon = "✅" if done else "🔄" if active else "⏳"
            formatted_response += f"{status_icon} STAGE {i + 1}: {stage.name.upper()}\n"
            position = f"{stage.step + 1}/{len(stage.steps)}" if 0 <= stage.step < len(stage.steps) else "N/A"
            formatted_response += f"Duration: {stage.duration / 60:g} min | Current Step: {position}\n"
            formatted_response += f"Position index: {stage.position} {'(PAUSED)' if stage.paused else ''}\n\n"
            
            for j, step in enumerate(stage.steps):
                finished = done or (i == tracker.stage and j < stage.step)
                current = active and j == stage.step and not stage.paused
                step_icon = "✅" if finished else "▶️" if current else "⏸️"
                step_name = step.name if step.name else f"{step.type.title()} Step"
                formatted_response += f"  {step_icon} {step_name}"
                
                formatted_response += f" @ {step.time / 60:g} min"
                if step.value is not None:
                    formatted_response += f" ({step.value}°C)"
                formatted_response += "\n"
                
                if step.description:
                    formatted_response += f"     📝 {step.description}\n"
                
                if step.tooltip and step.tooltip != step.description:
                    formatted_response += f"     💡 {step.tooltip}\n"
                    
                formatted_response += "\n"
            
            formatted_response += "\n"
        
        return formatted_response

    except Exception:
        logger.error("Error getting brewtracker data")
        raise


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="get_batch_last_reading",
    description="Get the most recent sensor reading from brewing devices for a batch",
)
async def get_batch_last_reading(batch_id: str) -> str:
    """Get last sensor reading with current brewing status"""
    try:
        reading = await brewfather_client.get_batch_last_reading(batch_id)
        
        reading_time = datetime.fromtimestamp(reading.time / 1000).strftime("%Y-%m-%d %H:%M:%S")
        
        formatted_response = f"""LATEST SENSOR READING
{'='*40}

Device: {reading.name or reading.device_id or reading.id or reading.type} ({reading.device_type or reading.type})
Reading Time: {reading_time}
Device ID: {display(reading.device_id, reading.id)}

MEASUREMENTS:
-------------"""
        
        if reading.temp is not None:
            formatted_response += f"\n🌡️  Temperature: {reading.temp}°C"
        
        if reading.sg is not None:
            formatted_response += f"\n🍺  Specific Gravity: {reading.sg:.4f}"
            
        if reading.battery is not None:
            formatted_response += f"\nBattery (device value): {reading.battery:g}"

        if reading.rssi is not None:
            signal_icon = "📶" if reading.rssi > -50 else "📊" if reading.rssi > -70 else "📱"
            formatted_response += f"\n{signal_icon}  Signal: {reading.rssi:.1f} dBm"
            
        if reading.target_temp is not None:
            formatted_response += f"\n🎯  Target Temp: {reading.target_temp}°C"
            
        if reading.ph is not None:
            formatted_response += f"\n🧪  pH: {reading.ph}"
            
        if reading.angle is not None:
            formatted_response += f"\nAngle: {reading.angle}°"
        if reading.comment:
            formatted_response += f"\nComment: {reading.comment}"
        if reading.pressure is not None:
            formatted_response += f"\n⚡  Pressure: {reading.pressure}"
        
        return formatted_response

    except HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return "No reading found for this batch."
        raise
    except Exception:
        logger.error("Error getting last reading data")
        raise


def _timestamp_ms(value: int | str | None) -> int | None:
    if value is None or isinstance(value, int):
        return value
    try:
        if value.isdecimal():
            return int(value)
        date = datetime.fromisoformat(value)
    except ValueError:
        raise InvalidData("Use Unix milliseconds or an ISO timestamp with a timezone") from None
    if date.tzinfo is None:
        raise InvalidData("Include a timezone offset or Z in ISO timestamps")
    return round(date.timestamp() * 1000)


async def _filtered_readings(
    batch_id: str,
    start_time: int | str | None,
    end_time: int | str | None,
    device_id: str | None,
    reading_type: str | None,
    *,
    chronological: bool = True,
) -> list[BatchReading]:
    start = _timestamp_ms(start_time)
    end = _timestamp_ms(end_time)
    if start is not None and end is not None and start > end:
        raise InvalidData("start_time must not exceed end_time")
    readings = await brewfather_client.get_batch_readings(batch_id)
    matches = (
        row for row in readings.root
        if (start is None or row.time >= start)
        and (end is None or row.time <= end)
        and (device_id is None or device_id in (row.device_id, row.id))
        and (reading_type is None or row.type == reading_type)
    )
    return sorted(matches, key=lambda row: row.time) if chronological else list(matches)


READING_HELP = (
    " Filter locally by device_id (deviceId or id), reading_type (type), "
    "and inclusive start_time/end_time (Unix ms or ISO 8601 with timezone). "
    "Limit selects the latest matches, presented oldest first."
)


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="get_batch_readings",
    description="Return original reading fields as JSON. Omit limit for all readings." + READING_HELP,
)
async def get_batch_readings(
    batch_id: str,
    limit: StrictInt | None = None,
    start_time: StrictInt | str | None = None,
    end_time: StrictInt | str | None = None,
    device_id: str | None = None,
    reading_type: str | None = None,
) -> str:
    if limit is not None and limit < 1:
        raise InvalidData("limit must be positive")
    matches = await _filtered_readings(batch_id, start_time, end_time, device_id, reading_type)
    if limit is not None:
        matches = matches[-limit:]
    return json_result([row.model_dump(by_alias=True, exclude_unset=True) for row in matches])


@mcp.tool(
    annotations=_READ_ONLY, structured_output=False,
    name="get_batch_readings_summary",
    description="Summarize recent batch readings and trends." + READING_HELP,
)
async def get_batch_readings_summary(
    batch_id: str,
    limit: StrictInt = 10,
    start_time: StrictInt | str | None = None,
    end_time: StrictInt | str | None = None,
    device_id: str | None = None,
    reading_type: str | None = None,
) -> str:
    """Get summary of recent readings with trends."""
    try:
        if limit < 1:
            raise InvalidData("limit must be positive")
        readings = await _filtered_readings(batch_id, start_time, end_time, device_id, reading_type)
        if not readings:
            return "No matching readings found for this batch."
        
        # Get the most recent readings (limited to avoid huge responses)
        recent_readings = readings[-limit:]

        formatted_response = f"""RECENT SENSOR READINGS SUMMARY
{'='*50}

Matching readings: {len(readings)}
Showing latest {len(recent_readings)} readings:

"""
        
        for reading in recent_readings:
            reading_time = datetime.fromtimestamp(reading.time / 1000).strftime("%m-%d %H:%M")
            
            device_name = reading.name or reading.device_id or reading.id or reading.type or "Unknown Device"
            line = f"{reading_time} | {device_name}"
            
            if reading.temp is not None:
                line += f" | {reading.temp:.1f}°C"
            if reading.sg is not None:
                line += f" | SG {reading.sg:.4f}"
            if reading.ph is not None:
                line += f" | pH {reading.ph:g}"
            if reading.pressure is not None:
                line += f" | Pressure {reading.pressure:g}"
            if reading.battery is not None:
                line += f" | Battery: {reading.battery:g}"
                
            formatted_response += line + "\n"
        
        # A display limit can split conflicting samples at the first displayed time.
        # Check all ties for trends without adding rows to the displayed result.
        start = bisect_left(readings, recent_readings[0].time, key=lambda row: row.time)
        trend_rows = readings[start:]
        sources = {fermentation.source_key(r) for r in trend_rows}
        if len(sources) > 1:
            formatted_response += "\nMultiple sources. Filter by device_id and reading_type for trends.\n"
        elif fermentation.unidentified(next(iter(sources))):
            formatted_response += "\nUnidentified sensor. Cannot establish a single source for trends.\n"
        elif len({r.time for r in recent_readings}) >= 3:
            trends = []
            for field, label, threshold, fmt, unit in (
                ("temp", "Temperature", 0.5, "+.1f", "°C"),
                ("sg", "Specific Gravity", 0.002, "+.4f", ""),
            ):
                samples, rejected = fermentation.clean_series(trend_rows, field)
                if rejected or len(samples) < 2:
                    continue
                change = round(samples[-1][1] - samples[0][1], 8)
                trend = "↗️ Rising" if change > threshold else "↘️ Falling" if change < -threshold else "➡️ Stable"
                trends.append(f"{label}: {trend} ({change:{fmt}}{unit})\n")
            if trends:
                formatted_response += "\nTREND ANALYSIS:\n" + "".join(trends)

        return formatted_response

    except Exception:
        logger.error("Error getting readings summary")
        raise


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def analyze_fermentation(
    batch_id: ResourceId, device_id: str | None = None, reading_type: str | None = None,
    start_time: StrictInt | str | None = None, end_time: StrictInt | str | None = None,
    window_hours: Annotated[int, Field(strict=True, ge=1, le=720)] = 48,
    max_gap_hours: Annotated[int, Field(strict=True, ge=1, le=720)] = 12,
    sg_tolerance: Annotated[float, Field(strict=True, ge=0, le=0.1, allow_inf_nan=False)] = 0.001,
) -> fermentation.FermentationReport:
    """Analyze independent sensor streams for SG stability, trends, anomalies and apparent attenuation.
    Times are inclusive Unix milliseconds or ISO with timezone. end_time is the reference clock (default now).
    Stability is null with insufficient, conflicting or stale data. It cannot confirm fermentation is complete.
    """
    end = _timestamp_ms(end_time)
    if end is None:
        end = int(datetime.now().timestamp() * 1000)
    # Analysis sorts each independent stream once, after grouping by source.
    rows = await _filtered_readings(batch_id, start_time, end, device_id, reading_type, chronological=False)
    batch = await brewfather_client.get_batch_reference(batch_id)
    return fermentation.analyze(batch, rows, end, window_hours, max_gap_hours, sg_tolerance)


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def compare_batches(batch_id: ResourceId, other_batch_id: ResourceId) -> history.Comparison:
    """Compare two distinct batches in any status. Measured change is second minus first.
    Each deviation is measured minus that batch's target. Percent changes are percentage points.
    Missing observations produce nulls. Use list_batches for IDs.
    """
    if batch_id == other_batch_id:
        raise InvalidData("Choose two distinct batches")
    first, second = await parallel(
        brewfather_client.get_history_batch(key) for key in (batch_id, other_batch_id)
    )
    return history.compare(first, second)


@mcp.tool(annotations=_READ_ONLY, structured_output=True)
async def analyze_brewing_history(
    recipe_id: ResourceId | None = None,
    start_date: CalendarDate | None = None,
    end_date: CalendarDate | None = None,
    include_archived: Annotated[bool, Field(strict=True)] = False,
    group_by: history.Grouping = "year",
) -> history.BrewingHistory:
    """Summarize Completed batches with measurements, optionally including Archived batches.
    Inclusive UTC brew dates (YYYY-MM-DD). Group by year, month or none. Scans all matching pages.
    Each metric uses its own measured count. Deviations use only measured/target pairs.
    Signed deviations are measured minus target. Percentage differences are percentage points.
    """
    if start_date and end_date and start_date > end_date:
        raise InvalidData("start_date must be on or before end_date")
    batches = await brewfather_client.get_brewing_history(include_archived)
    return history.analyze(batches, recipe_id, start_date, end_date, include_archived, group_by)


register_prompts(mcp)
register_delete_tools(mcp, brewfather_client.transport.mode)
