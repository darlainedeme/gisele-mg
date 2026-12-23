"""Find sites' communities: the settlement atlas's outlines merged into communities, one table per
merge distance, built from the country's settlement table (`gisele.data.find_sites`) and the atlas's
own outlines.

Why: the atlas often draws one village as several outlines a few hundred metres apart, so a screen
on single outlines misses villages whose parts are each small.

**The rule: an anchor-based radius merge, with no chaining.** The outline with the most
buildings not yet in a community anchors the next one, and takes every outline not yet in one
whose edge is within D metres of its own edge. A member never brings in outlines near itself
but farther than D from the anchor. Ties go by the atlas's id, so every run merges the same.
D is 500 m by default and 1,000 m as the switch. Distances are exact edge-to-edge distances
(GEOS's `dwithin`) in a transverse Mercator centred on the country's settlements, whose scale
error stays under 0.5% across a country ten degrees wide.

**The aggregation, as the script makes it:** sums for buildings, population and the outlines' area;
the nearest of the members' distances (lines, substation, road, rivers, travel times, town, health
post and school); the most of the members' night light, economic mass and services counts;
building-weighted shares, the wealth index's included (a column only); density over the community's
convex hull; the name, provinces and id of the anchor, the largest member. Each distance keeps the
source of the member it came from. The community's outline is the union of its members' outlines,
which the server makes from their ids when a study starts, so none is stored here.

The tables are stored privately beside the settlement table, each in its own folder, and
read the same way (`find_sites.load` with its unit). Screening only: no step reads them.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import shapely

from gisele.data import find_sites as fs

CODE_VERSION = "find-sites-communities/1"
# D, the merge distance in metres: 500 by default, 1,000 as the switch; placeholder (D) until
# the gap one low-voltage span bridges is described in the methods page
MERGE_M = (500, 1000)
DEFAULT_M = 500
OUTLINES = "outlines"  # the atlas's outlines as they are, unmerged
# the smallest hull a density divides by, as the script clips it
MIN_HULL_KM2 = 0.01

SUM = ("population", "num_buildings", "buildings_valued", "area_km2")
NEAREST = (
    "planned_km",
    "town_km",
    "mv_km",
    "mv_osm_km",
    "mv_gridfinder_km",
    "hv_km",
    "substation_km",
    "perennial_km",
    "tt_town_h",
    "tt_50k_h",
    "road_km",
    "health_km",
    "school_km",
)
MOST = ("radiance", "radiance_year", "econ_mass_25km", "health_n", "school_n")
WEIGHTED = (
    "rwi",
    "lit_share",
    "served_share",
    "protected_share",
    "flood_share",
    "cropland_share",
    "cropland_near_water",
    "growth_pp",
)
ANCHOR = ("geohash", "village_name", "admin_cgaz_1", "admin_cgaz_2", "admin3_id", "admin3")
SOURCE_OF = {"mv_source": "mv_km", "hv_source": "hv_km", "substation_source": "substation_km"}
STRINGS = (*ANCHOR, *SOURCE_OF, "member_ids", "member_names")


def unit_of(d_m: int) -> str:
    return f"communities-{int(d_m)}m"


UNITS = (*(unit_of(d) for d in MERGE_M), OUTLINES)
DEFAULT_UNIT = unit_of(DEFAULT_M)


def distance_of(unit: str) -> int | None:
    """A community unit's merge distance in metres; None for the atlas's outlines."""
    for d in MERGE_M:
        if unit == unit_of(d):
            return d
    return None


def table_unit(unit: str) -> str | None:
    """The store's folder for a unit: None for the settlement table itself."""
    return None if unit == OUTLINES else unit


# ------------------------------------------------------------------ the merge


def projection(lon: np.ndarray, lat: np.ndarray) -> Any:
    """Degrees to metres: a transverse Mercator centred on the settlements' box."""
    from pyproj import Transformer

    ok = np.isfinite(lon) & np.isfinite(lat)
    lon0 = (float(np.min(lon[ok])) + float(np.max(lon[ok]))) / 2 if ok.any() else 0.0
    lat0 = (float(np.min(lat[ok])) + float(np.max(lat[ok]))) / 2 if ok.any() else 0.0
    crs = (
        f"+proj=tmerc +lat_0={lat0:.4f} +lon_0={lon0:.4f} +k=1 +x_0=0 +y_0=0"
        " +ellps=WGS84 +units=m +no_defs"
    )
    return Transformer.from_crs("EPSG:4326", crs, always_xy=True)


def to_metres(geoms: np.ndarray, tr: Any) -> np.ndarray:
    """The outlines in the projection's metres, made valid; a missing one stays missing."""

    def move(xy: np.ndarray) -> np.ndarray:
        x, y = tr.transform(xy[:, 0], xy[:, 1])
        return np.column_stack([x, y])

    out = shapely.transform(np.asarray(geoms, dtype=object), move)
    return np.asarray(shapely.make_valid(out), dtype=object)


def merge(geoms_m: np.ndarray, buildings: np.ndarray, ids: Any, d_m: float) -> np.ndarray:
    """Each outline's community, numbered 0 to n-1 in the order the anchors were taken: the
    anchor-based radius merge with no chaining (the module's rule)."""
    n = len(geoms_m)
    b = np.nan_to_num(np.asarray(buildings, dtype=float), nan=0.0)
    order = np.lexsort((np.asarray([str(i) for i in ids]), -b))
    geoms_m = np.asarray(geoms_m, dtype=object)
    tree = shapely.STRtree(geoms_m)
    lab = np.full(n, -1, dtype=np.int64)
    cid = 0
    for i in order:
        if lab[i] >= 0:
            continue
        g = geoms_m[i]
        if g is not None and not shapely.is_empty(g):
            near = tree.query(g, predicate="dwithin", distance=float(d_m))
            near = near[lab[near] < 0]
            lab[near] = cid
        lab[i] = cid
        cid += 1
    return lab


# ------------------------------------------------------------------ the aggregation


def _groups(labels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The rows in community order, and where each community starts in it."""
    order = np.argsort(labels, kind="stable")
    starts = np.r_[0, np.flatnonzero(np.diff(labels[order])) + 1]
    return order, starts


def _sum(v: np.ndarray, starts: np.ndarray) -> np.ndarray:
    missing = np.isnan(v)
    s = np.add.reduceat(np.where(missing, 0.0, v), starts)
    none = np.logical_and.reduceat(missing, starts)
    return np.where(none, np.nan, s)


def _weighted(v: np.ndarray, w: np.ndarray, starts: np.ndarray) -> np.ndarray:
    ok = np.isfinite(v)
    num = np.add.reduceat(np.where(ok, v * w, 0.0), starts)
    den = np.add.reduceat(np.where(ok, w, 0.0), starts)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, num / den, np.nan)


def aggregate(
    cols: Mapping[str, np.ndarray], labels: np.ndarray, geoms_m: np.ndarray, tr: Any
) -> pa.Table:
    """One row per community, with the settlement table's columns aggregated by the module's
    rules, and its members: `members` (how many), `member_ids` (";"-joined, the anchor
    first, then by buildings) and `member_names` (the same order, "|"-joined, for the study
    page to name each pick); and its hull (`hull_km2`). `area_km2` is the members' outlines'
    area; `density` is the buildings over the hull. `lon` and `lat` are the hull's centre."""
    order, starts = _groups(labels)
    sizes = np.diff(np.r_[starts, len(order)])
    ids = np.asarray([str(x) for x in cols["geohash"]], dtype=object)
    b = np.nan_to_num(fs._f(cols["num_buildings"]), nan=0.0)
    # the anchor of each community: its largest member, ties by id (as the merge took it)
    anchors = np.empty(len(starts), dtype=np.int64)
    members: list[str] = []
    names: list[str] = []
    village = cols.get("village_name")
    for ci, (s, n) in enumerate(zip(starts, sizes, strict=True)):
        g = order[s : s + n]
        g = g[np.lexsort((ids[g], -b[g]))]
        anchors[ci] = g[0]
        members.append(";".join(ids[g]))
        names.append(
            "|".join(
                "" if village is None or village[j] is None else str(village[j]).replace("|", "/")
                for j in g
            )
        )
    out: dict[str, Any] = {}
    for k in ANCHOR:
        if k in cols:
            out[k] = [
                None if v is None else str(v) for v in np.asarray(cols[k], dtype=object)[anchors]
            ]
    out["members"] = sizes.astype(np.float64)
    out["member_ids"] = members
    out["member_names"] = names
    w = b[order]
    for k in SUM:
        if k in cols:
            out[k] = _sum(fs._f(cols[k])[order], starts)
    for k in NEAREST:
        if k in cols:
            out[k] = np.fmin.reduceat(fs._f(cols[k])[order], starts)
    for k in MOST:
        if k in cols:
            out[k] = np.fmax.reduceat(fs._f(cols[k])[order], starts)
    for k in WEIGHTED:
        if k in cols:
            out[k] = _weighted(fs._f(cols[k])[order], w, starts)
    # each distance's source: the member the nearest distance came from
    for src, dist in SOURCE_OF.items():
        if src in cols and dist in cols:
            v = fs._f(cols[dist])
            s_col = np.asarray(cols[src], dtype=object)
            picked: list[str | None] = []
            for s, n in zip(starts, sizes, strict=True):
                g = order[s : s + n]
                vals = v[g]
                j = g[int(np.nanargmin(vals))] if np.isfinite(vals).any() else g[0]
                picked.append(None if s_col[j] is None else str(s_col[j]))
            out[src] = picked
    # the hull: over every member's outline; a community without outlines has none
    gm = np.asarray(geoms_m, dtype=object)
    hulls = np.full(len(starts), None, dtype=object)
    for ci, (s, n) in enumerate(zip(starts, sizes, strict=True)):
        parts = [g for g in gm[order[s : s + n]] if g is not None and not shapely.is_empty(g)]
        if parts:
            hulls[ci] = shapely.convex_hull(shapely.GeometryCollection(parts))
    hull_km2 = np.asarray([shapely.area(h) / 1e6 if h is not None else np.nan for h in hulls])
    out["hull_km2"] = np.round(hull_km2, 6)
    if "area_km2" in out:
        out["area_km2"] = np.round(out["area_km2"], 6)
    if "num_buildings" in out:
        out["density"] = np.round(out["num_buildings"] / np.clip(hull_km2, MIN_HULL_KM2, None), 2)
    # the hull's centre, back in degrees; the anchor's point where there is no hull
    lon = fs._f(cols["lon"])[anchors].copy()
    lat = fs._f(cols["lat"])[anchors].copy()
    has = np.asarray([h is not None for h in hulls])
    if has.any():
        c = shapely.centroid(hulls[has])
        x, y = tr.transform(shapely.get_x(c), shapely.get_y(c), direction="INVERSE")
        lon[has], lat[has] = np.round(x, 7), np.round(y, 7)
    out["lon"], out["lat"] = lon, lat
    table = pa.table(
        {
            k: pa.array(list(v), pa.string())
            if k in STRINGS
            else pa.array(np.asarray(v, dtype=np.float64), pa.float64())
            for k, v in out.items()
        }
    )
    return table.take(pc.sort_indices(table, sort_keys=[("geohash", "ascending")]))


# ------------------------------------------------------------------ the build


def outlines_for(ctx: Any, iso3: str, geohash: Any) -> tuple[np.ndarray, Any]:
    """The atlas's outline for each of the table's settlements, joined by id, from the same
    mirror the settlement table was built on; a settlement the mirror lacks has none."""
    from gisele.data import geoparquet
    from gisele.data.adapters import _key_of

    store = ctx.public
    entry = ctx.entry("dre-atlas-settlements", iso3.upper())
    if store is None or entry is None:
        raise RuntimeError(f"no DRE Atlas extract for {iso3}")
    st = geoparquet.read_all(store, _key_of(store, entry.uri))
    shapes = shapely.from_wkb(st.column("geometry").to_numpy(zero_copy_only=False))
    by_id = {str(g): s for g, s in zip(st.column("geohash").to_pylist(), shapes, strict=True)}
    got = np.asarray([by_id.get(str(g)) for g in geohash], dtype=object)
    return got, entry


def build(
    ctx: Any,
    private: Any,
    iso3: str,
    distances: Sequence[int] = MERGE_M,
    log: fs.Log = print,
    limit: int | None = None,
) -> Iterator[tuple[str, fs.Loaded]]:
    """Each community table, with its unit, from the country's stored settlement table and
    the atlas's outlines. `limit` merges a smoke subset (`find_sites.smoke_rows`)."""
    iso3 = iso3.upper()
    loaded = fs.load(private, iso3)
    if loaded is None:
        raise RuntimeError(f"no Find sites settlement table is built for {iso3}")
    t0 = time.time()
    cols = dict(loaded.columns)
    if limit is not None:
        keep = fs.smoke_rows(cols["admin_cgaz_1"], cols["geohash"], limit)
        cols = {k: v[keep] for k, v in cols.items()}
    geoms, entry = outlines_for(ctx, iso3, cols["geohash"])
    lon, lat = fs._f(cols["lon"]), fs._f(cols["lat"])
    without = np.asarray([g is None for g in geoms])
    if without.any():
        # a settlement without an outline merges by its point
        geoms[without] = shapely.points(lon[without], lat[without])
    tr = projection(lon, lat)
    geoms_m = to_metres(geoms, tr)
    log(f"{iso3}: {len(geoms):,} outlines read and projected ({time.time() - t0:.0f} s)")
    for d in distances:
        t1 = time.time()
        labels = merge(geoms_m, cols["num_buildings"], cols["geohash"], d)
        table = aggregate(cols, labels, geoms_m, tr)
        unit = unit_of(d)
        version = f"{loaded.version};{CODE_VERSION};merge_m={int(d)}" + (
            f";smoke={len(geoms)}" if limit is not None else ""
        )
        sources = [
            *loaded.sources,
            {
                "dataset": "find-sites-communities",
                "version": CODE_VERSION,
                "merge_m": int(d),
                "settlements": len(geoms),
                "settlements_without_outline": int(without.sum()),
                "outlines_release": getattr(entry, "version", None),
                "licence": None,
                "attribution": ("the anchor-based radius merge of the atlas's outlines"),
            },
        ]
        meta = {fs.VERSION_KEY: version.encode(), fs.SOURCES_KEY: json.dumps(sources).encode()}
        out = fs.from_table(table.replace_schema_metadata(meta))
        log(f"{unit}: {table.num_rows:,} communities ({time.time() - t1:.1f} s)")
        yield unit, out
