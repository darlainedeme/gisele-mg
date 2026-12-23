"""Where businesses could go: each activity's score per 100 m cell inside the outline, for the
Productive use page to draw as a heat map.

Read on request and kept, never a step of the run: it reads the productive use preview's
own answer for the run (the features it scored the site with, each activity's group) and the
preview's site geometry from the same once-a-site cache, so a run's stored outputs, its keys
and the code-versions lock are untouched. The road segments by class, which the site's
geometry keeps only merged, are read again here with the site's own reach, once a site.
The rule is `gisele.core.block4.v2.surface`'s, every part of it a D placeholder; the answer
carries the tag and the method sentence.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from threading import Lock
from typing import Any

import numpy as np

from gisele.core.block4.v2 import surface
from gisele.core.block4.v2.scoring import Feature
from gisele.core.geometry import project, project_xy
from gisele.core.pins import Pin
from gisele.core.types import AOI
from gisele.data import adapters
from gisele.data.adapters import DataContext

BEST = 5  # the best cells listed per activity
METHOD = (
    "Each cell scores the activity on productive use's own criteria, read at the cell where "
    "they vary inside a site (the class of the roads within 100 m of the cell, the distances "
    "to fishable and perennial water), times its placement rule read at the cell (a road, "
    "the market centre, water, or households weighted by building footprint), from the "
    "worst cell of the site to the best. Where none of an activity's criteria varies inside "
    "the site, the criteria give the site's score at every cell, so the map follows the "
    "placement rule alone, up to the site's score at the best cell. A default rule (D), not "
    "measured, until a site is checked by hand."
)

_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
_ROADS: OrderedDict[str, surface.Roads] = OrderedDict()
_LOCK = Lock()


def _key(v2_key: str, activities: tuple[str, ...]) -> str:
    raw = json.dumps({"v2": v2_key, "acts": list(activities)})
    return hashlib.sha256(raw.encode()).hexdigest()


def roads_of(ctx: DataContext, aoi: AOI, polygon_m: Any) -> surface.Roads:
    """The road segments the site's road features read, with their class and surface: the
    same Overture segments productive use v2 reads (half a kilometre around the outline),
    kept within 100 m of the outline. Kept once a site and segments version."""
    from gisele.api import productive_v2

    entry = ctx.entry(adapters.SEGMENTS.id, aoi.iso3)
    key = json.dumps({"aoi": aoi.hash, "segments": getattr(entry, "version", None)})
    with _LOCK:
        hit = _ROADS.get(key)
        if hit is not None:
            _ROADS.move_to_end(key)
            return hit
    segs = adapters.SEGMENTS.fetch(ctx, aoi, productive_v2._deg(0.5, float(aoi.shape().centroid.y)))
    p = segs.payload
    if len(p):
        cls = p.column("class").astype(str)
        srf = (
            p.column("surface").astype(str)
            if "surface" in p.columns
            else np.full(len(cls), "None", dtype=object)
        )
        out = surface.road_segments(project(p.geometry, "EPSG:4326", aoi.crs), cls, srf, polygon_m)
    else:
        out = surface.road_segments(np.zeros(0, dtype=object), [], [], polygon_m)
    with _LOCK:
        _ROADS[key] = out
        while len(_ROADS) > 8:
            _ROADS.popitem(last=False)
    return out


def compute(
    ctx: DataContext,
    aoi: AOI,
    twin_bytes: bytes,
    b4_bytes: bytes,
    pins: tuple[Pin, ...],
    v2: dict[str, Any],
    activities: tuple[str, ...] = (),
    overrides: dict[str, float] | None = None,
) -> dict[str, Any]:
    """The surfaces of `activities` (every activity the preview scored when empty) for the
    preview `v2` the page shows: its features, groups and the user's criteria edits."""
    from gisele.api import productive_v2

    key = _key(str(v2.get("cache_key")), activities)
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit
    cat, crit, _, versions = productive_v2._tables_and_versions(ctx, aoi)
    _, site, _, _ = productive_v2.site_features_once(
        ctx, aoi, twin_bytes, json.loads(b4_bytes), pins, cat, versions
    )
    feats = {k: Feature.model_validate(f) for k, f in (v2.get("features") or {}).items()}
    groups = {str(c["activity_id"]): str(c["group"]) for c in v2.get("candidates") or []}
    acts = [a for a in (activities or tuple(groups)) if a in groups]
    roads = roads_of(ctx, aoi, site.polygon)
    g, surfaces = surface.surfaces(
        site, feats, crit, groups, acts, "central", overrides or {}, roads=roads
    )
    lon, lat = project_xy(g.xy[:, 0], g.xy[:, 1], aoi.crs, "EPSG:4326")
    cells = [[round(float(x), 6), round(float(y), 6)] for x, y in zip(lon, lat, strict=True)]
    out: dict[str, Any] = {
        "cell_m": g.cell_m,
        "cells": cells,
        "tag": surface.TAG.value,
        "method": METHOD,
        "unknown": sorted(set(activities) - set(groups)),
        "activities": {},
    }
    for s in surfaces:
        score = np.round(s.score, 4)
        order = np.lexsort((np.arange(len(score)), -score))
        best = [int(i) for i in order[:BEST] if score[i] > 0]
        out["activities"][s.activity_id] = {
            "score": score.tolist(),
            "max": float(score.max()) if len(score) else 0.0,
            "site_score": round(s.site_score, 4),
            "rule": s.rule,
            "reads": s.reads,
            "varies": s.varies,
            "best": [{"cell": i, "lon": cells[i][0], "lat": cells[i][1]} for i in best],
            "notes": s.notes,
        }
    with _LOCK:
        _CACHE[key] = out
        while len(_CACHE) > 16:
            _CACHE.popitem(last=False)
    return out
