"""Per-country Overture extract.

Reads the release on S3 around the country, clips every theme to the country
(buildings by centroid inside the land polygon, the rest by intersection with
the border buffered by 5.5 km), Hilbert-sorts and writes one GeoParquet per
theme to `extracts/<ISO3>/overture-<theme>/<release>/`.
"""

from __future__ import annotations

import gc
import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core.types import FeatureSet, Mode
from gisele.data import geoparquet, layout
from gisele.data import overture as ov
from gisele.data.catalogue import CatalogueEntry, now_iso
from gisele.data.mirror.common import Log, sha256_file, upload, workdir
from gisele.data.sources import OVERTURE_RELEASE, source
from gisele.data.storage import ObjectStore


def run(
    store: ObjectStore,
    iso3: str = "MOZ",
    release: str = OVERTURE_RELEASE,
    themes: tuple[str, ...] = (
        "buildings",
        "segments",
        "places",
        "infrastructure",
        "land_use",
        "water",
    ),
    bounds: tuple[float, float, float, float] | None = None,
    workers: int = 16,
    log: Log = print,
    resume: bool = True,
) -> dict[str, Any]:
    """Build the extracts. With `resume`, themes already in the bucket are kept,
    so a preempted container that restarts picks up where it stopped."""
    started = time.perf_counter()
    out = workdir()
    polygon, areas = ov.country_polygon(iso3, release)
    log(f"{iso3} land polygon from Overture divisions, {areas.num_rows} division areas")
    entries: list[CatalogueEntry] = []
    stats: list[dict[str, Any]] = []

    # the land polygon itself, for block 0 and the precompute
    border = out / "country.parquet"
    fs = FeatureSet(
        geometry=np.array([polygon], dtype=object), columns={"iso3": np.array([iso3], dtype=object)}
    )
    geoparquet.write(geoparquet.to_arrow(fs), border, hilbert=False)
    upload(
        store,
        layout.extract(iso3, "overture-division-areas", release, "country.parquet"),
        border,
        "application/vnd.apache.parquet",
    )

    for theme in ("division_areas", *themes):
        th = ov.THEMES[theme]
        key = layout.extract(iso3, th.dataset_id, release, ov.extract_filename(theme))
        meta = _existing(store, key, out) if resume and bounds is None else None
        if meta is not None:
            log(f"{theme}: already in the bucket ({meta['rows']} rows), kept")
            stats.append({"theme": theme, "rows_kept": meta["rows"], "resumed": True})
        else:
            log(f"extracting {theme}")
            path = out / ov.extract_filename(theme)
            if theme == "division_areas":
                geoparquet.write(
                    areas,
                    path,
                    row_group_size=th.row_group_size,
                    extent=ov.COUNTRY_BOUNDS[iso3],
                    metadata={"gisele:overture_release": release, "gisele:iso3": iso3},
                )
                st: dict[str, Any] = {"theme": theme, "rows_kept": areas.num_rows}
            else:
                result = ov.build_theme_extract(
                    theme, iso3, polygon, path, release, workers, bounds, log
                )
                log(f"  {theme}: kept {result.rows_kept} of {result.rows_read} rows")
                log(f"  {theme}: {result.seconds}s")
                st = asdict(result)
            upload(store, key, path, "application/vnd.apache.parquet")
            meta = _fingerprint(path)
            store.put_bytes(key + ".meta.json", json.dumps(meta).encode(), "application/json")
            stats.append(st)
            path.unlink(missing_ok=True)
            gc.collect()
        entries.append(_entry(store, theme, iso3, release, key, meta, polygon))

    return {
        "iso3": iso3,
        "release": release,
        "seconds": round(time.perf_counter() - started, 1),
        "stats": stats,
        "entries": [e.model_dump(mode="json") for e in entries],
        "country_area_deg2": float(shapely.area(polygon)),
    }


def _fingerprint(path: Path) -> dict[str, Any]:
    return {
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "rows": pq.ParquetFile(path).metadata.num_rows,
    }


def _existing(store: ObjectStore, key: str, tmp: Path) -> dict[str, Any] | None:
    """The sidecar of a finished theme, rebuilt from the file if a run died before writing it."""
    if store.exists(key + ".meta.json"):
        meta: dict[str, Any] = json.loads(store.get_bytes(key + ".meta.json"))
        return meta
    if not store.exists(key):
        return None
    local = tmp / Path(key).name
    local.write_bytes(store.get_bytes(key))
    meta = _fingerprint(local)
    store.put_bytes(key + ".meta.json", json.dumps(meta).encode(), "application/json")
    local.unlink(missing_ok=True)
    return meta


def _entry(
    store: ObjectStore,
    theme: str,
    iso3: str,
    release: str,
    key: str,
    meta: dict[str, Any],
    polygon: BaseGeometry,
) -> CatalogueEntry:
    th = ov.THEMES[theme]
    src = source(th.dataset_id)
    return CatalogueEntry(
        dataset_id=th.dataset_id,
        version=release,
        iso3=iso3,
        released=release[:10],
        retrieved=now_iso(),
        mode=Mode.MIRROR,
        uri=store.uri(key),
        format="geoparquet",
        crs="EPSG:4326",
        bbox=_bounds4(polygon),
        licence=src.licence,
        attribution=src.attribution,
        checksum=f"sha256:{meta['sha256']}",
        size_bytes=int(meta["size_bytes"]),
        notes=(
            "centroid inside the country land polygon"
            if th.keep_by_centroid
            else f"intersecting the country land polygon buffered by {ov.BORDER_PAD_DEG} deg"
        ),
        extra={"theme": theme, "overture_release": release, "rows": int(meta["rows"])},
    )


def _bounds4(geom: BaseGeometry) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = geom.bounds
    return (float(x0), float(y0), float(x1), float(y1))
