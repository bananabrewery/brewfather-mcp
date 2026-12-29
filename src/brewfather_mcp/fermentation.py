"""Descriptive fermentation signals, kept separate for each sensor stream."""

import math
from collections import defaultdict
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel

from .types.analysis import BatchReference
from .types.brewtracker import BatchReading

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
    series: Series, invalid: set[int], report: FermentationReport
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


def _stream(key: tuple, rows: list[BatchReading], report: FermentationReport) -> Stream:
    alerts = defaultdict(list)
    bad_sg = set()

    def series(field: str) -> Series:
        grouped = defaultdict(set)
        for row in rows:
            value = getattr(row, field)
            if value is not None:
                grouped[row.time].add(value)
        result = []
        for t, values in sorted(grouped.items()):
            value = next(iter(values))
            if (
                len(values) > 1
                or not math.isfinite(value)
                or (field == "sg" and not 0.1 <= value <= 1.9)
                or (field == "ph" and not 0 <= value <= 14)
            ):
                alerts[f"conflicting_or_invalid_{field}"].append(t)
                if field == "sg":
                    bad_sg.add(t)
                continue
            result.append((t, value))
        return result

    sg = series("sg")
    temp = series("temp")
    gravity = _trend(sg)
    stability = _stability(sg, bad_sg, report)
    if key[1] == "anonymous" and key[0].casefold() != "manual" and sg:
        alerts["unidentified_sensor"].append(sg[-1][0])
        stability.stable = None
        stability.reason = "unidentified_sensor"
    for (t, a), (u, b) in pairwise(sg):
        if u - t > report.max_gap_hours * HOUR:
            alerts["sg_gap"].append(u)
        if round(b - a, 8) > 0.003:
            alerts["sg_rise"].append(u)
        if u - t <= HOUR and round(abs(b - a), 8) >= 0.010:
            alerts["sg_jump"].append(u)
    for (t, a), (u, b) in pairwise(temp):
        if u - t <= HOUR and abs(b - a) >= 3:
            alerts["temperature_jump"].append(u)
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
    return Stream(
        reading_type=key[0],
        source_field=key[1],
        source=key[2],
        readings=len(rows),
        gravity=gravity,
        temperature_c=_trend(temp),
        ph=_trend(series("ph")),
        apparent_attenuation_pct=attenuation,
        sg_above_target=delta,
        stability=stability,
        alerts=[
            Alert(reason=reason, count=len(times), latest_ms=max(times))
            for reason, times in sorted(alerts.items())
        ],
    )


def analyze(
    batch: BatchReference,
    rows: list[BatchReading],
    as_of_ms: int,
    window_hours: int,
    max_gap_hours: int,
    sg_tolerance: float,
) -> FermentationReport:
    target = batch.fg if batch.fg is not None else getattr(batch.recipe, "fg", None)
    report = FermentationReport(
        batch_id=batch.id,
        as_of_ms=as_of_ms,
        measured_og=batch.measured_og,
        target_fg=target,
        window_hours=window_hours,
        max_gap_hours=max_gap_hours,
        sg_tolerance=sg_tolerance,
        streams=[],
    )
    groups = defaultdict(list)
    for row in rows:
        field = next(
            (k for k in ("device_id", "id", "name") if getattr(row, k)), "anonymous"
        )
        source = getattr(row, field, None) if field != "anonymous" else None
        groups[row.type, field, source].append(row)
    report.streams = [_stream(key, group, report) for key, group in groups.items()]
    return report
