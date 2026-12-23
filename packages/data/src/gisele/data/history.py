"""The readers behind "How this place has changed".

Each national series is one multi-band COG in the public bucket (one band per year,
`gisele.data.mirror.history`), read over the polygon in one windowed request. HREA is
read live from its official bucket, a year per request, as block 1 does. Open Buildings
2.5D Temporal is read live from Google's public bucket at its 4 m overview, the tiles
found through the mirrored tile index.
"""

from __future__ import annotations

import csv
import functools
import json
from concurrent.futures import ThreadPoolExecutor
from importlib import resources
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from gisele.core.history import Stack, count_in
from gisele.core.types import Artefact, Mode, Status
from gisele.data import raster
from gisele.data.adapters import MEMO, DataContext, _key_of, provenance
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.reads import read_or_fail
from gisele.data.sources import (
    HREA_URL,
    HREA_VERSION,
    HREA_YEARS,
    OB_TEMPORAL_VERSION,
    WPP_VERSION,
)
from gisele.data.storage import NotFound, ObjectStore, StoreError

# the Open Buildings overview read: 4 m pixels (decimation 8 of the 0.5 m grid), the dataset's
# effective resolution; its sums match the full grid's within 0.2% on the reference site
OB_DECIMATION = 8
OB_BAND = 1  # building_fractional_count
OB_PRESENCE_BAND = 3  # building_presence, the model's confidence that a building is there


# the history datasets' own catalogue namespace (as productive use v2's catalogue-productive-v2/):
# an index and per-version JSON beside the shared catalogue, never in it, so they stay out of the
# default run's dataset digest and out of the shared index's rebuilds
NAMESPACE = "catalogue-history-v1"
DATASETS = (
    "ntl-li-harmonised",
    "ntl-black-marble",
    "ntl-join",
    "ghsl-built-s",
    "ghsl-pop",
    "worldpop-series",
    "worldpop-agesex",
    "ob-temporal",
)


def _index_key() -> str:
    return f"{NAMESPACE}/index.parquet"


def _entry_key(e: CatalogueEntry) -> str:
    return f"{NAMESPACE}/{e.dataset_id}/{e.version}" + (f"-{e.iso3}" if e.iso3 else "") + ".json"


def load_catalogue(store: ObjectStore | None) -> Catalogue:
    """The history namespace's index, read fresh."""
    if store is None:
        return Catalogue()
    try:
        data = store.get_bytes(_index_key())
    except (NotFound, StoreError):
        return Catalogue()
    entries = []
    for row in pq.read_table(pa.BufferReader(data)).to_pylist():
        row["bbox"] = tuple(row["bbox"]) if row.get("bbox") else None
        row["extra"] = json.loads(row.pop("extra_json", None) or "{}")
        entries.append(CatalogueEntry(**{k: v for k, v in row.items() if v is not None}))
    return Catalogue(entries)


def history_catalogue(store: ObjectStore | None) -> Catalogue:
    """The namespace's index, once per process (as the shared catalogue is)."""
    where = store.uri("") if store is not None else "none"
    cat: Catalogue = MEMO.get(
        ("history-catalogue", NAMESPACE, where), lambda: load_catalogue(store)
    )
    return cat


def publish(store: ObjectStore, entries: list[CatalogueEntry]) -> Catalogue:
    """Add `entries` to the namespace: re-read its index, add, write the per-version JSON
    and the index, then read it back and check every entry, old and new, is there."""
    before = load_catalogue(store)
    old = {(e.dataset_id, e.version, e.iso3) for e in before.entries}
    for e in entries:
        if e.dataset_id not in DATASETS:
            raise ValueError(f"{e.dataset_id} is not a history dataset")
        before.add(e)
        store.put_bytes(
            _entry_key(e),
            json.dumps(e.stac(), indent=2, sort_keys=True).encode(),
            "application/json",
        )
    sink = pa.BufferOutputStream()
    pq.write_table(before.index_table(), sink, compression="zstd")
    store.put_bytes(_index_key(), sink.getvalue().to_pybytes(), "application/octet-stream")
    after = load_catalogue(store)
    have = {(e.dataset_id, e.version, e.iso3) for e in after.entries}
    want = old | {(e.dataset_id, e.version, e.iso3) for e in entries}
    if have != want:
        raise RuntimeError(f"history index check failed: missing {sorted(map(str, want - have))}")
    with MEMO._lock:  # the next reader loads the new index
        MEMO._data.pop(("history-catalogue", NAMESPACE, store.uri("")), None)
    return after


def history_context(ctx: DataContext) -> DataContext:
    """`ctx` reading the history namespace, sharing its stores and ledger."""
    return DataContext(
        ctx.public,
        history_catalogue(ctx.public),
        ctx.cache,
        ctx.ledger,
        dict(ctx.keys),
        ctx.point_cache,
    )


def unavailable(note: str) -> Artefact[Stack | None]:
    return Artefact(payload=None, provenance=(), status=Status.UNAVAILABLE, note=note)


class SeriesRaster:
    """A mirrored multi-band series (one band per year or group)."""

    mode = Mode.MIRROR

    def __init__(self, dataset_id: str, pad_px: int = 1) -> None:
        self.id = dataset_id
        self.pad_px = pad_px

    def fetch(
        self, ctx: DataContext, bounds: tuple[float, float, float, float], iso3: str
    ) -> Artefact[Stack | None]:
        entry = ctx.entry(self.id, iso3)
        if entry is None:
            return unavailable(f"no {self.id} mirror for {iso3} in the catalogue")
        # mirrored for the country, so a failed read fails the history, naming the series; a polygon
        # outside the raster reads as nodata, not as an error
        data, transform, labels, nodata = read_or_fail(
            f"{self.id} {iso3}", lambda: raster.read_stack(entry.uri, bounds, self.pad_px)
        )
        prov = provenance(self.id, entry.version, Mode.MIRROR, entry.uri, checksum=entry.checksum)
        ctx.ledger.record(prov)
        stack = Stack(data, transform, labels, None if nodata is None else float(nodata))
        return Artefact(payload=stack, provenance=(prov,))


LI = SeriesRaster("ntl-li-harmonised")
BLACK_MARBLE = SeriesRaster("ntl-black-marble")
GHSL_BUILT = SeriesRaster("ghsl-built-s")
GHSL_POP = SeriesRaster("ghsl-pop")
WORLDPOP_SERIES = SeriesRaster("worldpop-series")
WORLDPOP_AGESEX = SeriesRaster("worldpop-agesex")


def ntl_join(ctx: DataContext, iso3: str) -> Artefact[dict[str, Any] | None]:
    """The quantile maps that put Black Marble on the Li scale, one per overlap year."""
    entry = ctx.entry("ntl-join", iso3)
    if entry is None or ctx.public is None:
        return Artefact(payload=None, provenance=(), status=Status.UNAVAILABLE, note="no join")
    store = ctx.public

    def build() -> dict[str, Any]:
        return dict(json.loads(store.get_bytes(_key_of(store, entry.uri))))

    maps = MEMO.get(("ntl-join", iso3, entry.version), build)
    prov = provenance("ntl-join", entry.version, Mode.MIRROR, entry.uri, checksum=entry.checksum)
    ctx.ledger.record(prov)
    return Artefact(payload=maps, provenance=(prov,))


def wpp_national(ctx: DataContext, iso3: str) -> Artefact[dict[int, float]]:
    """UN WPP 2024 national totals (thousands), medium variant, from the packaged table."""
    text = (
        resources.files("gisele.data")
        .joinpath("tables/wpp2024_national_v0.csv")
        .read_text(encoding="utf-8")
    )
    rows = {
        int(r["year"]): float(r["pop_thousands"])
        for r in csv.DictReader(text.splitlines())
        if r["iso3"] == iso3
    }
    prov = provenance(
        "un-wpp", WPP_VERSION, Mode.MIRROR, "gisele.data/tables/wpp2024_national_v0.csv"
    )
    ctx.ledger.record(prov)
    if not rows:
        return Artefact(payload={}, provenance=(prov,), status=Status.UNAVAILABLE, note="no row")
    return Artefact(payload=rows, provenance=(prov,))


WDI_VERSION = "WDI-2026-07-13"


def wdi_growth(ctx: DataContext, iso3: str, year: int = 2025) -> Artefact[dict[str, float]]:
    """Rural, urban and total population growth in `year` (fractions a year), World Bank
    WDI SP.RUR.TOTL.ZG, SP.URB.GROW and SP.POP.GROW, whose rural and urban split comes
    from UN World Urbanization Prospects; the packaged table, retrieved 29 Sept 2026."""
    text = resources.files("gisele.data").joinpath("tables/wdi_growth_v0.csv").read_text("utf-8")
    rates: dict[str, float] = {}
    for r in csv.DictReader(text.splitlines()):
        if r["iso3"] == iso3 and int(r["year"]) == year:
            for key, col in (
                ("rural", "rural_pct"),
                ("urban", "urban_pct"),
                ("total", "total_pct"),
            ):
                if r[col]:
                    rates[key] = float(r[col]) / 100
    prov = provenance(
        "wdi-growth", WDI_VERSION, Mode.MIRROR, "gisele.data/tables/wdi_growth_v0.csv"
    )
    ctx.ledger.record(prov)
    if not rates:
        return Artefact(payload={}, provenance=(prov,), status=Status.UNAVAILABLE, note="no row")
    return Artefact(payload=rates, provenance=(prov,))


def smod_at(ctx: DataContext, lon: float, lat: float, iso3: str) -> int | None:
    """GHSL's settlement class (SMOD, epoch 2020) at a point, as block 0 reads it at the
    site's centroid."""
    from gisele.data import adapters

    g = adapters.GHSL.fetch_bounds(ctx, (lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01), iso3)
    if not g.available:
        return None
    v = g.payload.sample(np.array([lon]), np.array([lat]))[0]
    return None if not np.isfinite(v) else int(v)


# --------------------------------------------------------------------------- HREA


def hrea_scores(
    ctx: DataContext,
    bounds: tuple[float, float, float, float],
    iso3: str,
    lon: np.ndarray,
    lat: np.ndarray,
    pool: ThreadPoolExecutor,
) -> tuple[list[int], list[np.ndarray | None], list[Any]]:
    """HREA's lightscore at each point, every year, read in parallel."""
    from gisele.data.adapters import HREA

    def one(year: int) -> tuple[np.ndarray | None, Any]:
        pinned = ctx.catalogue.pinned(HREA.id, f"{HREA_VERSION}-{year}", iso3)
        url = (
            pinned.uri
            if pinned is not None
            else HREA_URL.format(iso3=iso3, var=HREA.variable, year=year)
        )
        # a year that cannot be read fails the history, naming HREA and the year, rather than drop
        # out of the lit history
        win = read_or_fail(f"HREA {iso3} {year}", lambda: raster.read_window(url, bounds))
        prov = provenance(HREA.id, f"{HREA_VERSION}-{year}", Mode.CLOUD, url)
        ctx.ledger.record(prov)
        return win.sample(lon, lat), prov

    # a catalogue that pins HREA years for the country (a mirror, or the test fixture)
    # is read for those years only; otherwise every year is read live from the source
    pinned = sorted(
        int(e.version.rsplit("-", 1)[-1])
        for e in ctx.catalogue.entries
        if e.dataset_id == HREA.id and e.iso3 == iso3.upper() and ctx.public is not None
    )
    years = [y for y in HREA_YEARS if y in pinned] if pinned else list(HREA_YEARS)
    results = list(pool.map(one, years))
    return years, [r[0] for r in results], [r[1] for r in results if r[1] is not None]


# --------------------------------------------------------------------------- Open Buildings


def ob_index(ctx: DataContext, iso3: str) -> tuple[pa.Table | None, Any]:
    entry = ctx.entry("ob-temporal", iso3)
    if entry is None or ctx.public is None:
        return None, None
    store = ctx.public

    def build() -> pa.Table:
        return pq.read_table(pa.BufferReader(store.get_bytes(_key_of(store, entry.uri))))

    table = MEMO.get(("ob-temporal", iso3, entry.version), build)
    return table, entry


def _ob_read(
    url: str, bounds_native: tuple[float, float, float, float], band: int = OB_BAND
) -> tuple[np.ndarray, Any]:
    import rasterio
    from rasterio.windows import Window, from_bounds

    path, _, _ = raster.gdal_path(url)
    with rasterio.Env(**raster._GDAL_OPTIONS):
        with rasterio.open(path) as src:
            decs = src.overviews(OB_BAND)
        level = decs.index(OB_DECIMATION) if OB_DECIMATION in decs else None
        kwargs = {} if level is None else {"overview_level": level}
        with rasterio.open(path, **kwargs) as src:
            w = from_bounds(*bounds_native, transform=src.transform)
            col0, row0 = int(np.floor(w.col_off)), int(np.floor(w.row_off))
            col1 = int(np.ceil(w.col_off + w.width))
            row1 = int(np.ceil(w.row_off + w.height))
            win = Window(col0, row0, max(col1 - col0, 1), max(row1 - row0, 1))
            data = src.read(band, window=win, boundless=True, fill_value=-99.0)
            t = src.window_transform(win)
    return data, (t.a, t.b, t.c, t.d, t.e, t.f)


def _reproject(geom: Any, tr: Any) -> Any:
    def xy(c: np.ndarray) -> np.ndarray:
        return np.column_stack(tr.transform(c[:, 0], c[:, 1]))

    return shapely.transform(geom, xy)


def ob_first_seen(
    ctx: DataContext,
    lon: np.ndarray,
    lat: np.ndarray,
    iso3: str,
    pool: ThreadPoolExecutor,
    threshold: float,
) -> Artefact[dict[str, Any]]:
    """The first year Open Buildings 2.5D Temporal sees each point as a building: its
    `building_presence` at the 4 m overview at or above `threshold`, 2016 to 2023. A
    point is read in the first tile, in URL order, that covers it."""
    from pyproj import Transformer

    table, entry = ob_index(ctx, iso3)
    n = len(lon)
    if table is None or n == 0:
        return Artefact(payload={}, provenance=(), status=Status.UNAVAILABLE, note="no tile index")
    x0, y0, x1, y1 = float(lon.min()), float(lat.min()), float(lon.max()), float(lat.max())
    t = table.to_pydict()
    hits = [
        i
        for i in range(len(t["url"]))
        if t["lon0"][i] <= x1 and t["lon1"][i] >= x0 and t["lat0"][i] <= y1 and t["lat1"][i] >= y0
    ]
    years = sorted({int(t["year"][i]) for i in hits})

    def one_year(year: int) -> tuple[int, np.ndarray]:
        seen = np.full(n, np.nan)
        for i in sorted((i for i in hits if int(t["year"][i]) == year), key=lambda i: t["url"][i]):
            todo = np.isnan(seen)
            if not todo.any():
                break
            tr = Transformer.from_crs(4326, int(t["epsg"][i]), always_xy=True)
            xs, ys = tr.transform(lon[todo], lat[todo])
            xs, ys = np.asarray(xs), np.asarray(ys)
            inside = (xs >= t["x0"][i]) & (xs < t["x1"][i]) & (ys > t["y0"][i]) & (ys <= t["y1"][i])
            if not inside.any():
                continue
            pad = 8.0
            b = (
                xs[inside].min() - pad,
                ys[inside].min() - pad,
                xs[inside].max() + pad,
                ys[inside].max() + pad,
            )
            url = t["url"][i]
            data, (a, _, c, _, e, f) = read_or_fail(
                f"Open Buildings 2.5D Temporal {year} tile",
                functools.partial(_ob_read, url, b, OB_PRESENCE_BAND),
            )
            col = np.floor((xs[inside] - c) / a).astype(int)
            row = np.floor((ys[inside] - f) / e).astype(int)
            ok = (row >= 0) & (row < data.shape[0]) & (col >= 0) & (col < data.shape[1])
            vals = np.full(inside.sum(), np.nan)
            vals[ok] = data[row[ok], col[ok]]
            vals[vals < 0] = np.nan
            idx = np.flatnonzero(todo)[inside]
            seen[idx] = vals
        return year, seen

    by_year = dict(pool.map(one_year, years))
    first: list[int | None] = [None] * n
    for year in years:
        v = by_year[year]
        for k in np.flatnonzero(np.nan_to_num(v, nan=-1.0) >= threshold):
            if first[k] is None:
                first[k] = year
    prov = provenance(
        "ob-temporal",
        OB_TEMPORAL_VERSION,
        Mode.CLOUD,
        entry.uri,
        note=f"building_presence at {n} building centroids, 4 m overview",
    )
    ctx.ledger.record(prov)
    return Artefact(
        payload={"years": years, "first_seen": first, "threshold": threshold},
        provenance=(prov,),
    )


def ob_counts(
    ctx: DataContext, polygon: Any, iso3: str, pool: ThreadPoolExecutor
) -> Artefact[dict[int, float | None]]:
    """Open Buildings 2.5D Temporal building counts over the polygon, per year: the sum of
    `building_fractional_count` at the 4 m overview. Tiles overlap (they are cut per S2
    cell and UTM zone and carry the same values where they overlap), so each part of the
    polygon is counted in the first tile, in URL order, that covers it."""
    from pyproj import Transformer

    table, entry = ob_index(ctx, iso3)
    if table is None:
        return Artefact(payload={}, provenance=(), status=Status.UNAVAILABLE, note="no tile index")
    x0, y0, x1, y1 = polygon.bounds
    t = table.to_pydict()
    hits = [
        i
        for i in range(len(t["url"]))
        if t["lon0"][i] <= x1 and t["lon1"][i] >= x0 and t["lat0"][i] <= y1 and t["lat1"][i] >= y0
    ]
    by_year: dict[int, list[int]] = {}
    for i in hits:
        by_year.setdefault(int(t["year"][i]), []).append(i)

    def year_count(year: int) -> tuple[int, float | None]:
        idx = sorted(by_year.get(year, []), key=lambda i: t["url"][i])
        if not idx:
            return year, None
        covered = shapely.Polygon()
        total = 0.0
        for i in idx:
            epsg = int(t["epsg"][i])
            to_native = Transformer.from_crs(4326, epsg, always_xy=True)
            to_ll = Transformer.from_crs(epsg, 4326, always_xy=True)
            tile_native = shapely.box(t["x0"][i], t["y0"][i], t["x1"][i], t["y1"][i])
            tile_ll = _reproject(shapely.segmentize(tile_native, 500), to_ll)
            keep_ll = shapely.difference(tile_ll, covered)
            part = shapely.intersection(polygon, keep_ll)
            covered = shapely.union(covered, tile_ll)
            if part.is_empty:
                continue

            part_native = _reproject(part, to_native)
            # a tile that cannot be read fails the history, naming the year, rather than leave the
            # year empty
            url, bnds = t["url"][i], part_native.bounds
            data, transform = read_or_fail(
                f"Open Buildings 2.5D Temporal {year} tile", functools.partial(_ob_read, url, bnds)
            )
            total += count_in(data, transform, part_native, part_native)
        return year, total

    counts = dict(pool.map(year_count, sorted(by_year)))
    prov = provenance(
        "ob-temporal",
        OB_TEMPORAL_VERSION,
        Mode.CLOUD,
        entry.uri,
        note=f"{len(hits)} tiles over the polygon, read at the 4 m overview",
    )
    ctx.ledger.record(prov)
    return Artefact(payload=counts, provenance=(prov,))


__all__ = [
    "BLACK_MARBLE",
    "GHSL_BUILT",
    "GHSL_POP",
    "LI",
    "WORLDPOP_AGESEX",
    "WORLDPOP_SERIES",
    "hrea_scores",
    "ntl_join",
    "ob_counts",
    "wpp_national",
]
