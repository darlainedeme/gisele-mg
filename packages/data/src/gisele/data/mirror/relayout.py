"""Re-lay out existing extracts so a site reads only what it needs.

The content does not change, only how it is stored:

- Overture water and land use (base theme). A handful of polygons carry most of the bytes (two water
  polygons of 228,895 vertices), and 20,000-row groups meant any site read a whole group. Polygons
  with more than `MAX_VERTICES` coordinates are cut on a 0.1 degree grid (the pieces keep the
  feature's id and attributes, with a `part` number, and their union is the original), then rows are
  Hilbert-sorted and grouped by bytes, about 256 KiB of geometry per row group.
- The per-building precompute. Partitions were Hilbert-sorted already but
  written in 5,000-row groups, so a town read most of each partition it
  touched (about 12 MB for three). They are rewritten with 1,000-row groups.

Readers need no change: the bbox read selects row groups by their statistics,
and consumers of water and protected areas test intersection or distance,
which the pieces answer exactly as the whole did.
"""

from __future__ import annotations

import io
import itertools
import json
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from gisele.core.types import FeatureSet
from gisele.data import geoparquet

MAX_VERTICES = 2_000
CELL_DEG = 0.1
TARGET_GROUP_BYTES = 256 * 1024
BUILDINGS_GROUP_ROWS = 1_000


def subdivide(
    fs: FeatureSet, max_vertices: int = MAX_VERTICES, cell: float = CELL_DEG
) -> FeatureSet:
    """Cut geometries with more than `max_vertices` coordinates on a `cell`-degree grid."""
    n = len(fs)
    if n == 0:
        return fs
    counts = shapely.get_num_coordinates(fs.geometry)
    big = np.flatnonzero(counts > max_vertices)
    if len(big) == 0:
        return FeatureSet(
            geometry=fs.geometry,
            columns={**fs.columns, "part": np.zeros(n, dtype=np.int32)},
            crs=fs.crs,
        )
    keep_rows: list[int] = []
    geoms: list[Any] = []
    parts: list[int] = []
    for i in range(n):
        g = fs.geometry[i]
        if counts[i] <= max_vertices:
            keep_rows.append(i)
            geoms.append(g)
            parts.append(0)
            continue
        x0, y0, x1, y1 = g.bounds
        k = 0
        for gx in np.arange(np.floor(x0 / cell) * cell, x1, cell):
            for gy in np.arange(np.floor(y0 / cell) * cell, y1, cell):
                piece = shapely.clip_by_rect(g, gx, gy, gx + cell, gy + cell)
                if piece.is_empty:
                    continue
                if g.geom_type in ("Polygon", "MultiPolygon"):
                    polys = [
                        p
                        for p in shapely.get_parts(piece)
                        if p.geom_type == "Polygon" and p.area > 0
                    ]
                    if not polys:
                        continue
                    piece = polys[0] if len(polys) == 1 else shapely.MultiPolygon(polys)
                keep_rows.append(i)
                geoms.append(piece)
                parts.append(k)
                k += 1
    idx = np.asarray(keep_rows, dtype=np.int64)
    return FeatureSet(
        geometry=np.asarray(geoms, dtype=object),
        columns={**{c: v[idx] for c, v in fs.columns.items()}, "part": np.asarray(parts, np.int32)},
        crs=fs.crs,
    )


def group_bounds_by_bytes(sizes: np.ndarray, target: int = TARGET_GROUP_BYTES) -> list[int]:
    """Row offsets where each group starts, so each holds about `target` bytes."""
    starts = [0]
    acc = 0
    for i, s in enumerate(sizes.tolist()):
        if acc > 0 and acc + s > target:
            starts.append(i)
            acc = 0
        acc += s
    return starts


def write_grouped(
    table: pa.Table,
    extent: tuple[float, float, float, float] | None = None,
    metadata: dict[str, str] | None = None,
    target_bytes: int = TARGET_GROUP_BYTES,
) -> bytes:
    """Hilbert-sort and write with row groups of about `target_bytes` of geometry."""
    table = geoparquet.sort_hilbert(table, extent)
    meta = dict(table.schema.metadata or {})
    meta[b"geo"] = json.dumps(geoparquet.geo_metadata(table)).encode()
    for k, v in (metadata or {}).items():
        meta[k.encode()] = v.encode()
    table = table.replace_schema_metadata(meta)
    sizes = pc_binary_lengths(table.column("geometry"))
    starts = [*group_bounds_by_bytes(sizes, target_bytes), table.num_rows]
    sink = io.BytesIO()
    with pq.ParquetWriter(
        sink, table.schema, compression="zstd", compression_level=6, write_statistics=True
    ) as writer:
        for a, b in itertools.pairwise(starts):
            chunk = table.slice(a, b - a)
            writer.write_table(chunk, row_group_size=max(1, chunk.num_rows))
    return sink.getvalue()


def pc_binary_lengths(col: pa.ChunkedArray) -> np.ndarray:
    import pyarrow.compute as pc

    out: np.ndarray = pc.binary_length(col).to_numpy(zero_copy_only=False).astype(np.int64)
    return out


def relayout_base_theme(
    data: bytes, extent: tuple[float, float, float, float]
) -> tuple[bytes, dict[str, int]]:
    """A water or land-use extract: big polygons cut, rows grouped by bytes."""
    table = pq.read_table(pa.BufferReader(data))
    meta = {
        k.decode(): v.decode()
        for k, v in (table.schema.metadata or {}).items()
        if k.decode().startswith("gisele:")
    }
    fs = geoparquet.from_arrow(table)
    cut = subdivide(fs)
    out_table = geoparquet.to_arrow(cut)
    body = write_grouped(out_table, extent, {**meta, "gisele:relayout": "cut-0.1deg-256KiB"})
    md = pq.ParquetFile(pa.BufferReader(body)).metadata
    return body, {
        "rows_before": fs.geometry.size,
        "rows_after": len(cut),
        "row_groups": md.num_row_groups,
        "max_vertices_before": int(shapely.get_num_coordinates(fs.geometry).max(initial=0)),
        "max_vertices_after": int(shapely.get_num_coordinates(cut.geometry).max(initial=0)),
    }


def relayout_partition(
    data: bytes, version: str, row_group_size: int = BUILDINGS_GROUP_ROWS
) -> bytes:
    """A precompute partition, Hilbert-sorted again and written in smaller row groups."""
    table = pq.read_table(pa.BufferReader(data))
    meta = {
        k.decode(): v.decode()
        for k, v in (table.schema.metadata or {}).items()
        if k.decode().startswith("gisele:")
    }
    meta["gisele:precompute_version"] = version
    meta["gisele:relayout"] = f"hilbert-{row_group_size}-rows"
    table = table.replace_schema_metadata(None)
    return geoparquet.to_bytes(table, row_group_size=row_group_size, metadata=meta)


def run_theme(store: Any, iso3: str, theme: str, log: Any = print) -> dict[str, Any]:
    """Relay out one base-theme extract into a new version and return its catalogue entry."""
    import hashlib

    from gisele.data import layout
    from gisele.data import overture as ov
    from gisele.data.adapters import _key_of
    from gisele.data.catalogue import Catalogue, now_iso

    th = ov.THEMES[theme]
    catalogue = Catalogue.load(store)
    entry = catalogue.current(th.dataset_id, iso3)
    if entry is None:
        raise RuntimeError(f"no {th.dataset_id} extract for {iso3}")
    if entry.extra.get("relayout"):
        log(f"{theme}: {entry.version} is already re-laid out")
        return {"entries": [], "info": {"skipped": entry.version}}
    data = store.get_bytes(_key_of(store, entry.uri))
    body, info = relayout_base_theme(data, ov.COUNTRY_BOUNDS[iso3])
    version = f"{entry.version}-r1"
    key = layout.extract(iso3, th.dataset_id, version, ov.extract_filename(theme))
    store.put_bytes(key, body, "application/vnd.apache.parquet")
    log(f"{theme}: {info} -> {key} ({len(body) / 1e6:.1f} MB)")
    new = entry.model_copy(
        update={
            "version": version,
            "uri": store.uri(key),
            "retrieved": now_iso(),
            "checksum": "sha256:" + hashlib.sha256(body).hexdigest(),
            "size_bytes": len(body),
            "notes": (entry.notes or "")
            + f" Re-laid out from {entry.version}: polygons over {MAX_VERTICES} vertices cut "
            f"on a {CELL_DEG} degree grid, row groups of about {TARGET_GROUP_BYTES // 1024} KiB.",
            "extra": {**entry.extra, "relayout": {"from": entry.version, **info}},
        }
    )
    return {"entries": [new.model_dump(mode="json")], "info": info}
