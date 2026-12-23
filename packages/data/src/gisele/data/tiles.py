"""Vector tiles as one PMTiles file per layer (architecture s2, map tiles).

A small pure-Python builder for national line and point layers (grid lines,
substations), used where tippecanoe is not installed. Tiles are Mapbox Vector
Tiles in Web Mercator, gzip-compressed, written in tile-id order so the archive
is clustered. MapLibre reads the file by HTTP range request through the
`pmtiles://` protocol; there is no tile server.

Only tiles that hold a feature are written: a tile at zoom z is examined only
if its parent at z - 1 held a feature, so empty ocean and bush cost nothing.
"""

from __future__ import annotations

import gzip
import io
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from pyproj import Transformer

EXTENT = 4096
BUFFER = 64  # tile units of overlap, so line joins do not show at tile edges
WORLD = 20037508.342789244
_TO_MERC = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)


@dataclass(frozen=True)
class TileSummary:
    tiles: int
    features: int
    bytes: int
    min_zoom: int
    max_zoom: int
    per_zoom: dict[int, int]


def _merc(geoms: np.ndarray) -> np.ndarray:
    def fwd(xy: np.ndarray) -> np.ndarray:
        x, y = _TO_MERC.transform(xy[:, 0], np.clip(xy[:, 1], -85.05, 85.05))
        return np.column_stack([x, y])

    out: np.ndarray = shapely.transform(geoms, fwd)
    return out


def tile_bounds(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    size = 2 * WORLD / (1 << z)
    minx = -WORLD + x * size
    maxy = WORLD - y * size
    return (minx, maxy - size, minx + size, maxy)


def _tiles_for_bbox(z: int, bbox: Sequence[float] | np.ndarray) -> list[tuple[int, int]]:
    size = 2 * WORLD / (1 << z)
    n = (1 << z) - 1
    x0 = int(np.clip((bbox[0] + WORLD) // size, 0, n))
    x1 = int(np.clip((bbox[2] + WORLD) // size, 0, n))
    y0 = int(np.clip((WORLD - bbox[3]) // size, 0, n))
    y1 = int(np.clip((WORLD - bbox[1]) // size, 0, n))
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def _clean(props: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in props.items():
        if v is None:
            continue
        if isinstance(v, float) and np.isnan(v):
            continue
        if isinstance(v, np.generic):
            v = v.item()
        out[k] = v
    return out


def build_pmtiles(
    geometries: np.ndarray,
    properties: list[dict[str, Any]],
    out: Path,
    layer: str,
    min_zoom: int = 3,
    max_zoom: int = 11,
    feature_min_zoom: np.ndarray | None = None,
    metadata: dict[str, Any] | None = None,
) -> TileSummary:
    """Write `geometries` (EPSG:4326) with their properties to a PMTiles archive."""
    import mapbox_vector_tile
    from pmtiles.tile import Compression, TileType, zxy_to_tileid
    from pmtiles.writer import Writer

    geoms = np.asarray(geometries, dtype=object)
    keep = ~shapely.is_empty(geoms) & ~shapely.is_missing(geoms)
    geoms = geoms[keep]
    props = [_clean(p) for p, k in zip(properties, keep, strict=True) if k]
    fmin = (
        np.asarray(feature_min_zoom)[keep]
        if feature_min_zoom is not None
        else np.full(len(geoms), min_zoom)
    )
    if len(geoms) == 0:
        raise ValueError("no features to tile")
    merc = _merc(geoms)
    lon0, lat0, lon1, lat1 = shapely.total_bounds(geoms)
    tiles: list[tuple[int, bytes]] = []
    per_zoom: dict[int, int] = {}
    frontier = _tiles_for_bbox(min_zoom, shapely.total_bounds(merc))
    for z in range(min_zoom, max_zoom + 1):
        size = 2 * WORLD / (1 << z)
        tol = size / EXTENT * 0.5
        # the tree holds every feature, so a tile whose only feature starts at a
        # deeper zoom still leads to its children
        simplified = shapely.simplify(merc, tol, preserve_topology=False)
        tree = shapely.STRtree(simplified)
        pad = size * BUFFER / EXTENT
        filled: list[tuple[int, int]] = []
        for x, y in frontier:
            b = tile_bounds(z, x, y)
            hits = tree.query(shapely.box(*b), predicate="intersects")
            if len(hits) == 0:
                continue
            filled.append((x, y))
            hits = hits[fmin[hits] <= z]
            if len(hits) == 0:
                continue
            clipped = shapely.clip_by_rect(
                simplified[hits], b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad
            )
            feats = [
                {"geometry": g, "properties": props[int(h)]}
                for g, h in zip(clipped, hits, strict=True)
                if not shapely.is_empty(g)
            ]
            if not feats:
                continue
            data = mapbox_vector_tile.encode(
                [{"name": layer, "features": feats}],
                default_options={"quantize_bounds": b, "extents": EXTENT},
            )
            tiles.append((zxy_to_tileid(z, x, y), gzip.compress(data, mtime=0)))
            per_zoom[z] = per_zoom.get(z, 0) + 1
        frontier = [(2 * x + dx, 2 * y + dy) for x, y in filled for dx in (0, 1) for dy in (0, 1)]
    tiles.sort(key=lambda t: t[0])
    fields = sorted({k for p in props for k in p})
    meta = {
        "name": layer,
        "format": "pbf",
        "vector_layers": [
            {
                "id": layer,
                "fields": dict.fromkeys(fields, "String"),
                "minzoom": min_zoom,
                "maxzoom": max_zoom,
            }
        ],
        **(metadata or {}),
    }
    buf = io.BytesIO()
    writer = Writer(buf)
    for tid, data in tiles:
        writer.write_tile(tid, data)
    writer.finalize(
        {
            "tile_type": TileType.MVT,
            "tile_compression": Compression.GZIP,
            "min_zoom": min_zoom,
            "max_zoom": max_zoom,
            "min_lon_e7": int(lon0 * 1e7),
            "min_lat_e7": int(lat0 * 1e7),
            "max_lon_e7": int(lon1 * 1e7),
            "max_lat_e7": int(lat1 * 1e7),
            "center_zoom": min_zoom + 2,
            "center_lon_e7": int((lon0 + lon1) / 2 * 1e7),
            "center_lat_e7": int((lat0 + lat1) / 2 * 1e7),
        },
        meta,
    )
    out.write_bytes(buf.getvalue())
    return TileSummary(
        tiles=len(tiles),
        features=len(geoms),
        bytes=out.stat().st_size,
        min_zoom=min_zoom,
        max_zoom=max_zoom,
        per_zoom=per_zoom,
    )


def read_header(data: bytes) -> dict[str, Any]:
    """The PMTiles header of an archive's first 127 bytes (for tests and checks)."""
    from pmtiles.tile import deserialize_header

    header: dict[str, Any] = dict(deserialize_header(data[:127]))
    return header


def read_tile(path: Path, z: int, x: int, y: int) -> dict[str, Any] | None:
    """Decode one tile of a local archive (for tests)."""
    import mapbox_vector_tile
    from pmtiles.reader import MmapSource, Reader

    with path.open("rb") as f:
        reader = Reader(MmapSource(f))
        data = reader.get(z, x, y)
    if not data:
        return None
    decoded: dict[str, Any] = mapbox_vector_tile.decode(gzip.decompress(data))
    return decoded


def summary_json(s: TileSummary) -> str:
    return json.dumps(s.__dict__, sort_keys=True)
