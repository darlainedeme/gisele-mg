"""The ranks' cell figures: the figures the DRE Atlas does not give per settlement, placed among the
populated cells of the site's admin 3, admin 2, admin 1 and country:

- the set is populated cells only: a cell enters when it holds a building or people
  (condition 2), so empty forest, water and bush do not lift every settlement to the top;
- like for like (condition 1): the site's figure is measured on its own cells from the same
  table and the same release, as each member's is;
- the units are geoBoundaries' (`gisele.data.boundaries`) for site and set alike, each cell
  placed by its centre;
- a rank below 20 members, every level naming its set and count (`gisele.core.ranks`).

The cells are the national precompute's H3 resolution 8 cells (about 0.74 km2 each), with their
population (WorldPop) and buildings (Overture). It ranks population density and building density per
km2 of each cell's own area, the share of lit homes from HREA, the Global Wind Atlas's mean speed at
50 m at the cell's centre, and the built-up surface GHSL adds from 2010 to 2020 over a square of
about the cell's size around its centre (percentage points of the land), and Black Marble's annual
night-light radiance at the cell's centre.

Built once per country from data already mirrored,
and stored privately beside the settlement table.
"""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import h3
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core import ranks as cr
from gisele.core.types import RasterWindow
from gisele.data import boundaries, layout
from gisele.data import sources as src
from gisele.data.adapters import MEMO, DataContext
from gisele.data.precompute import PRECOMPUTE_VERSION, read_precomputed
from gisele.data.storage import NotFound, ObjectStore, StoreError

REFERENCE_ID = "ranks-cells"
CODE_VERSION = "ranks-cells/2"
READ = (
    "cell_id",
    "lon",
    "lat",
    "population",
    "n_buildings",
    "hrea_mean",
    "n_buildings_hrea",
)
SET_NAME = "populated cells of about 0.74 km2"
SOURCES = {
    "population_density": "WorldPop people per cell, from the national precompute",
    "building_density": "Overture buildings per cell, from the national precompute",
    "hrea_mean": "HREA's probability that a home is lit, from the national precompute",
    "wind_50m": "Global Wind Atlas mean speed at 50 m, at each cell's centre",
    "growth_2010_2020": "GHSL built-up surface, 2010 and 2020 epochs, over each cell's square",
    "radiance": "NASA Black Marble (VNP46A4) annual night-light radiance, at each cell's centre",
}
NONE: dict[str, Any] = {
    "cells": 0,
    "population_density": None,
    "building_density": None,
    "hrea_mean": None,
    "wind_50m": None,
    "growth_2010_2020": None,
    "radiance": None,
}


def _prefix(iso3: str) -> str:
    return f"{layout.CACHE}/reference/{REFERENCE_ID}/{iso3.upper()}"


def _floats(col: Any) -> np.ndarray:
    """Floats from a list or an Arrow column, nan for a null (an Arrow scalar of a null
    does not convert, so a column is read as a list first)."""
    values = col.to_pylist() if hasattr(col, "to_pylist") else col
    return np.array([np.nan if v is None else float(v) for v in values], dtype=np.float64)


def densities(
    cell_ids: Iterable[str], population: np.ndarray, buildings: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Each cell's area (km2, its own) and its people and buildings per km2."""
    area = np.array([h3.cell_area(str(c), "km^2") for c in cell_ids], dtype=np.float64)
    pop = np.nan_to_num(np.asarray(population, dtype=np.float64), nan=0.0)
    bld = np.nan_to_num(np.asarray(buildings, dtype=np.float64), nan=0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return area, np.where(area > 0, pop / area, np.nan), np.where(area > 0, bld / area, np.nan)


# growth: GHSL's built-up surface added between two observed epochs (2025 and 2030 are
# projections), as percentage points of the land, averaged over the square of a cell's area
# around each cell's centre (about 0.86 km a side at resolution 8)
GROWTH_FROM, GROWTH_TO = "2010", "2020"
# night-light radiance: Black Marble's annual composite (VNP46A4), its latest full year on
# the mirror, a placeholder (D) fixed here so the site and its set read the same year
RADIANCE_SERIES, RADIANCE_YEAR = "ntl-black-marble", "2025"
BLOCK_KM = 0.86
M_PER_DEG = 111_320.0


PARTITION_RES = 4  # H3 res 4 (about 1,770 km2): one two-band GHSL read per partition


def block_mean(
    data: np.ndarray,
    transform: tuple[float, ...],
    nodata: float | None,
    lon: np.ndarray,
    lat: np.ndarray,
    side_km: float = BLOCK_KM,
) -> np.ndarray:
    """Each point's mean over the square of `side_km` around it (whole pixels), ignoring
    nodata; nan where the square holds no value."""
    a = abs(float(transform[0]))
    lat0 = float(np.nanmean(lat)) if len(lat) else 0.0
    half = max(0, round(side_km * 1000 / (a * M_PER_DEG * max(np.cos(np.radians(lat0)), 0.01)) / 2))
    a6, b6, c6, d6, e6, f6 = (float(v) for v in transform[:6])
    row, col = RasterWindow(data, (a6, b6, c6, d6, e6, f6), "EPSG:4326", nodata).pixel_of(lon, lat)
    h, w = data.shape
    vals = data.astype(np.float64)
    if nodata is not None:
        vals = np.where(data == nodata, np.nan, vals)
    out = np.full(len(row), np.nan)
    for i, (r, c) in enumerate(zip(row, col, strict=True)):
        r0, r1, c0, c1 = (
            max(r - half, 0),
            min(r + half + 1, h),
            max(c - half, 0),
            min(c + half + 1, w),
        )
        if r0 < r1 and c0 < c1:
            block = vals[r0:r1, c0:c1]
            if np.isfinite(block).any():
                out[i] = float(np.nanmean(block))
    return out


def growth(
    before: np.ndarray,
    after: np.ndarray,
    transform: tuple[float, ...],
    nodata: float | None,
    lon: np.ndarray,
    lat: np.ndarray,
) -> np.ndarray:
    """Built-up surface added between two GHSL epochs (m2 per pixel), as percentage points
    of the land in each point's square; nan where either epoch has no value."""
    a, e = abs(float(transform[0])), abs(float(transform[4]))
    lat0 = float(np.nanmean(lat)) if len(lat) else 0.0
    pixel_m2 = (a * M_PER_DEG * np.cos(np.radians(lat0))) * (e * 110_574.0)
    b = block_mean(before, transform, nodata, lon, lat)
    f = block_mean(after, transform, nodata, lon, lat)
    return np.asarray((f - b) / pixel_m2 * 100.0, dtype=np.float64)


def read_bands(
    url: str, bounds: tuple[float, float, float, float], labels: tuple[str, ...]
) -> tuple[list[np.ndarray], tuple[float, float, float, float, float, float], float | None] | None:
    """The named bands of a series (one band per year, named by its description) over
    `bounds`, padded a pixel, in one windowed read; None where the series lacks one."""
    from rasterio.windows import Window, from_bounds

    from gisele.data import raster

    with raster.open_raster(url) as src:
        names = [d or str(i + 1) for i, d in enumerate(src.descriptions)]
        if any(label not in names for label in labels):
            return None
        win = from_bounds(*bounds, transform=src.transform)
        col0, row0 = int(np.floor(win.col_off)) - 1, int(np.floor(win.row_off)) - 1
        col1 = int(np.ceil(win.col_off + win.width)) + 1
        row1 = int(np.ceil(win.row_off + win.height)) + 1
        window = Window(col0, row0, max(col1 - col0, 1), max(row1 - row0, 1))
        nodata = src.nodata
        data = src.read(
            indexes=[names.index(label) + 1 for label in labels],
            window=window,
            boundless=True,
            fill_value=nodata if nodata is not None else 0,
        )
        t = src.window_transform(window)
    return (
        [np.asarray(d) for d in data],
        (t.a, t.b, t.c, t.d, t.e, t.f),
        None if nodata is None else float(nodata),
    )


RASTER_COLUMNS = ("wind_50m", "growth_2010_2020", "radiance")


def raster_figures(
    ctx: DataContext,
    iso3: str,
    cell_ids: list[str],
    lon: np.ndarray,
    lat: np.ndarray,
    threads: int = 8,
) -> dict[str, np.ndarray]:
    """Each cell's mean wind speed at 50 m (Global Wind Atlas, its centre's pixel), its
    built-up growth 2010 to 2020 (`growth`, read partition by partition) and its night-light
    radiance in `RADIANCE_YEAR` (Black Marble, its centre's pixel); nan where the country
    has no mirror of one."""
    from gisele.data import history as dh
    from gisele.data import raster
    from gisele.data.resource import _store_key

    n = len(lon)
    out = {k: np.full(n, np.nan) for k in RASTER_COLUMNS}
    if not n or ctx.public is None:
        return out
    pad = BLOCK_KM / 111.0

    def box(sub: np.ndarray) -> tuple[float, float, float, float]:
        return (
            float(lon[sub].min()) - pad,
            float(lat[sub].min()) - pad,
            float(lon[sub].max()) + pad,
            float(lat[sub].max()) + pad,
        )

    every = np.arange(n)
    entry = ctx.entry("global-wind-atlas", iso3)
    if entry is not None:
        win = raster.read_window(ctx.public.uri(_store_key(ctx.public, entry.uri)), box(every))
        out["wind_50m"] = win.sample(lon, lat)
    hctx = dh.history_context(ctx)
    lights = hctx.entry(RADIANCE_SERIES, iso3)
    if lights is not None:
        got = read_bands(lights.uri, box(every), (RADIANCE_YEAR,))
        if got is not None:
            (band,), t, nodata = got
            out["radiance"] = RasterWindow(band, t, "EPSG:4326", nodata).sample(lon, lat)
    series = hctx.entry("ghsl-built-s", iso3)
    if series is None:
        return out
    groups: dict[str, list[int]] = {}
    for i, c in enumerate(cell_ids):
        groups.setdefault(str(h3.cell_to_parent(str(c), PARTITION_RES)), []).append(i)

    def one(idx: list[int]) -> tuple[list[int], np.ndarray]:
        sub = np.asarray(idx)
        got = read_bands(series.uri, box(sub), (GROWTH_FROM, GROWTH_TO))
        if got is None:
            return idx, np.full(len(idx), np.nan)
        (before, after), t, nodata = got
        return idx, growth(before, after, t, nodata, lon[sub], lat[sub])

    with ThreadPoolExecutor(threads) as pool:
        for idx, values in pool.map(one, list(groups.values())):
            out["growth_2010_2020"][np.asarray(idx)] = values
    return out


def raster_versions(ctx: DataContext, iso3: str) -> str:
    """The wind, GHSL and night-light releases the table reads, for its version ("none"
    where absent), with the radiance year."""
    from gisele.data import history as dh

    wind = ctx.entry("global-wind-atlas", iso3)
    hctx = dh.history_context(ctx) if ctx.public else None
    series = hctx.entry("ghsl-built-s", iso3) if hctx else None
    lights = hctx.entry(RADIANCE_SERIES, iso3) if hctx else None
    return (
        f"wind={wind.version if wind else 'none'};"
        f"ghsl={series.version if series else 'none'};"
        f"lights={f'{lights.version}:{RADIANCE_YEAR}' if lights else 'none'}"
    )


# the datasets the table reads, each kept with its licence
CATALOGUE_SOURCES = ("worldpop-pop-100m", "overture-buildings")
# read from its host, not catalogued: the precompute reads HREA's latest year (as of none)
CLOUD_SOURCES = {"hrea-lightscore": f"{src.HREA_VERSION}-{src.HREA_YEARS[-1]}"}
RASTER_SOURCES = ("global-wind-atlas",)
HISTORY_SOURCES = ("ghsl-built-s", RADIANCE_SERIES)
SOURCES_KEY = b"gisele.sources"


def sources_of(ctx: DataContext, iso3: str, boundaries_entry: Any) -> list[dict[str, Any]]:
    """Each dataset the table reads, with its release, licence and attribution as its
    catalogue entry states them; a dataset the country lacks is left out."""
    from gisele.data import history as dh

    hctx = dh.history_context(ctx) if ctx.public else None
    entries = [ctx.entry(d, iso3) for d in (*CATALOGUE_SOURCES, *RASTER_SOURCES)]
    entries += [hctx.entry(d, iso3) if hctx else None for d in HISTORY_SOURCES]
    entries.append(boundaries_entry)
    out = [
        {
            "dataset": e.dataset_id,
            "version": e.version,
            "licence": e.licence,
            "attribution": e.attribution,
        }
        for e in entries
        if e is not None
    ]
    for dataset, version in CLOUD_SOURCES.items():
        known = src.source(dataset)
        out.append(
            {
                "dataset": dataset,
                "version": version,
                "licence": known.licence,
                "attribution": known.attribution,
            }
        )
    return out


def sources_in(table: pa.Table) -> list[dict[str, Any]]:
    """The sources a built table carries in its metadata (none on a table without)."""
    meta = table.schema.metadata or {}
    raw = meta.get(SOURCES_KEY)
    return list(json.loads(raw)) if raw else []


def populated(population: np.ndarray, buildings: np.ndarray) -> np.ndarray:
    """A cell that holds a building or people."""
    pop = np.nan_to_num(np.asarray(population, dtype=np.float64), nan=0.0)
    bld = np.nan_to_num(np.asarray(buildings, dtype=np.float64), nan=0.0)
    return (pop > 0) | (bld > 0)


def _units(table: pa.Table | None, lon: np.ndarray, lat: np.ndarray) -> dict[str, list[Any]]:
    """Each point's admin 3 id and name, and its admin 2 and 1 names, from geoBoundaries;
    where a country has no admin 3, admin 2 holds the parents."""
    n = len(lon)
    out: dict[str, list[Any]] = {k: [None] * n for k in ("admin3_id", "admin3", "admin2", "admin1")}
    if table is None or not n:
        return out
    levels = set(table.column("level").to_pylist())
    if "admin3" in levels:
        for i, h in enumerate(boundaries.locate(table, lon, lat, "admin3")):
            if h is not None:
                out["admin3_id"][i], out["admin3"][i] = h["id"], h["name"]
                out["admin2"][i], out["admin1"][i] = h["admin2"], h["admin1"]
    missing = [i for i in range(n) if out["admin2"][i] is None]
    if missing and "admin2" in levels:
        hits = boundaries.locate(table, lon[missing], lat[missing], "admin2")
        for i, h in zip(missing, hits, strict=True):
            if h is not None:
                out["admin2"][i], out["admin1"][i] = h["name"], h["admin1"]
    return out


def build(ctx: DataContext, iso3: str, threads: int = 16) -> tuple[pa.Table, str]:
    """The country's populated cells with their units and densities, and the version."""
    iso3 = iso3.upper()
    store = ctx.public
    if store is None:
        raise RuntimeError("needs the public store")
    adm = boundaries.load(store, iso3)
    if adm is None:
        raise RuntimeError(f"no geoBoundaries mirror for {iso3}")
    btable, bentry = adm
    prefix = f"{layout.PRECOMPUTE}/{iso3}/{PRECOMPUTE_VERSION}/cells"
    keys = sorted(k for k in store.list(prefix) if k.endswith(".parquet"))

    def read(key: str) -> pa.Table:
        return pq.read_table(io.BytesIO(store.get_bytes(key)), columns=list(READ))

    with ThreadPoolExecutor(threads) as pool:
        parts = [t for t in pool.map(read, keys) if t.num_rows]
    cells = pa.concat_tables(parts) if parts else pa.table({k: [] for k in READ})
    pop = _floats(cells.column("population").to_pylist())
    bld = _floats(cells.column("n_buildings").to_pylist())
    keep = np.flatnonzero(populated(pop, bld))
    cells = cells.take(pa.array(keep))
    ids = cells.column("cell_id").to_pylist()
    pop, bld = pop[keep], bld[keep]
    area, pd, bd = densities(ids, pop, bld)
    lon = _floats(cells.column("lon").to_pylist())
    lat = _floats(cells.column("lat").to_pylist())
    units = _units(btable, lon, lat)
    rasters = raster_figures(ctx, iso3, ids, lon, lat, threads=threads)
    table = pa.table(
        {
            "cell_id": pa.array(ids, pa.string()),
            **{k: pa.array(v, pa.string()) for k, v in units.items()},
            "area_km2": pa.array(np.round(area, 5), pa.float64()),
            "population_density": pa.array(pd, pa.float64()),
            "building_density": pa.array(bd, pa.float64()),
            # HREA's mean over the cell's buildings with a value (none where it has none)
            "hrea_mean": pa.array(_floats(cells.column("hrea_mean").to_pylist()), pa.float64()),
            **{k: pa.array(v, pa.float64()) for k, v in rasters.items()},
        }
    )
    version = (
        f"{CODE_VERSION};precompute={PRECOMPUTE_VERSION};admin={bentry.version};"
        f"{raster_versions(ctx, iso3)};{cr.CODE_VERSION}"
    )
    sources = json.dumps(sources_of(ctx, iso3, bentry), ensure_ascii=False).encode()
    table = table.replace_schema_metadata({**(table.schema.metadata or {}), SOURCES_KEY: sources})
    return table, version


def write(private: ObjectStore, iso3: str, table: pa.Table, version: str) -> str:
    digest = hashlib.sha256(version.encode()).hexdigest()[:16]
    key = f"{_prefix(iso3)}/{digest}.parquet"
    sink = io.BytesIO()
    pq.write_table(table, sink, compression="zstd")
    private.put_bytes(key, sink.getvalue(), "application/vnd.apache.parquet")
    pointer = {
        "key": key,
        "version": version,
        "rows": table.num_rows,
        "sources": sources_in(table),
    }
    private.put_bytes(
        f"{_prefix(iso3)}/current.json", json.dumps(pointer).encode(), "application/json"
    )
    with MEMO._lock:
        MEMO._data.pop(("ranks-cells", private.uri(""), iso3.upper()), None)
    return key


def load(private: ObjectStore, iso3: str) -> tuple[pa.Table, str] | None:
    def read() -> tuple[pa.Table, str] | None:
        try:
            pointer = json.loads(private.get_bytes(f"{_prefix(iso3)}/current.json"))
            data = private.get_bytes(str(pointer["key"]))
        except (NotFound, StoreError, ValueError, KeyError):
            return None
        return pq.read_table(io.BytesIO(data)), str(pointer["version"])

    got: tuple[pa.Table, str] | None = MEMO.get(
        ("ranks-cells", private.uri(""), iso3.upper()), read
    )
    return got


def site_figures(ctx: DataContext, iso3: str, poly: BaseGeometry) -> dict[str, Any] | None:
    """The site measured on its own populated cells, from the same precompute: people and
    buildings over the cells' own area (cells whose centre lies in the site), and its units
    by its centre. None where the country has no precompute here."""
    got = read_precomputed(ctx, iso3, poly)
    if got is None:
        return None
    _b, cells = got
    if not len(cells):
        return dict(NONE)
    ids = np.asarray(cells.column("cell_id"), dtype=object)
    lon = np.asarray(cells.column("lon"), dtype=float)
    lat = np.asarray(cells.column("lat"), dtype=float)
    pop = _floats(cells.column("population"))
    bld = _floats(cells.column("n_buildings"))
    inside = np.asarray(
        [poly.contains(shapely.Point(x, y)) for x, y in zip(lon, lat, strict=True)], dtype=bool
    ) & populated(pop, bld)
    if not inside.any():
        return dict(NONE)
    area, _pd, _bd = densities(ids[inside], pop[inside], bld[inside])
    total = float(area.sum())
    # the site's light at night: its cells' HREA means, each weighted by its buildings with
    # a value, as each member cell's is the mean over its own
    light = _floats(cells.column("hrea_mean"))[inside]
    weight = np.nan_to_num(_floats(cells.column("n_buildings_hrea"))[inside], nan=0.0)
    ok = np.isfinite(light) & (weight > 0)
    rasters = raster_figures(
        ctx, iso3, [str(c) for c in ids[inside]], lon[inside], lat[inside], threads=2
    )
    share = area / total if total > 0 else np.zeros(len(area))

    def weighted(v: np.ndarray) -> float | None:
        good = np.isfinite(v)
        return float(np.sum(v[good] * share[good]) / np.sum(share[good])) if good.any() else None

    return {
        "cells": int(inside.sum()),
        "population_density": float(np.nansum(pop[inside]) / total) if total > 0 else None,
        "building_density": float(np.nansum(bld[inside]) / total) if total > 0 else None,
        "hrea_mean": float(np.average(light[ok], weights=weight[ok])) if ok.any() else None,
        **{k: weighted(v) for k, v in rasters.items()},
    }


def site_ranks(
    ctx: DataContext, table: pa.Table, version: str, poly: BaseGeometry, iso3: str
) -> dict[str, Any]:
    """The site's cell figures placed among its units' populated cells."""
    figures = site_figures(ctx, iso3, poly)
    if figures is None:
        return {"status": "unavailable", "note": f"no precompute for {iso3} here"}
    c = poly.centroid
    adm = boundaries.load(ctx.public, iso3)
    units = _units(adm[0] if adm else None, np.array([c.x]), np.array([c.y]))
    unit3 = (units["admin3_id"][0], units["admin3"][0]) if units["admin3_id"][0] else None
    # a column the country's mirrors left empty (no wind, GHSL or night-light mirror) is left out
    columns = {
        k: v
        for k, v in ((k, _floats(table.column(k).to_pylist())) for k in SOURCES)
        if k in table.column_names and np.isfinite(v).any()
    }
    placed = cr.placings(
        {k: figures.get(k) for k in columns},
        columns,
        table.column("admin1").to_pylist(),
        table.column("admin2").to_pylist(),
        units["admin1"][0],
        units["admin2"][0],
        SET_NAME,
        table.column("admin3_id").to_pylist(),
        unit3,
        indicators=cr.CELL_INDICATORS,
    )
    for ind in cr.CELL_INDICATORS:
        if ind.key in placed:
            placed[ind.key]["source"] = SOURCES[ind.column]
            placed[ind.key]["figure_of"] = f"the site's own {figures['cells']} populated cells"
    return {
        "status": "computed",
        "reference_version": version,
        "cells": figures["cells"],
        "units": {
            "admin1": units["admin1"][0],
            "admin2": units["admin2"][0],
            "admin3": units["admin3"][0],
        },
        "indicators": placed,
    }
