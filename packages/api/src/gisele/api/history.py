"""How this place has changed: a site's time series, computed once per polygon and kept in the site
store, `sites/<site_hash>/history/<key>.json` in the private bucket.

It is not a step of the run. The page asks for it (and the web app asks ahead, once the
run's pages have landed), so the main run is never slower for it. The key is the
sha256 of the code version, the dataset versions, the parameters and HREA's threshold,
so a new mirror or a changed default recomputes it and nothing else does.
"""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from gisele.core import history as h
from gisele.core.block1.served import PARAMS as SERVED_PARAMS
from gisele.core.canonical import canonical_json, digest
from gisele.core.geometry import site_hash
from gisele.core.types import AOI
from gisele.core.version import CODE_VERSION
from gisele.data import history as dh
from gisele.data import layout
from gisele.data.adapters import DataContext
from gisele.data.sources import GHSL_PROJECTED_FROM, SOURCES
from gisele.data.storage import NotFound, ObjectStore, StoreError

DATASETS = dh.DATASETS
# one computation per site at a time: a second request waits for the first's result
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock(key: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.Lock())


def versions(ctx: DataContext, iso3: str) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for d in DATASETS:
        e = ctx.entry(d, iso3)
        out[d] = e.version if e is not None else None
    return out


def cache_key(
    ctx: DataContext, aoi: AOI, overrides: dict[str, Any], hrea_threshold: float
) -> tuple[str, str]:
    shash = site_hash(aoi.shape())
    params = {k: p.value for k, p in h.site_params(overrides).items()}
    key = digest(
        {
            "code": [h.CODE_VERSION, CODE_VERSION],
            "versions": versions(dh.history_context(ctx), aoi.iso3 or ""),
            "params": params,
            "hrea_threshold": hrea_threshold,
            "migration": {k: v["value"] for k, v in h.MIGRATION_SENSITIVITIES.items()},
        }
    )
    return shash, key


def buildings_of(table_bytes: bytes | None) -> tuple[list[str], np.ndarray, np.ndarray]:
    """Block 2's buildings: ids and centroids."""
    import shapely

    if not table_bytes:
        return [], np.empty(0), np.empty(0)
    table = pq.read_table(pa.BufferReader(table_bytes), columns=["id", "geometry"])
    geoms = shapely.from_wkb(table.column("geometry").to_numpy(zero_copy_only=False))
    c = shapely.centroid(geoms)
    return [str(i) for i in table.column("id").to_pylist()], shapely.get_x(c), shapely.get_y(c)


def compute(
    ctx: DataContext,
    aoi: AOI,
    buildings: tuple[list[str], np.ndarray, np.ndarray],
    persons: float | None,
    overrides: dict[str, Any] | None = None,
    hrea_threshold: float | None = None,
    pool: ThreadPoolExecutor | None = None,
) -> dict[str, Any]:
    """Every series for the polygon. Reads run in parallel: one windowed read per
    mirrored series, eight HREA years and the Open Buildings years."""
    t0 = time.perf_counter()
    own = pool is None
    pool = pool or ThreadPoolExecutor(max_workers=24, thread_name_prefix="gisele-history")
    try:
        iso3 = aoi.iso3 or ""
        poly = aoi.shape()
        # the series live in the history namespace; HREA stays on the shared catalogue
        hctx = dh.history_context(ctx)
        p = h.site_params(overrides)
        thr = float(
            hrea_threshold if hrea_threshold is not None else SERVED_PARAMS["hrea_threshold"].value
        )
        bounds = aoi.bounds(0.0)
        ids, lon, lat = buildings
        timings: dict[str, float] = {}

        def timed(name: str, fn: Any) -> Any:
            def run() -> Any:
                t = time.perf_counter()
                try:
                    return fn()
                finally:
                    timings[name] = round(time.perf_counter() - t, 3)

            return pool.submit(run)

        # the Open Buildings and HREA readers fan out on their own pool, so a year never
        # waits for a thread this pool's own tasks hold
        inner = ThreadPoolExecutor(max_workers=16, thread_name_prefix="gisele-history-io")
        futs = {
            "li": timed("li", lambda: dh.LI.fetch(hctx, bounds, iso3)),
            "bm": timed("bm", lambda: dh.BLACK_MARBLE.fetch(hctx, bounds, iso3)),
            "join": timed("join", lambda: dh.ntl_join(hctx, iso3)),
            "built": timed("built", lambda: dh.GHSL_BUILT.fetch(hctx, bounds, iso3)),
            "ghs_pop": timed("ghs_pop", lambda: dh.GHSL_POP.fetch(hctx, bounds, iso3)),
            "wp": timed("wp", lambda: dh.WORLDPOP_SERIES.fetch(hctx, bounds, iso3)),
            "agesex": timed("agesex", lambda: dh.WORLDPOP_AGESEX.fetch(hctx, bounds, iso3)),
            "wpp": timed("wpp", lambda: dh.wpp_national(ctx, iso3)),
            "wdi": timed("wdi", lambda: dh.wdi_growth(ctx, iso3)),
            "smod": timed(
                "smod",
                lambda: dh.smod_at(ctx, float(poly.centroid.x), float(poly.centroid.y), iso3),
            ),
            "ob": timed("ob", lambda: dh.ob_counts(hctx, poly, iso3, inner)),
            "ob_seen": timed(
                "ob_seen",
                lambda: dh.ob_first_seen(
                    hctx, lon, lat, iso3, inner, float(p["ob_presence_threshold"].value)
                ),
            ),
            "hrea": timed(
                "hrea", lambda: dh.hrea_scores(ctx, aoi.bounds(0.001), iso3, lon, lat, inner)
            ),
        }
        got = {k: f.result() for k, f in futs.items()}
        inner.shutdown(wait=False)
        notes = {
            k: v.note
            for k, v in got.items()
            if k != "hrea" and hasattr(v, "available") and (not v.available or v.note)
        }
        ntl = h.night_lights(got["li"].payload, got["bm"].payload, got["join"].payload, poly, p)
        years, scores, _ = got["hrea"]
        lit = h.buildings_lit(lon, lat, ids, years, scores, thr)
        growth = h.settlement_growth(
            got["built"].payload, poly, got["ob"].payload or {}, GHSL_PROJECTED_FROM
        )
        pop = h.population(
            got["wp"].payload,
            poly,
            got["ghs_pop"].payload,
            got["wpp"].payload or {},
            p,
            persons,
            got["wdi"].payload or None,
            got["smod"],
        )
        total_2025 = next((r["people"] for r in pop["worldpop"] if r["year"] == 2025), None)
        pyr = h.pyramid(got["agesex"].payload, poly, total_2025)
        used = sorted({pr.dataset_id + "@" + pr.version for pr in ctx.ledger.rows()})
        return {
            "code_version": h.CODE_VERSION,
            "night_lights": ntl,
            "buildings_lit": lit,
            "growth": growth,
            "footprints": got["ob_seen"].payload or None,
            "population": {**pop, "pyramid": pyr, "pyramid_year": 2025},
            "migration": {
                "parameter": "history.grid_arrival_migration",
                "value": p["grid_arrival_migration"].value,
                "tag": str(p["grid_arrival_migration"].tag),
                "sensitivities": h.MIGRATION_SENSITIVITIES,
                "findings": list(h.MIGRATION_FINDINGS),
                "default_source": h.LEE_2020,
                "evidence": h.EVIDENCE_NOTE,
            },
            "parameters": {
                k: {
                    "value": v.value,
                    "unit": v.unit,
                    "tag": str(v.tag),
                    "basis": v.basis,
                }
                for k, v in p.items()
            },
            "hrea_threshold": thr,
            "unavailable": notes,
            "datasets": used,
            "sources": sources_table(used),
            "timings": {**timings, "total": round(time.perf_counter() - t0, 3)},
        }
    finally:
        if own:
            pool.shutdown(wait=False)


def sources_table(used: list[str]) -> list[dict[str, str]]:
    seen = []
    for d in sorted({u.split("@", 1)[0] for u in used}):
        s = SOURCES.get(d)
        if s is not None:
            seen.append(
                {
                    "dataset": d,
                    "title": s.title,
                    "licence": s.licence,
                    "attribution": s.attribution,
                    "homepage": s.homepage,
                    "versions": ", ".join(
                        u.split("@", 1)[1] for u in used if u.startswith(d + "@")
                    ),
                }
            )
    return seen


def site_history(
    ctx: DataContext,
    store: ObjectStore | None,
    aoi: AOI,
    buildings_bytes: Any,
    persons: float | None,
    overrides: dict[str, Any] | None = None,
    hrea_threshold: float | None = None,
    pool: ThreadPoolExecutor | None = None,
) -> tuple[dict[str, Any], bool]:
    """The site's history from the site store, or computed and stored there. Returns the
    body and whether it came from the store. `buildings_bytes` is block 2's
    buildings.parquet, or a callable that reads it (called only on a miss)."""
    overrides = {k: v for k, v in (overrides or {}).items() if k.startswith("history.")}
    thr = float(
        hrea_threshold if hrea_threshold is not None else SERVED_PARAMS["hrea_threshold"].value
    )
    shash, key = cache_key(ctx, aoi, overrides, thr)
    path = layout.site_file(shash, "history", f"{key}.json")
    with _lock(path):
        if store is not None:
            try:
                return json.loads(store.get_bytes(path)), True
            except (NotFound, StoreError):
                pass
        data = buildings_bytes() if callable(buildings_bytes) else buildings_bytes
        body = compute(ctx.for_run(), aoi, buildings_of(data), persons, overrides, thr, pool)
        body["site_hash"] = shash
        body["key"] = key
        if store is not None:
            store.put_bytes(path, canonical_json(body), "application/json")
        return json.loads(canonical_json(body)), False
