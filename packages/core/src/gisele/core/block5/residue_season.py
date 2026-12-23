"""The seasonal residue limit, behind `block5.residue_seasonal`: crop residue arrives at harvest,
waits in a store and expires, so the gasifier's fuel is a stock by day and not a yearly total.

- **Release.** Each crop's year of residue arrives as one pulse at its GGCMI Phase 3 maturity
  day (maturity read as collection-ready harvest, D). The date is attached to each MapSPAM cell
  and crop before anything is added up: a cohort is one crop and one maturity day, never an
  average of December and January days, never every crop on maize's date.
- **The calendar.** GGCMI Phase 3 (Jaegermeyr et al. 2021, Zenodo 5062513, CC BY 4.0), the
  rainfed files the mirror holds. Three transfers are explicit, each D: the rainfed calendar
  stands for a crop's whole MapSPAM production; pearl and small millet take GGCMI's one millet
  calendar; rice takes its first season. A cell whose crop has no calendar cell over it is not
  evaluated, with its reason, and its residue is not in the seasonal fuel: never an invented
  date.
- **Storage.** A cohort is usable from the start of its arrival day and unusable from the start
  of the same date `residue_storage_months` calendar months later (six, D), clipped to the
  month's end where the month is shorter, which the cohort records. Cohorts stay separate, so
  adding them up never extends one's life. No storage loss rate is researched: this is the
  zero-loss scenario (D), named wherever the limit shows.
- **Opening stock.** Declared, never a free annual grant. `steady` (D): the design year repeats,
  so a cohort released late in the year is the one burnt early in the next, carried across 1
  January with its own expiry (each cohort's mass counts once a year). `zero`: the
  commissioning year, with no stock before the first release.
- **Days.** The design year is 365 days, day d is its hours 24d to 24d + 23, and a reference
  non-leap year (2025, then 2026 for an expiry past December) sets the month lengths. A
  maturity day of 366 is read as day 365, which the cohort records.
- **What is checked**. A MapSPAM cell's date comes from the one GGCMI cell of its crop that contains
  its centre, and that cell's maturity day must be a finite whole day from 1 to 366. No containing
  cell, more than one, or a day outside that is not evaluated with its reason, never clipped to a
  date. Masses and kWh keep full precision (rounding is for display only), and the cohorts and the
  residue not evaluated add up to the reading's annual physical residue, or the reading fails.

Dung keeps its annual budget: fresh dung is not stored for six months under the residue rule, and a
chronological biogas mode needs a gas holder, which comes later.
"""

from __future__ import annotations

import calendar
import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from pydantic import BaseModel

from gisele.core.fuel_stock import DAYS, OPENINGS
from gisele.core.params import Param, param
from gisele.core.types import Tag

DESIGN = "GISEle's seasonal residue design"
PLACEHOLDER = f"{DESIGN}: a placeholder (D) until it is validated"
REFERENCE_YEAR = 2025  # a non-leap year; an expiry past December falls in 2026, also non-leap
# GGCMI's grid is half a degree: a MapSPAM cell takes the calendar cell its centre lies in
CALENDAR_HALF_DEG = 0.25 + 1e-6
# the GGCMI calendar each MapSPAM cereal takes (rainfed files only in the mirror)
CALENDAR_CROP = {"maize": "maize", "rice": "rice", "sorghum": "sorghum", "millet": "millet"}
TRANSFERS = (
    "the rainfed GGCMI calendar stands for each crop's whole MapSPAM production (D)",
    "pearl and small millet take GGCMI's one millet calendar (D)",
    "rice takes GGCMI's first rice season (D)",
)
LOSS = "the zero-loss scenario (D): no storage loss rate is researched"
# the conservation check's relative tolerance: float summation order, never a rounding
CONSERVATION_REL = 1e-9
NO_CELL = "no GGCMI calendar cell over these MapSPAM cells"
NO_CALENDAR = "the GGCMI calendar is not in the catalogue for this country"
NOT_UNIQUE = (
    "more than one GGCMI calendar cell of this crop contains these MapSPAM cells' centres, so "
    "the containing cell is not unique"
)

PARAMS: dict[str, Param] = {
    "residue_seasonal": param(
        True,
        None,
        "Seasonal residue limit, read only with the biomass reading on, provisional "
        "and on by default. On, each crop's residues arrive at its harvest and keep for "
        "a set time, and the gasifier burns only what has arrived and not yet spoiled. "
        "Off, the gasifier may burn its year of residues at any time. Its sources and "
        "why it is on are in the methods record sources-on-by-default",
    ),
    "residue_storage_months": param(
        6,
        "months",
        f"{PLACEHOLDER}: a cohort of residue is usable from its arrival day and unusable from "
        "the same date six calendar months later, clipped to the month's end",
    ),
    "residue_opening": param(
        "steady",
        None,
        f"{PLACEHOLDER}: 'steady', the design year repeats and each cohort released late in "
        "the year is carried across 1 January with its own expiry; 'zero', the commissioning "
        "year, with no stock before the first release",
    ),
}


class ResidueCohort(BaseModel):
    """One crop's residue released on one day: its mass, its life, its electricity, at full
    precision (a page rounds them for display)."""

    crop: str
    maturity_day: int  # GGCMI's day of the year, 1 to 366
    released: str  # MM-DD of the reference year
    expires: str  # MM-DD, the first day it can no longer be used
    release_index: int  # the design year's day, 0 to 364
    usable_days: int  # from its release to its expiry
    clipped: bool  # the expiry clipped to a shorter month's end, or day 366 read as 365
    cereal_t: float
    residue_t: float
    kwh: float
    cells: int  # the MapSPAM cells it gathers


class ResidueSeason(BaseModel):
    """The residues as cohorts: what the gasifier's fuel is by season. `status` is "computed" when
    at least one cohort has a checked date, else "not_evaluated" with its `reason`: no residue is
    then in the seasonal fuel."""

    status: str = "computed"
    reason: str | None = None
    cohorts: list[ResidueCohort]
    kwh_year: float  # the cohorts' total at full precision, the seasonal case's year of fuel
    not_evaluated: list[dict[str, Any]]  # crop, residue t and kWh with no calendar, and why
    storage_months: int
    opening: str
    loss: str
    calendar: str  # the calendar's dataset and version
    transfers: list[str]
    tag: Tag = Tag.PROXY
    note: str


def day_problem(maturity_day: Any) -> str | None:
    """Why a calendar cell's maturity day cannot date a cohort, or None when it can: GGCMI's days
    are whole days from 1 to 366."""
    try:
        d = float(maturity_day)
    except (TypeError, ValueError):
        return f"its GGCMI maturity day {maturity_day!r} is not a number"
    if not np.isfinite(d):
        return "its GGCMI calendar cell has no maturity day (not finite)"
    if d != round(d):
        return f"its GGCMI maturity day {d:g} is not a whole day"
    if not 1 <= d <= DAYS + 1:
        return f"its GGCMI maturity day {d:g} is outside 1 to 366"
    return None


def release_index(maturity_day: int) -> tuple[int, bool]:
    """The design year's day (0 to 364) a GGCMI maturity day (1 to 366) releases on, and
    whether day 366 was read as day 365. Anything else fails, never clipped to a date."""
    why = day_problem(maturity_day)
    if why is not None:
        raise ValueError(f"a maturity day is a whole day from 1 to 366: {why}")
    d = round(float(maturity_day))
    return (min(d, DAYS) - 1, d > DAYS)


def calendar_day(
    kcal: tuple[np.ndarray, np.ndarray, np.ndarray] | None, lon: float, lat: float
) -> tuple[int | None, str | None]:
    """The maturity day of the one GGCMI cell of a crop that contains a MapSPAM cell's centre,
    or None and the reason it is not evaluated: no calendar cell over it, more than one, or a
    day that is not a finite whole day from 1 to 366."""
    if kcal is None or not len(kcal[0]):
        return None, NO_CELL
    inside = (np.abs(kcal[0] - lon) <= CALENDAR_HALF_DEG) & (
        np.abs(kcal[1] - lat) <= CALENDAR_HALF_DEG
    )
    hits = np.flatnonzero(inside)
    if len(hits) == 0:
        return None, NO_CELL
    if len(hits) > 1:
        return None, NOT_UNIQUE
    day = kcal[2][int(hits[0])]
    why = day_problem(day)
    if why is not None:
        return None, why
    return round(float(day)), None


def expiry(release: int, months: int) -> tuple[int, bool]:
    """The days a cohort released on design-year day `release` is usable, and whether its
    expiry was clipped to a shorter month's end: usable from the start of its arrival date,
    unusable from the start of the same date `months` calendar months later."""
    if not 1 <= int(months) <= 12:
        raise ValueError(f"a residue keeps 1 to 12 months, not {months}")
    start = dt.date(REFERENCE_YEAR, 1, 1) + dt.timedelta(days=int(release))
    m = start.month - 1 + int(months)
    year, month = start.year + m // 12, m % 12 + 1
    last = calendar.monthrange(year, month)[1]
    end = dt.date(year, month, min(start.day, last))
    return (end - start).days, start.day > last


def mmdd(index: int) -> str:
    """The reference year's MM-DD of a design-year day (wrapping into the next year)."""
    d = dt.date(REFERENCE_YEAR, 1, 1) + dt.timedelta(days=int(index) % DAYS)
    return f"{d.month:02d}-{d.day:02d}"


def build_season(
    spam: Mapping[str, np.ndarray],
    weight: np.ndarray,
    cereals: Mapping[str, Sequence[str]],
    calendar_rows: Mapping[str, Sequence[Any]] | None,
    calendar_source: str,
    ratios: Mapping[str, float],
    recoverable: float,
    kg_per_kwh: float,
    p: Mapping[str, Param],
    annual_residue_t: float | None = None,
) -> tuple[ResidueSeason, list[str]]:
    """The residues as cohorts: each MapSPAM cell's crops, at the weight of the cell in the
    disk, take the maturity day of the one GGCMI cell their centre lies in, then cells and
    crops with one day are gathered into one cohort. `spam` holds the cells' `lon`, `lat` and
    crop columns, `calendar_rows` GGCMI's `crop`, `lon`, `lat` and `maturity_day`, and
    `annual_residue_t`, when given, the reading's annual physical residue, which the cohorts
    and the residue not evaluated must add up to."""
    warnings: list[str] = []
    months = round(float(p["residue_storage_months"].value))
    opening = str(p["residue_opening"].value)
    if opening not in OPENINGS:
        raise ValueError(f"residue_opening must be one of {OPENINGS}, not {opening!r}")
    lon, lat = np.asarray(spam["lon"], dtype=float), np.asarray(spam["lat"], dtype=float)
    cal: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    if calendar_rows:
        crop_col = np.asarray(list(calendar_rows.get("crop") or []), dtype=object)
        clon = np.asarray(calendar_rows.get("lon") or [], dtype=float)
        clat = np.asarray(calendar_rows.get("lat") or [], dtype=float)
        cday = np.asarray(calendar_rows.get("maturity_day") or [], dtype=float)
        for crop in set(CALENDAR_CROP.values()):
            sel = crop_col == crop
            cal[crop] = (clon[sel], clat[sel], cday[sel])
    groups: dict[tuple[str, int], dict[str, float]] = {}
    missing: dict[tuple[str, str], dict[str, float]] = {}
    physical_t = 0.0  # the annual physical residue the cohorts and the left-out must add to
    for crop, cols in cereals.items():
        tonnes = sum(np.asarray(spam[c], dtype=float) for c in cols) * weight
        kcal = cal.get(CALENDAR_CROP.get(crop, ""))
        for i in np.flatnonzero(tonnes > 0):
            residue_t = float(tonnes[i]) * float(ratios.get(crop, 0.0)) * recoverable
            physical_t += residue_t
            if calendar_rows:
                day, why = calendar_day(kcal, float(lon[i]), float(lat[i]))
            else:
                day, why = None, NO_CALENDAR
            if day is None:
                m = missing.setdefault(
                    (crop, why or NO_CELL), {"cereal_t": 0.0, "residue_t": 0.0, "cells": 0}
                )
                m["cereal_t"] += float(tonnes[i])
                m["residue_t"] += residue_t
                m["cells"] += 1
                continue
            g = groups.setdefault((crop, day), {"cereal_t": 0.0, "residue_t": 0.0, "cells": 0})
            g["cereal_t"] += float(tonnes[i])
            g["residue_t"] += residue_t
            g["cells"] += 1
    # full precision for the physical mass and the energy caps: rounding is for display only (two
    # cohorts of 0.06 kWh hand on 0.12, never 0.2)
    cohorts = []
    for (crop, day), g in sorted(groups.items(), key=lambda kv: (release_index(kv[0][1]), kv[0])):
        start, leap = release_index(day)
        usable, clipped = expiry(start, months)
        cohorts.append(
            ResidueCohort(
                crop=crop,
                maturity_day=day,
                released=mmdd(start),
                expires=mmdd(start + usable),
                release_index=start,
                usable_days=usable,
                clipped=clipped or leap,
                cereal_t=g["cereal_t"],
                residue_t=g["residue_t"],
                kwh=g["residue_t"] * 1000.0 / kg_per_kwh,
                cells=int(g["cells"]),
            )
        )
    not_evaluated: list[dict[str, Any]] = [
        {
            "crop": crop,
            "cereal_t": m["cereal_t"],
            "residue_t": m["residue_t"],
            "kwh": m["residue_t"] * 1000.0 / kg_per_kwh,
            "cells": int(m["cells"]),
            "reason": why,
        }
        for (crop, why), m in sorted(missing.items())
    ]
    for row in not_evaluated:
        warnings.append(
            f"the seasonal residue limit leaves out {round(row['residue_t'], 3):g} t of "
            f"{row['crop']} residue: {row['reason']}"
        )
    total = sum(c.kwh for c in cohorts)
    conserve(cohorts, not_evaluated, physical_t, kg_per_kwh, annual_residue_t)
    status = "computed" if cohorts else "not_evaluated"
    reason = (
        None
        if cohorts
        else "; ".join(sorted({str(r["reason"]) for r in not_evaluated}))
        or "no cereal residue in the disk"
    )
    season = ResidueSeason(
        status=status,
        reason=reason,
        cohorts=cohorts,
        kwh_year=total,
        not_evaluated=not_evaluated,
        storage_months=months,
        opening=opening,
        loss=LOSS,
        calendar=calendar_source,
        transfers=list(TRANSFERS),
        note=(
            "each crop's residue released at its GGCMI maturity day (a static, gap-filled "
            "growing period, not this year's observed harvest, and it can fall after the "
            "harvest a local calendar gives: disclosed, never repaired), usable for "
            f"{months} calendar months, in {LOSS}; the gasifier burns only what has arrived "
            "and not yet expired"
            + (
                ", carried across 1 January in the steady year"
                if opening == "steady"
                else ", with no stock before the first release (the commissioning year)"
            )
        ),
    )
    return season, warnings


def conserve(
    cohorts: Sequence[ResidueCohort],
    not_evaluated: Sequence[Mapping[str, Any]],
    physical_t: float,
    kg_per_kwh: float,
    annual_residue_t: float | None = None,
) -> None:
    """Rounding can never create or lose fuel."""
    mass = sum(c.residue_t for c in cohorts) + sum(float(r["residue_t"]) for r in not_evaluated)
    kwh = sum(c.kwh for c in cohorts) + sum(float(r["kwh"]) for r in not_evaluated)
    budgets = [physical_t] + ([float(annual_residue_t)] if annual_residue_t is not None else [])
    for budget in budgets:
        if not np.isfinite(budget):
            continue
        tol = CONSERVATION_REL * max(abs(budget), 1.0)
        if abs(mass - budget) > tol:
            raise ValueError(
                f"the residue cohorts and the residue left out hold {mass!r} t, not the "
                f"annual {budget!r} t: the seasonal limit must conserve the residue"
            )
        if abs(kwh - budget * 1000.0 / kg_per_kwh) > tol * 1000.0 / kg_per_kwh:
            raise ValueError(
                f"the residue cohorts and the residue left out hold {kwh!r} kWh, not the "
                f"annual {budget * 1000.0 / kg_per_kwh!r} kWh"
            )
