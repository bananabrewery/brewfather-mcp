"""Descriptive fermentation signals, kept separate for each sensor stream."""

import math
from collections import defaultdict
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel

from .types.analysis import BatchReference
from .types.batch import BatchDetail
from .types.brewtracker import BatchReading
from .types.history import HistoricalBatch

HOUR = 3_600_000
type Series = list[tuple[int, float]]


class Trend(BaseModel):
    samples: int
    first_ms: int
    latest_ms: int
    first: float
    latest: float
    minimum: float
    maximum: float
    change: float | None
    average_change_per_day: float | None


class Stability(BaseModel):
    stable: bool | None
    reason: Literal[
        "no_sg",
        "unidentified_sensor",
        "stale",
        "insufficient_span",
        "too_few_samples",
        "conflicting_or_invalid_sg",
        "gap",
        "within_tolerance",
        "outside_tolerance",
    ]
    samples: int = 0
    span_hours: float = 0
    range_sg: float | None = None
    largest_gap_hours: float | None = None


class Alert(BaseModel):
    reason: str
    count: int
    latest_ms: int


class Stream(BaseModel):
    reading_type: str
    source: str | None
    source_field: str
    readings: int
    gravity: Trend | None
    temperature_c: Trend | None
    ph: Trend | None
    apparent_attenuation_pct: float | None
    sg_above_target: float | None
    stability: Stability
    alerts: list[Alert]


class FermentationReport(BaseModel):
    batch_id: str
    as_of_ms: int
    measured_og: float | None
    target_fg: float | None
    target_fg_source: Literal["estimatedFg", "fg", "recipe.fg"] | None
    window_hours: int
    max_gap_hours: int
    sg_tolerance: float
    streams: list[Stream]
    note: str = "Stability describes recorded gravity only. Verify sensor accuracy and fermentation separately."


def _trend(series: Series) -> Trend | None:
    if not series:
        return None
    start, first = series[0]
    end, last = series[-1]
    values = [v for _, v in series]
    change = round(last - first, 8) if end > start else None
    return Trend(
        samples=len(series),
        first_ms=start,
        latest_ms=end,
        first=first,
        latest=last,
        minimum=min(values),
        maximum=max(values),
        change=change,
        average_change_per_day=round((last - first) * 24 * HOUR / (end - start), 6)
        if end > start
        else None,
    )


def _stability(
    series: Series, invalid: list[int], report: FermentationReport
) -> Stability:
    if not series:
        return Stability(stable=None, reason="no_sg")
    latest = series[-1][0]
    cutoff = latest - report.window_hours * HOUR
    # Keep one sample on or before the window boundary to prove the full span.
    start = len(series) - 1
    while start > 0 and series[start][0] > cutoff:
        start -= 1
    window = series[start:]
    values = [v for _, v in window]
    spread = Decimal(str(max(values))) - Decimal(str(min(values)))
    gaps = [(b[0] - a[0]) / HOUR for a, b in pairwise(window)]
    stats = dict(
        samples=len(window),
        span_hours=(latest - window[0][0]) / HOUR,
        range_sg=float(spread),
        largest_gap_hours=max(gaps, default=None),
    )
    reason = None
    if report.as_of_ms - latest > report.max_gap_hours * HOUR:
        reason = "stale"
    elif any(t >= window[0][0] for t in invalid):
        reason = "conflicting_or_invalid_sg"
    elif window[0][0] > cutoff:
        reason = "insufficient_span"
    elif len(window) < 3:
        reason = "too_few_samples"
    elif max(gaps) > report.max_gap_hours:
        reason = "gap"
    if reason:
        return Stability(stable=None, reason=reason, **stats)
    stable = spread <= Decimal(str(report.sg_tolerance))
    return Stability(
        stable=stable,
        reason="within_tolerance" if stable else "outside_tolerance",
        **stats,
    )


def source_key(row: BatchReading) -> tuple[str, str, str | None]:
    for field in ("device_id", "id", "name"):
        if (value := getattr(row, field)) and value.strip():
            return row.type, field, value
    return row.type, "anonymous", None


def unidentified(key: tuple) -> bool:
    return key[1] == "anonymous" and key[0].casefold() != "manual"


def clean_series(rows: list[BatchReading], field: str) -> tuple[Series, list[int]]:
    """Collapse a sorted metric in one pass. A conflict rejects that whole timestamp."""
    samples: Series = []
    rejected: list[int] = []
    for row in rows:
        t, value = row.time, getattr(row, field)
        if value is None or (rejected and rejected[-1] == t):
            continue
        if samples and samples[-1][0] == t:
            if samples[-1][1] != value:
                samples.pop()
                rejected.append(t)
        elif (
            not math.isfinite(value)
            or (field == "sg" and not 0.1 <= value <= 1.9)
            or (field == "ph" and not 0 <= value <= 14)
        ):
            rejected.append(t)
        else:
            samples.append((t, value))
    return samples, rejected


def _stream(key: tuple, rows: list[BatchReading], report: FermentationReport) -> Stream:
    alerts = defaultdict(list)

    def series(field: str) -> Series:
        values, rejected = clean_series(rows, field)
        if rejected:
            alerts[f"conflicting_or_invalid_{field}"] = rejected
        return values

    sg = series("sg")
    bad_sg = alerts.get("conflicting_or_invalid_sg", [])
    gravity = _trend(sg)
    stability = _stability(sg, bad_sg, report)
    if unidentified(key) and sg:
        alerts["unidentified_sensor"].append(sg[-1][0])
        stability.stable = None
        stability.reason = "unidentified_sensor"
    for (t, a), (u, b) in pairwise(sg):
        if u - t > report.max_gap_hours * HOUR:
            alerts["sg_gap"].append(u)
        delta = round(b - a, 8)
        if delta > 0.003:
            alerts["sg_rise"].append(u)
        if u - t <= HOUR and abs(delta) >= 0.010:
            alerts["sg_jump"].append(u)
    if stability.reason == "stale":
        alerts["stale_sg"].append(sg[-1][0])
    attenuation = delta = None
    og = report.measured_og
    if gravity and og is not None and 1 < og <= 1.9:
        attenuation = round(100 * (og - gravity.latest) / (og - 1), 2)
        if gravity.latest > og:
            alerts["sg_above_measured_og"].append(gravity.latest_ms)
    if gravity and report.target_fg is not None:
        delta = round(gravity.latest - report.target_fg, 6)
    # Release each metric before allocating the next full time series.
    del sg
    temp = series("temp")
    for (t, a), (u, b) in pairwise(temp):
        if u - t <= HOUR and round(abs(b - a), 8) >= 3:
            alerts["temperature_jump"].append(u)
    temperature = _trend(temp)
    del temp
    return Stream(
        reading_type=key[0],
        source_field=key[1],
        source=key[2],
        readings=len(rows),
        gravity=gravity,
        temperature_c=temperature,
        ph=_trend(series("ph")),
        apparent_attenuation_pct=attenuation,
        sg_above_target=delta,
        stability=stability,
        alerts=[
            Alert(reason=reason, count=len(times), latest_ms=max(times))
            for reason, times in sorted(alerts.items())
        ],
    )


def gravity_target(
    batch: BatchReference | BatchDetail | HistoricalBatch, field: Literal["og", "fg"]
) -> tuple[str | None, float | None]:
    """Resolve the same target in the detail view and in live sensor analysis."""
    targets = (
        (f"estimated{field.title()}", getattr(batch, f"estimated_{field}", None)),
        (field, getattr(batch, field, None)),
        (f"recipe.{field}", getattr(batch.recipe, field, None)),
    )
    return next(
        (
            (key, value)
            for key, value in targets
            if value is not None and 0.1 <= value <= 1.9
        ),
        (None, None),
    )


def analyze(
    batch: BatchReference,
    rows: list[BatchReading],
    as_of_ms: int,
    window_hours: int,
    max_gap_hours: int,
    sg_tolerance: float,
) -> FermentationReport:
    source, target = gravity_target(batch, "fg")
    report = FermentationReport(
        batch_id=batch.id,
        as_of_ms=as_of_ms,
        measured_og=batch.measured_og,
        target_fg=target,
        target_fg_source=source,
        window_hours=window_hours,
        max_gap_hours=max_gap_hours,
        sg_tolerance=sg_tolerance,
        streams=[],
    )
    groups = defaultdict(list)
    for row in rows:
        groups[source_key(row)].append(row)
    for key, group in groups.items():
        group.sort(key=lambda row: row.time)
        report.streams.append(_stream(key, group, report))
    return report
