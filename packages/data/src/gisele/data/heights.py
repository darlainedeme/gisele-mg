"""Google Open Buildings 2.5D Temporal building heights, keyless.

Google's public bucket `open-buildings-temporal-data` holds the product as cloud-optimised
GeoTIFFs of 0.5 m pixels (three bands: fractional count, height in metres above the terrain,
presence; -99 where missing), 12.5 km tiles in UTM, one epoch a year from 2016 to 2023. Its
Earth Engine ingestion manifests (`v1/manifests/<s2 cell>_EPSG_<code>_<epoch>.json`) list each
tile with its transform, so a site's tiles are found without Earth Engine or a key, and its
pixels are read by HTTP range through GDAL. Nothing is mirrored: a site reads a few
megabytes once and the API keeps the result (`gisele.api.model3d`).

The windows come in chunks of `CHUNK_PX` pixels on each tile's own grid, only those under a
footprint, so a 3 km site never holds its whole 0.5 m raster in memory.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np
import shapely

from gisele.core.types import RasterWindow
from gisele.data import raster

DATASET_ID = "open-buildings-25d-temporal"
EPOCH = "2023_06_30"  # the latest the bucket holds (27 Oct 2026)
VERSION = "v1-2023-06-30"
CODE_VERSION = "ob25d/1"
BUCKET = "open-buildings-temporal-data"
BASE_URL = f"https://storage.googleapis.com/{BUCKET}/"
LISTING_URL = f"https://storage.googleapis.com/storage/v1/b/{BUCKET}/o"
HEIGHT_BAND = 2
MISSING = -99.0
PIXEL_M = 0.5
CHUNK_PX = 1024


@dataclass(frozen=True)
class Tile:
    epsg: int
    x0: float
    y0: float
    x1: float
    y1: float
    url: str


def _get_json(url: str, params: dict[str, str] | None = None) -> Any:
    import httpx

    resp = httpx.get(url, params=params, timeout=30.0, follow_redirects=True)
    resp.raise_for_status()
    return resp.json()


@lru_cache(maxsize=4)
def manifest_names(epoch: str = EPOCH) -> tuple[str, ...]:
    """The bucket's manifests for one epoch, from its public listing."""
    names: list[str] = []
    token: str | None = None
    while True:
        q = {"prefix": "v1/manifests/", "maxResults": "1000", "fields": "items(name),nextPageToken"}
        if token:
            q["pageToken"] = token
        page = _get_json(LISTING_URL, q)
        names += [str(i["name"]) for i in page.get("items", [])]
        token = page.get("nextPageToken")
        if not token:
            break
    return tuple(sorted(n for n in names if n.endswith(f"_{epoch}.json")))


def parse_manifest(manifest: dict[str, Any], epsg: int) -> list[Tile]:
    """The tiles one manifest lists, with their extent in its UTM zone."""
    prefix = str(manifest["uriPrefix"]).replace(f"gs://{BUCKET}/", BASE_URL)
    out = []
    for src in manifest["tilesets"][0]["sources"]:
        a, d = src["affineTransform"], src["dimensions"]
        x0, y1 = float(a["translateX"]), float(a["translateY"])
        x1 = x0 + int(d["width"]) * float(a["scaleX"])
        y0 = y1 + int(d["height"]) * float(a["scaleY"])
        out.append(Tile(epsg, x0, y0, x1, y1, prefix + src["uris"][0]))
    return out


@lru_cache(maxsize=16)
def tiles(epsg: int, epoch: str = EPOCH) -> tuple[Tile, ...]:
    """Every tile of one UTM zone and epoch, across the S2 cells the zone crosses."""
    out: list[Tile] = []
    for name in manifest_names(epoch):
        if f"_EPSG_{epsg}_" in name:
            out += parse_manifest(_get_json(BASE_URL + name), epsg)
    return tuple(out)


def chunks(
    tile_list: Sequence[Tile], boxes: Sequence[tuple[float, float, float, float]]
) -> list[tuple[Tile, tuple[float, float, float, float]]]:
    """The `CHUNK_PX` squares of each tile's pixel grid that a box touches, clipped to the
    tile, each once. `boxes` are the footprints' bounds grown by the caller's buffer."""
    if not boxes:
        return []
    grown = shapely.box(*np.asarray(boxes, dtype=float).T)
    tree = shapely.STRtree(grown)
    step = CHUNK_PX * PIXEL_M
    out = []
    for t in tile_list:
        frame = shapely.box(t.x0, t.y0, t.x1, t.y1)
        if not len(tree.query(frame)):
            continue
        for gx in np.arange(t.x0, t.x1, step):
            for gy in np.arange(t.y1, t.y0, -step):
                cell = (
                    float(gx),
                    float(max(gy - step, t.y0)),
                    float(min(gx + step, t.x1)),
                    float(gy),
                )
                if len(tree.query(shapely.box(*cell))):
                    out.append((t, cell))
    return out


def windows(
    boxes: Sequence[tuple[float, float, float, float]],
    epsg: int,
    epoch: str = EPOCH,
) -> Iterator[tuple[Tile, RasterWindow]]:
    """The height band under `boxes` (metres, in EPSG `epsg`), chunk by chunk."""
    crs = f"EPSG:{epsg}"
    for t, cell in chunks(tiles(epsg, epoch), boxes):
        yield t, raster.read_window(t.url, cell, band=HEIGHT_BAND, bounds_crs=crs)
