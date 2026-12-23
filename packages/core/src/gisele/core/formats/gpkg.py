"""A minimal GeoPackage reader: feature tables to shapely geometries.

Enough for uploads and mirrors (OGC GeoPackage 1.x): the geometry blob is a
small header ("GP", version, flags, SRS id, optional envelope) followed by WKB.
"""

from __future__ import annotations

import sqlite3
import struct
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import shapely

_ENVELOPE_BYTES = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}


@dataclass(frozen=True)
class FeatureTable:
    name: str
    geometry_column: str
    srs_id: int
    crs: str | None


def _blob_to_wkb(blob: bytes) -> bytes:
    if blob[:2] != b"GP":
        return blob  # plain WKB, which some writers produce
    flags = blob[3]
    envelope = _ENVELOPE_BYTES.get((flags >> 1) & 0b111, 0)
    return blob[8 + envelope :]


def blob_srs(blob: bytes) -> int:
    flags = blob[3]
    fmt = "<i" if flags & 1 else ">i"
    return int(struct.unpack(fmt, blob[4:8])[0])


def feature_tables(path: str | Path) -> list[FeatureTable]:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as con:
        rows = con.execute(
            "SELECT c.table_name, g.column_name, g.srs_id, s.organization, "
            "s.organization_coordsys_id, s.definition "
            "FROM gpkg_contents c "
            "JOIN gpkg_geometry_columns g ON g.table_name = c.table_name "
            "LEFT JOIN gpkg_spatial_ref_sys s ON s.srs_id = g.srs_id "
            "WHERE c.data_type = 'features'"
        ).fetchall()
    out = []
    for name, col, srs_id, org, org_id, definition in rows:
        crs = None
        if org and org_id is not None and str(org).upper() == "EPSG" and int(org_id) > 0:
            crs = f"EPSG:{int(org_id)}"
        elif definition and definition != "undefined":
            crs = str(definition)
        out.append(FeatureTable(str(name), str(col), int(srs_id), crs))
    return out


def read_table(
    path: str | Path,
    table: FeatureTable,
    bounds: tuple[float, float, float, float] | None = None,
    batch: int = 50_000,
) -> Iterator[tuple[np.ndarray, dict[str, list[Any]]]]:
    """Yield (geometries, attribute columns) in batches, optionally within `bounds`.

    Uses the table's R-tree when it has one and `bounds` is given.
    """
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as con:
        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{table.name}")')]
        attrs = [c for c in cols if c != table.geometry_column]
        select = ", ".join(f'"{c}"' for c in [*attrs, table.geometry_column])
        rtree = f"rtree_{table.name}_{table.geometry_column}"
        has_rtree = bool(
            con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (rtree,)
            ).fetchone()
        )
        pk = next((r[1] for r in con.execute(f'PRAGMA table_info("{table.name}")') if r[5]), None)
        if bounds is not None and has_rtree and pk:
            xmin, ymin, xmax, ymax = bounds
            sql = (
                f'SELECT {select} FROM "{table.name}" WHERE "{pk}" IN '
                f'(SELECT id FROM "{rtree}" '
                "WHERE maxx >= ? AND minx <= ? AND maxy >= ? AND miny <= ?)"
            )
            cur = con.execute(sql, (xmin, xmax, ymin, ymax))
        else:
            cur = con.execute(f'SELECT {select} FROM "{table.name}"')
        while True:
            rows = cur.fetchmany(batch)
            if not rows:
                return
            blobs = [r[-1] for r in rows]
            geoms = shapely.from_wkb([_blob_to_wkb(b) if b else None for b in blobs])
            columns = {a: [r[i] for r in rows] for i, a in enumerate(attrs)}
            if bounds is not None and not (has_rtree and pk):
                keep = shapely.intersects(np.asarray(geoms), shapely.box(*bounds))
                geoms = np.asarray(geoms)[keep]
                columns = {
                    k: [v for v, ok in zip(vals, keep, strict=True) if ok]
                    for k, vals in columns.items()
                }
            yield np.asarray(geoms, dtype=object), columns
