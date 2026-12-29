# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
"""Shared recipe formatting utilities."""

from brewfather_mcp.types import RecipeDetail
from brewfather_mcp.units import FERMENTABLE_UNIT, HOP_UNIT, addition_time_unit


def display(value, fallback="N/A") -> str:
    if value is None:
        value = fallback
    return "N/A" if value is None else str(value)


def measurement_display(measured: float | None, target: float | None, unit: str = "") -> str:
    """Label a fallback estimate and preserve a measured zero."""
    if measured is not None:
        return f"{measured}{unit}"
    return "N/A" if target is None else f"{target}{unit} (target)"


def quantity(value, unit: str | None) -> str:
    if value is None:
        return "N/A"
    if unit in {"%", "°C", "°P"}:
        return f"{value}{unit}"
    return f"{value} {unit or '(unit unspecified)'}"


def duration(time, unit, use=None, is_days=False) -> str:
    if time is None:
        return "N/A"
    return f"{time:g} {addition_time_unit(unit, use, is_days)}"


def format_recipe_details(recipe: RecipeDetail, section_title: str = "RECIPE DETAILS") -> str:
    """Format recipe details into a comprehensive string representation.
    
    Args:
        recipe: The RecipeDetail object to format
        section_title: Optional title for the section (used in batch output)
    
    Returns:
        Formatted string with complete recipe information
    """
    # Basic recipe info
    created_date = "N/A"
    last_modified = "N/A"
    if recipe.created:
        created_date = recipe.created.to_datetime().strftime("%Y-%m-%d %H:%M:%S")
    if recipe.timestamp:
        last_modified = recipe.timestamp.to_datetime().strftime("%Y-%m-%d %H:%M:%S")
    
    formatted_response = f"""Recipe: {recipe.name}
Author: {display(recipe.author)}
Type: {display(recipe.type)}
Created: {created_date}
Last Modified: {last_modified}
Public: {recipe.public if recipe.public is not None else 'N/A'}
Tags: {', '.join(map(str, recipe.tags)) if recipe.tags else 'None'}

Style Information:
-----------------
Name: {recipe.style.name if recipe.style else 'N/A'}
Category: {display(recipe.style.category) if recipe.style else 'N/A'}
Type: {display(recipe.style.type) if recipe.style else 'N/A'}
Style Guide: {display(recipe.style.style_guide) if recipe.style else 'N/A'}
Conformity: {display(recipe.style_conformity)}

Specifications:
--------------
Batch Size: {quantity(recipe.batch_size, 'L')}
Boil Size: {quantity(recipe.boil_size, 'L')}
Boil Time: {quantity(recipe.boil_time, 'minutes')}
Brewhouse Efficiency: {quantity(recipe.efficiency, '%')}
Mash Efficiency: {quantity(recipe.mash_efficiency, '%')}
Original Gravity: {display(recipe.og)} ({quantity(recipe.og_plato, '°P')})
Final Gravity: {display(recipe.fg)}
Estimated Final Gravity: {display(recipe.fg_estimated)}
IBU: {display(recipe.ibu)} (Formula: {display(recipe.ibu_formula)})
Color: {quantity(recipe.color, 'SRM')}
ABV: {quantity(recipe.abv, '%')}
Attenuation: {quantity(recipe.attenuation, '%')}
BU:GU Ratio: {display(recipe.bu_gu_ratio)}
Carbonation: {quantity(recipe.carbonation, 'volumes')}
Carbonation Temperature: {quantity(recipe.carbonation_temp, '°C')}
Priming Sugar Equivalent: {quantity(recipe.priming_sugar_equiv, 'g')}
Pre-Boil Gravity: {display(recipe.pre_boil_gravity)}
Post-Boil Gravity: {display(recipe.post_boil_gravity)}

Process Details:
---------------
FG Formula: {display(recipe.fg_formula)}
Primary Temp: {quantity(recipe.primary_temp, '°C')}
First Wort Gravity: {display(recipe.first_wort_gravity)}
Diastatic Power: {display(recipe.diasmatic_power)}
Hopstand Temp: {quantity(recipe.avg_weighted_hopstand_temp, '°C')}
Dry Hop Rate: {quantity(recipe.sum_dry_hop_per_liter, 'g/L')}

Ingredient Totals:
-----------------
Total Fermentables: {quantity(recipe.fermentables_total_amount, FERMENTABLE_UNIT)}
Total Hops: {quantity(recipe.hops_total_amount, HOP_UNIT)}

Equipment Profile:
----------------
Name: {recipe.equipment.name if recipe.equipment else 'N/A'}

Fermentables:
------------
"""
    for ferm in recipe.fermentables:
        formatted_response += f"{ferm.name}: {quantity(ferm.amount, FERMENTABLE_UNIT)} ({quantity(ferm.percentage, '%')}) - {display(ferm.type)}"
        if ferm.use:
            formatted_response += f" ({ferm.use})"
        if ferm.time is not None:
            formatted_response += f" for {duration(ferm.time, ferm.time_unit, ferm.use, ferm.time_is_days)}"
        formatted_response += "\n"

    formatted_response += "\nHops Schedule:\n-------------\n"
    for hop in recipe.hops:
        formatted_response += f"{hop.name}: {quantity(hop.amount, HOP_UNIT)} ({quantity(hop.alpha, '%')} AA) - {display(hop.use)}"
        if hop.time is not None:
            formatted_response += f" for {duration(hop.time, hop.time_unit, hop.use, hop.time_is_days)}"
        if hop.temp is not None:
            formatted_response += f" @ {hop.temp:g}°C"
        formatted_response += "\n"

    formatted_response += "\nYeast:\n------\n"
    for yeast in recipe.yeasts:
        formatted_response += f"{yeast.name} ({display(yeast.laboratory)}) - {quantity(yeast.amount, yeast.unit)}\n"
        formatted_response += f"Form: {display(yeast.form)}, Attenuation: {quantity(yeast.attenuation, '%')}\n"

    if recipe.miscs:
        formatted_response += "\nMiscellaneous:\n-------------\n"
        for misc in recipe.miscs:
            formatted_response += f"{misc.name}: {quantity(misc.amount, misc.unit)} - {display(misc.use)}"
            if misc.time is not None:
                formatted_response += f" @ {duration(misc.time, misc.time_unit, misc.use, misc.time_is_days)}"
            formatted_response += "\n"

    # Add boil steps if available
    if recipe.boil_steps:
        formatted_response += "\nBoil Schedule:\n-------------\n"
        for step in recipe.boil_steps:
            formatted_response += f"@ {step.time} min: {step.name}\n"
    
    # Add mash profile if available
    if recipe.mash:
        formatted_response += "\nMash Profile:\n------------\n"
        formatted_response += f"Name: {display(recipe.mash.name)}\n"
        for i, step in enumerate(recipe.mash.steps, 1):
            formatted_response += f"Step {i}: {step.type} - {step.step_temp}°C for {step.step_time:g} min"
            if step.ramp_time is not None:
                formatted_response += f" (ramp: {step.ramp_time} min)"
            formatted_response += "\n"
    
    if recipe.water:
        formatted_response += "\nWater Profile:\n-------------\n"
        formatted_response += f"Source Water: {display(recipe.water.source.name) if recipe.water.source else 'N/A'}\n"
        formatted_response += f"Mash pH: {display(recipe.water.mash_ph)}\n"
        if recipe.water.acid_ph_adjustment is not None:
            formatted_response += f"Acid pH Adjustment: {recipe.water.acid_ph_adjustment}\n"
        
        for label, profile in (
            ("Source", recipe.water.source),
            ("Target", recipe.water.target),
            ("Total", recipe.water.total),
        ):
            if profile:
                formatted_response += f"\n{label} Profile (ppm):\n"
                formatted_response += (
                    f"Ca: {display(profile.calcium)} Mg: {display(profile.magnesium)} "
                    f"Na: {display(profile.sodium)} Cl: {display(profile.chloride)} "
                    f"SO4: {display(profile.sulfate)} HCO3: {display(profile.bicarbonate)}\n"
                )

        ma = recipe.water.mash_adjustments
        if ma:
            salts = {
                "CaCl2": ma.calcium_chloride, "CaSO4": ma.calcium_sulfate,
                "MgSO4": ma.magnesium_sulfate, "NaCl": ma.sodium_chloride,
                "NaHCO3": ma.sodium_bicarbonate,
            }
            if any(value is not None for value in salts.values()):
                formatted_response += "\nMash Adjustments (g):\n"
                for name, value in salts.items():
                    if value is not None:
                        formatted_response += f"{name}: {value}g\n"

    if recipe.fermentation:
        formatted_response += "\nFermentation Schedule:\n--------------------\n"
        formatted_response += f"Profile: {display(recipe.fermentation.name)}\n"
        for i, step in enumerate(recipe.fermentation.steps, 1):
            formatted_response += f"Step {i}: {step.type} - {step.step_temp}°C for {step.step_time:g} days"
            if step.actual_time is not None:
                formatted_response += f" ({step.actual_time:g} h from start)"
            if step.ramp is not None:
                formatted_response += f" (ramp: {step.ramp:g} days)"
            formatted_response += "\n"

    if recipe.notes:
        formatted_response += f"\nNotes:\n------\n{recipe.notes}\n"
        
    # Add efficiency calculations if available
    if recipe.rb_ratio is not None:
        formatted_response += "\nAdvanced Calculations:\n---------------------\n"
        formatted_response += f"RB Ratio: {recipe.rb_ratio}\n"
        if recipe.total_gravity is not None:
            formatted_response += f"Total Gravity: {recipe.total_gravity}\n"
        if recipe.extra_gravity is not None:
            formatted_response += f"Extra Gravity: {recipe.extra_gravity}\n"
    
    # Add version and metadata
    formatted_response += "\nMetadata:\n---------\n"
    formatted_response += f"Recipe ID: {recipe.id}\n"
    formatted_response += f"Version: {display(recipe.version)}\n"
    formatted_response += f"Revision: {display(recipe.rev)}\n"
    if recipe.search_tags:
        formatted_response += f"Search Tags: {', '.join(recipe.search_tags)}\n"
    
    return formatted_response
