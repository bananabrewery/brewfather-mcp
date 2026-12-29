"""Compare recorded batches and aggregate only comparable measurements."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from heapq import nlargest
from math import fsum
from statistics import fmean
from typing import Literal, get_args

from pydantic import BaseModel

from .fermentation import gravity_target
from .types.batch import BatchDetail
from .types.history import HistoricalBatch, RecipeTargets

Grouping = Literal["month", "year", "none"]
Metric = Literal[
    "og_sg", "fg_sg", "abv_pct", "efficiency_pct", "mash_efficiency_pct", "batch_size_l"
]


@dataclass(slots=True)
class Observation:
    measured: float | None
    target: float | None
    target_source: str | None
    deviation: float | None


class BatchInfo(BaseModel):
    batch_id: str
    name: str | None
    status: str
    brew_date: date | None
    recipe_id: str | None
    recipe_name: str | None


class Performance(BatchInfo):
    metrics: dict[Metric, Observation]


class Comparison(BaseModel):
    first: Performance
    second: Performance
    measured_change: dict[Metric, float | None]


class Statistics(BaseModel):
    measured_count: int
    measured_mean: float | None
    paired_count: int
    mean_deviation: float | None
    mean_absolute_deviation_from_target: float | None


class Summary(BaseModel):
    batches: int
    measured_volume_l: float | None
    metrics: dict[Metric, Statistics]


class Period(Summary):
    period: str


class Exclusions(BaseModel):
    status: int = 0
    other_recipe: int = 0
    missing_date: int = 0
    outside_range: int = 0
    no_measurements: int = 0


class BrewingHistory(BaseModel):
    scanned: int
    excluded: Exclusions
    undated_included: int
    overall: Summary
    group_by: Grouping
    periods: list[Period]
    recent: list[BatchInfo]


def _difference(value: float | None, reference: float | None) -> float | None:
    return (
        round(value - reference, 8)
        if value is not None and reference is not None
        else None
    )


def _observe(
    measured: float | None, source: str | None, target: float | None
) -> Observation:
    return Observation(
        measured=measured,
        target=target,
        target_source=source if target is not None else None,
        deviation=_difference(measured, target),
    )


def _info(batch: HistoricalBatch) -> BatchInfo:
    brew_date = None
    if batch.brew_date is not None:
        brew_date = datetime.fromtimestamp(batch.brew_date // 1000, UTC).date()
    return BatchInfo(
        batch_id=batch.id,
        name=batch.name,
        status=batch.status,
        brew_date=brew_date,
        recipe_id=batch.recipe_id or (batch.recipe and batch.recipe.id),
        recipe_name=batch.recipe and batch.recipe.name,
    )


def abv_target(batch: HistoricalBatch | BatchDetail) -> tuple[str | None, float | None]:
    for source, value in (
        ("estimatedAbv", batch.estimated_abv),
        ("abv", batch.abv),
        ("recipe.abv", getattr(batch.recipe, "abv", None)),
    ):
        if value is not None and 0 <= value <= 100:
            return source, value
    return None, None


def _metrics(batch: HistoricalBatch) -> dict[Metric, Observation]:
    recipe = batch.recipe or RecipeTargets()
    return {
        "og_sg": _observe(batch.measured_og, *gravity_target(batch, "og")),
        "fg_sg": _observe(batch.measured_fg, *gravity_target(batch, "fg")),
        "abv_pct": _observe(batch.measured_abv, *abv_target(batch)),
        "efficiency_pct": _observe(
            batch.measured_efficiency, "recipe.efficiency", recipe.efficiency
        ),
        "mash_efficiency_pct": _observe(
            batch.measured_mash_efficiency,
            "recipe.mashEfficiency",
            recipe.mash_efficiency,
        ),
        "batch_size_l": _observe(
            batch.measured_batch_size, "recipe.batchSize", recipe.batch_size
        ),
    }


def compare(first: HistoricalBatch, second: HistoricalBatch) -> Comparison:
    left, right = _metrics(first), _metrics(second)
    return Comparison(
        first=Performance(**_info(first).model_dump(), metrics=left),
        second=Performance(**_info(second).model_dump(), metrics=right),
        measured_change={
            key: _difference(right[key].measured, value.measured)
            for key, value in left.items()
        },
    )


def _mean(values: list[float]) -> float | None:
    return round(fmean(values), 8) if values else None


def _statistics(observations: list[Observation]) -> Statistics:
    values = [o.measured for o in observations if o.measured is not None]
    deviations = [o.deviation for o in observations if o.deviation is not None]
    return Statistics(
        measured_count=len(values),
        measured_mean=_mean(values),
        paired_count=len(deviations),
        mean_deviation=_mean(deviations),
        mean_absolute_deviation_from_target=_mean([abs(d) for d in deviations]),
    )


def _summary(rows: list[dict[Metric, Observation]]) -> Summary:
    metrics = {key: _statistics([row[key] for row in rows]) for key in get_args(Metric)}
    volumes = [row["batch_size_l"].measured for row in rows]
    return Summary(
        batches=len(rows),
        metrics=metrics,
        measured_volume_l=round(fsum(v for v in volumes if v is not None), 8)
        if metrics["batch_size_l"].measured_count
        else None,
    )


def analyze(
    batches: list[HistoricalBatch],
    recipe_id: str | None,
    start: date | None,
    end: date | None,
    include_archived: bool,
    group_by: Grouping,
) -> BrewingHistory:
    excluded = Exclusions()
    rows = []
    groups = defaultdict(list)
    dated = []
    for batch in batches:
        if batch.status != "Completed" and not (
            include_archived and batch.status == "Archived"
        ):
            excluded.status += 1
            continue
        info = _info(batch)
        if recipe_id and recipe_id != info.recipe_id:
            excluded.other_recipe += 1
            continue
        day = info.brew_date
        if day is None:
            if start or end:
                excluded.missing_date += 1
                continue
        elif (start and day < start) or (end and day > end):
            excluded.outside_range += 1
            continue
        metrics = _metrics(batch)
        if all(o.measured is None for o in metrics.values()):
            excluded.no_measurements += 1
            continue
        rows.append(metrics)
        if day is not None:
            dated.append((batch.brew_date, batch.id, info))
            if group_by != "none":
                groups[day.isoformat()[: 7 if group_by == "month" else 4]].append(
                    metrics
                )

    return BrewingHistory(
        scanned=len(batches),
        excluded=excluded,
        undated_included=len(rows) - len(dated),
        overall=_summary(rows),
        group_by=group_by,
        periods=[
            Period(period=key, **_summary(group).model_dump())
            for key, group in sorted(groups.items())
        ],
        recent=[info for _, _, info in nlargest(5, dated)],
    )
