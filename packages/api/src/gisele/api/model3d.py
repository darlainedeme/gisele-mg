"""The 3D village view's reads: the heights of a stored run's footprints and the ground under them,
from keyless public data, read on request and cached, never a step of the run. No block reruns and
no stored output changes, so every stored run gets the view.

- Heights: Google Open Buildings 2.5D Temporal (`gisele.data.heights`), folded footprint by
  footprint through the rule of `gisele.core.heights`. A building with no measured height is
  drawn at the storey convention and the answer says which.
- Terrain: block 5's elevation model, Copernicus GLO-30 through the same adapter and version
  (`gisele.data.resource.DEM`), over the site plus `TERRAIN_PAD_M`, served as one Terrarium
  PNG of true metres; the view applies `EXAGGERATION` in its decoder and says so.

Both are kept under sha256 of the dataset, its version, what they were read for (the run's
footprints, or the bounds) and the code version, in the private bucket when hosted and under
`~/.gisele` locally.
"""

from __future__ import annotations

import hashlib
import json
import struct
import zlib
from collections.abc import Callable, Iterable
from typing import Any

import numpy as np
import shapely
from shapely.geometry import shape

from gisele.api.report_cache import note_hole
from gisele.core import heights as ch
from gisele.core.geometry import WGS84, project, utm_epsg
from gisele.core.params import param
from gisele.core.types import AOI, Artefact, Mode, Provenance, RasterWindow, Status
from gisele.data import heights as dh
from gisele.data import resource
from gisele.data.adapters import DataContext, provenance
from gisele.data.cache import Cache, cache_key

CODE_VERSION = "model3d/2"
# Heights and terrain have not changed: keep the same cache keys across lenses.
SURFACE_VERSION = "model3d/1"
TERRAIN_PAD_M = 500.0
PARAMS = {
    "exaggeration": param(
        1.5,
        None,
        "the terrain's vertical exaggeration on the view, stated on it: the median site's "
        "29 m of relief reads as 43 m beside 3 to 6 m buildings without turning a hillside "
        "into a wall",
    ),
}
TERRAIN_NOTE = "a surface model (trees and roofs included)"

Windows = Callable[
    [list[tuple[float, float, float, float]], int], Iterable[tuple[Any, RasterWindow]]
]


def _footprints(layer: dict[str, Any] | None) -> tuple[list[str], np.ndarray, np.ndarray]:
    """The layer's ids, polygons (WGS 84) and num_floors (NaN where not carried)."""
    feats = (layer or {}).get("features") or []
    ids, geoms, floors = [], [], []
    for i, f in enumerate(feats):
        props = f.get("properties") or {}
        ids.append(str(props.get("id", i)))
        geoms.append(shape(f["geometry"]))
        n = props.get("num_floors")
        floors.append(float(n) if isinstance(n, int | float) else np.nan)
    return ids, np.asarray(geoms, dtype=object), np.asarray(floors, dtype=float)


def _digest(raw: bytes | str) -> str:
    data = raw.encode() if isinstance(raw, str) else raw
    return hashlib.sha256(data).hexdigest()[:32]


def measured_max(
    geoms_wgs84: np.ndarray, buffer_m: float, windows: Windows | None = None
) -> tuple[np.ndarray, list[str]]:
    """Each footprint's measured maximum (NaN where no pixel within the buffer reads a
    height) and the tiles read, in the site's UTM zone."""
    out = np.full(len(geoms_wgs84), np.nan)
    if not len(geoms_wgs84):
        return out, []
    c = shapely.centroid(shapely.union_all(shapely.envelope(geoms_wgs84)))
    epsg = utm_epsg(float(c.x), float(c.y))
    utm = np.asarray(project(geoms_wgs84, WGS84, f"EPSG:{epsg}"), dtype=object)
    boxes = [
        (float(b[0]), float(b[1]), float(b[2]), float(b[3]))
        for b in shapely.bounds(shapely.buffer(utm, buffer_m))
    ]
    urls: list[str] = []
    for tile, window in (windows or dh.windows)(boxes, epsg):
        ch.accumulate_max(utm, window, buffer_m, out)
        url = str(getattr(tile, "url", tile))
        if url not in urls:
            urls.append(url)
    return out, urls


def heights_view(
    layer_raw: bytes | None,
    cache: Cache | None,
    windows: Windows | None = None,
) -> dict[str, Any]:
    """The answer's `heights`: every footprint's drawn height and whether it is measured."""
    layer = json.loads(layer_raw) if layer_raw else None
    ids, geoms, floors = _footprints(layer)
    p = ch.PARAMS
    buffer_m = float(p["buffer_m"].value)
    key = cache_key(
        dh.DATASET_ID,
        dh.VERSION,
        _digest(layer_raw or b""),
        f"{dh.CODE_VERSION};{SURFACE_VERSION};buffer={buffer_m}",
    )
    available, note = True, None
    prov: list[dict[str, Any]] = []
    hit = cache.get(key) if cache is not None and layer_raw else None
    if layer is None:
        available, note = False, "this run stores no footprints (block2/buildings)"
        raw = np.full(0, np.nan)
    elif hit is not None:
        raw = np.array([np.nan if v is None else float(v) for v in hit.payload["max"]])
        prov = [p.model_dump(mode="json") for p in hit.provenance]
    else:
        try:
            raw, urls = measured_max(geoms, buffer_m, windows)
        except Exception as e:  # no answer from Google's bucket: every building falls back
            note_hole(f"measured heights: {type(e).__name__}")  # never kept
            available = False
            note = (
                f"measured heights unavailable ({type(e).__name__}); "
                "every building is drawn at the storey convention"
            )
            raw = np.full(len(ids), np.nan)
        else:
            pv = provenance(dh.DATASET_ID, dh.VERSION, Mode.CLOUD, ";".join(urls) or dh.BASE_URL)
            prov = [pv.model_dump(mode="json")]
            if not urls:
                note = (
                    "no Open Buildings 2.5D tile covers this site; "
                    "every building is drawn at the storey convention"
                )
            if cache is not None:
                payload = {
                    "ids": ids,
                    "max": [None if np.isnan(v) else round(float(v), 3) for v in raw],
                }
                cache.put(key, Artefact(payload=payload, provenance=(pv,)))
    drawn, keep = ch.heights(raw, floors) if len(raw) else (np.zeros(0), np.zeros(0, dtype=bool))
    return {
        "available": available,
        "note": note,
        "ids": ids,
        "height_m": [round(float(v), 2) for v in drawn],
        "measured": [bool(v) for v in keep],
        "counts": {
            "total": len(ids),
            "measured": int(keep.sum()),
            "fallback": int(len(ids) - keep.sum()),
        },
        "tags": {"measured": ch.MEASURED_TAG.value, "fallback": ch.FALLBACK_TAG.value},
        "rule": {k: {"value": v.value, "unit": v.unit, "basis": v.basis} for k, v in p.items()},
        "dataset": {
            "id": dh.DATASET_ID,
            "version": dh.VERSION,
            "epoch": dh.EPOCH.replace("_", "-"),
        },
        "provenance": prov,
    }


def terrain_bounds(aoi: AOI, layer_raw: bytes | None) -> tuple[float, float, float, float]:
    """The site's bounds, with its footprints, grown by `TERRAIN_PAD_M`."""
    b = list(aoi.shape().bounds)
    if layer_raw:
        _, geoms, _ = _footprints(json.loads(layer_raw))
        if len(geoms):
            g = shapely.total_bounds(geoms)
            b = [min(b[0], g[0]), min(b[1], g[1]), max(b[2], g[2]), max(b[3], g[3])]
    lat = (b[1] + b[3]) / 2
    dy = TERRAIN_PAD_M / 111_320.0
    dx = dy / max(np.cos(np.radians(lat)), 0.1)
    return (b[0] - dx, b[1] - dy, b[2] + dx, b[3] + dy)


def terrain(
    ctx: DataContext, aoi: AOI, layer_raw: bytes | None, cache: Cache | None
) -> Artefact[RasterWindow]:
    """Block 5's DEM over the view, read once per bounds and kept."""
    bounds = terrain_bounds(aoi, layer_raw)
    key = cache_key(
        resource.DEM.id,
        resource.DEM_VERSION,
        _digest(json.dumps([round(v, 6) for v in bounds])),
        f"{resource.DEM.code_version};{SURFACE_VERSION}",
    )
    hit = cache.get(key) if cache is not None else None
    if hit is not None:
        return hit
    try:
        art = resource.DEM.fetch_bounds(ctx, bounds, aoi.iso3)
    except Exception as e:
        note_hole(f"the elevation model: {type(e).__name__}")  # never kept
        return Artefact(
            payload=RasterWindow(np.zeros((1, 1), np.float32), (1, 0, 0, 0, -1, 0), WGS84),
            provenance=(),
            status=Status.UNAVAILABLE,
            note=f"the elevation model did not answer ({type(e).__name__})",
        )
    if art.available and cache is not None:
        cache.put(key, art)
    return art


def _bounds_of(w: RasterWindow) -> list[float]:
    a, _, c, _, e, f = w.transform
    h, wd = w.data.shape
    return [c, f + h * e, c + wd * a, f]


def terrain_view(run_id: str, art: Artefact[RasterWindow]) -> dict[str, Any]:
    """The answer's `terrain`: where the PNG is, its bounds, the exaggeration and the note."""
    k = float(PARAMS["exaggeration"].value)
    if not art.available:
        return {
            "available": False,
            "note": f"{art.note or 'no elevation model here'}; the ground is drawn flat",
            "exaggeration": k,
        }
    z = art.payload.data
    finite = z[np.isfinite(z)]
    return {
        "available": True,
        "note": TERRAIN_NOTE,
        "image": f"/api/runs/{run_id}/model3d/terrain.png",
        "bounds": [round(v, 7) for v in _bounds_of(art.payload)],
        "exaggeration": k,
        "min_m": round(float(finite.min()), 1) if finite.size else None,
        "max_m": round(float(finite.max()), 1) if finite.size else None,
        "dataset": {"id": resource.DEM.id, "version": resource.DEM_VERSION},
        "basis": PARAMS["exaggeration"].basis,
        "provenance": [_prov(p) for p in art.provenance],
    }


def _prov(p: Provenance) -> dict[str, Any]:
    return p.model_dump(mode="json")


def terrarium_png(w: RasterWindow) -> bytes:
    """The window as a Terrarium-encoded PNG (height = R*256 + G + B/256 - 32768), true
    metres, holes filled with the lowest value so the sea or a missing tile reads flat."""
    z = np.asarray(w.data, dtype=np.float64)
    finite = z[np.isfinite(z)]
    z = np.where(np.isfinite(z), z, finite.min() if finite.size else 0.0)
    v = np.clip(z + 32768.0, 0, 65535.996)
    r = np.floor(v / 256.0)
    g = np.floor(v - r * 256.0)
    b = np.floor((v - np.floor(v)) * 256.0)
    rgb = np.stack([r, g, b], axis=-1).astype(np.uint8)
    return _png(rgb)


def _png(rgb: np.ndarray) -> bytes:
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    head = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
