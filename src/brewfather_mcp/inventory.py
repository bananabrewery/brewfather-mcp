# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
"""Request summary fields with each inventory page, avoiding per-item GETs."""

from .api import BrewfatherClient, ListQueryParams
from .formatter import display, quantity
from .units import FERMENTABLE_UNIT, HOP_UNIT
from .utils import AnyDictList


async def get_fermentables_summary(client: BrewfatherClient, limit: int) -> AnyDictList:
    params = ListQueryParams(limit=limit, inventory_exists=True, include="friability,bestBeforeDate")
    items = await client.get_fermentables_list(params)
    return [
        {
            "Name": item.name,
            "Type": display(item.type),
            "Friability": display(item.friability),
            "Best Before Date": display(item.best_before_date),
            "Inventory Amount": quantity(item.inventory, FERMENTABLE_UNIT),
        }
        for item in items.root
    ]


async def get_hops_summary(client: BrewfatherClient, limit: int) -> AnyDictList:
    params = ListQueryParams(limit=limit, inventory_exists=True, include="year,bestBeforeDate")
    items = await client.get_hops_list(params)
    return [
        {
            "Name": item.name,
            "Year": display(item.year),
            "Alpha Acid": quantity(item.alpha, "%"),
            "Best Before Date": display(item.best_before_date),
            "Inventory Amount": quantity(item.inventory, HOP_UNIT),
        }
        for item in items.root
    ]


async def get_yeast_summary(client: BrewfatherClient, limit: int) -> AnyDictList:
    params = ListQueryParams(limit=limit, inventory_exists=True, include="unit,form,bestBeforeDate")
    items = await client.get_yeasts_list(params)
    return [
        {
            "Name": item.name,
            "Form": display(item.form),
            "Attenuation": quantity(item.attenuation, "%"),
            "Best Before Date": display(item.best_before_date),
            "Inventory Amount": quantity(item.inventory, item.unit),
        }
        for item in items.root
    ]


async def get_miscs_summary(client: BrewfatherClient, limit: int) -> AnyDictList:
    params = ListQueryParams(limit=limit, inventory_exists=True, include="unit,notes")
    items = await client.get_miscs_list(params)
    return [
        {
            "Name": item.name,
            "Type": display(item.type),
            "Notes": display(item.notes),
            "Inventory Amount": quantity(item.inventory, item.unit),
        }
        for item in items.root
    ]
