"""The community's demand by class and by end use, over the hours, the project's years and
the map, beside the loads the run sizes on and never an input to them.

One set of classes in every demand view: the day's, the households, electric cooking, the public
buildings and productive use, with productive use's two parts beside it, the businesses and the
household entrepreneurs. The day keeps splitting the households by service level and the public
buildings by kind.

What is stored, at run time, is only what the stored outputs don't already hold:

- block 3, `END_USE_FILE`: each bundle's P50 energy by service level and year, each level's
  end-use shares by month and the appliances behind them; `SHAPES_FILE`, the service levels'
  hourly shapes, which only weigh;
- block 3, `FACILITY_SHAPES_FILE`: the unrounded annual shape of each timing profile that the
  facility records name (`facility_loads`, which owns them), so a facility's year is kwh_day x 365 x
  shape, the public load's own arithmetic;
- block 4, `SUMMARY_FILE`: each bundle's kWh a year by class, productive use's parts and end
  use, and the household entrepreneurs' day by year; `SURFACE_FILE`, the heat map's 100 m
  squares with their customers and each class's spatial weight by bundle.

The hours of a year, the day and each square's kWh are computed on request from those and the
stored loads (`profile_8760.parquet`, `load_8760.parquet`). Every view adds up to its total to
the bit: an hour's parts are whole multiples of the float64 spacing of that hour's total, so
they sum back to it exactly in any order (`partition`). A run whose stored loads don't
reconcile stores `not_stored` with the reason, and the run goes on.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from gisele.api.demand_day import PRODUCTIVE
from gisele.api.household_types import BASKETS, COOLING, K_MIN, RAMP_SOURCE, blanked
from gisele.core.block3.profiles import tier_for_power
from gisele.core.lattice import CELL_M, cell_grid
from gisele.core.types import Tag

# 2: one set of classes with the day, the hours on request, RAMP's hours of use, an unallocated row,
# the release view, the facility records
VERSION = 2
END_USE_FILE = "demand_end_uses.json"
SHAPES_FILE = "demand_level_shapes.parquet"
FACILITY_SHAPES_FILE = "demand_facility_shapes.parquet"
SUMMARY_FILE = "demand_breakdown.json"
SURFACE_FILE = "demand_surface.json"

HOUSEHOLDS = "households"
COOKING = "electric cooking"
PUBLIC = "public"
CLASSES = (HOUSEHOLDS, COOKING, PUBLIC, PRODUCTIVE)
BUSINESSES = "businesses"
ENTREPRENEURS = "household entrepreneurs"
PRODUCTIVE_PARTS = (BUSINESSES, ENTREPRENEURS)
UNALLOCATED = "unallocated"
HOUSEHOLD_USES = (
    "lighting",
    "appliances",
    "cooling",
    "refrigeration",
    "water heating",
    UNALLOCATED,
)
PUBLIC_USE = "public services"
PRODUCTIVE_USE = "productive activities"
END_USES = (*HOUSEHOLD_USES, COOKING, PUBLIC_USE, PRODUCTIVE_USE)
# the heat map's classes: productive use is placed by its two parts
SURFACE_KEYS = (HOUSEHOLDS, COOKING, PUBLIC, BUSINESSES, ENTREPRENEURS)
HOURS = 8760
DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
# the run profile's hours by month (365 days, no leap day)
MONTH_OF_HOUR = np.repeat(np.arange(12), np.array(DAYS_IN_MONTH) * 24)

END_USE_LABEL = "estimated split by end use"
METHOD = (
    "Each service level's hourly load is split by the appliances of its RAMP tier, each "
    "weighed by units times rated power times its typical hours of use a day, cooling only in "
    "the months its regime cools; electric cooking keeps its own modelled load, and the public "
    "buildings and productive use keep their whole loads."
)
RAMP_INPUTS = (
    "RAMP household archetypes 1.0.0, the archetypes' own RAMP inputs "
    "(inputs_ramp_legacy_py.zip: each appliance's func_time and occasional_use), Stevanato "
    "2026, Zenodo doi 10.5281/zenodo.22832973, CC BY 4.0, retrieved 19 Nov 2026"
)
NOTE = (
    "Within a service level the shares are the same in every hour of a month; they are "
    "estimates, not appliance schedules. The toaster, iron and oven of tier 5 stay in "
    "appliances: electric cooking is only the separately modelled cooking load."
)
PLACEHOLDER_REASON = (
    "This run used placeholder hours of use, not the RAMP archetype library, so its "
    "households' load has no appliance basket to split by: it is all unallocated."
)
NO_WEIGHT_REASON = "An hour whose service levels carry no load leaves its households unallocated."
FACILITIES_NOT_STORED = (
    "Each public facility's day is kept when the study option to include every mapped public "
    "facility is on; this run has it off."
)

# Typical use a day of each appliance in the RAMP inputs behind the household archetypes, by
# tier: minutes of use a day (`func_time`) and the share of days it is used (`occasional_use`;
# the tier 5 iron on weekends only, 2 days in 7). The same in every latitude zone, cooling
# regime and month of the record's 1,200 household input files.
FRIDGE = "fridge"
DAILY_USE: dict[int, dict[str, tuple[float, float]]] = {
    1: {"light bulb": (120.0, 1.0), "phone charger": (240.0, 1.0)},
    2: {"light bulb": (120.0, 1.0), "radio": (60.0, 1.0), "phone charger": (240.0, 1.0)},
    3: {
        "light bulb": (120.0, 1.0),
        "radio": (60.0, 1.0),
        "TV": (90.0, 1.0),
        "phone charger": (240.0, 1.0),
    },
    4: {
        "light bulb": (120.0, 1.0),
        "radio": (60.0, 1.0),
        "stereo": (30.0, 0.5),
        "TV": (90.0, 1.0),
        "DVD": (60.0, 0.33),
        "decoder": (90.0, 0.33),
        FRIDGE: (1440.0, 1.0),
        "phone charger": (240.0, 1.0),
    },
    5: {
        "light bulb": (120.0, 1.0),
        "radio": (60.0, 1.0),
        "stereo": (30.0, 1.0),
        "TV": (90.0, 1.0),
        "DVD": (60.0, 1.0),
        "decoder": (90.0, 1.0),
        "toaster": (5.0, 0.33),
        FRIDGE: (1440.0, 1.0),
        "phone charger": (240.0, 1.0),
        "PC": (180.0, 1.0),
        "iron": (30.0, 2.0 / 7.0),
        "oven": (60.0, 0.2),
        "water heater": (60.0, 1.0),
    },
}
# The fridge is on all day, in three duty cycles (RAMP's specific_cycle_1 to 3: 140 W for 20,
# 15 or 10 minutes, then 5 W for 10, 15 or 20), each in the windows cycle_behaviour gives it:
# 09:40 to 20:00, 07:00 to 09:39 and the rest of the day (620, 159 and 658 minutes). Its
# typical hours are the full-power hours of that mean power over the day.
FRIDGE_CYCLES = (
    (620.0, 140.0, 20.0, 5.0, 10.0),
    (159.0, 140.0, 15.0, 5.0, 15.0),
    (658.0, 140.0, 10.0, 5.0, 20.0),
)
FRIDGE_W = 140.0
# Cooling appliances (only in the regime's cooling months): minutes of use a day, and the share
# of days they are used by the month's place in the season, its shoulder, middle and peak
# months (one exception in the record: the tier 4 fan in August in zone F4 of the AS regime,
# 0.33 where the other four zones and May give 0.66; this takes 0.66).
COOLING_MINUTES = {"fan": 300.0, "air conditioner": 120.0}
COOLING_SHARE: dict[int, dict[str, tuple[float, float, float]]] = {
    3: {"fan": (0.25, 0.5, 0.75)},
    4: {"fan": (0.33, 0.66, 1.0)},
    5: {"fan": (0.5, 0.75, 1.0), "air conditioner": (0.1, 0.2, 0.3)},
}
# each regime's cooling months and their place in its season (0 shoulder, 1 middle, 2 peak);
# all year (AY) takes the middle share every month, NC cools in none
SEASON: dict[str, dict[int, int]] = {
    "AS": {4: 0, 5: 1, 6: 2, 7: 2, 8: 1, 9: 0},
    "OM": {10: 0, 11: 1, 12: 2, 1: 2, 2: 1, 3: 0},
    "AY": dict.fromkeys(range(1, 13), 1),
}
APPLIANCE_USE = {
    "light bulb": "lighting",
    "fan": "cooling",
    "air conditioner": "cooling",
    FRIDGE: "refrigeration",
    "water heater": "water heating",
}


def fridge_hours() -> float:
    """The fridge's typical full-power hours a day, from its RAMP duty cycles."""
    windows = sum(c[0] for c in FRIDGE_CYCLES)
    mean_w = sum(w * (p1 * t1 + p2 * t2) / (t1 + t2) for w, p1, t1, p2, t2 in FRIDGE_CYCLES)
    return 24.0 * mean_w / windows / FRIDGE_W


def typical_hours(tier: int, appliance: str) -> float:
    """An appliance's typical hours of use a day in a tier's RAMP inputs."""
    if appliance == FRIDGE:
        return fridge_hours()
    minutes, days = DAILY_USE[tier][appliance]
    return minutes / 60.0 * days


def level_shares(
    watts: float, regime: str | None
) -> tuple[list[dict[str, float]], list[dict[str, Any]]]:
    """A service level's end-use shares in each month (January first) and the appliances
    behind them: units x rated power x typical hours a day, by end use."""
    tier = int(tier_for_power(watts)[1:])
    base = dict.fromkeys(HOUSEHOLD_USES, 0.0)
    record: list[dict[str, Any]] = []
    for name, units, power in BASKETS[tier]:
        hours = typical_hours(tier, name)
        if not 0 < hours <= 24:
            raise ValueError(f"typical hours of {name} must be in (0, 24]")
        use = APPLIANCE_USE.get(name, "appliances")
        base[use] += units * power * hours
        record.append(
            {
                "appliance": name,
                "units": units,
                "rated_w": power,
                "end_use": use,
                "hours_day": round(hours, 4),
                "months": "all",
            }
        )
    season = SEASON.get(regime or "", {})
    for name, units, power in COOLING[tier]:
        shares = COOLING_SHARE[tier][name]
        record.append(
            {
                "appliance": name,
                "units": units,
                "rated_w": power,
                "end_use": "cooling",
                "hours_day": {
                    str(m): round(COOLING_MINUTES[name] / 60.0 * shares[k], 4)
                    for m, k in sorted(season.items())
                },
                "months": sorted(season) or "none",
            }
        )
    months: list[dict[str, float]] = []
    for month in range(1, 13):
        wh = dict(base)
        if month in season:
            for name, units, power in COOLING[tier]:
                share = COOLING_SHARE[tier][name][season[month]]
                wh["cooling"] += units * power * COOLING_MINUTES[name] / 60.0 * share
        total = sum(wh.values())
        months.append({k: v / total for k, v in wh.items()})
    return months, record


def encode(value: Any) -> bytes:
    return json.dumps(value, allow_nan=False, separators=(",", ":")).encode()


def not_stored(reason: str) -> dict[str, Any]:
    return {"version": VERSION, "status": "not_stored", "reason": reason}


def guarded(name: str, write: Callable[[], dict[str, bytes]]) -> dict[str, bytes]:
    """A reporting writer's files, or `name` holding `not_stored` and the reason: reporting beside
    the loads never fails the run."""
    try:
        return write()
    except Exception as exc:  # whatever goes wrong here must leave the run whole
        return {name: encode(not_stored(f"The demand breakdown could not be made: {exc}"))}


def table(data: bytes) -> pa.Table:
    return pq.read_table(io.BytesIO(data))


def array(t: pa.Table, key: str) -> np.ndarray:
    return np.asarray(t[key].to_numpy(), dtype=np.float64)


def spacing32(x: np.ndarray) -> np.ndarray:
    """The float32 spacing at each stored value: the most its storage can have moved it."""
    return np.asarray(np.spacing(np.abs(x).astype(np.float32)), dtype=np.float64)


def quantum(total: np.ndarray) -> np.ndarray:
    """Each total's float64 spacing: parts in whole multiples of it sum back exactly."""
    return np.where(total > 0, np.spacing(total), 1.0)


def partition(
    total: np.ndarray,
    weights: Sequence[np.ndarray],
    unit: np.ndarray,
    *,
    fallback: int = 0,
) -> list[np.ndarray]:
    """Split each total in proportion to the weights, in whole multiples of `unit` (a power of
    two that divides the total), the largest part taking what the rounding down leaves. Every
    part is then a whole multiple of the unit no larger than the total, so any partial sum is
    exact and the parts add back to the total to the bit, in any order. A total with no weight
    goes whole to `fallback`."""
    w = np.stack([np.asarray(x, dtype=np.float64) for x in weights])
    if not np.isfinite(w).all() or np.any(w < 0):
        raise ValueError("demand parts must be finite and not negative")
    summed = w.sum(axis=0)
    scale = np.divide(total, summed, out=np.zeros_like(total), where=summed > 0)
    out = np.floor(w * scale / unit)
    largest = np.where(summed > 0, np.argmax(w, axis=0), fallback)
    for k in np.unique(largest):
        mask = largest == k
        out[k, mask] = 0.0
        out[k, mask] = total[mask] / unit[mask] - out[:, mask].sum(axis=0)
    return list(out * unit)


def _parquet(columns: Mapping[str, Any]) -> bytes:
    """Shapes as Parquet: no dictionary and split bytes keep about 40% less after zstd."""
    sink = io.BytesIO()
    table = pa.table(dict(columns))
    pq.write_table(
        table, sink, compression="zstd", use_dictionary=False, use_byte_stream_split=True
    )
    return sink.getvalue()


def write_demand(result: Any) -> dict[str, bytes]:
    """Block 3's end-use basis (every bundle's P50 energy by service level and year, each
    level's shares by month, the level shapes) and the unrounded shapes the facility
    records name. Nothing here feeds back into the demand."""
    shapes = result.load_shapes or {}
    regime = shapes.get("cooling_regime")
    # placeholder shapes write no RAMP source, and their levels have no basket
    ramp = bool(shapes.get("source"))
    energy: dict[str, list[list[float]]] = {}
    watts: list[float] = []
    level_shapes: np.ndarray | None = None
    for name in result.bundles:
        s = result.series[name]
        levels = s["reporting_levels"]
        watts = [float(w) for w in levels["watts"]]
        level_shapes = np.asarray(levels["shapes"], dtype=np.float64)
        rows = []
        for i, factor in enumerate(s["factor"]):
            forced = "everyone_from" in s and i + 1 >= s["everyone_from"]
            key = (
                ("everyone_first" if i == 0 else "everyone")
                if forced
                else ("first" if i == 0 else "main")
            )
            rows.append([float(v) * float(factor) for v in levels[key]])
        energy[name] = rows
    names = [f"{w:g} W" for w in watts]
    by_level = {n: level_shares(w, regime) for n, w in zip(names, watts, strict=True)}
    basis = {
        "version": VERSION,
        "status": "available",
        "label": END_USE_LABEL,
        "method": METHOD,
        "note": NOTE,
        "tag": Tag.PROXY.value,
        "source": RAMP_INPUTS,
        "basket_source": RAMP_SOURCE,
        "levels": names,
        "cooling_regime": regime,
        "allocated": ramp,
        "unallocated_reason": NO_WEIGHT_REASON if ramp else PLACEHOLDER_REASON,
        "shares_by_month": {n: by_level[n][0] for n in names},
        "appliances": {n: by_level[n][1] for n in names},
        "energy_kwh_year": energy,
    }
    files = {END_USE_FILE: encode(basis)}
    if level_shapes is not None:
        files[SHAPES_FILE] = _parquet(
            {n: level_shapes[k].astype(np.float32) for k, n in enumerate(names)}
        )
    facility = getattr(result, "facility_shapes", None) or {}
    if facility:
        files[FACILITY_SHAPES_FILE] = _parquet(
            {k: np.asarray(v, dtype=np.float64) for k, v in sorted(facility.items())}
        )
    return files


def entrepreneurs_by_year(result: Any, years: Sequence[int]) -> dict[str, list[float]]:
    """Block 4's household entrepreneurs, each year's day (kW), from its wired groups."""
    groups = getattr(result, "hourly_by_group", None) or {}
    return {
        str(y): [float(v) for v in groups.get(str(y), {}).get("household businesses", np.zeros(24))]
        for y in years
    }


def split(
    p50: np.ndarray,
    residential: np.ndarray,
    cooking: np.ndarray,
    productive: np.ndarray,
    entrepreneurs: np.ndarray,
    estimates: Sequence[np.ndarray],
) -> dict[str, Any]:
    """The hours' parts from the stored loads. Block 3's P50 is its households, cooking and
    public buildings, each stored in float32, so the public part is what the P50 holds beyond
    the other two, and the check allows each stored value its own float32 spacing, however
    large one part is against the others. Electric cooking keeps its stored value;
    the rest is split by the parts' weights."""
    stored = (p50, residential, cooking, productive)
    if not all(np.isfinite(x).all() and np.all(x >= 0) for x in stored):
        raise ValueError("the stored loads must be finite and not negative")
    total = p50 + productive
    unit = quantum(total)
    room = 8 * np.spacing(np.maximum(entrepreneurs, productive))
    if np.any(entrepreneurs - productive > spacing32(productive) + room):
        raise ValueError("household entrepreneurs exceed the stored productive load")
    public = np.maximum(p50 - residential - cooking, 0.0)
    ent = np.minimum(entrepreneurs, productive)
    tolerance = sum(spacing32(x) for x in stored) + 8 * np.spacing(total)
    if np.any(np.abs(residential + cooking + public + productive - total) > tolerance):
        raise ValueError("demand components do not reconcile to the stored load")
    cook = np.minimum(np.floor(cooking / unit) * unit, total)
    hh, pub, bus, en = partition(total - cook, [residential, public, productive - ent, ent], unit)
    uses = partition(hh, estimates, unit, fallback=HOUSEHOLD_USES.index(UNALLOCATED))
    by_use = dict(zip(HOUSEHOLD_USES, uses, strict=True))
    by_use.update({COOKING: cook, PUBLIC_USE: pub, PRODUCTIVE_USE: bus + en})
    by_class = {HOUSEHOLDS: hh, COOKING: cook, PUBLIC: pub, PRODUCTIVE: bus + en}
    for parts in (by_class, by_use):
        if not np.array_equal(sum(parts.values()), total):
            raise ValueError("demand parts do not add up to the stored load")
    return {
        "total": total,
        "classes": by_class,
        "parts": {BUSINESSES: bus, ENTREPRENEURS: en},
        "end_uses": by_use,
    }


class Stored:
    """What a bundle's hours are computed from: block 3's profile and end-use basis, block 4's
    load and its entrepreneurs' days."""

    def __init__(
        self,
        profile: bytes,
        load: bytes,
        basis: Mapping[str, Any],
        shapes: bytes | None,
        entrepreneurs: Mapping[str, Sequence[float]],
    ) -> None:
        if basis.get("status") != "available":
            raise ValueError(str(basis.get("reason") or "no end-use basis was stored"))
        self.profile = table(profile)
        self.load = table(load)
        self.basis = basis
        names = list(basis["levels"])
        t = table(shapes) if shapes is not None else None
        self.shapes = (
            np.stack([array(t, n) for n in names])
            if t is not None and names
            else np.zeros((0, HOURS))
        )
        self.shares = np.array(
            [[[m[u] for u in HOUSEHOLD_USES] for m in basis["shares_by_month"][n]] for n in names],
            dtype=np.float64,
        ).reshape(len(names), 12, len(HOUSEHOLD_USES))
        self.entrepreneurs = entrepreneurs

    def bundles(self) -> list[str]:
        return list(dict.fromkeys(str(b) for b in self.profile["bundle"].to_pylist()))

    def years(self, bundle: str) -> list[int]:
        t = self.profile.filter(pc.equal(self.profile["bundle"], bundle))
        return sorted({int(y) for y in t["year"].to_pylist()})

    def estimates(self, bundle: str, year: int) -> list[np.ndarray]:
        """The households' end uses in each hour of a year: the weights of their split."""
        if not self.basis.get("allocated"):
            return [*(np.zeros(HOURS) for _ in HOUSEHOLD_USES[:-1]), np.ones(HOURS)]
        energy = np.asarray(self.basis["energy_kwh_year"][bundle][year - 1], dtype=np.float64)
        level_kw = energy[:, None] * self.shapes
        by_use = np.einsum("kh,khu->uh", level_kw, self.shares[:, MONTH_OF_HOUR, :])
        return list(by_use)

    def hours(self, bundle: str, year: int) -> dict[str, Any]:
        """One bundle's year, hour by hour: its total, the classes, productive use's parts and
        the end uses, each set adding up to the total exactly."""
        p = self.profile.filter(
            pc.and_(pc.equal(self.profile["bundle"], bundle), pc.equal(self.profile["year"], year))
        )
        q = self.load.filter(pc.equal(self.load["year"], year))
        if p.num_rows != HOURS or q.num_rows != HOURS:
            raise LookupError("year is not stored in this run")
        p50, res = array(p, "p50_kw"), array(p, "p50_residential_kw")
        cook = array(p, "p50_cooking_kw") if "p50_cooking_kw" in p.column_names else p50 * 0
        prod = array(q, "productive_kw")
        day = np.asarray(self.entrepreneurs.get(str(year), np.zeros(24)), dtype=np.float64)
        return split(p50, res, cook, prod, np.tile(day, 365), self.estimates(bundle, year))


def figures(
    total: float,
    classes: Mapping[str, float],
    parts: Mapping[str, float],
    uses: Mapping[str, float],
) -> dict[str, Any]:
    """A period's kWh by class, productive use's parts and end use, each set adding up to the
    total exactly: all in whole multiples of the total's float64 spacing."""
    unit = quantum(np.array([total]))

    def share(
        of: float, keys: Sequence[str], got: Mapping[str, float], fallback: int = 0
    ) -> list[float]:
        out = partition(np.array([of]), [np.array([got[k]]) for k in keys], unit, fallback=fallback)
        return [float(v[0]) for v in out]

    by_class = dict(zip(CLASSES, share(total, CLASSES, classes), strict=True))
    by_part = dict(
        zip(PRODUCTIVE_PARTS, share(by_class[PRODUCTIVE], PRODUCTIVE_PARTS, parts), strict=True)
    )
    fallback = HOUSEHOLD_USES.index(UNALLOCATED)
    by_use = dict(
        zip(
            HOUSEHOLD_USES,
            share(by_class[HOUSEHOLDS], HOUSEHOLD_USES, uses, fallback),
            strict=True,
        )
    )
    by_use[COOKING] = by_class[COOKING]
    by_use[PUBLIC_USE] = by_class[PUBLIC]
    by_use[PRODUCTIVE_USE] = by_class[PRODUCTIVE]
    return {
        "total_kwh": total,
        "by_class_kwh": by_class,
        "productive_use_parts_kwh": by_part,
        "by_end_use_kwh": by_use,
    }


def year_figures(h: Mapping[str, Any], year: int) -> dict[str, Any]:
    sums = {
        k: {name: float(v.sum()) for name, v in h[k].items()}
        for k in ("classes", "parts", "end_uses")
    }
    out = figures(float(h["total"].sum()), sums["classes"], sums["parts"], sums["end_uses"])
    return {"year": year, **out}


BASIS = (
    "The community's load before the safety margin at the median draw: the bundle's "
    "households, cooking and public buildings with the run's own productive use, as the day "
    "gives them; for the run's bundle, the load Supply serves. A year's kWh is the sum of its "
    "8,760 hours, not the median of yearly energy across draws in the demand step's by_year."
)


def write_community(
    result: Any,
    load: bytes,
    profile: bytes,
    end_uses: bytes,
    shapes: bytes | None,
    demand: Mapping[str, Any],
    where: Mapping[str, tuple[float, float]],
) -> dict[str, bytes]:
    """Block 4's summary of every bundle's years, and the heat map's squares."""
    basis = json.loads(end_uses)
    if basis.get("status") != "available":
        reason = basis.get("reason") or "block 3 stored no end-use basis"
        return {SUMMARY_FILE: encode(not_stored(str(reason)))}
    years = sorted({int(y) for y in table(load)["year"].to_pylist()})
    ent = entrepreneurs_by_year(result, years)
    stored = Stored(profile, load, basis, shapes, ent)
    bundles: dict[str, Any] = {}
    for bundle in stored.bundles():
        rows = [year_figures(stored.hours(bundle, y), y) for y in stored.years(bundle)]
        across = figures(
            sum(r["total_kwh"] for r in rows),
            {k: sum(r["by_class_kwh"][k] for r in rows) for k in CLASSES},
            {k: sum(r["productive_use_parts_kwh"][k] for r in rows) for k in PRODUCTIVE_PARTS},
            {k: sum(r["by_end_use_kwh"][k] for r in rows) for k in END_USES},
        )
        bundles[bundle] = {"by_year": rows, "across_years": across}
    keys = ("label", "method", "note", "tag", "source", "allocated", "unallocated_reason")
    summary = {
        "version": VERSION,
        "status": "available",
        "statistic": "the median draw's hours",
        "unit": "kWh",
        "basis": BASIS,
        "time_basis": "run profile hour, 0 to 8759; 365 days, one-hour intervals",
        "classes": list(CLASSES),
        "productive_use_parts": list(PRODUCTIVE_PARTS),
        "end_uses": list(END_USES),
        "end_use_estimate": {k: basis[k] for k in keys},
        "entrepreneurs_day_kw": ent,
        "bundles": bundles,
    }
    return {
        SUMMARY_FILE: encode(summary),
        SURFACE_FILE: encode(surface_basis(demand, result, where)),
    }


Place = tuple[float, float] | None


def _place(lon: Any, lat: Any, building: Any, where: Mapping[str, tuple[float, float]]) -> Place:
    if (lon is None or lat is None) and building is not None and str(building) in where:
        lon, lat = where[str(building)]
    if lon is None or lat is None or not np.isfinite([float(lon), float(lat)]).all():
        return None
    return float(lon), float(lat)


def public_points(
    demand: Mapping[str, Any], where: Mapping[str, tuple[float, float]]
) -> list[tuple[Place, float]]:
    """The public buildings' places and daily kWh: the facility records where the run stored
    them, else block 3's public building rows and pinned facilities."""
    records = demand.get("facility_loads") or []
    if records:
        return [
            (_place(r.get("lon"), r.get("lat"), r.get("building_id"), where), float(r["kwh_day"]))
            for r in records
        ]
    bundles = demand.get("bundles") or {}
    first: Mapping[str, Any] = next(iter(bundles.values()), {})
    out: list[tuple[Place, float]] = [
        (_place(None, None, r["id"], where), float(r["kwh_day"]))
        for r in first.get("buildings", [])
        if str(r.get("customer_class", "")).startswith("public")
    ]
    out += [
        (_place(f.get("lon"), f.get("lat"), f.get("building_id"), where), float(f["kwh_day"]))
        for f in first.get("pinned_facilities", [])
    ]
    return out


def surface_basis(
    demand: Mapping[str, Any], result: Any, where: Mapping[str, tuple[float, float]]
) -> dict[str, Any]:
    """The heat map's 100 m squares: each square's customers (each home, public building and
    business once), its homes, and each class's spatial weight by bundle: the households, their
    cooking and their entrepreneurs by the homes' daily kWh, the public buildings by theirs,
    the businesses by theirs. Places missing from the run stay unlocated."""
    names = list(demand.get("bundles") or {})
    points: list[tuple[float, float]] = []
    entries: list[tuple[bool, dict[str, dict[str, float]]]] = []
    loose: dict[str, Any] = {
        "customers": 0,
        "homes": 0,
        "weights": {b: dict.fromkeys(SURFACE_KEYS, 0.0) for b in names},
    }

    def add(xy: Place, home: bool, w: dict[str, dict[str, float]]) -> None:
        if xy is None:
            loose["customers"] += 1
            loose["homes"] += int(home)
            for b, by in w.items():
                for k, v in by.items():
                    loose["weights"][b][k] += v
        else:
            points.append(xy)
            entries.append((home, w))

    homes: dict[str, dict[str, float]] = {}
    for b, out in (demand.get("bundles") or {}).items():
        for r in out.get("buildings", []):
            if r.get("customer_class") == "residential":
                homes.setdefault(str(r["id"]), {})[b] = float(r["kwh_day"])
    for building, kwh in homes.items():
        weights = {
            b: {k: kwh.get(b, 0.0) for k in (HOUSEHOLDS, COOKING, ENTREPRENEURS)} for b in names
        }
        add(_place(None, None, building, where), True, weights)
    for xy, kwh_day in public_points(demand, where):
        add(xy, False, {b: {PUBLIC: kwh_day} for b in names})
    for ld in getattr(result, "loads", []):
        # lever 2's new micro-businesses live on household premises: they are entrepreneurs
        if ld.status == "new":
            continue
        xy = _place(ld.lon, ld.lat, ld.building_id, where)
        add(xy, False, {b: {BUSINESSES: float(ld.daily_kwh_year1)} for b in names})
    cells: list[dict[str, Any]] = []
    grid = cell_grid(points)
    if grid is not None:
        (x0, y0, dx, dy), members = grid
        for (i, j), slots in members.items():
            weights = {b: dict.fromkeys(SURFACE_KEYS, 0.0) for b in names}
            for s in slots:
                for b, by in entries[s][1].items():
                    for k, v in by.items():
                        weights[b][k] += v
            cells.append(
                {
                    "cell": [i, j],
                    "bounds": [x0 + i * dx, y0 + j * dy, x0 + (i + 1) * dx, y0 + (j + 1) * dy],
                    "customers": len(slots),
                    "homes": sum(1 for s in slots if entries[s][0]),
                    "weights": weights,
                }
            )
    return {
        "version": VERSION,
        "cell_m": CELL_M,
        "tag": Tag.PROXY.value,
        "cells": cells,
        "unlocated": loose,
    }


SURFACE_BASIS = (
    "A spatial allocation, not metered demand: each year's energy of each class is spread "
    "over the 100 m squares by the run's homes', public buildings' and businesses' daily kWh; "
    "cooking and household entrepreneurs follow the homes. Places missing from the run stay "
    "unlocated. No home's id or point is given."
)
RELEASE_RULE = (
    f"From the release, a square with fewer than {K_MIN} homes (or, with none, fewer than "
    f"{K_MIN} customers) shows no figures, and if those squares together hold fewer than "
    f"{K_MIN}, the smallest other squares show none either."
)
FIGURES = ("by_class_kwh", "productive_use_parts_kwh", "total_kwh")


def surface(
    basis: Mapping[str, Any],
    summary: Mapping[str, Any],
    bundle: str,
    year: int,
    *,
    protect: bool,
) -> dict[str, Any]:
    """The heat map of a bundle's year: each class's year spread over the squares and the unlocated
    in whole multiples of the year total's spacing, so the squares and the unlocated add up to each
    class exactly."""
    rows = summary["bundles"][bundle]["by_year"]
    got = next((r for r in rows if r["year"] == year), None)
    if got is None:
        raise LookupError("year is not stored in this run")
    energy = {**got["by_class_kwh"], **got["productive_use_parts_kwh"]}
    cells, loose = basis["cells"], basis["unlocated"]
    unit = quantum(np.array([float(got["total_kwh"])]))
    alloc: dict[str, list[float]] = {}
    for k in SURFACE_KEYS:
        w = [np.array([c["weights"][bundle][k]]) for c in cells]
        w.append(np.array([loose["weights"][bundle][k]]))
        parts = partition(np.array([float(energy[k])]), w, unit, fallback=len(cells))
        alloc[k] = [float(v[0]) for v in parts]

    def by(n: int) -> dict[str, Any]:
        cls = {k: alloc[k][n] for k in (HOUSEHOLDS, COOKING, PUBLIC)}
        prod = {k: alloc[k][n] for k in PRODUCTIVE_PARTS}
        cls[PRODUCTIVE] = prod[BUSINESSES] + prod[ENTREPRENEURS]
        return {
            "by_class_kwh": cls,
            "productive_use_parts_kwh": prod,
            "total_kwh": sum(cls.values()),
        }

    counts = [int(c["homes"] or c["customers"]) for c in cells]
    hidden = blanked(counts) if protect else set()
    features = []
    for n, c in enumerate(cells):
        x0, y0, x1, y1 = c["bounds"]
        few = n in hidden
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]],
                },
                "properties": {
                    "cell": c["cell"],
                    "customers": c["customers"],
                    "few_buildings": few,
                    "why": ("few" if counts[n] < K_MIN else "held") if few else None,
                    **(dict.fromkeys(FIGURES) if few else by(n)),
                },
            }
        )
    return {
        "type": "FeatureCollection",
        "version": VERSION,
        "bundle": bundle,
        "year": year,
        "cell_m": basis["cell_m"],
        "unit": "kWh/year per square",
        "tag": basis["tag"],
        "basis": SURFACE_BASIS,
        "rule": RELEASE_RULE if protect else None,
        "features": features,
        "unlocated": {"customers": loose["customers"], **by(len(cells))},
    }


def facility_hours(record: Mapping[str, Any], shapes: bytes) -> np.ndarray:
    """A facility's hourly year (kW): its daily energy x 365 on its timing profile's unrounded
    shape, the arithmetic of the public load it is part of."""
    t = table(shapes)
    if record["profile"] not in t.column_names:
        raise LookupError("this facility's profile was not stored")
    return float(record["kwh_day"]) * 365.0 * array(t, str(record["profile"]))


def mean_day(series: np.ndarray) -> list[float]:
    return [round(float(v), 6) for v in series.reshape(-1, 24).mean(axis=0)]


def day_parts(stored: Stored, bundle: str, years: Sequence[tuple[str, int]]) -> dict[str, Any]:
    """The day view's additions: each year's average day of productive use's parts and of the
    end uses, from the same hours as the other views."""
    out: dict[str, Any] = {"productive_use_parts": {}, "end_uses": {}}
    for key, y in years:
        if y not in stored.years(bundle):
            continue
        h = stored.hours(bundle, y)
        out["productive_use_parts"][key] = {k: mean_day(v) for k, v in h["parts"].items()}
        out["end_uses"][key] = {k: mean_day(v) for k, v in h["end_uses"].items()}
    keys = ("label", "method", "note", "tag", "source", "allocated")
    out["end_use_estimate"] = {k: stored.basis[k] for k in keys}
    return out
