"""The grid extension's MV route, a step of its own: as
soon as block 1 has named the grid's connection points and block 5 the power house,
the roads between them are read and the route found for each distance block 9 uses
(the connection point today, the one mapped by the as-of year, gridfinder's predicted
line, an HV corridor). Block 9 waits for it without depending on it: without a route
it falls back to the straight line times the detour factor, and says so.
"""

from __future__ import annotations

import json
import time
from typing import Any

import numpy as np
import shapely
from pydantic import BaseModel, Field
from shapely.ops import nearest_points

from gisele.core.block9 import route as rt
from gisele.core.block9.model import PARAMS as P9
from gisele.core.geometry import WGS84, project
from gisele.core.params import resolve, values
from gisele.data import adapters

CODE_VERSION = rt.GRID_ROUTE_VERSION
KEYS = ("current", "as_of", "gridfinder", "hv_corridor")
LABELS = {
    "current": "grid connection point today",
    "as_of": "grid connection point as of the back-cast year",
    "gridfinder": "gridfinder predicted MV line (estimate)",
    "hv_corridor": "HV corridor, needs a new substation",
}
# the roads read around the start and the targets' nearest points: a quarter of the
# farthest distance on every side, at least 5 km, the box at most 150 km across
PAD_SHARE, PAD_MIN_M, BOX_MAX_M = 0.25, 5_000.0, 150_000.0


class GridRouteResult(BaseModel):
    site_id: str
    status: str  # computed, no_targets
    message: str | None = None
    start: dict[str, Any] = Field(default_factory=dict)
    routes: dict[str, dict[str, Any]] = Field(default_factory=dict)
    roads: dict[str, Any] = Field(default_factory=dict)
    parameters: dict[str, Any] = Field(default_factory=dict)
    rule: str = ""
    code_version: str = CODE_VERSION


def _ll(g: Any, crs: str) -> Any:
    return project(g, crs, WGS84)


def grid_route(state: Any) -> Any:
    from gisele.api.network_run import root_point
    from gisele.api.runner import BlockOutput, output_json

    t0 = time.perf_counter()
    b1 = output_json(state, "block1")
    lon, lat, source = root_point(state)
    # the one block 9 input the route reads, and its key declares (gisele.core.graph)
    edit = state.params.assumptions.get("block9.grid_offroad_multiplier")
    p = values(
        resolve(P9, {} if edit is None else {"block9.grid_offroad_multiplier": edit}, "block9")
    )
    mult = float(p["grid_offroad_multiplier"])
    params = {"offroad_multiplier": mult, "basis": rt.OFFROAD_BASIS}
    rule = (rt.__doc__ or "").strip().split("\n\n")[0]
    start = {"lon": round(lon, 6), "lat": round(lat, 6), "source": source}
    wanted = {k: list(v) for k, v in (b1.get("grid_targets") or {}).items() if k in KEYS}
    grid = state.data.get("grid")
    base = GridRouteResult(
        site_id=state.card.site_id, status="computed", start=start, parameters=params, rule=rule
    )
    if not grid.available or not len(grid.payload) or not any(wanted.values()):
        return BlockOutput(
            output=base.model_copy(
                update={
                    "status": "no_targets",
                    "message": "block 1 found no grid connection point to route to",
                }
            )
        )
    fs = grid.payload
    ids = fs.column("id").astype(str)
    crs = state.aoi.crs
    start_m = project(shapely.Point(lon, lat), WGS84, crs)
    targets: dict[str, list[tuple[str, Any]]] = {}
    for key in KEYS:
        rows = [int(np.flatnonzero(ids == w)[0]) for w in wanted.get(key, []) if (ids == w).any()]
        targets[key] = [(str(ids[i]), project(fs.geometry[i], WGS84, crs)) for i in rows]
    ends = [nearest_points(start_m, g)[1] for v in targets.values() for _, g in v]
    far = max((float(shapely.distance(start_m, e)) for e in ends), default=0.0)
    pad = max(PAD_MIN_M, PAD_SHARE * far)
    xs = [start_m.x, *(e.x for e in ends)]
    ys = [start_m.y, *(e.y for e in ends)]
    half = BOX_MAX_M / 2.0
    box = shapely.box(
        max(min(xs) - pad, start_m.x - half),
        max(min(ys) - pad, start_m.y - half),
        min(max(xs) + pad, start_m.x + half),
        min(max(ys) + pad, start_m.y + half),
    )
    t_read = time.perf_counter()
    art = adapters.SEGMENTS.read(state.data.ctx, _ll(box, crs).bounds, state.aoi.iso3)
    seg = art.payload
    roads: list[Any] = []
    if len(seg):
        sub = seg.column("subtype").astype(str)
        keep = [g for g in seg.geometry[sub == "road"] if g is not None and not g.is_empty]
        roads = list(project(np.asarray(keep, dtype=object), WGS84, crs)) if keep else []
    read_s = time.perf_counter() - t_read
    t_route = time.perf_counter()
    found = rt.route_to_grid(
        (start_m.x, start_m.y), roads, targets, rt.RouteParams(offroad_multiplier=mult)
    )
    route_s = time.perf_counter() - t_route
    routes: dict[str, dict[str, Any]] = {}
    feats: list[dict[str, Any]] = []
    for key, r in found.items():
        attach = _ll(shapely.Point(*r.attach_xy), crs)
        routes[key] = {
            "label": LABELS[key],
            "status": r.status,
            "target_id": r.target_id,
            "straight_km": round(r.straight_m / 1000.0, 3),
            "route_km": round(r.route_m / 1000.0, 3),
            "road_km": round(r.road_m / 1000.0, 3),
            "offroad_km": round(r.offroad_m / 1000.0, 3),
            "priced_km": round(r.priced_m / 1000.0, 3),
            "road_share": round(r.road_share, 4),
            "attach": {"lon": round(float(attach.x), 6), "lat": round(float(attach.y), 6)},
        }
        line = _ll(shapely.LineString(r.path_xy), crs)
        feats.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(x, 6), round(y, 6)] for x, y in line.coords],
                },
                "properties": {"key": key, **{k: routes[key][k] for k in ("label", "route_km")}},
            }
        )
    prov = art.provenance[0] if art.provenance else None
    out = base.model_copy(
        update={
            "routes": routes,
            "roads": {
                "segments": len(roads),
                "bounds": [round(float(x), 5) for x in _ll(box, crs).bounds],
                "source": None if prov is None else f"{prov.dataset_id}@{prov.version}",
            },
        }
    )
    layer = {"type": "FeatureCollection", "features": feats}
    # wall-clock times beside the output, never in it, so the output is the same bytes
    # on every run and both profiles
    timings = {
        "read_s": round(read_s, 3),
        "route_s": round(route_s, 3),
        "total_s": round(time.perf_counter() - t0, 3),
    }
    files = {"timings.json": json.dumps(timings, sort_keys=True).encode()}
    return BlockOutput(output=out, layers={"routes": layer}, files=files)
