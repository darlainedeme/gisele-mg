"""Nationwide precompute per building and per H3 cell, and the live path.

The country is cut into H3 resolution-5 partitions (about 252 km2). For each partition the job reads
the buildings whose centroid falls in it, the roads within 5.5 km, the places, the HREA and WorldPop
windows, computes the building attributes and the resolution-8 cell attributes with the same core
functions a live run uses, and writes two small GeoParquet files. A 5 km2 polygon then touches one
or two partitions.

`live_attributes` computes the same tables for one polygon straight from the
extracts (or from Overture's S3), which is what countries without a precompute
do and what the equality test compares against.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import h3
import numpy as np
import pyarrow as pa
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core import cells as cellmod
from gisele.core.block2 import attributes as battr
from gisele.core.types import FeatureSet, RasterWindow
from gisele.data import adapters, geoparquet, layout
from gisele.data.adapters import DataContext
from gisele.data.sources import OVERTURE_RELEASE

PARTITION_RES = 5
ROAD_PAD_DEG = 0.05  # 5.5 km, more than the 5 km road-distance cap
# H3 resolution-8 children reach up to 0.0139 degrees past the bounding box of
# their resolution-5 parent (measured over Mozambique), so a partition reads
# its buildings and pixels with this margin.
FOOTPRINT_PAD_DEG = 0.02
# v2: the read margin above and the border ring of `country_partitions` (v1 lost 15,543 of
# 17,766,196 Mozambique buildings to both) v3: v2 re-laid out, Hilbert order in 1,000-row groups, so
# a town reads only the row groups under it; the attributes are unchanged
PRECOMPUTE_VERSION = f"v3-{OVERTURE_RELEASE}"
BUILDINGS_ROW_GROUP = 1_000
Log = Callable[[str], None]


def partition_bounds(part: str, pad: float = 0.0) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = cellmod.cell_polygon(part).bounds
    return (x0 - pad, y0 - pad, x1 + pad, y1 + pad)


def country_partitions(border: BaseGeometry) -> list[str]:
    """Every resolution-5 partition that can hold a building of the country.

    A building belongs to the parent of its resolution-8 cell. H3 children
    overhang their parent, so near the border that parent can be a cell whose
    own hexagon misses the country while one of its children overlaps it. The
    cover at resolution 5 is therefore extended with the ring of neighbouring
    cells that have a resolution-8 child overlapping the border.
    """
    cover = set(cellmod.cells_covering(border, PARTITION_RES))
    ring = {n for c in cover for n in h3.grid_disk(c, 1)} - cover
    local = shapely.from_wkb(shapely.to_wkb(border))  # prepared geometries are not thread-safe
    shapely.prepare(local)
    extra = set()
    for part in ring:
        children = h3.cell_to_children(part, cellmod.RESOLUTION)
        polys = np.array([cellmod.cell_polygon(c) for c in children], dtype=object)
        if bool(shapely.intersects(local, polys).any()):
            extra.add(part)
    return sorted(cover | extra)


@dataclass
class Inputs:
    """The national layers a precompute container loads once."""

    ctx: DataContext
    iso3: str
    persons_per_household: float
    lines: cellmod.LineIndex
    as_of_year: int | None = None


def load_inputs(ctx: DataContext, iso3: str, as_of_year: int | None = None) -> Inputs:
    row, _ = adapters.COUNTRY_TABLE.row(ctx, iso3)
    pph = float(row["persons_per_household"]) if row and row.get("persons_per_household") else 4.4
    grid = adapters.GRID_LINES.fetch_national(ctx, iso3)
    return Inputs(ctx, iso3, pph, cellmod.LineIndex(grid.payload), as_of_year)


def _read(
    ctx: DataContext, theme: str, bounds: tuple[float, float, float, float], iso3: str
) -> FeatureSet:
    return (
        {
            "buildings": adapters.BUILDINGS,
            "segments": adapters.SEGMENTS,
            "places": adapters.PLACES,
        }[theme]
        .read(ctx, bounds, iso3)
        .payload
    )


def _windows(
    inputs: Inputs, bounds: tuple[float, float, float, float]
) -> tuple[RasterWindow | None, RasterWindow | None]:
    ctx, iso3 = inputs.ctx, inputs.iso3
    hrea = adapters.HREA.fetch_bounds(ctx, bounds, iso3, inputs.as_of_year)
    pop = adapters.WORLDPOP.fetch_bounds(ctx, bounds, iso3)
    return (hrea.payload if hrea.available else None, pop.payload if pop.available else None)


def compute_partition(inputs: Inputs, part: str) -> tuple[FeatureSet, FeatureSet]:
    """Buildings and cells of one resolution-5 partition."""
    ctx, iso3 = inputs.ctx, inputs.iso3
    box = partition_bounds(part, FOOTPRINT_PAD_DEG)
    b_all = _read(ctx, "buildings", box, iso3)
    if len(b_all):
        cent = shapely.centroid(b_all.geometry)
        r8 = [
            h3.latlng_to_cell(y, x, cellmod.RESOLUTION)
            for x, y in zip(shapely.get_x(cent), shapely.get_y(cent), strict=True)
        ]
        mine = np.array([h3.cell_to_parent(c, PARTITION_RES) == part for c in r8], dtype=bool)
        b_all = b_all.take(np.flatnonzero(mine))
    roads = _read(ctx, "segments", partition_bounds(part, ROAD_PAD_DEG), iso3)
    places = _read(ctx, "places", box, iso3)
    hrea, pop = _windows(inputs, box)
    attrs = battr.building_attributes(b_all, roads, places, hrea, inputs.persons_per_household)
    # cells: children of the partition with a building or a populated pixel
    cell_ids = set(attrs.column("h3_r8").tolist()) if len(attrs) else set()
    if pop is not None and pop.data.size:
        ids, _vals, _x, _y = cellmod.pixel_cells(pop)
        cell_ids |= {c for c in set(ids.tolist()) if h3.cell_to_parent(c, PARTITION_RES) == part}
    cells = cellmod.cell_attributes(sorted(cell_ids), inputs.lines, pop, attrs)
    return attrs, cells


def live_attributes(inputs: Inputs, polygon: BaseGeometry) -> tuple[FeatureSet, FeatureSet]:
    """Building attributes (centroid in the polygon) and cell attributes (cells overlapping it),
    computed from the extracts or Overture live, exactly as the precompute does."""
    ctx, iso3 = inputs.ctx, inputs.iso3
    cell_ids = cellmod.cells_covering(polygon, cellmod.RESOLUTION)
    union = shapely.union_all([cellmod.cell_polygon(c) for c in cell_ids]) if cell_ids else polygon
    x0, y0, x1, y1 = union.bounds
    box = (
        x0 - FOOTPRINT_PAD_DEG,
        y0 - FOOTPRINT_PAD_DEG,
        x1 + FOOTPRINT_PAD_DEG,
        y1 + FOOTPRINT_PAD_DEG,
    )
    b_all = _read(ctx, "buildings", box, iso3)
    wanted = set(cell_ids)
    if len(b_all):
        cent = shapely.centroid(b_all.geometry)
        r8 = [
            h3.latlng_to_cell(y, x, cellmod.RESOLUTION)
            for x, y in zip(shapely.get_x(cent), shapely.get_y(cent), strict=True)
        ]
        b_all = b_all.take(np.flatnonzero(np.array([c in wanted for c in r8], dtype=bool)))
    roads = _read(
        ctx,
        "segments",
        (x0 - ROAD_PAD_DEG, y0 - ROAD_PAD_DEG, x1 + ROAD_PAD_DEG, y1 + ROAD_PAD_DEG),
        iso3,
    )
    places = _read(ctx, "places", box, iso3)
    hrea, pop = _windows(inputs, box)
    attrs = battr.building_attributes(b_all, roads, places, hrea, inputs.persons_per_household)
    cells = cellmod.cell_attributes(cell_ids, inputs.lines, pop, attrs)
    # the precompute stores only cells with a building or a populated pixel
    occupied = (cells.column("n_buildings") > 0) | (cells.column("population").astype(float) > 0)
    cells = cells.take(np.flatnonzero(occupied))
    inside = (
        shapely.contains_xy(polygon, attrs.column("lon"), attrs.column("lat"))
        if len(attrs)
        else np.zeros(0, bool)
    )
    return attrs.take(np.flatnonzero(inside)), cells


def concat(tables: list[pa.Table]) -> pa.Table:
    """Partitions' tables as one. A column all null in one partition (`served` where no
    building was lit) is typed null there and bool elsewhere; the null type is promoted."""
    return pa.concat_tables(tables, promote_options="default")


def read_precomputed(
    ctx: DataContext, iso3: str, polygon: BaseGeometry, version: str = PRECOMPUTE_VERSION
) -> tuple[FeatureSet, FeatureSet] | None:
    """The same two tables from the precompute partitions, or None if a partition is missing."""
    store = ctx.public
    if store is None:
        return None
    cell_ids = cellmod.cells_covering(polygon, cellmod.RESOLUTION)
    parts = sorted({h3.cell_to_parent(c, PARTITION_RES) for c in cell_ids})
    union = shapely.union_all([cellmod.cell_polygon(c) for c in cell_ids]) if cell_ids else polygon
    x0, y0, x1, y1 = union.bounds
    bounds = (
        x0 - FOOTPRINT_PAD_DEG,
        y0 - FOOTPRINT_PAD_DEG,
        x1 + FOOTPRINT_PAD_DEG,
        y1 + FOOTPRINT_PAD_DEG,
    )
    if not _complete(ctx, iso3, version, parts):
        return None  # not precomputed (yet): the caller takes the live path
    # every partition and table at once; an empty partition has no file
    jobs = [
        (table, layout.precompute(iso3, version, table, part))
        for part in parts
        for table in ("buildings", "cells")
    ]
    results = list(
        _READS.map(lambda j: (j[0], geoparquet.read_bbox_or_empty(store, j[1], bounds)), jobs)
    )
    b_tables = [t for name, t in results if name == "buildings" and t is not None]
    c_tables = [t for name, t in results if name == "cells" and t is not None]
    b = geoparquet.from_arrow(concat(b_tables)) if b_tables else FeatureSet.empty()
    c = geoparquet.from_arrow(concat(c_tables)) if c_tables else FeatureSet.empty()
    if len(b):
        inside = shapely.contains_xy(
            polygon, b.column("lon").astype(float), b.column("lat").astype(float)
        )
        b = b.take(np.flatnonzero(inside))
    if len(c):
        c = c.take(np.flatnonzero(np.isin(c.column("cell_id"), cell_ids)))
    return _sorted(b, "id"), _sorted(c, "cell_id")


def count_buildings(
    ctx: DataContext, iso3: str, polygon: BaseGeometry, version: str = PRECOMPUTE_VERSION
) -> int | None:
    """The polygon's buildings in the precompute partitions, those whose centre lies inside it as
    block 2 takes them, read from their positions alone: block 0's guard on a site's size. None
    where the country is not precomputed."""
    store = ctx.public
    if store is None:
        return None
    cell_ids = cellmod.cells_covering(polygon, cellmod.RESOLUTION)
    parts = sorted({h3.cell_to_parent(c, PARTITION_RES) for c in cell_ids})
    if not parts or not _complete(ctx, iso3, version, parts):
        return None
    x0, y0, x1, y1 = polygon.bounds
    bounds = (
        x0 - FOOTPRINT_PAD_DEG,
        y0 - FOOTPRINT_PAD_DEG,
        x1 + FOOTPRINT_PAD_DEG,
        y1 + FOOTPRINT_PAD_DEG,
    )
    tables = _READS.map(
        lambda part: geoparquet.read_bbox_or_empty(
            store, layout.precompute(iso3, version, "buildings", part), bounds, ["lon", "lat"]
        ),
        parts,
    )
    n = 0
    for t in tables:
        if t is None or t.num_rows == 0:
            continue
        lon = t.column("lon").to_numpy().astype(float)
        lat = t.column("lat").to_numpy().astype(float)
        n += int(shapely.contains_xy(polygon, lon, lat).sum())
    return n


_READS = ThreadPoolExecutor(max_workers=16, thread_name_prefix="precompute-read")


def shutdown_pool() -> None:
    """Stop the read workers when the process is going away (see geoparquet)."""
    _READS.shutdown(wait=False, cancel_futures=True)


def _complete(ctx: DataContext, iso3: str, version: str, parts: list[str]) -> bool:
    """Whether these partitions are all precomputed.

    The catalogue entry is published only after a run of the whole country with
    no error, so it vouches for every partition without a request. Without it
    (a run in progress, a test), the partition markers are checked in parallel.
    """
    entry = ctx.catalogue.current("gisele-precompute", iso3) if ctx.public is not None else None
    if entry is not None and entry.version == version:
        return True
    store = ctx.public
    if store is None:
        return False
    markers = [layout.precompute_marker(iso3, version, p) for p in parts]
    return all(_READS.map(store.exists, markers))


def _sorted(fs: FeatureSet, key: str) -> FeatureSet:
    if len(fs) == 0:
        return fs
    return fs.take(np.argsort(fs.column(key).astype(str), kind="stable"))


def write_partition(
    store: Any,
    iso3: str,
    part: str,
    attrs: FeatureSet,
    cells: FeatureSet,
    version: str = PRECOMPUTE_VERSION,
) -> dict[str, int]:
    meta = {"gisele:precompute_version": version, "gisele:partition": part, "gisele:iso3": iso3}
    counts = {"buildings": len(attrs), "cells": len(cells)}
    if len(attrs):
        data = geoparquet.to_bytes(
            geoparquet.to_arrow(_sorted(attrs, "id")),
            row_group_size=BUILDINGS_ROW_GROUP,
            metadata=meta,
        )
        store.put_bytes(
            layout.precompute(iso3, version, "buildings", part),
            data,
            "application/vnd.apache.parquet",
        )
    if len(cells):
        data = geoparquet.to_bytes(
            geoparquet.to_arrow(_sorted(cells, "cell_id")), row_group_size=5_000, metadata=meta
        )
        store.put_bytes(
            layout.precompute(iso3, version, "cells", part), data, "application/vnd.apache.parquet"
        )
    return counts


def relayout_partitions(
    ctx: DataContext, iso3: str, parts: Iterable[str], src: str, dst: str
) -> dict[str, Any]:
    """Rewrite partitions of version `src` into `dst` with 1,000-row groups."""
    from gisele.data.mirror.relayout import relayout_partition

    started = time.perf_counter()
    store = ctx.public
    if store is None:
        raise RuntimeError("no public bucket configured")
    done = 0
    bytes_in = bytes_out = 0
    for part in parts:
        marker = layout.precompute_marker(iso3, src, part)
        if not store.exists(marker):
            raise RuntimeError(f"partition {part} of {src} is not complete")
        for table in ("buildings", "cells"):
            key = layout.precompute(iso3, src, table, part)
            try:
                data = store.get_bytes(key)
            except Exception:
                continue  # an empty partition has no file
            body = relayout_partition(data, dst) if table == "buildings" else data
            store.put_bytes(
                layout.precompute(iso3, dst, table, part), body, "application/vnd.apache.parquet"
            )
            bytes_in += len(data)
            bytes_out += len(body)
        store.put_bytes(
            layout.precompute_marker(iso3, dst, part),
            store.get_bytes(marker),
            "application/json",
        )
        done += 1
    return {
        "partitions": done,
        "bytes_in": bytes_in,
        "bytes_out": bytes_out,
        "seconds": round(time.perf_counter() - started, 1),
    }


def run_partitions(
    ctx: DataContext,
    iso3: str,
    parts: Iterable[str],
    version: str = PRECOMPUTE_VERSION,
    skip_existing: bool = True,
    log: Log = print,
) -> dict[str, Any]:
    """Compute and write a list of partitions; the unit of work of one container."""
    started = time.perf_counter()
    inputs = load_inputs(ctx, iso3)
    store = ctx.public
    if store is None:
        raise RuntimeError("no public bucket configured")
    done: dict[str, dict[str, int]] = {}
    skipped = 0
    for part in parts:
        marker = layout.precompute_marker(iso3, version, part)
        if skip_existing and store.exists(marker):
            skipped += 1
            done[part] = json.loads(store.get_bytes(marker))
            continue
        t = time.perf_counter()
        attrs, cells = compute_partition(inputs, part)
        counts = write_partition(store, iso3, part, attrs, cells, version)
        counts["ms"] = int((time.perf_counter() - t) * 1000)
        store.put_bytes(marker, json.dumps(counts).encode(), "application/json")
        done[part] = counts
    return {
        "partitions": len(done),
        "skipped": skipped,
        "buildings": sum(v["buildings"] for v in done.values()),
        "cells": sum(v["cells"] for v in done.values()),
        "seconds": round(time.perf_counter() - started, 1),
        "per_partition": done,
    }
