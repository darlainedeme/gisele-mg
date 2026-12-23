"""How a place compares: the reference table over a country's DRE Atlas settlements, and any
polygon's own indicators, read with the same code.

- The layers are the tool's own: the per-building precompute (footprint area and HREA light
  score), the relative wealth index (`wealth.read_rwi`, block 3's lookup) and the national
  grid layer (block 1's mapped connection points, `mapped_mask`).
- `site_indicators` measures one polygon; `build_reference` measures every Atlas settlement
  over its own outline, streaming the precompute once, partition by partition. A settlement's
  row equals `site_indicators` on its outline (the test checks it).
- The index is CC BY-NC 4.0, so the table holds derived values of it and lives in the
  private store with the index's own cache, never in the public bucket.

The arithmetic is `gisele.core.compare`'s; this module only reads and assembles.
"""

from __future__ import annotations

import io
import time
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core import compare as cc
from gisele.core import wealth as cw
from gisele.core.block1.context import mapped_mask
from gisele.core.geometry import WGS84, project, utm_epsg
from gisele.core.types import FeatureSet
from gisele.data import adapters, geoparquet, layout, wealth
from gisele.data.adapters import DataContext
from gisele.data.precompute import PRECOMPUTE_VERSION, read_precomputed
from gisele.data.storage import ObjectStore

REFERENCE_ID = "compare-reference"
BUILDING_COLUMNS = ("lon", "lat", "area_m2", "hrea_lightscore")
SETTLEMENT_COLUMNS = ("geohash", "village_name", "admin_cgaz_1", "admin_cgaz_2", "lon", "lat")
Log = Callable[[str], None]


@dataclass(frozen=True)
class Layers:
    """The national layers a polygon is measured on, read once."""

    rwi: Mapping[int, float]  # zoom-14 tile key -> index
    grid: np.ndarray  # mapped connection points, EPSG:4326
    versions: Mapping[str, str]


def load_layers(ctx: DataContext, iso3: str) -> Layers:
    rwi = wealth.read_rwi(ctx, iso3).payload
    grid = adapters.GRID_LINES.fetch_national(ctx, iso3)
    entry = ctx.entry("grid-lines", iso3)
    dre = ctx.entry("dre-atlas-settlements", iso3)
    return Layers(
        rwi={} if rwi is None else dict(zip(rwi.key.tolist(), rwi.rwi.tolist(), strict=True)),
        grid=grid.payload.geometry[mapped_mask(grid.payload)],
        versions={
            "precompute": PRECOMPUTE_VERSION,
            "meta-rwi": "none" if rwi is None else rwi.version,
            "grid-lines": "none" if entry is None else entry.version,
            "dre-atlas-settlements": "none" if dre is None else dre.version,
        },
    )


def version(layers: Layers) -> str:
    """The reference table's version: its code and every layer's version."""
    parts = [cc.CODE_VERSION] + [f"{k}={layers.versions[k]}" for k in sorted(layers.versions)]
    return ";".join(parts)


def reference_key(iso3: str, version_: str) -> str:
    import hashlib

    digest = hashlib.sha256(version_.encode()).hexdigest()[:16]
    return f"{layout.CACHE}/reference/{REFERENCE_ID}/{iso3.upper()}/{digest}.parquet"


# ------------------------------------------------------------------ the shared pieces


def rwi_at(lookup: Mapping[int, float], lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Each point's index: its zoom-14 tile's, or the nearest tile's within two, ring by
    ring and in block 3's order (`wealth.site_inputs`); nan where none has one."""
    x, y = cw.tile_xy(np.asarray(lon), np.asarray(lat))
    out = np.full(len(x), np.nan)
    if not len(x):
        return out
    keys = cw.tile_key(x, y)
    uniq, inverse = np.unique(keys, return_inverse=True)
    vals = np.full(len(uniq), np.nan)
    for i, k in enumerate(uniq.tolist()):
        tx, ty = int(k) >> 20, int(k) & ((1 << 20) - 1)
        got = lookup.get(int(k))
        if got is None:
            for d in (1, 2):
                for dx in range(-d, d + 1):
                    for dy in range(-d, d + 1):
                        if max(abs(dx), abs(dy)) != d or got is not None:
                            continue
                        near = cw.tile_key(np.array([tx + dx]), np.array([ty + dy]))
                        got = lookup.get(int(near[0]))
                if got is not None:
                    break
        if got is not None:
            vals[i] = got
    out[:] = vals[inverse]
    return out


def _crs(poly: BaseGeometry) -> str:
    c = poly.centroid
    return f"EPSG:{utm_epsg(float(c.x), float(c.y))}"


def areas_km2(polys: np.ndarray) -> np.ndarray:
    """Each polygon's area in its own UTM zone (block 0's working CRS), km2."""
    out = np.zeros(len(polys))
    crs = np.array([_crs(p) for p in polys], dtype=object)
    for zone in np.unique(crs):
        sel = crs == zone
        out[sel] = shapely.area(project(polys[sel], WGS84, str(zone))) / 1e6
    return out


def grid_km(polys: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """Each polygon's edge distance to the nearest mapped connection point, in its own UTM
    zone, as block 1's `mapped_candidates`; nan with no grid."""
    out = np.full(len(polys), np.nan)
    if not len(grid) or not len(polys):
        return out
    crs = np.array([_crs(p) for p in polys], dtype=object)
    for zone in np.unique(crs):
        sel = np.flatnonzero(crs == zone)
        lines = project(grid, WGS84, str(zone))
        tree = shapely.STRtree(lines)
        poly_m = project(polys[sel], WGS84, str(zone))
        _idx, dist = tree.query_nearest(poly_m, return_distance=True, all_matches=False)
        out[sel] = dist / 1000.0
    return out


def _measure(
    area_km2: float, buildings: Mapping[str, np.ndarray], km: float, layers: Layers
) -> dict[str, float | None]:
    lon, lat = buildings["lon"], buildings["lat"]
    order = np.lexsort((lat, lon))  # a fixed order, so the arithmetic is the same each time
    return cc.indicators(
        area_km2,
        buildings["area_m2"][order],
        buildings["hrea_lightscore"][order],
        rwi_at(layers.rwi, lon[order], lat[order]),
        km,
    )


def _floats(fs: FeatureSet | pa.Table, name: str) -> np.ndarray:
    col = fs.column(name)
    raw = col.to_numpy(zero_copy_only=False) if isinstance(col, pa.ChunkedArray) else col
    return np.array([np.nan if v is None else v for v in raw], dtype=np.float64)


# ------------------------------------------------------------------ one polygon


def measure_polygon(
    polygon: BaseGeometry, buildings: Mapping[str, np.ndarray], layers: Layers
) -> dict[str, float | None]:
    """The five indicators of one polygon from buildings (`BUILDING_COLUMNS`) that may reach
    beyond it: those whose centroid lies within it count."""
    lon, lat = buildings["lon"], buildings["lat"]
    inside = shapely.within(shapely.points(lon, lat), polygon) if len(lon) else np.zeros(0, bool)
    cols = {k: np.asarray(buildings[k], dtype=np.float64)[inside] for k in BUILDING_COLUMNS}
    poly = np.array([polygon], dtype=object)
    return _measure(float(areas_km2(poly)[0]), cols, float(grid_km(poly, layers.grid)[0]), layers)


def site_indicators(
    ctx: DataContext, iso3: str, polygon: BaseGeometry, layers: Layers
) -> dict[str, float | None] | None:
    """The five indicators of one polygon, or None where the country has no precompute."""
    got = read_precomputed(ctx, iso3, polygon)
    if got is None:
        return None
    b, _cells = got
    return measure_polygon(polygon, {k: _floats(b, k) for k in BUILDING_COLUMNS}, layers)


# ------------------------------------------------------------------ the reference table


def _partitions(store: ObjectStore, iso3: str) -> list[str]:
    prefix = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}/buildings"
    return sorted(k for k in store.list(prefix) if k.endswith(".parquet"))


def build_reference(
    settlements: pa.Table,
    partitions: Iterable[pa.Table],
    layers: Layers,
    log: Log = print,
) -> pa.Table:
    """Every settlement measured over its own outline, sorted by geohash. `partitions`
    yields the precompute's building tables (at least `BUILDING_COLUMNS`), each building in
    exactly one of them."""
    hulls = shapely.from_wkb(settlements.column("geometry").to_numpy(zero_copy_only=False))
    tree = shapely.STRtree(hulls)
    hull_i: list[np.ndarray] = []
    cols: dict[str, list[np.ndarray]] = {k: [] for k in BUILDING_COLUMNS}
    seen = 0
    for table in partitions:
        if table.num_rows == 0:
            continue
        lon, lat = _floats(table, "lon"), _floats(table, "lat")
        pt, hull = tree.query(shapely.points(lon, lat), predicate="within")
        hull_i.append(hull)
        for k in BUILDING_COLUMNS:
            cols[k].append(_floats(table, k)[pt])
        seen += table.num_rows
    log(f"{seen:,} buildings read, {sum(len(h) for h in hull_i):,} inside a settlement")
    h = np.concatenate(hull_i) if hull_i else np.zeros(0, np.int64)
    joined = {k: (np.concatenate(v) if v else np.zeros(0)) for k, v in cols.items()}
    order = np.argsort(h, kind="stable")
    h = h[order]
    joined = {k: v[order] for k, v in joined.items()}
    bounds = np.searchsorted(h, np.arange(len(hulls) + 1))
    area = areas_km2(hulls)
    km = grid_km(hulls, layers.grid)
    rows: dict[str, list[Any]] = {k: [] for k, _l, _u in cc.INDICATORS}
    count = []
    for i in range(len(hulls)):
        s, e = bounds[i], bounds[i + 1]
        part = {k: v[s:e] for k, v in joined.items()}
        got = _measure(float(area[i]), part, float(km[i]), layers)
        for k in rows:
            rows[k].append(got[k])
        count.append(int(e - s))
    out = {
        "geohash": settlements.column("geohash"),
        "name": settlements.column("village_name"),
        "admin1": settlements.column("admin_cgaz_1"),
        "admin2": settlements.column("admin_cgaz_2"),
        "lon": settlements.column("lon"),
        "lat": settlements.column("lat"),
        "area_km2": pa.array(np.round(area, 6)),
        "buildings": pa.array(count, pa.int64()),
        **{k: pa.array(v, pa.float64()) for k, v in rows.items()},
    }
    table = pa.table(out)
    return table.take(pc.sort_indices(table, sort_keys=[("geohash", "ascending")]))


def build(
    ctx: DataContext, iso3: str = "MOZ", threads: int = 16, log: Log = print
) -> tuple[pa.Table, str]:
    """The reference table for a country from the stores, and its version."""
    t0 = time.time()
    layers = load_layers(ctx, iso3)
    entry = ctx.entry("dre-atlas-settlements", iso3)
    if entry is None or ctx.public is None:
        raise RuntimeError(f"no DRE Atlas extract for {iso3} in the catalogue")
    store = ctx.public
    settlements = geoparquet.read_all(
        store, adapters._key_of(store, entry.uri), (*SETTLEMENT_COLUMNS, "geometry")
    )
    keys = _partitions(store, iso3)
    log(f"{iso3}: {settlements.num_rows:,} settlements, {len(keys):,} precompute partitions")

    def read(key: str) -> pa.Table:
        return pq.read_table(io.BytesIO(store.get_bytes(key)), columns=list(BUILDING_COLUMNS))

    with ThreadPoolExecutor(threads) as pool:
        table = build_reference(settlements, pool.map(read, keys), layers, log)
    v = version(layers)
    log(f"built in {time.time() - t0:.0f} s, version {v}")
    return table, v


def write(store: ObjectStore, iso3: str, table: pa.Table, version_: str) -> str:
    key = reference_key(iso3, version_)
    sink = io.BytesIO()
    meta = {b"gisele:version": version_.encode(), b"gisele:code": cc.CODE_VERSION.encode()}
    pq.write_table(table.replace_schema_metadata(meta), sink, compression="zstd")
    store.put_bytes(key, sink.getvalue(), "application/vnd.apache.parquet")
    return key
