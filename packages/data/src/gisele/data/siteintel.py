"""The optional readings about a site's surroundings, each from its own source.

- `opencellid`: OpenCelliD's cell positions for the country's mobile country code. The token is
used
  only by the mirror job; the readers read the mirror and need no key.
- `map-health-motorised` and `map-health-walking`: the Malaria Atlas Project's travel time to the
  nearest health care facility, motorised and walking only (Weiss et al. 2020, Nature Medicine 26),
  minutes at 30 arc-seconds, cut to the country's box.
- `wpdx-basic`: the Water Point Data Exchange's water points in the country.
- `iati-dportal`: IATI activities with a point location in the country's box, read keyless through
  d-portal, one row per activity and point, with its main sector.

Like the risks layers, they keep their own namespace (`catalogue-siteintel-v1/`), never the shared
catalogue, and no step of a run reads them, so a run's key and outputs cannot depend on them.
"""

from __future__ import annotations

import io
import json
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core.geometry import WGS84, project, project_xy, utm_epsg
from gisele.core.params import param
from gisele.core.types import Artefact, Mode, Status, Tag
from gisele.data.adapters import MEMO, DataContext, provenance
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.storage import NotFound, ObjectStore, StoreError

NAMESPACE = "catalogue-siteintel-v1"
DATASETS = (
    "opencellid",
    "map-health-motorised",
    "map-health-walking",
    "wpdx-basic",
    "iati-dportal",
)
HEALTH = {"motorised": "map-health-motorised", "walking": "map-health-walking"}

PARAMS = {
    "towers_radii_km": param(
        (5.0, 10.0),
        "km",
        "the rings the towers line counts cells in, from the polygon's edge; a reading of where "
        "the crowd has measured a signal, not a coverage model (placeholder)",
    ),
    "water_radii_km": param(
        (1.0, 5.0),
        "km",
        "the rings the water points line counts in, from the polygon's edge: 1 km, about a "
        "15 minute walk with a full container, and 5 km for the area a scheme could serve "
        "",
    ),
    "projects_radii_km": param(
        (10.0, 25.0),
        "km",
        "the rings the projects line counts in, from the polygon's edge: 25 km after the "
        "board's 'within 25 km', 10 km for the nearer "
        "ring",
    ),
    "projects_shared_point_max": param(
        20,
        "activities",
        "a point more activities than this share is a placeholder (an office in Maputo, the "
        "country's centroid), not where the work is, and is left out: 2,614 of Mozambique's 6,029 "
        "activity points sat on 30 such points when it was set (placeholder)",
    ),
    "projects_precisions": param(
        (1, 2),
        None,
        "the IATI location exactness codes kept, 1 exact and 2 approximate; rows with none "
        "are left out",
    ),
    "projects_listed": param(
        5, "activities", "how many of the nearest activities the line names (placeholder)"
    ),
}

# IATI's ActivityStatus codelist
IATI_STATUS = {
    1: "pipeline",
    2: "implementation",
    3: "finalisation",
    4: "closed",
    5: "cancelled",
    6: "suspended",
}


def _index_key() -> str:
    return f"{NAMESPACE}/index.parquet"


def _entry_key(e: CatalogueEntry) -> str:
    return f"{NAMESPACE}/{e.dataset_id}/{e.version}" + (f"-{e.iso3}" if e.iso3 else "") + ".json"


def load_catalogue(store: ObjectStore | None) -> Catalogue:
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


def siteintel_catalogue(store: ObjectStore | None) -> Catalogue:
    where = store.uri("") if store is not None else "none"
    cat: Catalogue = MEMO.get(
        ("siteintel-catalogue", NAMESPACE, where), lambda: load_catalogue(store)
    )
    return cat


def publish(store: ObjectStore, entries: list[CatalogueEntry]) -> Catalogue:
    """Add `entries` to the namespace and check every entry, old and new, is there."""
    before = load_catalogue(store)
    old = {(e.dataset_id, e.version, e.iso3) for e in before.entries}
    for e in entries:
        if e.dataset_id not in DATASETS:
            raise ValueError(f"{e.dataset_id} is not a site intelligence dataset")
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
        raise RuntimeError(f"siteintel index check failed: missing {sorted(map(str, want - have))}")
    with MEMO._lock:
        MEMO._data.pop(("siteintel-catalogue", NAMESPACE, store.uri("")), None)
    return after


def _entry(ctx: DataContext, dataset_id: str, iso3: str) -> CatalogueEntry | None:
    return siteintel_catalogue(ctx.public).current(dataset_id, iso3)


def _key(ctx: DataContext, uri: str) -> str:
    if ctx.public is None:
        return uri
    base = ctx.public.uri("")
    return uri[len(base) :].lstrip("/") if uri.startswith(base) else uri.split("/", 3)[-1]


def _unavailable(dataset_id: str, iso3: str) -> Artefact[Any]:
    return Artefact(
        payload=None,
        provenance=(),
        status=Status.UNAVAILABLE,
        note=f"no {dataset_id} mirror for {iso3} yet",
    )


def _table(ctx: DataContext, entry: CatalogueEntry) -> pa.Table:
    def load() -> pa.Table:
        assert ctx.public is not None
        return pq.read_table(io.BytesIO(ctx.public.get_bytes(_key(ctx, entry.uri))))

    table: pa.Table = MEMO.get(
        ("siteintel-table", entry.dataset_id, entry.iso3 or "", entry.version), load
    )
    return table


def distances_km(geom: BaseGeometry, lons: np.ndarray, lats: np.ndarray) -> np.ndarray:
    """Distance in km from the polygon's edge (0 inside) to each point, in the polygon's UTM
    zone: within 0.1% to 100 km of the polygon in its own zone, about 1% one zone off."""
    if not len(lons):
        return np.zeros(0)
    c = geom.centroid
    crs = f"EPSG:{utm_epsg(float(c.x), float(c.y))}"
    g = project(geom, WGS84, crs)
    x, y = project_xy(np.asarray(lons, float), np.asarray(lats, float), WGS84, crs)
    out: np.ndarray = shapely.distance(g, shapely.points(x, y)) / 1000.0
    return out


def towers(ctx: DataContext, iso3: str, geom: BaseGeometry) -> Artefact[dict[str, Any] | None]:
    """OpenCelliD's cells around the polygon: the nearest's distance and radio, and the count
    within each ring of `towers_radii_km`, in all and by radio (GSM, UMTS, LTE, NR, CDMA).

    A cell is OpenCelliD's estimate of where a cell's measurements centre, not a mast, and
    several cells share a mast; an empty ring says no one has contributed measurements there,
    which is weaker than no signal (the dataset card)."""
    entry = _entry(ctx, "opencellid", iso3)
    if entry is None or ctx.public is None:
        return _unavailable("opencellid", iso3)
    t = _table(ctx, entry)
    radios = np.asarray(t.column("radio").to_pylist(), dtype=object)
    d = distances_km(
        geom, t.column("lon").to_numpy(zero_copy_only=False), t.column("lat").to_numpy()
    )
    radii = [float(r) for r in PARAMS["towers_radii_km"].value]
    kinds = sorted({str(r) for r in radios})
    within: dict[str, int] = {}
    by_radio: dict[str, dict[str, int]] = {}
    for r in radii:
        key = f"{r:g}"
        near = d <= r
        within[key] = int(near.sum())
        by_radio[key] = {k: int((near & (radios == k)).sum()) for k in kinds}
    i = int(np.argmin(d)) if len(d) else -1
    prov = provenance("opencellid", entry.version, Mode.MIRROR, entry.uri, tag=Tag.PROXY)
    art: Artefact[dict[str, Any] | None] = Artefact(
        payload={
            "nearest_km": round(float(d[i]), 2) if i >= 0 else None,
            "nearest_radio": str(radios[i]) if i >= 0 else None,
            "within": within,
            "by_radio": by_radio,
            "cells_in_country": int(t.num_rows),
            "radii_km": radii,
            "version": entry.version,
        },
        provenance=(prov,),
    )
    ctx.ledger.record_artefact(art)
    return art


def _raster(ctx: DataContext, entry: CatalogueEntry) -> bytes:
    def load() -> bytes:
        assert ctx.public is not None
        return ctx.public.get_bytes(_key(ctx, entry.uri))

    body: bytes = MEMO.get(
        ("siteintel-raster", entry.dataset_id, entry.iso3 or "", entry.version), load
    )
    return body


def polygon_minutes(body: bytes, geom: BaseGeometry) -> dict[str, float | int] | None:
    """The surface's minutes over the polygon: the median, least and most of the cells whose
    centre it holds, or the one cell under its centroid when it holds no centre (a polygon
    smaller than a 1 km cell). None where every such cell is no data (the sea)."""
    import rasterio
    from rasterio.features import geometry_mask
    from rasterio.windows import from_bounds

    with rasterio.MemoryFile(body) as mem, mem.open() as ds:
        x0, y0, x1, y1 = geom.bounds
        pad = ds.res[0]
        w = (
            from_bounds(x0 - pad, y0 - pad, x1 + pad, y1 + pad, ds.transform)
            .round_offsets()
            .round_lengths()
        )
        arr = ds.read(1, window=w, boundless=True, fill_value=ds.nodata).astype(np.float64)
        tr = ds.window_transform(w)
        nodata = ds.nodata
        inside = ~geometry_mask([geom], arr.shape, tr, all_touched=False)
        if not inside.any():
            c = geom.centroid
            r, col = ds.index(float(c.x), float(c.y))
            arr = ds.read(1, window=((r, r + 1), (col, col + 1)), boundless=True,
                          fill_value=nodata).astype(np.float64)  # fmt: skip
            inside = np.ones(arr.shape, bool)
    vals = arr[inside]
    vals = vals[np.isfinite(vals) & (vals != nodata) & (vals >= 0)]
    if not vals.size:
        return None
    return {
        "median": round(float(np.median(vals)), 1),
        "min": round(float(vals.min()), 1),
        "max": round(float(vals.max()), 1),
        "cells": int(vals.size),
    }


def health_travel(
    ctx: DataContext, iso3: str, geom: BaseGeometry
) -> Artefact[dict[str, Any] | None]:
    """Travel time to the nearest health care facility from the polygon, motorised and walking
    only, in minutes (each `None` where the surface has no value there). A modelled surface
    over 2019's roads and facilities, so a proxy for the site."""
    found = {mode: _entry(ctx, ds, iso3) for mode, ds in HEALTH.items()}
    if ctx.public is None or all(e is None for e in found.values()):
        return _unavailable("map-health", iso3)
    payload: dict[str, Any] = {}
    provs = []
    for mode, entry in found.items():
        if entry is None:
            payload[mode] = None
            continue
        payload[mode] = polygon_minutes(_raster(ctx, entry), geom)
        provs.append(provenance(entry.dataset_id, entry.version, Mode.MIRROR, entry.uri))
        payload["version"] = entry.version
    art: Artefact[dict[str, Any] | None] = Artefact(payload=payload, provenance=tuple(provs))
    ctx.ledger.record_artefact(art)
    return art


def _rings(d: np.ndarray, radii: list[float]) -> dict[str, np.ndarray]:
    return {f"{r:g}": d <= r for r in radii}


def water_points(
    ctx: DataContext, iso3: str, geom: BaseGeometry
) -> Artefact[dict[str, Any] | None]:
    """WPdx's water points around the polygon: the nearest's distance, and within each ring
    of `water_radii_km` the count, how many were reported working (`status_id` Yes; WPdx's
    cleaned status reads non-functional wherever the raw status was empty, which in
    Mozambique is 3,643 of 3,672 points), and the count by technology."""
    entry = _entry(ctx, "wpdx-basic", iso3)
    if entry is None or ctx.public is None:
        return _unavailable("wpdx-basic", iso3)
    t = _table(ctx, entry)
    d = distances_km(geom, t.column("lon").to_numpy(), t.column("lat").to_numpy())
    working = np.asarray([s == "Yes" for s in t.column("status_id").to_pylist()])
    tech = np.asarray([s or "unknown" for s in t.column("water_tech_category").to_pylist()])
    radii = [float(r) for r in PARAMS["water_radii_km"].value]
    rings: dict[str, Any] = {}
    for key, near in _rings(d, radii).items():
        rings[key] = {
            "points": int(near.sum()),
            "reported_working": int((near & working).sum()),
            "by_tech": {k: int((near & (tech == k)).sum()) for k in sorted(set(tech[near]))},
        }
    years = t.column("report_date").to_pylist()
    i = int(np.argmin(d)) if len(d) else -1
    prov = provenance("wpdx-basic", entry.version, Mode.MIRROR, entry.uri)
    art: Artefact[dict[str, Any] | None] = Artefact(
        payload={
            "nearest_km": round(float(d[i]), 2) if i >= 0 else None,
            "nearest_tech": str(tech[i]) if i >= 0 else None,
            "nearest_reported": years[i] if i >= 0 else None,
            "rings": rings,
            "points_in_country": int(t.num_rows),
            "radii_km": radii,
            "version": entry.version,
        },
        provenance=(prov,),
    )
    ctx.ledger.record_artefact(art)
    return art


def projects(ctx: DataContext, iso3: str, geom: BaseGeometry) -> Artefact[dict[str, Any] | None]:
    """IATI activities with a point near the polygon, after leaving out shared placeholder
    points and imprecise locations (`projects_*` in PARAMS): within each ring of
    `projects_radii_km` the distinct activities, in all and by status, and the nearest few
    by title, reporter, status, dates and link. Context, not a number any block reads."""
    entry = _entry(ctx, "iati-dportal", iso3)
    if entry is None or ctx.public is None:
        return _unavailable("iati-dportal", iso3)
    t = _table(ctx, entry)
    keep_prec = {int(p) for p in PARAMS["projects_precisions"].value}
    shared_max = int(PARAMS["projects_shared_point_max"].value)
    prec = t.column("precision").to_pylist()
    shared = t.column("shared_by").to_pylist()
    ok = np.asarray(
        [p in keep_prec and n <= shared_max for p, n in zip(prec, shared, strict=True)], bool
    )
    sub = t.filter(pa.array(ok))
    d = distances_km(geom, sub.column("lon").to_numpy(), sub.column("lat").to_numpy())
    aids = np.asarray(sub.column("aid").to_pylist(), dtype=object)
    status = sub.column("status_code").to_pylist()
    radii = [float(r) for r in PARAMS["projects_radii_km"].value]
    rings: dict[str, Any] = {}
    for key, near in _rings(d, radii).items():
        first: dict[str, int] = {}
        for a, s in zip(aids[near], np.asarray(status, dtype=object)[near], strict=True):
            first.setdefault(str(a), s)
        by: dict[str, int] = {}
        for s in first.values():
            name = IATI_STATUS.get(int(s), "unknown") if s is not None else "unknown"
            by[name] = by.get(name, 0) + 1
        rings[key] = {"activities": len(first), "by_status": dict(sorted(by.items()))}
    rows = sub.to_pylist()
    nearest: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i in np.argsort(d, kind="stable"):
        r = rows[int(i)]
        if r["aid"] in seen or d[i] > max(radii):
            continue
        seen.add(r["aid"])
        code = r["status_code"]
        nearest.append(
            {
                "aid": r["aid"],
                "title": r["title"],
                "reporting": r["reporting"],
                "status": IATI_STATUS.get(int(code), "unknown") if code is not None else None,
                "start": r["start"],
                "end": r["end"],
                "sector": r["sector_code"],
                "km": round(float(d[i]), 1),
                "link": f"https://d-portal.org/ctrack.html#view=act&aid={r['aid']}",
            }
        )
        if len(nearest) >= int(PARAMS["projects_listed"].value):
            break
    prov = provenance("iati-dportal", entry.version, Mode.MIRROR, entry.uri)
    art: Artefact[dict[str, Any] | None] = Artefact(
        payload={
            "rings": rings,
            "nearest": nearest,
            "kept_rows": int(sub.num_rows),
            "rows_in_box": int(t.num_rows),
            "radii_km": radii,
            "version": entry.version,
        },
        provenance=(prov,),
    )
    ctx.ledger.record_artefact(art)
    return art
