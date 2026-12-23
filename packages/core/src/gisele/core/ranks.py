"""Where a site's figures sit among its district's, province's and country's.

The site is placed as the Atlas settlement it holds, so its figure and its set's come from one
source and one release, and its units are that settlement's own admin 1 and admin 2 names
(geoBoundaries' CGAZ, as the Atlas carries them). A level with fewer than `rank_below` members gives
a rank ("4th of 12"), not a percentile, and every placing names its set and its count.

Comparative context only: no step reads any of it. The arithmetic is here; the reading of
the reference table is `gisele.data.ranks`'s.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.compare import percentile, tied
from gisele.core.household_size import plain
from gisele.core.params import Param, param

CODE_VERSION = "ranks/1"

PARAMS: dict[str, Param] = {
    "rank_below": param(
        20,
        "members",
        "below 20 members a percentile means little, so the page shows a rank",
    ),
    "bins": param(12, "bins", "placeholder: the small distribution's bars (D)"),
}

# the levels, smallest first; what each is called differs by country (Kenya's admin 1 is its
# counties, Uganda's its regions), so a placing names its unit, never the level's word
LEVELS = ("admin3", "admin2", "admin1", "country")


@dataclass(frozen=True)
class Indicator:
    key: str
    label: str
    unit: str | None
    column: str  # the reference table's column
    log: bool  # bins on a log scale (sizes and distances), else linear
    higher: str  # what a higher value means, in plain words
    # on a log scale, a set with members at 0 gives them a bar of their own and keeps the log
    # scale for the rest (`bins`); without it such a set falls back to a linear scale
    zero_bar: bool = False


# the page's order first, then the resource and access figures
INDICATORS: tuple[Indicator, ...] = (
    Indicator("population", "Population", "people", "population", True, "more people"),
    Indicator("buildings", "Buildings", "buildings", "num_buildings", True, "more buildings"),
    Indicator("lit_share", "Share of buildings lit", "%", "lit_share", False, "more lit"),
    Indicator(
        "grid_km",
        "Distance to the grid",
        "km",
        "distance_to_existing_transmission_lines",
        True,
        "farther from the grid",
    ),
    Indicator("rwi", "Relative wealth index", None, "mean_rwi", False, "wealthier"),
    Indicator("demand_kwh_day", "Demand", "kWh/day", "demand", True, "more demand"),
    Indicator(
        "connections", "Potential connections", "connections", "num_connections", True, "more"
    ),
    Indicator("pv", "Solar yield", "kWh/kWp/year", "pv_value", False, "sunnier"),
    Indicator(
        "town_km", "Distance to a town", "km", "dist_nearest_hub_km", True, "farther from a town"
    ),
    Indicator(
        "planned_grid_km",
        "Distance to planned lines",
        "km",
        "distance_to_planned_transmission_lines",
        True,
        "farther from a planned line",
    ),
)


# the cell figures (the second part): measured per km2 of each populated cell's own area. Their
# sizes take a bar at 0: a few very dense cells squeezed nearly every other into the first of the
# linear bars. The settlement figures keep theirs: only their distances have members at 0, and a log
# scale from a few metres would stretch the near end over half the bars (above 15% of the country's
# settlements, would move from the first bar to the ninth)
CELL_INDICATORS: tuple[Indicator, ...] = (
    Indicator(
        "population_density",
        "Population density",
        "people/km2",
        "population_density",
        True,
        "more densely peopled",
        zero_bar=True,
    ),
    Indicator(
        "building_density",
        "Building density",
        "buildings/km2",
        "building_density",
        True,
        "denser",
        zero_bar=True,
    ),
    # HREA's likelihood that a place is lit at night, the cell's mean over its buildings
    Indicator(
        "light_at_night",
        "Light at night (likelihood)",
        "0 to 1",
        "hrea_mean",
        False,
        "more likely lit",
    ),
    Indicator("wind", "Wind speed at 50 m", "m/s", "wind_50m", False, "windier"),
    # skewed like sizes (a sixth of Mozambique's populated cells added none, and on a linear
    # scale 99% of the rest fill the first bar), so binned on a log scale
    Indicator(
        "growth",
        "Built-up surface added, 2010 to 2020",
        "percentage points of the land",
        "growth_2010_2020",
        True,
        "grew more",
        zero_bar=True,
    ),
    # Black Marble's annual radiance (VNP46A4), skewed like sizes, so binned on a log scale
    Indicator(
        "radiance",
        "Night-light radiance",
        "nW/cm2/sr",
        "radiance",
        True,
        "brighter at night",
        zero_bar=True,
    ),
)


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _bars(edges: np.ndarray, counts: np.ndarray) -> list[dict[str, float | int]]:
    return [
        {"from": round(float(a), 4), "to": round(float(b), 4), "count": int(c)}
        for a, b, c in zip(edges[:-1], edges[1:], counts, strict=True)
    ]


def _edges(v: np.ndarray, count: int, log: bool, zero_bar: bool) -> tuple[np.ndarray, bool] | None:
    """The bars' exact bounds for a set of finite values, and whether a zero bar leads them
    (`bins`); None for a set at one value, which is one bar."""
    lo, hi = float(v.min()), float(v.max())
    if lo == hi:
        return None
    if log and zero_bar and lo == 0 and count >= 2:
        least = float(v[v > 0].min())
        if least == hi:
            return np.array([hi, hi]), True
        edges = np.logspace(np.log10(least), np.log10(hi), count)
        edges[0], edges[-1] = least, hi
        return edges, True
    use_log = log and lo > 0
    edges = (
        np.logspace(np.log10(lo), np.log10(hi), count + 1)
        if use_log
        else np.linspace(lo, hi, count + 1)
    )
    edges[0], edges[-1] = lo, hi
    return edges, False


def bins(
    values: np.ndarray, count: int, log: bool, zero_bar: bool = False
) -> list[dict[str, float | int]]:
    """`count` bars of equal width between the set's least and greatest value (on a log
    scale for sizes and distances where every value is above 0), each with its bounds and
    how many members it holds; the last bar holds the greatest value.

    With `zero_bar`, a log set with members at 0 (populated cells WorldPop gives no one) gives them
    a first bar of their own, from 0 to 0, and the members above 0 the other bars on a log scale. A
    set with a value below 0 stays linear."""
    v = np.asarray(values, dtype=np.float64)
    v = v[np.isfinite(v)]
    if not len(v):
        return []
    lay = _edges(v, count, log, zero_bar)
    if lay is None:
        lo = float(v.min())
        return [{"from": lo, "to": lo, "count": len(v)}]
    edges, zero = lay
    if zero:
        above = v[v > 0]
        first: dict[str, float | int] = {"from": 0.0, "to": 0.0, "count": len(v) - len(above)}
        if edges[0] == edges[-1]:
            hi = float(edges[-1])
            return [first, {"from": round(hi, 4), "to": round(hi, 4), "count": len(above)}]
        counts, _ = np.histogram(above, bins=edges)
        return [first, *_bars(edges, counts)]
    counts, _ = np.histogram(v, bins=edges)
    return _bars(edges, counts)


def bin_of(
    value: float | None, values: np.ndarray, count: int, log: bool, zero_bar: bool = False
) -> int | None:
    """The bar `bins` counts the site's value in, by index, from the bars' exact bounds; None
    without a value."""
    if value is None or not np.isfinite(value):
        return None
    v = np.asarray(values, dtype=np.float64)
    v = v[np.isfinite(v)]
    if not len(v):
        return None
    lay = _edges(v, count, log, zero_bar)
    if lay is None:
        return 0
    edges, zero = lay
    if zero:
        if value <= 0:
            return 0
        if edges[0] == edges[-1]:
            return 1
    n = len(edges) - 1
    # as np.histogram counts: each bar holds its lower bound, the last its upper too
    i = int(np.searchsorted(edges, value, side="right")) - 1
    return (1 if zero else 0) + min(max(i, 0), n - 1)


def site_bin(value: float | None, bars: Sequence[Mapping[str, Any]]) -> int | None:
    """The bar the site's value falls in, by index; None without a value. A bar from a value
    to the same value (the zero bar, or a set at one value) holds that value; a value between
    two bounds the answer rounds apart falls in the first bar that ends above it."""
    if value is None or not np.isfinite(value) or not bars:
        return None
    for i, b in enumerate(bars):
        if b["from"] == b["to"] == value:
            return i
    for i, b in enumerate(bars):
        last = i == len(bars) - 1
        if b["from"] <= value < b["to"] or (last and b["from"] <= value <= b["to"]):
            return i
    if value < bars[0]["from"]:
        return 0
    return next((i for i, b in enumerate(bars) if value < b["to"]), len(bars) - 1)


def rank(value: float, values: np.ndarray) -> int:
    """The site's place from the top: 1 + the members with a greater value."""
    v = np.asarray(values, dtype=np.float64)
    return 1 + int((v[np.isfinite(v)] > value).sum())


def placing(
    ind: Indicator,
    value: float | None,
    values: np.ndarray,
    level: str,
    name: str | None,
    set_words: str,
) -> dict[str, Any]:
    """One level's placing: the set named in words with its size, the site's percentile
    (mid-rank, `gisele.core.compare.percentile`) or, below `rank_below` members, its rank
    from the top, and the small distribution with the site's bar."""
    v = np.asarray(values, dtype=np.float64)
    v = v[np.isfinite(v)]
    n = len(v)
    floor = int(PARAMS["rank_below"].value)
    out: dict[str, Any] = {
        "level": level,
        "name": name,
        "set": set_words,
        "n": n,
        "percentile": None,
        # the share of the set holding the site's very value: a percentile among settlements
        # that are mostly 0 (no lit building at nine in ten) says little without it
        "tied": None,
        "rank": None,
        "shows": None,
        "words": None,
        "bins": bins(v, int(PARAMS["bins"].value), ind.log, ind.zero_bar),
        "site_bin": None,
    }
    if value is None or not np.isfinite(value) or not n:
        out["words"] = "no value to place" if n else "no member of the set holds a value"
        return out
    out["site_bin"] = bin_of(value, v, int(PARAMS["bins"].value), ind.log, ind.zero_bar)
    out["tied"] = tied(value, v)
    if n < floor:
        r = rank(value, v)
        out.update(rank=r, shows="rank", words=f"{_ordinal(r)} highest of {n} {set_words}")
    else:
        pct = percentile(value, v)
        out.update(percentile=pct, shows="percentile")
        if pct is not None:
            # neutral words: whether higher is better depends on the figure (`higher`)
            out["words"] = f"above {round(pct)}% of {set_words}"
    return out


def placings(
    site: Mapping[str, float | None],
    table: Mapping[str, np.ndarray],
    admin1: Sequence[str | None],
    admin2: Sequence[str | None],
    province: str | None,
    district: str | None,
    set_name: str = "settlements",
    admin3: Sequence[str | None] | None = None,
    unit3: tuple[str, str | None] | None = None,
    indicators: Sequence[Indicator] = INDICATORS,
) -> dict[str, dict[str, Any]]:
    """Each indicator's placing in the site's admin 3 (where `admin3`, each member's unit id,
    and `unit3`, the site's unit id and name, are given), district, province and country.
    `table` holds one array per indicator column, aligned with `admin1` and `admin2`. A
    level whose unit the site lacks is absent, not null. Names match with accents, case and
    "distrito de" ignored (`household_size.plain`); admin 3 matches by its unit's id."""
    a1 = np.asarray([plain(a) for a in admin1], dtype=object)
    a2 = np.asarray([plain(a) for a in admin2], dtype=object)
    p_key, d_key = plain(province), plain(district)
    masks: list[tuple[str, str | None, np.ndarray]] = []
    if admin3 is not None and unit3 is not None and unit3[0]:
        a3 = np.asarray(list(admin3), dtype=object)
        masks.append(("admin3", unit3[1] or unit3[0], a3 == unit3[0]))
    if d_key and p_key:
        masks.append(("admin2", district, (a2 == d_key) & (a1 == p_key)))
    if p_key:
        masks.append(("admin1", province, a1 == p_key))
    masks.append(("country", None, np.ones(len(a1), dtype=bool)))
    out: dict[str, dict[str, Any]] = {}
    for ind in indicators:
        col = table.get(ind.column)
        if col is None:
            continue
        values = np.asarray(col, dtype=np.float64)
        value = site.get(ind.column)
        levels = []
        for level, name, mask in masks:
            words = f"{set_name} in {name}" if name else f"{set_name} in the country"
            levels.append(placing(ind, value, values[mask], level, name, words))
        out[ind.key] = {
            "label": ind.label,
            "unit": ind.unit,
            "value": value,
            "higher": ind.higher,
            "levels": levels,
        }
    return out
