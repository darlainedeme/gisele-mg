"""ESA WorldCover mirror: the tiles covering a country, copied as they are.

ESA publishes WorldCover v200 as 3 by 3 degree cloud-optimised GeoTIFFs (1024-pixel blocks, deflate,
overviews) in its AWS bucket in eu-central-1. Read from there, a site's window took 0.5 to 1.5 s and
once 10.75 s. The tiles are already COGs, so the mirror copies them byte for byte into the public
bucket next to WorldPop and keeps ESA's file names; a site window is then one or two range requests
to the store. Each tile's sha256 goes into the catalogue entry, and the adapter falls back to ESA's
bucket for a tile the mirror does not hold.
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import shapely

from gisele.core.types import Mode
from gisele.data import layout
from gisele.data.catalogue import CatalogueEntry, now_iso
from gisele.data.mirror.common import Log, upload, workdir
from gisele.data.sources import WORLDCOVER_URL, WORLDCOVER_VERSION, source
from gisele.data.storage import ObjectStore

DATASET = "esa-worldcover"


def tile_name(lon: float, lat: float) -> str:
    la = int(np.floor(lat / 3.0) * 3)
    lo = int(np.floor(lon / 3.0) * 3)
    ns = "N" if la >= 0 else "S"
    ew = "E" if lo >= 0 else "W"
    return f"{ns}{abs(la):02d}{ew}{abs(lo):03d}"


def tiles_for(border: Any, pad_deg: float = 0.05) -> list[str]:
    """The 3-degree tiles that intersect the country polygon buffered by `pad_deg`."""
    area = border.buffer(pad_deg)
    x0, y0, x1, y1 = area.bounds
    names = []
    for la in range(int(np.floor(y0 / 3) * 3), int(np.ceil(y1 / 3) * 3), 3):
        for lo in range(int(np.floor(x0 / 3) * 3), int(np.ceil(x1 / 3) * 3), 3):
            if shapely.box(lo, la, lo + 3, la + 3).intersects(area):
                names.append(tile_name(lo + 1.5, la + 1.5))
    return sorted(names)


def tile_file(tile: str) -> str:
    return WORLDCOVER_URL.format(tile=tile).rsplit("/", 1)[-1]


def _copy(store: ObjectStore, iso3: str, tile: str, log: Log) -> dict[str, Any] | None:
    url = WORLDCOVER_URL.format(tile=tile)
    path = workdir() / tile_file(tile)
    h = hashlib.sha256()
    with httpx.stream("GET", url, timeout=600, follow_redirects=True) as resp:
        if resp.status_code == 404:
            log(f"{tile}: no tile at ESA (sea)")
            return None
        resp.raise_for_status()
        with path.open("wb") as fh:
            for chunk in resp.iter_bytes(8 * 2**20):
                fh.write(chunk)
                h.update(chunk)
    key = layout.extract(iso3, DATASET, WORLDCOVER_VERSION, path.name)
    upload(store, key, path, "image/tiff")
    size = path.stat().st_size
    path.unlink()
    log(f"{tile}: {size / 1e6:.1f} MB copied")
    return {"tile": tile, "key": key, "sha256": h.hexdigest(), "size": size, "source_url": url}


def run(
    store: ObjectStore, iso3: str, border: Any, log: Log = print, workers: int = 6
) -> dict[str, Any]:
    names = tiles_for(border)
    log(f"{len(names)} WorldCover tiles for {iso3}: {', '.join(names)}")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        copied = [c for c in pool.map(lambda t: _copy(store, iso3, t, log), names) if c]
    copied.sort(key=lambda c: c["tile"])
    manifest = {c["tile"]: c["sha256"] for c in copied}
    total = sum(int(c["size"]) for c in copied)
    src = source(DATASET)
    entry = CatalogueEntry(
        dataset_id=DATASET,
        version=WORLDCOVER_VERSION,
        iso3=iso3,
        released="2021",
        retrieved=now_iso(),
        mode=Mode.MIRROR,
        uri=store.uri(layout.extract(iso3, DATASET, WORLDCOVER_VERSION, "")),
        format="cog-tiles",
        crs="EPSG:4326",
        bbox=tuple(float(v) for v in border.bounds),
        licence=src.licence,
        attribution=src.attribution,
        checksum="sha256:"
        + hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest(),
        size_bytes=total,
        notes="ESA WorldCover v200 (2021) 3x3 degree COG tiles, copied byte for byte",
        extra={
            "tiles": {c["tile"]: c["key"] for c in copied},
            "tile_sha256": manifest,
            "source_url_template": WORLDCOVER_URL,
        },
    )
    return {
        "entries": [entry.model_dump(mode="json")],
        "info": {"tiles": len(copied), "bytes": total},
    }


def local_path(root: Path, iso3: str, tile: str) -> Path:
    """Where a test fixture puts a tile in a local store."""
    return root / layout.extract(iso3, DATASET, WORLDCOVER_VERSION, tile_file(tile))
