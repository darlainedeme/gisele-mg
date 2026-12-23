"""Find sites: the country's settlement table, precomputed once.

One row per DRE Atlas settlement, with every figure the screens and the ranking in
`gisele.core.screen` read, and a source column beside every grid distance. Built once per
country by `scripts/find_sites_table.py` from data already mirrored, and stored privately
beside the ranks tables: the Atlas republishes the relative wealth index, whose licence is
CC BY-NC 4.0. A pointer file names the current build. Screening only: no step reads it.

Each figure and its source is listed in the methods record and the data card: night light (Black
Marble's latest year), lit and served shares (the national precompute's buildings, HREA and OSM
lines), the grid distances (OSM, gridfinder and the Atlas, the nearer counting, its name kept),
protected areas (Overture land use), flood (JRC), wealth (the Atlas's mean index), cropland near a
river that flows all year (WorldCover, HydroRIVERS and RiverATLAS), travel times and economic
activity (the productive-use cells), roads (Overture), health posts and schools (MISAU, INGD-CENOE)
and growth (GHSL).

Distances are measured in each point's own UTM zone, as the batch's filter measures them
(`gisele.core.batch.line_distance_m`). A layer the country lacks leaves its columns empty,
and the data card says so.
"""

from __future__ import annotations

import hashlib
import io
import json
import time
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely

from gisele.core import batch
from gisele.core import screen as cs
from gisele.core.types import RasterWindow
from gisele.data import layout
from gisele.data.adapters import MEMO, DataContext
from gisele.data.storage import NotFound, ObjectStore, StoreError

REFERENCE_ID = "find-sites"
Log = Callable[[str], None]
SOURCES_KEY = b"gisele.sources"
VERSION_KEY = b"gisele:version"

# the tool's served rule (`block1.drop_distance_m`, `block1.hrea_threshold`)
DROP_M = 100.0
LIT_SCORE = 0.5
# a sample grid of n by n points over each outline's box; the points inside it count
GRID_N = 5
# points across a disk's diameter for the cropland share
DISK_N = 15
# WorldCover's cropland class
CROPLAND = 40
# WorldCover read at an eighth of its 10 m pixels (its overview, about 80 m)
WORLDCOVER_DECIMATE = 8
# the Overture road classes a vehicle uses (the productive-use travel model's table, less
# the footpaths); placeholder (D)
DRIVABLE = (
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "unclassified",
    "residential",
    "living_street",
    "service",
    "track",
    "unknown",
)
# block 1's protected classes, with the land use subtype "protected"
PROTECTED_CLASSES = ("national_park", "nature_reserve", "protected_area", "wilderness_area")
KM_PER_DEG = 111.32

ATLAS_COLUMNS = (
    "geohash",
    "village_name",
    "admin_cgaz_1",
    "admin_cgaz_2",
    "lon",
    "lat",
    "population",
    "num_buildings",
    "mean_rwi",
    "has_nightlight",
    "distance_to_existing_transmission_lines",
    "distance_to_planned_transmission_lines",
    "dist_nearest_hub_km",
)


# ------------------------------------------------------------------ the pure measurements


def _f(a: Any) -> np.ndarray:
    if isinstance(a, np.ndarray) and a.dtype.kind == "f":
        return a
    if isinstance(a, pa.ChunkedArray | pa.Array):
        a = a.to_pylist()
    return np.array([np.nan if v is None else float(v) for v in a], dtype=np.float64)


def nearest_km(lon: np.ndarray, lat: np.ndarray, geoms: Any) -> np.ndarray:
    """Km from each point to the nearest geometry, in the point's own UTM zone (the batch's
    filter); nan where there is none."""
    d = batch.line_distance_m(lon, lat, geoms) / 1000.0
    d[~np.isfinite(d)] = np.nan
    return np.asarray(d, dtype=np.float64)


def nearer(*pairs: tuple[np.ndarray, str]) -> tuple[np.ndarray, np.ndarray]:
    """The smaller of several distances, row by row, and the name of the one that won; nan
    and no name where none has a value."""
    n = len(pairs[0][0])
    km = np.full(n, np.nan)
    src = np.array([None] * n, dtype=object)
    for d, name in pairs:
        d = _f(d)
        better = np.isfinite(d) & (~np.isfinite(km) | (d < km))
        km[better] = d[better]
        src[better] = name
    return km, src


def grid_points(outlines: np.ndarray, n: int = GRID_N) -> tuple[np.ndarray, ...]:
    """Sample points inside each outline: an n by n grid over its box, those inside it, and
    its representative point where none falls inside. Returns (owner, lon, lat)."""
    b = shapely.bounds(outlines)
    t = (np.arange(n) + 0.5) / n
    gx = b[:, [0]] + (b[:, [2]] - b[:, [0]]) * t[None, :]
    gy = b[:, [1]] + (b[:, [3]] - b[:, [1]]) * t[None, :]
    xs = np.repeat(gx, n, axis=1)
    ys = np.tile(gy, (1, n))
    owner = np.repeat(np.arange(len(outlines)), n * n)
    x, y = xs.ravel(), ys.ravel()
    inside = shapely.contains_xy(outlines[owner], x, y)
    have = np.bincount(owner[inside], minlength=len(outlines)) > 0
    rp = shapely.point_on_surface(outlines[~have])
    owner = np.concatenate([owner[inside], np.flatnonzero(~have)])
    x = np.concatenate([x[inside], shapely.get_x(rp)])
    y = np.concatenate([y[inside], shapely.get_y(rp)])
    return owner, x, y


def disk_points(
    lon: np.ndarray, lat: np.ndarray, radius_km: float, n: int = DISK_N
) -> tuple[np.ndarray, ...]:
    """Points on an n by n grid within `radius_km` of each point. Returns (owner, lon, lat)."""
    t = (np.arange(n) + 0.5) / n * 2.0 - 1.0
    dx, dy = np.meshgrid(t, t)
    keep = dx**2 + dy**2 <= 1.0
    dx, dy = dx[keep] * radius_km, dy[keep] * radius_km
    k = len(dx)
    owner = np.repeat(np.arange(len(lon)), k)
    coslat = np.cos(np.radians(np.repeat(lat, k)))
    x = np.repeat(lon, k) + np.tile(dx, len(lon)) / (KM_PER_DEG * np.maximum(coslat, 1e-6))
    y = np.repeat(lat, k) + np.tile(dy, len(lon)) / 110.57
    return owner, x, y


def reduce(owner: np.ndarray, values: np.ndarray, n: int, how: str) -> np.ndarray:
    """Each owner's max, mean or share of true values over its finite samples; nan where it
    has none."""
    v = np.asarray(values, dtype=np.float64)
    ok = np.isfinite(v)
    o, v = owner[ok], v[ok]
    out = np.full(n, np.nan)
    count = np.bincount(o, minlength=n)
    has = count > 0
    if how == "max":
        m = np.full(n, -np.inf)
        np.maximum.at(m, o, v)
        out[has] = m[has]
    else:
        s = np.bincount(o, weights=v, minlength=n)
        out[has] = s[has] / count[has]
    return out


def sample(window: RasterWindow | None, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    if window is None:
        return np.full(len(lon), np.nan)
    v = np.asarray(window.sample(lon, lat), dtype=np.float64)
    if window.nodata is not None:
        v[v == window.nodata] = np.nan
    return v


def area_share(outlines: np.ndarray, polys: Any) -> np.ndarray:
    """The share of each outline's area inside any of `polys`, in degrees (a ratio of areas
    that close together barely moves with the projection); 0 where none overlaps."""
    out = np.zeros(len(outlines))
    geoms = np.asarray(list(polys), dtype=object)
    if not len(geoms) or not len(outlines):
        return out
    tree = shapely.STRtree(geoms)
    oi, pi = tree.query(outlines, predicate="intersects")
    for i in np.unique(oi):
        hit = geoms[pi[oi == i]]
        whole = float(shapely.area(outlines[i]))
        if whole <= 0:
            continue
        inter = shapely.intersection(outlines[i], shapely.union_all(hit))
        out[i] = min(1.0, float(shapely.area(inter)) / whole)
    return out


def _km_xy(lon: np.ndarray, lat: np.ndarray, lat0: float) -> np.ndarray:
    return np.column_stack(
        [np.asarray(lon) * KM_PER_DEG * np.cos(np.radians(lat0)), np.asarray(lat) * 110.57]
    )


def on_earth(lon: Any, lat: Any) -> np.ndarray:
    """Which points have finite coordinates within plus or minus 180 and 90 degrees."""
    x, y = _f(lon), _f(lat)
    with np.errstate(invalid="ignore"):
        return np.asarray(
            np.isfinite(x) & np.isfinite(y) & (np.abs(x) <= 180.0) & (np.abs(y) <= 90.0),
            dtype=bool,
        )


def finite_points(lon: Any, lat: Any) -> tuple[np.ndarray, np.ndarray, int]:
    """The points on earth (`on_earth`), and how many were dropped."""
    x, y = _f(lon), _f(lat)
    ok = on_earth(x, y)
    return x[ok], y[ok], int((~ok).sum())


def within(
    lon: np.ndarray, lat: np.ndarray, plon: np.ndarray, plat: np.ndarray, radius_km: float
) -> tuple[np.ndarray, np.ndarray]:
    """How many of the points (plon, plat) lie within `radius_km` of each settlement, and
    the nearest one's km (a local flat projection, fine at these radii); nan with none. A
    point off the earth is left out, and a settlement off it reads nan."""
    from scipy.spatial import cKDTree

    n = len(lon)
    counts, near = np.zeros(n), np.full(n, np.nan)
    plon, plat, _dropped = finite_points(plon, plat)
    rows = np.flatnonzero(on_earth(lon, lat))
    if not len(plon) or not len(rows):
        counts[~on_earth(lon, lat)] = np.nan
        return counts, near
    x, y = _f(lon)[rows], _f(lat)[rows]
    lat0 = float(np.mean(y))
    tree = cKDTree(_km_xy(plon, plat, lat0))
    xy = _km_xy(x, y, lat0)
    counts[:] = np.nan
    counts[rows] = [len(h) for h in tree.query_ball_point(xy, r=radius_km)]
    d, _ = tree.query(xy, k=1)
    near[rows] = d
    return counts, near


def nearest_cell(
    lon: np.ndarray, lat: np.ndarray, clon: np.ndarray, clat: np.ndarray
) -> np.ndarray:
    """The index of each settlement's nearest cell centre among the cells on earth; -1 for a
    settlement off it, or where no cell is."""
    from scipy.spatial import cKDTree

    out = np.full(len(lon), -1, dtype=np.int64)
    cells = np.flatnonzero(on_earth(clon, clat))
    rows = np.flatnonzero(on_earth(lon, lat))
    if not len(cells) or not len(rows):
        return out
    x, y = _f(lon)[rows], _f(lat)[rows]
    lat0 = float(np.mean(y))
    cx, cy = _f(clon)[cells], _f(clat)[cells]
    _, i = cKDTree(_km_xy(cx, cy, lat0)).query(_km_xy(x, y, lat0), k=1)
    out[rows] = cells[np.asarray(i, dtype=np.int64)]
    return out


@dataclass
class Served:
    """Each settlement's buildings with an HREA value, those lit, and those lit with a
    mapped line within the drop distance."""

    valued: np.ndarray
    lit: np.ndarray
    served: np.ndarray


def served_counts(
    outlines: np.ndarray,
    partitions: Iterable[Mapping[str, np.ndarray]],
    mapped_lines: Any,
    drop_m: float = DROP_M,
    lit_score: float = LIT_SCORE,
) -> Served:
    """The tool's served rule per settlement: a building is served when it is lit (HREA's
    lightscore at or above `lit_score`) and a mapped line lies within `drop_m` of it.
    `partitions` yields the precompute's buildings (`lon`, `lat`, `hrea_lightscore`), each
    building in exactly one; a building counts for the settlement whose outline holds it."""
    n = len(outlines)
    valued = np.zeros(n)
    lit = np.zeros(n)
    served = np.zeros(n)
    tree = shapely.STRtree(outlines)
    lines: Any = np.asarray(list(mapped_lines), dtype=object)
    for part in partitions:
        lon, lat = _f(part["lon"]), _f(part["lat"])
        if not len(lon):
            continue
        score = _f(part["hrea_lightscore"])
        pt, hull = tree.query(shapely.points(lon, lat), predicate="within")
        if not len(pt):
            continue
        s = score[pt]
        has = np.isfinite(s)
        np.add.at(valued, hull[has], 1.0)
        is_lit = has & (s >= lit_score)
        np.add.at(lit, hull[is_lit], 1.0)
        if is_lit.any() and len(lines):
            d = batch.line_distance_m(lon[pt][is_lit], lat[pt][is_lit], lines)
            np.add.at(served, hull[is_lit][d <= drop_m], 1.0)
    return Served(valued, lit, served)


# ------------------------------------------------------------------ the layers, read once


@dataclass
class Layers:
    """Everything the table is measured on, read once. Arrays are WGS 84; an empty array or
    None is a layer the country lacks."""

    iso3: str
    atlas: Mapping[str, np.ndarray]  # `ATLAS_COLUMNS`
    outlines: np.ndarray
    osm_mv: np.ndarray = field(default_factory=lambda: np.array([], dtype=object))
    osm_hv: np.ndarray = field(default_factory=lambda: np.array([], dtype=object))
    gridfinder: np.ndarray = field(default_factory=lambda: np.array([], dtype=object))
    substations: np.ndarray = field(default_factory=lambda: np.array([], dtype=object))
    protected: np.ndarray = field(default_factory=lambda: np.array([], dtype=object))
    roads: np.ndarray = field(default_factory=lambda: np.array([], dtype=object))
    perennial: np.ndarray = field(default_factory=lambda: np.array([], dtype=object))
    radiance: RasterWindow | None = None
    radiance_year: int | None = None
    flood: RasterWindow | None = None
    cropland: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None  # 1 cropland, 0 not
    growth: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None  # points of the land
    cells: Mapping[str, np.ndarray] | None = None  # lon, lat, tt_10k_h, tt_50k_h, mass
    health: tuple[np.ndarray, np.ndarray] | None = None  # lon, lat
    schools: tuple[np.ndarray, np.ndarray] | None = None
    buildings: Callable[[], Iterable[Mapping[str, np.ndarray]]] | None = None
    admin3: tuple[list[Any], list[Any]] | None = None  # ids, names
    versions: dict[str, str] = field(default_factory=dict)
    sources: list[dict[str, Any]] = field(default_factory=list)
    # rows of a point list left out for coordinates off the earth, by dataset
    dropped: dict[str, int] = field(default_factory=dict)


def _param(key: str) -> float:
    return float(cs.PARAMS[key].value)


def assemble(layers: Layers, log: Log = print) -> pa.Table:
    """The table: one row per settlement, sorted by geohash."""
    a = layers.atlas
    n = len(layers.outlines)
    lon, lat = _f(a["lon"]), _f(a["lat"])
    out: dict[str, Any] = {
        "geohash": [str(g) for g in a["geohash"]],
        "village_name": [None if v is None else str(v) for v in a["village_name"]],
        "admin_cgaz_1": [None if v is None else str(v) for v in a["admin_cgaz_1"]],
        "admin_cgaz_2": [None if v is None else str(v) for v in a["admin_cgaz_2"]],
        "lon": lon,
        "lat": lat,
        "population": _f(a["population"]),
        "num_buildings": _f(a["num_buildings"]),
        "rwi": _f(a["mean_rwi"]),
        "planned_km": _f(a["distance_to_planned_transmission_lines"]),
        "town_km": _f(a["dist_nearest_hub_km"]),
    }
    if layers.admin3 is not None:
        out["admin3_id"], out["admin3"] = layers.admin3
    t0 = time.time()

    # the outline's area and density
    from gisele.data.compare import areas_km2

    area = areas_km2(layers.outlines)
    out["area_km2"] = np.round(area, 6)
    with np.errstate(divide="ignore", invalid="ignore"):
        dens = np.where(area > 0, out["num_buildings"] / area, np.nan)
    out["density"] = np.round(dens, 2)

    # light and the served rule
    owner, gx, gy = grid_points(layers.outlines)
    out["radiance"] = reduce(owner, sample(layers.radiance, gx, gy), n, "max")
    out["radiance_year"] = np.full(n, float(layers.radiance_year or np.nan))
    if layers.buildings is not None:
        mapped = np.concatenate([layers.osm_mv, layers.osm_hv])
        sv = served_counts(layers.outlines, layers.buildings(), mapped)
        with np.errstate(divide="ignore", invalid="ignore"):
            out["lit_share"] = np.where(sv.valued > 0, sv.lit / sv.valued, np.nan)
            out["served_share"] = np.where(sv.valued > 0, sv.served / sv.valued, np.nan)
        out["buildings_valued"] = sv.valued
    else:
        out["lit_share"] = np.full(n, np.nan)
        out["served_share"] = np.full(n, np.nan)
        out["buildings_valued"] = np.full(n, np.nan)
    log(f"light and served ({time.time() - t0:.0f} s)")

    # the grid
    mv_osm = nearest_km(lon, lat, layers.osm_mv)
    mv_gf = nearest_km(lon, lat, layers.gridfinder)
    out["mv_km"], out["mv_source"] = nearer((mv_osm, "osm"), (mv_gf, "gridfinder"))
    out["mv_osm_km"], out["mv_gridfinder_km"] = mv_osm, mv_gf
    hv_osm = nearest_km(lon, lat, layers.osm_hv)
    hv_atlas = _f(a["distance_to_existing_transmission_lines"])
    out["hv_km"], out["hv_source"] = nearer((hv_osm, "osm"), (hv_atlas, "dre-atlas"))
    sub = nearest_km(lon, lat, layers.substations)
    out["substation_km"], out["substation_source"] = nearer((sub, "osm"))
    log(f"grid distances ({time.time() - t0:.0f} s)")

    # exclusions
    out["protected_share"] = np.round(area_share(layers.outlines, layers.protected), 4)
    flood = sample(layers.flood, gx, gy)
    with np.errstate(invalid="ignore"):
        out["flood_share"] = np.round(reduce(owner, (flood > 0).astype(float), n, "mean"), 4)
    out["flood_share"][~np.isfinite(reduce(owner, flood, n, "max"))] = np.nan

    # productive use and access
    if layers.cropland is not None:
        do, dx, dy = disk_points(lon, lat, _param("cropland_radius_km"))
        out["cropland_share"] = np.round(reduce(do, layers.cropland(dx, dy), n, "mean"), 4)
    else:
        out["cropland_share"] = np.full(n, np.nan)
    out["perennial_km"] = nearest_km(lon, lat, layers.perennial)
    near_water = out["perennial_km"] <= _param("water_radius_km")
    out["cropland_near_water"] = np.where(
        np.isfinite(out["cropland_share"]), np.where(near_water, out["cropland_share"], 0.0), np.nan
    )
    if layers.cells is not None and len(layers.cells["lon"]):
        i = nearest_cell(lon, lat, layers.cells["lon"], layers.cells["lat"])
        for k, col in (
            ("tt_town_h", "tt_10k_h"),
            ("tt_50k_h", "tt_50k_h"),
            ("econ_mass_25km", "mass_ghijklm_25km"),
        ):
            v = _f(layers.cells[col]) if col in layers.cells else np.full(len(i), np.nan)
            out[k] = np.where(i >= 0, v[np.maximum(i, 0)], np.nan)
    else:
        for k in ("tt_town_h", "tt_50k_h", "econ_mass_25km"):
            out[k] = np.full(n, np.nan)
    out["road_km"] = nearest_km(lon, lat, layers.roads)
    r = _param("services_radius_km")
    for key, pts in (("health", layers.health), ("school", layers.schools)):
        if pts is None:
            out[f"{key}_n"], out[f"{key}_km"] = np.full(n, np.nan), np.full(n, np.nan)
        else:
            out[f"{key}_n"], out[f"{key}_km"] = within(lon, lat, pts[0], pts[1], r)
    out["growth_pp"] = np.full(n, np.nan) if layers.growth is None else _f(layers.growth(lon, lat))
    log(f"productive use, access and growth ({time.time() - t0:.0f} s)")

    strings = {
        "geohash",
        "village_name",
        "admin_cgaz_1",
        "admin_cgaz_2",
        "admin3_id",
        "admin3",
        "mv_source",
        "hv_source",
        "substation_source",
    }
    cols = {
        k: pa.array(list(v), pa.string())
        if k in strings
        else pa.array(np.asarray(v, dtype=np.float64), pa.float64())
        for k, v in out.items()
    }
    table = pa.table(cols)
    return table.take(pc.sort_indices(table, sort_keys=[("geohash", "ascending")]))


def version_of(layers: Layers) -> str:
    parts = [cs.CODE_VERSION] + [f"{k}={layers.versions[k]}" for k in sorted(layers.versions)]
    return ";".join(parts)


# ------------------------------------------------------------------ storing and reading


def _prefix(iso3: str, unit: str | None = None) -> str:
    """The country's folder; a community table (`gisele.data.find_sites_communities`) has its
    own folder inside it, so the settlement table's pointer and key never move."""
    base = f"{layout.CACHE}/reference/{REFERENCE_ID}/{iso3.upper()}"
    return f"{base}/{unit}" if unit else base


def pointer_key(iso3: str, unit: str | None = None) -> str:
    return f"{_prefix(iso3, unit)}/current.json"


def table_key(iso3: str, version: str, unit: str | None = None) -> str:
    digest = hashlib.sha256(version.encode()).hexdigest()[:16]
    return f"{_prefix(iso3, unit)}/{digest}.parquet"


def coverage(table: pa.Table) -> dict[str, int]:
    """Rows with a value, column by column: the data card's coverage table."""
    out: dict[str, int] = {"rows": table.num_rows}
    for name in table.column_names:
        col = table.column(name)
        if pa.types.is_floating(col.type):
            v = _f(col)
            out[name] = int(np.isfinite(v).sum())
        else:
            out[name] = int(table.num_rows - col.null_count)
    return out


def write(
    private: ObjectStore,
    iso3: str,
    table: pa.Table,
    version: str,
    sources: list[dict[str, Any]],
    unit: str | None = None,
) -> str:
    """Store the table and point the country's current build at it (a community table's
    under its own `unit`)."""
    key = table_key(iso3, version, unit)
    meta = {
        VERSION_KEY: version.encode(),
        SOURCES_KEY: json.dumps(sources, ensure_ascii=False).encode(),
    }
    sink = io.BytesIO()
    pq.write_table(table.replace_schema_metadata(meta), sink, compression="zstd")
    private.put_bytes(key, sink.getvalue(), "application/vnd.apache.parquet")
    pointer = {
        "key": key,
        "version": version,
        "rows": table.num_rows,
        "sources": sources,
        "coverage": coverage(table),
    }
    private.put_bytes(pointer_key(iso3, unit), json.dumps(pointer).encode(), "application/json")
    with MEMO._lock:
        MEMO._data.pop((REFERENCE_ID, private.uri(""), iso3.upper(), unit or ""), None)
    return key


@dataclass(frozen=True)
class Loaded:
    table: pa.Table
    version: str
    sources: list[dict[str, Any]]
    columns: dict[str, np.ndarray]  # the columns as arrays, read once


def as_columns(table: pa.Table) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    for name in table.column_names:
        col = table.column(name)
        out[name] = (
            _f(col) if pa.types.is_floating(col.type) else np.asarray(col.to_pylist(), dtype=object)
        )
    return out


def from_table(table: pa.Table) -> Loaded:
    meta = table.schema.metadata or {}
    raw = meta.get(SOURCES_KEY)
    return Loaded(
        table=table,
        version=meta.get(VERSION_KEY, b"").decode() or "unknown",
        sources=list(json.loads(raw)) if raw else [],
        columns=as_columns(table),
    )


def load(private: ObjectStore | None, iso3: str, unit: str | None = None) -> Loaded | None:
    """The country's current table (a community table's, with its `unit`), read once a
    process; None where none is built."""
    if private is None:
        return None

    def read() -> Loaded | None:
        try:
            pointer = json.loads(private.get_bytes(pointer_key(iso3, unit)))
            data = private.get_bytes(str(pointer["key"]))
        except (NotFound, StoreError, ValueError, KeyError):
            return None
        return from_table(pq.read_table(io.BytesIO(data)))

    got: Loaded | None = MEMO.get((REFERENCE_ID, private.uri(""), iso3.upper(), unit or ""), read)
    return got


def built_countries(private: ObjectStore | None) -> list[str]:
    """The countries with a built table (a pointer file in the store), alphabetically."""
    if private is None:
        return []
    root = f"{layout.CACHE}/reference/{REFERENCE_ID}/"
    try:
        keys = private.list(root)
    except (NotFound, StoreError):
        return []
    out = set()
    for k in keys:
        rest = k[len(root) :] if k.startswith(root) else k.split(root, 1)[-1]
        iso3, _, name = rest.partition("/")
        if name == "current.json" and len(iso3) == 3:
            out.add(iso3.upper())
    return sorted(out)


# ------------------------------------------------------------------ reading the mirrors


def _geoms(fs: Any, mask: np.ndarray | None = None) -> np.ndarray:
    g = np.asarray(fs.geometry, dtype=object)
    return g if mask is None else g[mask]


def _col(fs: Any, name: str) -> np.ndarray:
    if name not in fs.columns:
        return np.array([None] * len(fs), dtype=object)
    return np.asarray(fs.column(name), dtype=object)


def smoke_rows(admin1: np.ndarray, geohash: np.ndarray, limit: int) -> np.ndarray:
    """A smoke run's rows: the first `limit` settlements by geohash of the province with the
    most settlements, so a check of the wiring reads few building partitions and tiles."""
    names, counts = np.unique(np.asarray([str(a) for a in admin1]), return_counts=True)
    top = names[int(np.argmax(counts))]
    idx = np.flatnonzero(np.asarray([str(a) for a in admin1]) == top)
    order = np.argsort(np.asarray([str(g) for g in geohash[idx]]), kind="stable")
    return np.sort(idx[order][:limit])


def partitions_for(lon: np.ndarray, lat: np.ndarray, res: int) -> set[str]:
    """The precompute's H3 partitions holding the points, with their neighbours, so an
    outline that crosses a partition's edge keeps its buildings."""
    import h3

    cells = {h3.latlng_to_cell(float(y), float(x), res) for x, y in zip(lon, lat, strict=True)}
    return {n for c in cells for n in h3.grid_disk(c, 1)}


def load_layers(
    ctx: DataContext, iso3: str, threads: int = 8, log: Log = print, limit: int | None = None
) -> Layers:
    """Every layer the table reads, from the stores (the public bucket, and the private one
    for the river tables), with each dataset's version and licence. `limit` builds a smoke
    table of that many settlements (`smoke_rows`), reading only their building partitions."""
    from gisele.data import adapters, boundaries, geoparquet, risks
    from gisele.data import history as dh
    from gisele.data import ranks_cells as rc
    from gisele.data import raster as dr
    from gisele.data import rivers as rv
    from gisele.data import sources as src
    from gisele.data.adapters import _key_of
    from gisele.data.overture import COUNTRY_BOUNDS
    from gisele.data.precompute import PRECOMPUTE_VERSION

    iso3 = iso3.upper()
    store = ctx.public
    if store is None:
        raise RuntimeError("needs the public store")
    entry = ctx.entry("dre-atlas-settlements", iso3)
    bounds = COUNTRY_BOUNDS.get(iso3)
    if entry is None or bounds is None:
        raise RuntimeError(f"no DRE Atlas extract for {iso3}")
    t0 = time.time()
    used: dict[str, Any] = {}

    def note(dataset: str, e: Any) -> None:
        if e is not None:
            used[dataset] = e

    # the settlements
    note("dre-atlas-settlements", entry)
    st = geoparquet.read_all(store, _key_of(store, entry.uri))
    outlines = shapely.from_wkb(st.column("geometry").to_numpy(zero_copy_only=False))
    atlas = {
        k: np.asarray(st.column(k).to_pylist(), dtype=object)
        if k in st.column_names
        else np.array([None] * st.num_rows, dtype=object)
        for k in ATLAS_COLUMNS
    }
    if limit is not None:
        keep = smoke_rows(atlas["admin_cgaz_1"], atlas["geohash"], limit)
        atlas = {k: v[keep] for k, v in atlas.items()}
        outlines = outlines[keep]
        used["smoke"] = f"{len(keep)} settlements"
    # a settlement's point: the release's own, else its outline's centroid
    lon, lat = _f(atlas["lon"]), _f(atlas["lat"])
    miss = ~np.isfinite(lon) | ~np.isfinite(lat)
    if miss.any():
        c = shapely.centroid(outlines[miss])
        lon[miss], lat[miss] = shapely.get_x(c), shapely.get_y(c)
    atlas["lon"], atlas["lat"] = lon, lat
    layers = Layers(iso3=iso3, atlas=atlas, outlines=np.asarray(outlines, dtype=object))
    log(f"{iso3}: {len(outlines):,} settlements ({time.time() - t0:.0f} s)")

    # the grid: OSM lines by voltage class, gridfinder's predicted lines, OSM substations
    grid = adapters.GRID_LINES.fetch_national(ctx, iso3).payload
    note("grid-lines", ctx.entry("grid-lines", iso3))
    if len(grid):
        source = _col(grid, "source")
        feature = _col(grid, "feature")
        vclass = _col(grid, "voltage_class")
        is_line = feature == "line"
        layers.osm_mv = _geoms(grid, is_line & (source == "osm") & (vclass != "HV"))
        layers.osm_hv = _geoms(grid, is_line & (source == "osm") & (vclass == "HV"))
        layers.gridfinder = _geoms(grid, is_line & (source == "gridfinder"))
        layers.substations = _geoms(grid, (source == "osm") & (feature == "substation"))
    log(
        f"grid: {len(layers.osm_mv):,} OSM MV, {len(layers.osm_hv):,} OSM HV, "
        f"{len(layers.gridfinder):,} gridfinder, {len(layers.substations):,} substations"
    )

    # protected areas and roads from Overture
    lu = ctx.entry("overture-land-use", iso3)
    if lu is not None:
        note("overture-land-use", lu)
        t = geoparquet.read_all(store, _key_of(store, lu.uri), ("geometry", "subtype", "class"))
        sub = np.asarray(t.column("subtype").to_pylist(), dtype=object)
        cls = np.asarray(t.column("class").to_pylist(), dtype=object)
        keep = (sub == "protected") | np.isin(cls, list(PROTECTED_CLASSES))
        g = shapely.from_wkb(t.column("geometry").to_numpy(zero_copy_only=False))
        layers.protected = np.asarray(g[keep], dtype=object)
    seg = ctx.entry("overture-segments", iso3)
    if seg is not None:
        note("overture-segments", seg)
        t = geoparquet.read_all(store, _key_of(store, seg.uri), ("geometry", "subtype", "class"))
        sub = np.asarray(t.column("subtype").to_pylist(), dtype=object)
        cls = np.asarray(t.column("class").to_pylist(), dtype=object)
        keep = (sub == "road") & np.isin(cls, list(DRIVABLE))
        g = shapely.from_wkb(t.column("geometry").to_numpy(zero_copy_only=False))
        layers.roads = np.asarray(g[keep], dtype=object)
    log(
        f"{len(layers.protected):,} protected areas, {len(layers.roads):,} road segments "
        f"({time.time() - t0:.0f} s)"
    )

    # night light: the latest year of Black Marble mirrored
    hctx = dh.history_context(ctx)
    lights = hctx.entry(rc.RADIANCE_SERIES, iso3)
    if lights is not None:
        note(rc.RADIANCE_SERIES, lights)
        with dr.open_raster(lights.uri) as ds:
            years = sorted(d for d in ds.descriptions if d and d.isdigit())
        if years:
            year = years[-1]
            got = rc.read_bands(lights.uri, bounds, (year,))
            if got is not None:
                (band,), tr, nodata = got
                layers.radiance = RasterWindow(band, tr, "EPSG:4326", nodata)
                layers.radiance_year = int(year)
    # the 100-year flood
    fl = risks.flood_window(ctx, iso3, bounds).payload
    if fl is not None:
        note("jrc-flood-rp100", ctx.entry("jrc-flood-rp100", iso3))
        layers.flood = RasterWindow(fl["depth_m"], fl["transform"], "EPSG:4326", None)
    log(f"night light {layers.radiance_year}, flood ({time.time() - t0:.0f} s)")

    # growth: GHSL built-up 2010 to 2020 over each point's block, by H3 partition
    series = hctx.entry("ghsl-built-s", iso3)
    if series is not None:
        note("ghsl-built-s", series)
        layers.growth = _growth_reader(series.uri, threads)

    # cropland: WorldCover tiles read at their overview
    wc = ctx.entry("esa-worldcover", iso3)
    if wc is not None:
        note("esa-worldcover", wc)
        tiles = {t: store.uri(k) for t, k in dict(wc.extra.get("tiles", {})).items()}
        layers.cropland = _cropland_reader(tiles)

    # rivers that flow in their lowest month
    try:
        net = rv.network(ctx, iso3)
        q = np.asarray(net.reaches.column("dis_m3_pmn"), dtype=np.float64)
        layers.perennial = np.asarray(net.reaches.geometry, dtype=object)[q > 0]
        used["hydrorivers"] = net.checksums[rv.HYDRORIVERS]
        used["riveratlas"] = net.checksums[rv.RIVERATLAS]
    except rv.Unavailable as err:
        log(f"rivers: {err}")

    # productive-use cells
    layers.cells = _productive_cells(ctx, iso3, used)

    # health posts and schools
    for name, attr in (("misau-health-facilities", "health"), ("ingd-schools", "schools")):
        e = ctx.entry(name, iso3)
        if e is None:
            continue
        note(name, e)
        t = geoparquet.read_all(store, _key_of(store, e.uri), ("geometry",))
        g = shapely.from_wkb(t.column("geometry").to_numpy(zero_copy_only=False))
        c = shapely.centroid(g)
        px, py, bad = finite_points(shapely.get_x(c), shapely.get_y(c))
        layers.dropped[name] = bad
        log(f"{name}: {len(px):,} points, {bad:,} left out (coordinates off the earth)")
        setattr(layers, attr, (px, py))

    # buildings from the national precompute, for light and the served rule
    prefix = f"{layout.PRECOMPUTE}/{iso3}/{PRECOMPUTE_VERSION}/buildings"
    keys = sorted(k for k in store.list(prefix) if k.endswith(".parquet"))
    if limit is not None:
        from gisele.data.precompute import PARTITION_RES

        want = partitions_for(lon, lat, PARTITION_RES)
        keys = [k for k in keys if k.rsplit("/", 1)[-1].removesuffix(".parquet") in want]
    log(f"{len(keys):,} building partitions")
    if keys:
        used["gisele-precompute"] = PRECOMPUTE_VERSION
        cols = ("lon", "lat", "hrea_lightscore")

        def parts() -> Iterable[Mapping[str, np.ndarray]]:
            def read(key: str) -> dict[str, np.ndarray]:
                t = pq.read_table(io.BytesIO(store.get_bytes(key)), columns=list(cols))
                return {k: _f(t.column(k)) for k in cols}

            with ThreadPoolExecutor(threads) as pool:
                yield from pool.map(read, keys)

        layers.buildings = parts

    # admin 3 from geoBoundaries, by each settlement's point
    adm = boundaries.load(store, iso3)
    if adm is not None:
        btable, bentry = adm
        note("geoboundaries", bentry)
        hits = boundaries.locate(btable, lon, lat, "admin3")
        layers.admin3 = (
            [h["id"] if h else None for h in hits],
            [h["name"] if h else None for h in hits],
        )

    layers.versions = {
        k: (v if isinstance(v, str) else str(getattr(v, "version", v))) for k, v in used.items()
    }
    if layers.radiance_year:
        layers.versions[rc.RADIANCE_SERIES] += f":{layers.radiance_year}"
    layers.sources = _sources(used, src, layers.dropped)
    log(f"layers read ({time.time() - t0:.0f} s)")
    return layers


def _sources(
    used: Mapping[str, Any], src: Any, dropped: Mapping[str, int] | None = None
) -> list[dict[str, Any]]:
    out = []
    for dataset, e in sorted(used.items()):
        known = src.SOURCES.get(dataset)
        row = {
            "dataset": dataset,
            "version": e if isinstance(e, str) else str(getattr(e, "version", "")),
            "licence": getattr(e, "licence", None) or (known.licence if known else None),
            "attribution": getattr(e, "attribution", None)
            or (known.attribution if known else None),
        }
        if dropped and dataset in dropped:
            row["rows_left_out"] = dropped[dataset]
        out.append(row)
    return out


def _productive_cells(
    ctx: DataContext, iso3: str, used: dict[str, Any]
) -> dict[str, np.ndarray] | None:
    """The productive-use cells (travel times and economic activity), from productive use
    v2's own catalogue, as its route reads them."""
    from gisele.data.adapters import _key_of
    from gisele.data.catalogue import Catalogue

    store = ctx.public
    if store is None:
        return None
    cat = Catalogue.load(store, prefix=layout.PRODUCTIVE_V2_CATALOGUE)
    e = cat.current("productive-cells", iso3)
    if e is None:
        return None
    key = _key_of(store, e.uri).rsplit("/", 1)[0] + "/cells.parquet"
    try:
        table = pq.read_table(io.BytesIO(store.get_bytes(key)))
    except (NotFound, StoreError):
        return None
    used["productive-cells"] = e
    want = ("lon", "lat", "tt_10k_h", "tt_50k_h", "mass_ghijklm_25km")
    return {k: _f(table.column(k)) for k in want if k in table.column_names}


def _growth_reader(url: str, threads: int) -> Callable[[np.ndarray, np.ndarray], np.ndarray]:
    import h3

    from gisele.data import ranks_cells as rc

    def read(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        out = np.full(len(lon), np.nan)
        groups: dict[str, list[int]] = {}
        for i, (x, y) in enumerate(zip(lon, lat, strict=True)):
            groups.setdefault(h3.latlng_to_cell(float(y), float(x), rc.PARTITION_RES), []).append(i)
        pad = rc.BLOCK_KM / 111.0

        def one(idx: list[int]) -> tuple[list[int], np.ndarray]:
            sub = np.asarray(idx)
            box = (
                float(lon[sub].min()) - pad,
                float(lat[sub].min()) - pad,
                float(lon[sub].max()) + pad,
                float(lat[sub].max()) + pad,
            )
            got = rc.read_bands(url, box, (rc.GROWTH_FROM, rc.GROWTH_TO))
            if got is None:
                return idx, np.full(len(idx), np.nan)
            (before, after), t, nodata = got
            return idx, rc.growth(before, after, t, nodata, lon[sub], lat[sub])

        with ThreadPoolExecutor(threads) as pool:
            for idx, values in pool.map(one, list(groups.values())):
                out[np.asarray(idx)] = values
        return out

    return read


def _cropland_reader(tiles: Mapping[str, str]) -> Callable[[np.ndarray, np.ndarray], np.ndarray]:
    """1 where WorldCover's class at a point is cropland, 0 where it is another class, nan
    off the mirrored tiles. Each 3-degree tile is read once at its overview."""
    from rasterio.enums import Resampling

    from gisele.data import raster as dr
    from gisele.data.adapters import WORLDCOVER

    cache: dict[str, RasterWindow | None] = {}

    def window(tile: str) -> RasterWindow | None:
        if tile not in cache:
            url = tiles.get(tile)
            if url is None:
                cache[tile] = None
            else:
                with dr.open_raster(url) as ds:
                    h, w = ds.height // WORLDCOVER_DECIMATE, ds.width // WORLDCOVER_DECIMATE
                    data = ds.read(1, out_shape=(h, w), resampling=Resampling.nearest)
                    t = ds.transform * ds.transform.scale(ds.width / w, ds.height / h)
                    cache[tile] = RasterWindow(
                        np.asarray(data), (t.a, t.b, t.c, t.d, t.e, t.f), "EPSG:4326", 0
                    )
        return cache[tile]

    def read(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        out = np.full(len(lon), np.nan)
        names = np.array(
            [WORLDCOVER.tile_name(float(x), float(y)) for x, y in zip(lon, lat, strict=True)]
        )
        for tile in np.unique(names):
            m = names == tile
            win = window(str(tile))
            if win is None:
                continue
            v = np.asarray(win.sample(lon[m], lat[m]), dtype=np.float64)
            out[m] = np.where(v == 0, np.nan, (v == CROPLAND).astype(float))
        return out

    return read


def build(
    ctx: DataContext, iso3: str, threads: int = 8, log: Log = print, limit: int | None = None
) -> Loaded:
    """The country's table from the stores, with its version and sources; a smoke table of
    `limit` settlements when given (never written as the country's current table)."""
    layers = load_layers(ctx, iso3, threads=threads, log=log, limit=limit)
    table = assemble(layers, log=log)
    meta = {
        VERSION_KEY: version_of(layers).encode(),
        SOURCES_KEY: json.dumps(layers.sources, ensure_ascii=False).encode(),
    }
    return from_table(table.replace_schema_metadata(meta))
