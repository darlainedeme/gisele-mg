"""The raster store (for the map tiles): every raster a run reads, clipped over the polygon's
bounds padded by `PAD_M`, written band by band as cloud-optimised GeoTIFFs in the run's folder, with
a manifest that says what each holds.

It is a part of the background pass (`context_pass`, part `rasters`), so it is read beside
the run, never on its path. The run's map tiles are drawn from these files; nothing here draws.

- files: `runs/<run_id>/context/rasters/<layer>/<band>.tif`
- manifest: `runs/<run_id>/context/rasters.json` (`manifest`), one entry a layer:
  `{id, title, kind, unit, classes?, dataset, attribution, licence, crs, bounds_wgs84,
  resolution, dtype, nodata, bands: [{band, label, file, bytes, sha256}]}`, plus `version`,
  `pad_m`, `bounds_wgs84` and `missing` (each layer that could not be read, with why).

The values are the sources' own, unchanged: no number of the run reads them from here.
"""

from __future__ import annotations

import hashlib
import math
import re
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from gisele.api import context_pass as cp
from gisele.core.types import AOI, RasterWindow
from gisele.data import layout
from gisele.data.adapters import DataContext
from gisele.data.storage import ObjectStore

# 1: ten layers over the polygon padded by 10 km (18 Nov 2026)
VERSION = 1
# the version the manifest is stored and read under (`context_pass`: a part is read only by the
# code that made it)
CODE_VERSION = f"raster-store/{VERSION}"
# the land cover rings' reach (`gisele.core.landchange.RINGS_M`): the map around the site
PAD_M = 10_000.0
PART = "rasters"
M_PER_DEG_LAT = 110_574.0
M_PER_DEG_LON = 111_320.0

Band = tuple[str, RasterWindow]


@dataclass
class Read:
    """One layer as read: its bands, and where it came from."""

    bands: list[Band]
    dataset_id: str
    version: str
    attribution: str
    licence: str


@dataclass
class Layer:
    id: str
    title: str
    kind: str  # "continuous" or "classes"
    unit: str | None
    read: Callable[[DataContext, AOI, tuple[float, float, float, float], int | None], Read]
    classes: dict[int, str] | None = field(default=None)


def box(aoi: AOI, pad_m: float = PAD_M) -> tuple[float, float, float, float]:
    """The polygon's bounds padded by `pad_m`, in degrees (west, south, east, north)."""
    w, s, e, n = aoi.shape().bounds
    lat = (s + n) / 2
    dy = pad_m / M_PER_DEG_LAT
    dx = pad_m / (M_PER_DEG_LON * max(math.cos(math.radians(lat)), 0.01))
    return (float(w - dx), float(s - dy), float(e + dx), float(n + dy))


def _from_artefact(art: Any, label: str) -> Read:
    if not getattr(art, "available", True) or art.payload is None:
        raise LookupError(getattr(art, "note", None) or "not available here")
    p = art.provenance[0] if art.provenance else None
    return Read(
        bands=[(label, art.payload)],
        dataset_id=p.dataset_id if p else "",
        version=p.version if p else "",
        attribution=p.attribution if p else "",
        licence=p.licence if p else "",
    )


def _from_stack(art: Any) -> Read:
    if not getattr(art, "available", True) or art.payload is None:
        raise LookupError(getattr(art, "note", None) or "not available here")
    st = art.payload
    p = art.provenance[0]
    bands = [
        (str(label), RasterWindow(st.data[k], st.transform, "EPSG:4326", st.nodata))
        for k, label in enumerate(st.labels)
    ]
    return Read(bands, p.dataset_id, p.version, p.attribution, p.licence)


def _elevation(ctx: DataContext, aoi: AOI, b: Any, year: int | None) -> Read:
    from gisele.data import resource

    return _from_artefact(resource.DEM.fetch_bounds(ctx, b, aoi.iso3), "elevation")


def _land_cover(ctx: DataContext, aoi: AOI, b: Any, year: int | None) -> Read:
    from gisele.data import adapters

    return _from_artefact(adapters.WORLDCOVER.fetch_bounds(ctx, b, aoi.iso3), "classes")


def _population(ctx: DataContext, aoi: AOI, b: Any, year: int | None) -> Read:
    from gisele.data import adapters

    return _from_artefact(adapters.WORLDPOP.fetch_bounds(ctx, b, aoi.iso3 or ""), "people")


def _population_ghsl(ctx: DataContext, aoi: AOI, b: Any, year: int | None) -> Read:
    from gisele.data import adapters

    return _from_artefact(adapters.GHSL_POP.fetch_bounds(ctx, b, aoi.iso3 or ""), "people")


def _electrification(ctx: DataContext, aoi: AOI, b: Any, year: int | None) -> Read:
    from gisele.data import adapters

    art = adapters.HREA.fetch_bounds(ctx, b, aoi.iso3 or "", year)
    label = art.provenance[0].version.rsplit("-", 1)[-1] if art.provenance else "lightscore"
    return _from_artefact(art, label)


def _series(dataset: str) -> Callable[[DataContext, AOI, Any, int | None], Read]:
    def read(ctx: DataContext, aoi: AOI, b: Any, year: int | None) -> Read:
        from gisele.data import history as dh

        series = {s.id: s for s in (dh.LI, dh.GHSL_BUILT)}[dataset]
        return _from_stack(series.fetch(dh.history_context(ctx), b, aoi.iso3 or ""))

    return read


def _atlas(dataset: str, unit_note: str) -> Callable[[DataContext, AOI, Any, int | None], Read]:
    """A country mirror of an atlas (Global Solar Atlas's layers, Global Wind Atlas's speed),
    read as a window over the box."""

    def read(ctx: DataContext, aoi: AOI, b: Any, year: int | None) -> Read:
        from gisele.data import raster
        from gisele.data.resource import _store_key

        entry = ctx.entry(dataset, aoi.iso3) if aoi.iso3 else None
        if entry is None or ctx.public is None:
            raise LookupError(f"no {dataset} mirror for {aoi.iso3}")
        layers = dict(entry.extra.get("layers", {}))
        keys = layers or {unit_note: _store_key(ctx.public, entry.uri)}
        bands = [
            (str(name), raster.read_window(ctx.public.uri(key), b))
            for name, key in sorted(keys.items())
        ]
        return Read(bands, dataset, entry.version, entry.attribution, entry.licence)

    return read


IoRead = Callable[[str, int, tuple[float, float, float, float], int], RasterWindow]


def _io_read(
    tile: str, year: int, bounds_utm: tuple[float, float, float, float], epsg: int
) -> RasterWindow:
    from gisele.data import landchange as dl
    from gisele.data import raster

    return raster.read_window(dl.io_url(tile, year), bounds_utm, bounds_crs=f"EPSG:{epsg}")


def _land_use(reader: IoRead | None = None) -> Callable[[DataContext, AOI, Any, int | None], Read]:
    """Impact Observatory's first and last year, from the tile that holds the site's centre,
    in that tile's UTM grid."""

    def read(ctx: DataContext, aoi: AOI, b: Any, year: int | None) -> Read:
        from gisele.core.geometry import WGS84, project, utm_epsg
        from gisele.data import landchange as dl

        c = aoi.shape().centroid
        epsg = utm_epsg(float(c.x), float(c.y))
        tile = next(
            t for t, e in dl.io_tiles((float(c.x), float(c.y), float(c.x), float(c.y))) if e == epsg
        )
        import shapely

        bu = project(shapely.box(*b), WGS84, f"EPSG:{epsg}").bounds
        first, last = dl.IO_YEARS[0], dl.IO_YEARS[-1]
        get = reader or _io_read
        bands = [(str(y), get(tile, y, tuple(float(v) for v in bu), epsg)) for y in (first, last)]  # type: ignore[arg-type]
        return Read(bands, dl.IO_ID, dl.IO_VERSION, dl.IO_ATTRIBUTION, "CC-BY-4.0")

    return read


def layers(io_reader: IoRead | None = None) -> list[Layer]:
    """The store's layers, in the order the manifest lists them."""
    from gisele.core.block1.context import WORLDCOVER_CLASSES
    from gisele.data import landchange as dl

    return [
        Layer("elevation", "Elevation", "continuous", "m", _elevation),
        Layer(
            "land_cover",
            "Land cover (ESA WorldCover)",
            "classes",
            None,
            _land_cover,
            dict(WORLDCOVER_CLASSES),
        ),
        Layer(
            "land_use",
            "Land use, first and last year (Impact Observatory)",
            "classes",
            None,
            _land_use(io_reader),
            dict(dl.IO_CLASSES),
        ),
        Layer("population", "People (WorldPop)", "continuous", "people per pixel", _population),
        Layer(
            "population_ghsl", "People (GHSL)", "continuous", "people per pixel", _population_ghsl
        ),
        Layer(
            "built_up",
            "Built-up surface by epoch (GHSL)",
            "continuous",
            "m2 per pixel",
            _series("ghsl-built-s"),
        ),
        Layer(
            "night_lights",
            "Night lights by year (harmonised)",
            "continuous",
            "digital number",
            _series("ntl-li-harmonised"),
        ),
        Layer(
            "electrification",
            "Likelihood of electrification (HREA)",
            "continuous",
            "0 to 1",
            _electrification,
        ),
        Layer(
            "solar",
            "Solar resource (Global Solar Atlas)",
            "continuous",
            "kWh/m2 or kWh/kWp a day",
            _atlas("global-solar-atlas", "solar"),
        ),
        Layer(
            "wind",
            "Mean wind speed (Global Wind Atlas)",
            "continuous",
            "m/s",
            _atlas("global-wind-atlas", "wind"),
        ),
    ]


def _safe(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", label).strip("_") or "band"


def file_path(run_id: str, layer: str, band: str) -> str:
    return layout.run_file(run_id, "context", "rasters", layer, f"{_safe(band)}.tif")


def _bounds_wgs84(win: RasterWindow) -> list[float]:
    a, _b, c, _d, e, f = win.transform
    h, w = win.data.shape[-2:]
    x0, x1 = sorted((c, c + a * w))
    y0, y1 = sorted((f, f + e * h))
    if win.crs in ("EPSG:4326", "OGC:CRS84"):
        return [round(x0, 6), round(y0, 6), round(x1, 6), round(y1, 6)]
    from pyproj import Transformer

    t = Transformer.from_crs(win.crs, "EPSG:4326", always_xy=True)
    out = t.transform_bounds(x0, y0, x1, y1, densify_pts=21)
    return [round(float(v), 6) for v in out]


def _cog_bytes(win: RasterWindow) -> bytes:
    from gisele.data import raster

    data = np.asarray(win.data)
    if data.ndim == 3:
        data = data[0]
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "band.tif")
        raster.write_cog(path, data, tuple(win.transform), win.crs, win.nodata, 256)  # type: ignore[arg-type]
        return Path(path).read_bytes()


def build(
    store: ObjectStore,
    run_id: str,
    ctx: DataContext,
    aoi: AOI,
    as_of_year: int | None = None,
    *,
    which: Iterable[Layer] | None = None,
    pad_m: float = PAD_M,
) -> dict[str, Any]:
    """Read every layer over the padded box, store each band, and return the manifest (the
    pass stores it as `context/rasters.json`). A layer that cannot be read is left out and
    named in `missing`; the rest are stored."""
    b = box(aoi, pad_m)
    out: list[dict[str, Any]] = []
    missing: list[dict[str, str]] = []
    for layer in which if which is not None else layers():
        try:
            got = layer.read(ctx, aoi, b, as_of_year)
            if not got.bands:
                raise LookupError("no band read")
        except Exception as exc:  # the layer is named as missing, the rest go on
            missing.append({"id": layer.id, "why": f"{type(exc).__name__}: {exc}"[:300]})
            continue
        first = got.bands[0][1]
        a, _b, _c, _d, e, _f = first.transform
        bands = []
        for label, win in got.bands:
            data = _cog_bytes(win)
            path = file_path(run_id, layer.id, label)
            store.put_bytes(path, data, "image/tiff")
            bands.append(
                {
                    "band": _safe(label),
                    "label": label,
                    "file": path,
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
        entry: dict[str, Any] = {
            "id": layer.id,
            "title": layer.title,
            "kind": layer.kind,
            "unit": layer.unit,
            "dataset": {"id": got.dataset_id, "version": got.version},
            "attribution": got.attribution,
            "licence": got.licence,
            "crs": first.crs,
            "bounds_wgs84": _bounds_wgs84(first),
            "resolution": [abs(float(a)), abs(float(e))],
            "dtype": str(np.asarray(first.data).dtype),
            "nodata": first.nodata,
            "bands": bands,
        }
        if layer.classes is not None:
            entry["classes"] = {str(k): v for k, v in layer.classes.items()}
        out.append(entry)
    return {
        "version": VERSION,
        "pad_m": pad_m,
        "bounds_wgs84": [round(v, 6) for v in b],
        "built_at": cp.now_iso(),
        "layers": out,
        "missing": missing,
        "bytes": sum(band["bytes"] for entry in out for band in entry["bands"]),
    }


def manifest(store: ObjectStore, run_id: str) -> dict[str, Any] | None:
    """The run's manifest as the pass stored it, or None where it has not (yet), or where an
    older store's code made it."""
    return cp.read(store, run_id, PART, CODE_VERSION)


def read(store: ObjectStore, run_id: str, layer: str, band: str) -> bytes:
    """One band's GeoTIFF bytes."""
    return store.get_bytes(file_path(run_id, layer, band))
