"""Demand's day and year with productive use in it.

Block 3's day by customer class (`daily_by_class_kw`) holds the households, the public buildings and
electric cooking for years 1 and 5, and adds up to the day block 3 reports. The productive load is
block 4's, which runs after block 3, so it was in Supply's load and never in Demand's day. This view
adds it as its own class: block 4's productive P50 averaged over the year's days, from the hourly
table block 6 sizes on (`load_8760.parquet`), so the stacked day is the community's whole demand,
the load Supply serves before block 3's safety margin. Both years come with one ceiling for one
y-axis.

Computed on request from the stored outputs; nothing is stored and no number moves.
"""

from __future__ import annotations

import io
from collections.abc import Mapping
from typing import Any

import numpy as np

VERSION = 2
PRODUCTIVE = "productive use"
YEARS = (("year1", 1), ("year5", 5))
HOURS = 24
BASIS = (
    "The average day of each year at the median draw, by customer class: the households, the "
    "public buildings and electric cooking as the demand model gives them, and productive use "
    "as the productive model gives it to Supply, its seasons averaged over the year. Together "
    "they are the load Supply serves, before the safety margin."
)
NO_PRODUCTIVE = (
    "This run stored no productive load beside its demand, so the day shows the households, "
    "the public buildings and cooking only."
)


def productive_days(load: bytes) -> dict[int, list[float]]:
    """Block 4's productive load (kW), each year's 8,760 hours averaged into one day."""
    import pyarrow.parquet as pq

    table = pq.read_table(io.BytesIO(load), columns=["year", "productive_kw"])
    years = np.asarray(table.column("year").to_numpy(), dtype=np.int64)
    kw = np.asarray(table.column("productive_kw").to_numpy(), dtype=np.float64)
    out: dict[int, list[float]] = {}
    for y in sorted(set(years.tolist())):
        series = kw[years == y]
        if series.size % HOURS:
            continue
        out[int(y)] = [float(v) for v in series.reshape(-1, HOURS).mean(axis=0)]
    return out


def day(
    result: Mapping[str, Any],
    load: bytes | None,
    bundle: str | None = None,
    breakdown: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The day by class for years 1 and 5 of one bundle's demand (block 3's result for it),
    productive use among the classes where block 4 stored it, with each class's kWh a day and
    one ceiling for both years. Block 4's productive load is the run's own, whatever the
    bundle shown. `breakdown` is the additions for the same days
    (`demand_breakdown.day_parts`): productive use's two parts, the businesses and the
    household entrepreneurs, and the end uses, or why the run has none."""
    classes = result.get("daily_by_class_kw") or {}
    prod = productive_days(load) if load else {}
    years: dict[str, dict[str, list[float]]] = {}
    for key, y in YEARS:
        got = {str(k): [float(v) for v in vals] for k, vals in (classes.get(key) or {}).items()}
        if not got:
            continue
        p = prod.get(y)
        if p is not None and any(v > 0 for v in p):
            got[PRODUCTIVE] = p
        years[key] = {k: [round(v, 6) for v in vals] for k, vals in got.items()}
    totals = {
        key: [round(float(sum(col)), 6) for col in zip(*c.values(), strict=True)]
        for key, c in years.items()
    }
    kwh_day = {
        key: {k: round(float(sum(vals)), 3) for k, vals in c.items()} for key, c in years.items()
    }
    included = any(PRODUCTIVE in c for c in years.values())
    return {
        "version": VERSION,
        "bundle": bundle,
        "unit": "kW",
        "basis": BASIS if included or not years else f"{BASIS} {NO_PRODUCTIVE}",
        "years": years,
        "total_kw": totals,
        "kwh_day": kwh_day,
        # one ceiling for both years' charts (one y-axis for years 1 and 5)
        "y_max_kw": round(max((max(t) for t in totals.values() if t), default=0.0), 6),
        "productive": {
            "included": included,
            "class": PRODUCTIVE,
            "source": "the productive model's load at the median draw, as Supply serves it",
        },
        "breakdown": dict(breakdown) if breakdown is not None else None,
    }
