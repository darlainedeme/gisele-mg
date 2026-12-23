"""The Grid corridor quick screen: the communities near the run's stored grid extension route,
counted inside a band around it, with the line's indicative cost shared among them.

An indicative screen, not a network plan: the least-cost network is a planning problem the
tool does not solve here. It reads only what is stored and writes nothing:
- the line: the run's grid extension route (step `grid_route`, its `routes` layer), one
  LineString per key, the key block 9 prices by default;
- the band: a buffer of 1, 2 or 5 km around it (2 km by default, an assumption), in the
  transverse Mercator Find sites merges its communities in (`find_sites_communities`);
- the units: Find sites' communities, the DRE Atlas's outlines merged at 500 m. A community
  is in the band when its hull's centre is; the study's own community is kept apart;
- the energy: the Atlas's own `demand` and `num_connections`, summed over each community's
  members by id; a member with none is estimated from its people (people a household, kWh a
  day a household) and flagged;
- the cost: block 9's MV line cost a km with operation, for the lens, times the route's km;
- the facilities: counts only, of the national health and school lists and of the Overture
  places block 4 reads as businesses.
"""

from __future__ import annotations

import math
import threading
from collections import OrderedDict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely
from shapely.geometry import mapping

CODE_VERSION = "grid-corridor/1"
BANDS = (1, 2, 5)
DEFAULT_BAND_KM = 2
# the route's keys a corridor is drawn along; `as_of` is the back-cast's twin of `current`
ROUTE_KEYS = ("current", "gridfinder", "hv_corridor")
UNIT = "communities-500m"
TRUNK_LABEL = "trunk line only; no spurs, transformers or low-voltage network"
FACILITY_NOTE = "Schools and health facilities from the national lists; businesses from Overture."
BAND_RULE = (
    "a {km} km buffer around the route, in a transverse Mercator centred on the country's "
    "settlements, as Find sites merges its communities"
)
INSIDE_RULE = "a community is in the band when the centre of its members' hull is"
# "at the grid" reads the grid the line connects to: on the gridfinder route that line is itself
# gridfinder's prediction, so the predicted line counts there too; on the others, the mapped line
# only
AT_GRID_LINES = {
    "mapped": "the community's nearest mapped MV line (OpenStreetMap)",
    "mapped_or_predicted": (
        "the community's nearest MV line, mapped (OpenStreetMap) or gridfinder's predicted, "
        "the grid this route connects to"
    ),
}
AT_GRID_RULE = (
    "already at the grid: {line} is within the band's width; shown apart and not counted, "
    "since an extension's cost belongs to those it would serve"
)
PRICED_NOTE = (
    "the line is priced on block 9's own length for this route (its priced km), so it is the "
    "line Summary prices; people a km use the road route"
)
NO_PRICED = "block 9 stores no priced length for this route, so the line is not priced here"


def at_grid_basis(route_key: str) -> str:
    """Which grid a community is "at": the predicted line counts on the gridfinder route."""
    return "mapped_or_predicted" if route_key == "gridfinder" else "mapped"


STUDY_RULE = (
    "the study's own communities, kept apart and never counted: those holding the site's "
    "Atlas settlement, or whose centre lies inside the site"
)
# the band drawn on the map: simplified to this many metres, far below what a screen shows
DRAW_TOLERANCE_M = 25.0
# the communities listed in one answer, the most populous first
LIST_LIMIT = 2000


@dataclass(frozen=True)
class Points:
    """Points in degrees, as two equally long arrays."""

    lon: np.ndarray
    lat: np.ndarray

    @staticmethod
    def of(geoms: Any) -> Points:
        g = np.asarray(geoms, dtype=object)
        if not len(g):
            return Points(np.zeros(0), np.zeros(0))
        c = shapely.centroid(g)
        return Points(np.asarray(shapely.get_x(c), float), np.asarray(shapely.get_y(c), float))


@dataclass
class Inputs:
    """What the screen reads, already loaded."""

    line: Any  # the route, a shapely LineString in degrees
    route: Mapping[str, Any]  # its key, label and route_km
    band_km: float
    communities: Mapping[str, np.ndarray]  # Find sites' communities table, as columns
    projection: Any  # degrees to metres (`find_sites_communities.projection`)
    atlas: Mapping[str, Mapping[str, Any]]  # the Atlas's rows by geohash
    study_ids: Collection[str] = ()
    site: Any = None  # the site's outline in degrees, or None
    per_km_usd: float | None = None
    priced_km: float | None = None  # block 9's priced length for this route
    at_grid_basis: str = "mapped"
    grid_per_connection_usd: float | None = None
    minigrid_per_connection_usd: float | None = None
    study_connections: float | None = None
    persons_per_household: float = 4.4
    kwh_per_household_day: float = 0.34
    facilities: Mapping[str, Points] = field(default_factory=dict)


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _round(v: float | None, n: int = 0) -> float | int | None:
    if v is None:
        return None
    return round(v) if n == 0 else round(v, n)


def to_metres(geom: Any, tr: Any) -> Any:
    def move(xy: np.ndarray) -> np.ndarray:
        x, y = tr.transform(xy[:, 0], xy[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(geom, move)


def to_degrees(geom: Any, tr: Any) -> Any:
    def move(xy: np.ndarray) -> np.ndarray:
        x, y = tr.transform(xy[:, 0], xy[:, 1], direction="INVERSE")
        return np.column_stack([x, y])

    return shapely.transform(geom, move)


def band(line: Any, km: float, tr: Any) -> tuple[Any, Any]:
    """The band around the line, in metres and in degrees."""
    band_m = shapely.buffer(to_metres(line, tr), km * 1000.0)
    return band_m, to_degrees(band_m, tr)


def inside(band_m: Any, pts: Points, tr: Any) -> np.ndarray:
    """Which points lie in the band (a point off the earth lies nowhere)."""
    ok = np.isfinite(pts.lon) & np.isfinite(pts.lat)
    out = np.zeros(len(pts.lon), dtype=bool)
    if ok.any():
        x, y = tr.transform(pts.lon[ok], pts.lat[ok])
        out[ok] = shapely.contains_xy(band_m, np.asarray(x), np.asarray(y))
    return out


def members_of(cell: Any) -> list[str]:
    return [m for m in str(cell or "").split(";") if m]


def _energy(
    members: Sequence[str],
    population: float,
    atlas: Mapping[str, Mapping[str, Any]],
    pph: float,
    kwh_hh: float,
) -> tuple[float, float | None, bool, bool]:
    """A community's Atlas demand (kWh a day) and connections, summed over its members by
    id. Where a member has no demand, the community's people not covered by a member with
    one are estimated as households times kWh a day, and the figure is flagged. Also whether
    any member has night light (the Atlas's `has_nightlight`)."""
    demand = 0.0
    connections: float | None = None
    known_people = 0.0
    lacking = False
    lit = False
    for m in members:
        row = atlas.get(m) or {}
        lit = lit or bool(row.get("has_nightlight"))
        c = _num(row.get("num_connections"))
        if c is not None:
            connections = (connections or 0.0) + c
        d = _num(row.get("demand"))
        if d is None:
            lacking = True
            continue
        demand += d
        known_people += _num(row.get("population")) or 0.0
    estimated = False
    rest = max(population - known_people, 0.0)
    if lacking and rest > 0:
        demand += rest / pph * kwh_hh
        estimated = True
    return round(demand, 2), connections, estimated, lit


def _weighted(values: np.ndarray, weights: np.ndarray) -> float | None:
    ok = np.isfinite(values) & np.isfinite(weights) & (weights > 0)
    if not ok.any():
        return None
    return float(np.sum(values[ok] * weights[ok]) / np.sum(weights[ok]))


def _col(cols: Mapping[str, np.ndarray], name: str, n: int) -> np.ndarray:
    if name not in cols:
        return np.full(n, np.nan)
    return np.asarray([_num(v) if _num(v) is not None else np.nan for v in cols[name]], float)


def corridor(x: Inputs) -> dict[str, Any]:
    """The screen's answer for one line, band and lens (see the module's doc)."""
    cols = x.communities
    n = len(cols["lon"])
    lon, lat = _col(cols, "lon", n), _col(cols, "lat", n)
    band_m, _ = band(x.line, x.band_km, x.projection)
    in_band = inside(band_m, Points(lon, lat), x.projection)
    members = [members_of(v) for v in cols.get("member_ids", np.full(n, ""))]
    anchor = [str(v) for v in cols.get("geohash", np.full(n, ""))]
    wanted = set(x.study_ids)
    site_m = None if x.site is None else to_metres(x.site, x.projection)
    centre_in_site = (
        inside(site_m, Points(lon, lat), x.projection) if site_m is not None else np.zeros(n, bool)
    )
    is_study = np.asarray(
        [bool(wanted & ({anchor[i], *members[i]})) or bool(centre_in_site[i]) for i in range(n)]
    )
    pop = _col(cols, "population", n)
    area = _col(cols, "area_km2", n)
    buildings = _col(cols, "num_buildings", n)
    mv = _col(cols, "mv_km", n)
    grid_km = _col(cols, "mv_osm_km", n)
    if x.at_grid_basis == "mapped_or_predicted":
        grid_km = np.fmin(grid_km, _col(cols, "mv_gridfinder_km", n))
    at_grid_mask = in_band & ~is_study & np.isfinite(grid_km) & (grid_km <= x.band_km)
    lit_share = _col(cols, "lit_share", n)
    served_share = _col(cols, "served_share", n)
    names = cols.get("village_name", np.full(n, None))

    def row(i: int) -> dict[str, Any]:
        p = float(pop[i]) if np.isfinite(pop[i]) else 0.0
        d, c, est, lit = _energy(
            members[i] or [anchor[i]], p, x.atlas, x.persons_per_household, x.kwh_per_household_day
        )
        return {
            "id": anchor[i],
            "name": None if names[i] in (None, "") else str(names[i]),
            "lon": round(float(lon[i]), 6),
            "lat": round(float(lat[i]), 6),
            "population": _round(p),
            "area_km2": _round(_num(area[i]), 3),
            "members": max(len(members[i]), 1),
            "connections": _round(c),
            "demand_kwh_day": d,
            "demand_estimated": est,
            "mv_km": _round(_num(mv[i]), 1),
            "lit": lit,
        }

    def by_people(idx: np.ndarray) -> np.ndarray:
        return idx[np.argsort(-np.nan_to_num(pop[idx]), kind="stable")]

    near = by_people(np.flatnonzero(in_band & ~is_study & ~at_grid_mask))
    rows = [row(int(i)) for i in near]
    at_grid = [row(int(i)) for i in by_people(np.flatnonzero(at_grid_mask))]
    study = [row(int(i)) for i in np.flatnonzero(is_study)]

    route_km = _num(x.route.get("route_km"))
    people = float(sum(r["population"] or 0 for r in rows))
    area_sum = float(np.nansum(area[near])) if len(near) else 0.0
    demand = float(sum(r["demand_kwh_day"] for r in rows))
    conns = [r["connections"] for r in rows if r["connections"] is not None]
    mv_in = mv[near][np.isfinite(mv[near])] if len(near) else np.zeros(0)
    totals = {
        "communities": len(rows),
        "population": _round(people),
        "area_km2": _round(area_sum, 2),
        "density_per_km2": _round(people / area_sum) if area_sum > 0 else None,
        "people_per_km": _round(people / route_km) if route_km else None,
        "connections": _round(float(sum(conns))) if conns else None,
        "demand_kwh_day": round(demand, 1),
        "demand_estimated_communities": sum(1 for r in rows if r["demand_estimated"]),
        "lit_share": _round(_weighted(lit_share[near], buildings[near]), 3) if len(near) else None,
        "served_share": (
            _round(_weighted(served_share[near], buildings[near]), 3) if len(near) else None
        ),
        "communities_with_night_light": sum(1 for r in rows if r["lit"]),
        "mv_km": (
            {
                "median": round(float(np.median(mv_in)), 1),
                "min": round(float(np.min(mv_in)), 1),
                "max": round(float(np.max(mv_in)), 1),
            }
            if len(mv_in)
            else None
        ),
    }

    # priced on block 9's own length for the route, never the road length: one line, one cost on the
    # panel and on Summary
    line_usd = (
        x.per_km_usd * x.priced_km
        if (x.per_km_usd is not None and x.priced_km is not None)
        else None
    )
    study_people = float(sum(r["population"] or 0 for r in study))
    served = people + study_people
    cost = {
        "currency": "USD",
        "per_km_usd": x.per_km_usd,
        "route_km": route_km,
        "priced_km": x.priced_km,
        "line_usd": _round(line_usd),
        "basis": PRICED_NOTE if line_usd is not None else NO_PRICED,
        # over everyone the line passes: the corridor's communities and the study's own
        "per_person_usd": _round(line_usd / served) if line_usd and served else None,
        "per_community_usd": (
            _round(line_usd / (len(rows) + (1 if study else 0)))
            if line_usd and (rows or study)
            else None
        ),
    }

    study_demand = float(sum(r["demand_kwh_day"] for r in study)) if study else None
    share = (
        study_demand / (study_demand + demand)
        if study_demand is not None and study_demand + demand > 0
        else None
    )
    per_conn = (
        line_usd * share / x.study_connections
        if line_usd is not None and share is not None and x.study_connections
        else None
    )
    shared = {
        "study_demand_kwh_day": None if study_demand is None else round(study_demand, 1),
        "corridor_demand_kwh_day": round(demand, 1),
        "study_share": None if share is None else round(share, 4),
        "study_connections": _round(x.study_connections),
        "per_connection_usd": _round(per_conn),
        "block9_grid_per_connection_usd": x.grid_per_connection_usd,
        "block9_minigrid_per_connection_usd": x.minigrid_per_connection_usd,
        "label": TRUNK_LABEL,
    }

    def count(key: str) -> int | None:
        pts = x.facilities.get(key)
        return None if pts is None else int(inside(band_m, pts, x.projection).sum())

    # drawn only: simplified to DRAW_TOLERANCE_M and kept to five decimals (about a metre),
    # so a long road route stays small; route_km is the stored figure, never this line's
    def drawn(g_m: Any) -> dict[str, Any]:
        g = to_degrees(shapely.simplify(g_m, DRAW_TOLERANCE_M), x.projection)
        return dict(mapping(shapely.set_precision(g, 1e-5)))

    return {
        "status": "computed",
        "route": dict(x.route),
        "band": {
            "km": x.band_km,
            "choices": list(BANDS),
            "assumption": True,
            "rule": BAND_RULE.format(km=f"{x.band_km:g}"),
            "inside": INSIDE_RULE,
        },
        "geometry": {
            "line": drawn(to_metres(x.line, x.projection)),
            "band": drawn(band_m),
        },
        "study": study,
        "study_rule": STUDY_RULE,
        "at_grid": {
            "count": len(at_grid),
            "population": _round(float(sum(r["population"] or 0 for r in at_grid))),
            "rule": AT_GRID_RULE.format(line=AT_GRID_LINES[x.at_grid_basis]),
            "basis": x.at_grid_basis,
            "communities": at_grid[:LIST_LIMIT],
        },
        "communities": rows[:LIST_LIMIT],
        "truncated": len(rows) > LIST_LIMIT,
        "totals": totals,
        "cost": cost,
        "shared": shared,
        "facilities": {
            "health": count("health"),
            "schools": count("schools"),
            "productive_places": count("productive"),
            "note": FACILITY_NOTE,
        },
        "estimates": (
            "Where the Atlas gives a member no demand: its people / "
            f"{x.persons_per_household:g} people a household x {x.kwh_per_household_day:g} "
            "kWh a day a household (D)"
        ),
        "code_version": CODE_VERSION,
    }


class Kept:
    """The answers this process has given, per (run, route, band, lens): the screen reads
    only stored data, so an answer stands until the process ends."""

    def __init__(self, size: int = 64) -> None:
        self.size = size
        self._lock = threading.Lock()
        self._got: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()

    def get(self, key: tuple[Any, ...], make: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        with self._lock:
            if key in self._got:
                self._got.move_to_end(key)
                return self._got[key]
        got = make()
        # an answer a failed read left partial is given, never kept, so the next ask reads again
        if got.get("status") == "computed" and not got.get("partial"):
            with self._lock:
                self._got[key] = got
                while len(self._got) > self.size:
                    self._got.popitem(last=False)
        return got


KEPT = Kept()
