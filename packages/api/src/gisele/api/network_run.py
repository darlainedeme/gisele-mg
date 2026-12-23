"""Block 7 in the run.

Six steps. `block7_route` builds the routed tree as soon as block 5 fixes the
power house: it needs the buildings, the roads, the water, the existing lines and
the points the user placed, never the loads, so it runs while blocks 3 and 4 are
still drawing. `block7_connect` applies the connection cost cap on that tree as
soon as blocks 3 and 4 are there (milliseconds), so block 6 serves only the
customers it keeps. `block7_search` puts the design-year loads on the tree and
designs every feeder count at once: in worker processes on the local profile, in
parallel remote functions where a server has them, so the wait is one design, not
eight. `block7_chosen` works out the design the lens keeps in full (its bill, its
checks, its losses and the map). `block7` then records the choice: the lifetime
cost of every design at the run's discount rate, and each motor's start against
what forms the grid. `block7_plots` runs after the verdict and designs block 5's
other plots only where the choice says they can matter.

The design load of a building is its expected contribution at the peak in the
design year (block 6's, the earliest year within 0.1% of the largest demand):
block 3's expected household peak grown to that year, public buildings as block
3 has them, block 4's productive users at their buildings, and block 4's new
entrepreneurs, who have no address, spread over the households by their chance
of connecting. With `block7.coincident_design_load` on, the default, a
productive user enters at its value in the design hour of block 4's own hourly
year. With it off, every business and machine stands at 70% of its rated power.
Pins and anchors the user placed on the map are routed like buildings; ones
without a point count in the demand and the supply and are listed as not placed.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from pydantic import BaseModel

from gisele.core.block7 import checks, starters
from gisele.core.block7.bom import serial_to_bytes
from gisele.core.block7.design_load import FLOOR_KW
from gisele.core.block7.graph import (
    Route,
    RouteInputs,
    RouteParams,
    route,
    route_from_bytes,
    route_to_bytes,
)
from gisele.core.block7.mv import MvDesign, MvJob
from gisele.core.block7.network import (
    MOVE_BY_USER,
    MOVE_IN_BATCH,
    OUTPUT_VERSION,
    Customers,
    DesignJob,
    DesignPair,
    Lifetime,
    NetworkInputs,
    NetworkResult,
    PlotSearchResult,
    Search,
    SearchResult,
    choice_fields,
    choose,
    connection_cap,
    design_job,
    design_result,
    designs_from_bytes,
    designs_to_bytes,
    lifetime_of,
    plot_search_gate,
    rank_plots,
    search_designs,
    search_plots,
    with_plot_search_gate,
)
from gisele.core.block7.network import (
    PARAMS as N_PARAMS,
)
from gisele.core.block7.split import river_split
from gisele.core.geometry import WGS84, project, utm_epsg
from gisele.core.params import resolve, values
from gisele.core.pins import units
from gisele.core.types import FeatureSet, Tag, Value

PUBLIC = ("school", "health", "admin", "religious")
NOT_PLACED = (
    "no point on the map: counted in the demand and the supply, not in the network (the "
    "network's length and cost exclude it until it is placed)"
)


class RouteSummary(BaseModel):
    """The routing step's output: what it built and what it could not reach."""

    site_id: str
    root: dict[str, Any]
    crs: str
    potential_customers: int
    placed_points: int
    routing: dict[str, Any]
    unreachable: list[dict[str, Any]]
    # How water divides the potential customers (gisele.core.block7.split): their count, the served
    # side's count and direction, the count cut off, and whether it splits
    river_split: dict[str, Any]
    parameters: dict[str, Value]
    code_version: str


def root_point(state: Any) -> tuple[float, float, str]:
    """The power house where block 5's pick puts it: the user's point, the plot the run pins (the
    user's or block 7's), or the plot finder's first."""
    from gisele.api.runner import output_json

    root = output_json(state, "block5_pick").get("root") or {}
    return float(root["lon"]), float(root["lat"]), str(root.get("source") or "block 5")


def _load_km(plot: dict[str, Any]) -> float:
    return float((plot.get("components") or {}).get("load_km", float("inf")))


def other_plots(
    state: Any, b5: dict[str, Any], lon: float, lat: float
) -> tuple[list[dict[str, Any]], str]:
    """Block 5's plots other than the power house's that pass their land checks, where block 7
    weighs moving the power house when its feeders run past the reach; or why there are none: the
    user placed the power house, or block 7 already moved it."""
    if state.params.root_point is not None or state.params.plot_rank is not None:
        if getattr(state.params, "power_house_move", None):
            return [], "block 7 moved the power house to this plot"
        return [], "the user placed the power house"
    plots = [
        q
        for q in b5.get("candidates") or []
        if abs(float(q["lon"]) - lon) + abs(float(q["lat"]) - lat) > 1e-9
    ]
    ok = [q for q in plots if not (q.get("land_status") or {}).get("overlaps")]
    if not ok:
        return [], "no other plot of block 5 passes its land checks"
    # never back to a plot a move already tried
    tried = {int(x) for x in getattr(state.params, "power_house_tried", ()) or ()}
    ok = [q for q in ok if int(q["rank"]) not in tried]
    if not ok:
        return [], "block 7 does not move the power house back to a plot it already tried"
    from gisele.core.features import for_block

    barriers = [
        shapely.geometry.shape(f.geometry)
        for f in for_block(getattr(state.params, "features", ()), "block7")
        if f.kind == "land_class"
    ]
    if barriers:
        crs = f"EPSG:{utm_epsg(lon, lat)}"
        barrier = shapely.union_all([project(g, WGS84, crs) for g in barriers])
        shapely.prepare(barrier)
        ok = [
            q
            for q in ok
            if not barrier.intersects(
                project(shapely.Point(float(q["lon"]), float(q["lat"])), WGS84, crs)
            )
        ]
        if not ok:
            return [], "all other plots put the power house inside no_go_grid"
    return [
        {
            "rank": int(q["rank"]),
            "lon": float(q["lon"]),
            "lat": float(q["lat"]),
            "to_load_centre_m": round(_load_km(q) * 1000.0, 1),
            "score": q.get("score"),
        }
        for q in sorted(ok, key=lambda q: int(q["rank"]))
    ], ""


def potential_customers(t: FeatureSet, all_public: bool = False) -> np.ndarray:
    """Every building that could connect, whatever the offer (routing never waits for
    the price): unserved residential with households, public facilities, and the
    commercial and industrial buildings block 4 reads."""
    if not len(t):
        return np.zeros(0, dtype=bool)
    klass = t.column("class").astype(str)
    sub = t.column("subtype").astype(str)
    served = t.column("served").astype(bool)
    hh = t.column("households").astype(np.int64)
    res = (klass == "residential") & (hh > 0)
    pub = (klass == "public") & np.isin(sub, PUBLIC)
    if all_public:
        pub = klass == "public"
    prod = np.isin(klass, ["commercial", "industrial"]) | ((klass == "public") & (sub == "market"))
    out: np.ndarray = (res | pub | prod) & ~served
    return out


def placed(state: Any) -> tuple[list[tuple[str, float, float]], set[str], list[dict[str, Any]]]:
    """The user's anchors and pins: points to route, buildings they sit on, and the
    ones with neither (not placed)."""
    points: list[tuple[str, float, float]] = []
    on_buildings: set[str] = set()
    not_placed: list[dict[str, Any]] = []
    items: list[tuple[str, Any]] = [(f"anchor:{k}", a) for k, a in enumerate(state.params.anchors)]
    items += units(state.params.pins)
    for uid, it in items:
        kind = getattr(it, "kind", None) or getattr(it, "type_id", "anchor")
        if it.building_id is not None:
            on_buildings.add(str(it.building_id))
        elif it.lon is not None and it.lat is not None:
            points.append((uid, float(it.lon), float(it.lat)))
        else:
            not_placed.append({"id": uid, "kind": str(kind), "reason": NOT_PLACED})
    from gisele.api import public_facilities

    points.extend((p.id, p.lon, p.lat) for p in public_facilities.points(state))
    return points, on_buildings, not_placed


def _router(state: Any) -> tuple[Callable[[float, float], Route], dict[str, Any]]:
    """The run's routing inputs, gathered once: a function that routes the tree from any
    point of the site (lon, lat), and what the routing record needs. The power house's
    tree is routed from it, and block 5's other plots when they are weighed."""
    from gisele.api import public_facilities
    from gisele.api.runner import twin_table

    params_in = resolve(N_PARAMS, state.params.for_block("block7"), "block7")
    p = values(params_in)
    lon, lat, source = root_point(state)
    crs = f"EPSG:{utm_epsg(lon, lat)}"
    t = twin_table(state)
    points, on_buildings, _ = placed(state)
    if len(t):
        tid = t.column("id").astype(str)
        keep = potential_customers(t, public_facilities.enabled(state)) | np.isin(
            tid, sorted(on_buildings)
        )
        ids = [*tid[keep].tolist(), *(u for u, _, _ in points)]
        blon = np.r_[t.column("lon").astype(float)[keep], [x for _, x, _ in points]]
        blat = np.r_[t.column("lat").astype(float)[keep], [y for _, _, y in points]]
    else:
        ids = [u for u, _, _ in points]
        blon = np.array([x for _, x, _ in points], dtype=float)
        blat = np.array([y for _, _, y in points], dtype=float)
    if ids:
        pts = project(shapely.points(blon, blat), WGS84, crs)
        bxy = np.column_stack([shapely.get_x(pts), shapely.get_y(pts)])
    else:
        bxy = np.zeros((0, 2))
    area = state.aoi.shape().buffer(0.004)  # the site and about 400 m around it

    def near(fs: FeatureSet, lines: bool = False) -> list[Any]:
        """The features within the routing area, clipped to it (the line parts only
        for roads: a clip can leave points where a road touches the boundary)."""
        if not len(fs):
            return []
        g = fs.geometry
        hit = shapely.intersects(g, area)
        out: list[Any] = []
        for x in shapely.intersection(g[hit], area):
            if x is None or x.is_empty:
                continue
            parts = getattr(x, "geoms", [x])
            if lines:
                parts = [q for q in parts if q.geom_type == "LineString"]
            out.extend(project(q, WGS84, crs) for q in parts)
        return out

    infra = state.data.get("infrastructure").payload
    lv: list[Any] = []
    if len(infra):
        sub = infra.column("subtype").astype(str)
        cls = infra.column("class").astype(str)
        volt = infra.column("tag_voltage") if "tag_voltage" in infra.columns else None
        for i in np.flatnonzero((sub == "power") & np.isin(cls, ["minor_line", "cable"])):
            v = str(volt[i]) if volt is not None and volt[i] is not None else ""
            low = not v or all(x.isdigit() and int(x) <= 1000 for x in v.split(";") if x)
            g = infra.geometry[i]
            if low and g is not None and g.intersects(area) and g.geom_type.endswith("LineString"):
                clip = g.intersection(area)
                lv.extend(
                    project(q, WGS84, crs)
                    for q in getattr(clip, "geoms", [clip])
                    if q.geom_type == "LineString"
                )
    roads = near(state.data.get("roads").payload, lines=True)
    water = near(state.data.get("water").payload)
    from gisele.core.features import for_block

    exclusions = []
    moved: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for f in for_block(state.params.features, "block7"):
        g = project(shapely.geometry.shape(f.geometry), WGS84, crs)
        if f.kind == "road":
            roads.append(g)
        elif f.kind == "pole_moved":
            # The new place and the old, metres
            old = project(shapely.Point(*f.properties["from"]), WGS84, crs)
            moved.append(((float(g.x), float(g.y)), (float(old.x), float(old.y))))
        else:
            exclusions.append(g)
    params = RouteParams(
        node_spacing_m=float(p["node_spacing_m"]),
        max_drop_m=float(p["max_drop_m"]),
        drop_target_m=float(p["drop_target_m"]),
        min_drop_m=float(p["min_drop_m"]),
        road_weight=float(p["road_weight"]),
        offroad_weight=float(p["offroad_weight"]),
        pole_to_pole_weight=float(p["pole_to_pole_weight"]),
        max_offroad_m=float(p["max_offroad_m"]),
    )

    def route_at(x_lon: float, y_lat: float) -> Route:
        at = project(shapely.Point(x_lon, y_lat), WGS84, crs)
        return route(
            RouteInputs(
                root_xy=(float(at.x), float(at.y)),
                building_ids=np.asarray(ids, dtype=object),
                building_xy=bxy,
                roads=roads,
                water=water,
                existing_lines=lv,
                params=params,
                exclusions=exclusions,
                moved_poles=moved,
                move_radius_m=float(p["pole_span_m"]),
            )
        )

    info = {
        "params_in": params_in,
        "p": p,
        "root": (lon, lat, source),
        "crs": crs,
        "ids": ids,
        "points": points,
        "bxy": bxy,
        "roads": roads,
        "water": water,
        "exclusions": exclusions,
        "lv": lv,
    }
    return route_at, info


def block7_route(state: Any) -> Any:
    from gisele.api.runner import BlockOutput

    route_at, ctx = _router(state)
    params_in, p, crs = ctx["params_in"], ctx["p"], ctx["crs"]
    lon, lat, source = ctx["root"]
    ids, points, bxy = ctx["ids"], ctx["points"], ctx["bxy"]
    r = route_at(lon, lat)
    stats = {k: v for k, v in r.stats.items() if not k.endswith("_s")}
    timings = {k: v for k, v in r.stats.items() if k.endswith("_s")}
    if bool(p["compare_every_building"]) and len(ids):
        # the same inputs with every building its own terminal
        t_every = time.perf_counter()
        root = project(shapely.Point(lon, lat), WGS84, crs)
        every = route(
            RouteInputs(
                root_xy=(float(root.x), float(root.y)),
                building_ids=np.asarray(ids, dtype=object),
                building_xy=bxy,
                roads=ctx["roads"],
                water=ctx["water"],
                existing_lines=ctx["lv"],
                exclusions=ctx["exclusions"],
                params=RouteParams(
                    node_spacing_m=float(p["node_spacing_m"]),
                    max_drop_m=0.01,
                    drop_target_m=0.0,
                    min_drop_m=0.0,
                    road_weight=float(p["road_weight"]),
                    offroad_weight=float(p["offroad_weight"]),
                    pole_to_pole_weight=float(p["pole_to_pole_weight"]),
                    max_offroad_m=float(p["max_offroad_m"]),
                ),
            )
        )
        tree = float(r.stats["tree_length_m"])
        tree_every = float(every.stats["tree_length_m"])
        stats["tree_to_every_building_m"] = round(tree_every, 3)
        stats["backbone_share_of_that_tree"] = round(tree / tree_every, 4) if tree_every else None
        timings["compare_every_building_s"] = round(time.perf_counter() - t_every, 3)
    n_twin = len(ids) - len(points)  # the twin's buildings first, the placed points after
    summary = RouteSummary(
        site_id=state.card.site_id,
        root={"lon": round(lon, 7), "lat": round(lat, 7), "source": source},
        crs=crs,
        potential_customers=n_twin,
        placed_points=len(points),
        routing=stats,
        unreachable=r.unreachable,
        river_split=river_split(ids[:n_twin], bxy[:n_twin], r.unreachable),
        parameters={k: v.as_value() for k, v in params_in.items()},
        code_version=OUTPUT_VERSION,
    )
    files = {
        "route.npz": route_to_bytes(r),
        "timings.json": json.dumps(timings, sort_keys=True).encode(),
    }
    return BlockOutput(output=summary, files=files)


def design_year_load(state: Any) -> tuple[int, np.ndarray]:
    """Block 4's hourly year of largest demand (the earliest within 0.1%), as block 6."""
    table = pq.read_table(pa.BufferReader(state.results["block4"].files["load_8760.parquet"]))
    years = table["year"].to_numpy()
    total = table["residential_public_kw"].to_numpy().astype(np.float64) + table[
        "productive_kw"
    ].to_numpy().astype(np.float64)
    annual = {int(y): float(total[years == y].sum()) for y in sorted(set(years.tolist()))}
    top = max(annual.values()) if annual else 0.0
    dy = min((y for y in annual if annual[y] >= top * (1 - 1e-3)), default=1)
    return dy, total[years == dy]


def losses_year(state: Any) -> int | None:
    """The year the plant is sized for where it is set before the load is read (block 6's rule,
    `ageing.plant_year`: year 20 with ageing on): the year block 7 reports its losses on, as block 6
    does; None where block 6 takes the year of largest demand, block 7's own design year."""
    from gisele.core.block6 import ageing
    from gisele.core.block6.supply import PARAMS as P6

    table = pq.read_table(
        pa.BufferReader(state.results["block4"].files["load_8760.parquet"]), columns=["year"]
    )
    years = sorted({int(y) for y in table["year"].to_numpy().tolist()})
    named = resolve(P6, state.params.for_block("block6"), "block6")["design_year"].value
    return ageing.plant_year(years, state.params.for_block("ws05"), named)


def small_type_kw(state: Any) -> float:
    """Mean rated kW of block 4's new-entrepreneur types, on the run's shares."""
    from gisele.core.block4 import productive as prod
    from gisele.data import adapters

    text, _ = adapters.PRODUCTIVE_TYPES.text(state.data.ctx)
    types = prod.load_types(text)
    p4 = resolve(prod.PARAMS, state.params.for_block("block4"), "block4")
    machinery = {str(t) for t in p4["machinery_types"].value}
    shares = {
        t: float(w)
        for t, w in dict(p4["small_type_shares"].value).items()
        if t in types and t not in machinery
    }
    total = sum(shares.values())
    return sum(w * types[t].rated_kw for t, w in shares.items()) / total if total else 0.0


def _facility(f: dict[str, Any], i: int) -> dict[str, Any]:
    """A pinned public facility as one connection, for the input guard (block7.guard)."""
    what = str(f.get("name") or f.get("kind") or "public facility")
    return {"id": str(f["id"]), "building": i, "kind": "public", "type": what,
            "kw": float(f["peak_kw"])}  # fmt: skip


def customers(
    state: Any, route_ids: np.ndarray, horizon: bool = False
) -> tuple[Customers, dict[str, Any]]:
    """Design-year loads at the routed customers when they connect, in the route's order, and the
    P50 and P90 connected sets: every building with a productive user of block 4 or a public
    facility, then the residential buildings likeliest to connect (block 3's probability, then the
    id) until their households reach block 3's P50 (P90) connected households in the design year.
    Households outside the set are routed, not sized for. The design-horizon set too: the same rule
    on the P90 connected households of the run's own growth bundle (the high bundle under the
    sensitivity) in its final design year, each household's peak grown at its rate, the load every
    LV run must carry. Only the design asks for it (`horizon`): the cost cap and the affordability
    loop's passes never read it, so they do not build it."""
    from gisele.api.runner import bundle_of, grown_households, output_json, twin_table

    p7 = values(resolve(N_PARAMS, state.params.for_block("block7"), "block7"))
    lf = float(p7["productive_load_factor"])
    t = twin_table(state)
    tid = t.column("id").astype(str) if len(t) else np.empty(0, dtype=str)
    row_of = {str(i): k for k, i in enumerate(tid)}
    tlon = t.column("lon").astype(float) if len(t) else np.empty(0)
    tlat = t.column("lat").astype(float) if len(t) else np.empty(0)
    klass = t.column("class").astype(str) if len(t) else np.empty(0, dtype=str)

    b3 = output_json(state, "block3")
    bundle = bundle_of(b3, state.params)
    rows = {r["id"]: r for r in bundle["buildings"]}
    pinned_public = {f["id"]: f for f in bundle.get("pinned_facilities") or []}
    public_on: dict[str, list[dict[str, Any]]] = {}
    for f in pinned_public.values():
        if f.get("building_id"):
            public_on.setdefault(str(f["building_id"]), []).append(f)
    growth = float(bundle["parameters"]["growth"]["value"])
    growth_years = int(b3["parameters"]["growth_years"]["value"])
    dy, _ = design_year_load(state)
    grow = (1 + growth) ** min(dy - 1, growth_years)
    year_row = bundle["by_year"][min(dy, len(bundle["by_year"])) - 1]
    # The households of the design year over today's, in the houses there are; 1 without growth
    index = grown_households(b3)
    h_dy = index[min(dy, len(index)) - 1] if index else 1.0
    target = {q: float(year_row["connected"][q]) for q in ("p50", "p90")}

    b4 = output_json(state, "block4")
    by_building: dict[str, list[dict[str, Any]]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    from gisele.api.productive_population import active_loads, first_years

    active = active_loads(state, b4.get("loads") or [], dy)
    runs_from = first_years(state) if p7["motor_start_fixes"] else {}
    hours = _design_hours(state, b4, active, dy) if p7["coincident_design_load"] else None
    hour_prod = np.zeros(len(route_ids))
    grown_loads: list[tuple[int, float, bool]] = []  # Businesses a load stands for
    for active_load in active:
        if active_load.get("building_id"):
            by_building.setdefault(str(active_load["building_id"]), []).append(active_load)
        by_id[str(active_load["id"])] = active_load

    n = len(route_ids)
    peak = np.zeros(n)
    res_kw = np.zeros(n)  # the residential part of `peak`, for the horizon
    hh = np.zeros(n)
    prob = np.ones(n)
    residential = np.zeros(n, dtype=bool)
    always = np.zeros(n, dtype=bool)
    exempt = np.zeros(n, dtype=bool)  # pinned facilities and anchors: always connected
    n_prod_b = np.zeros(n)
    prod_kw = np.zeros(n)
    n_pub_b = np.zeros(n)
    pub_kw = np.zeros(n)  # the public facilities' part of `peak`, for their power factor
    motors: list[dict[str, Any]] = []  # the productive users' motors, for their start
    # the meters that are one load each, for the input guard (block7.guard)
    connections: list[dict[str, Any]] = []
    three = np.zeros(n, dtype=bool)
    meters = np.zeros(n, dtype=np.int64)
    meters_3ph = np.zeros(n, dtype=np.int64)
    kind = np.empty(n, dtype=object)
    lonlat = np.zeros((n, 2))
    n_prod = n_pub = 0
    for i, uid in enumerate(str(x) for x in route_ids):
        loads: list[dict[str, Any]] = []
        if uid in row_of:
            k = row_of[uid]
            lonlat[i] = (tlon[k], tlat[k])
            kind[i] = klass[k]
            row = rows.get(uid)
            if row is not None and row["customer_class"] == "residential":
                pc = float(row["connection_probability"])
                residential[i] = True
                prob[i] = pc
                hh[i] = max(int(row["households"]), 1)
                if not index:
                    meters[i] += int(hh[i])
                # block 3's expected peak over its draws, given the households connect
                res_kw[i] = float(row["peak_kw"]) / pc * grow * h_dy if pc > 0 else 0.0
                peak[i] += res_kw[i]
            elif row is not None:  # a public facility, connected by default
                always[i] = True
                peak[i] += float(row["peak_kw"])
                connections.append(
                    {"id": uid, "building": i, "kind": "public",
                     "type": str(row["customer_class"]).rpartition("/")[2] or "public facility",
                     "kw": float(row["peak_kw"])}
                )  # fmt: skip
                pub_kw[i] += float(row["peak_kw"])
                meters[i] += 1
                n_pub += 1
                n_pub_b[i] += 1
            for f in public_on.get(uid, []):  # a public facility pinned on the building
                always[i] = True
                exempt[i] = True
                peak[i] += float(f["peak_kw"])
                connections.append(_facility(f, i))
                pub_kw[i] += float(f["peak_kw"])
                meters[i] += 1
                n_pub += 1
                n_pub_b[i] += 1
            loads = by_building.get(uid, [])
        elif uid in pinned_public:
            f = pinned_public[uid]
            lonlat[i] = (float(f["lon"]), float(f["lat"]))
            kind[i] = "public"
            always[i] = True
            exempt[i] = True
            peak[i] += float(f["peak_kw"])
            connections.append(_facility(f, i))
            pub_kw[i] += float(f["peak_kw"])
            meters[i] += 1
            n_pub += 1
            n_pub_b[i] += 1
        else:
            ld = by_id.get(uid)
            if ld is not None:
                loads = [ld]
                lonlat[i] = (float(ld["lon"]), float(ld["lat"]))
            kind[i] = "productive"
        # block 4 counts its users whole: connected, each on its own meter
        for ld in loads:
            always[i] = True
            # the businesses the load stands for, under population growth
            units_ld = float(ld.get("units") or 1.0)
            peak[i] += float(ld["rated_kw"]) * lf * units_ld
            meters[i] += 1
            n_prod += 1
            n_prod_b[i] += 1
            prod_kw[i] += float(ld["rated_kw"]) * lf * units_ld
            if units_ld != 1.0:
                grown_loads.append((i, units_ld, bool(ld.get("three_phase"))))
            if hours is not None:
                hour_prod[i] += max(hours.at_hour.get(str(ld["id"]), 0.0), FLOOR_KW)
            tid_ld, name_ld = str(ld.get("type_id") or ""), str(ld.get("type_name") or "")
            connections.append(
                {"id": str(ld.get("id") or ""), "building": i, "kind": "productive",
                 "type": name_ld or tid_ld, "kw": float(ld["rated_kw"]) * lf,
                 "three_phase": bool(ld.get("three_phase"))}
            )  # fmt: skip
            which = starters.motor_kw if p7["motor_start_fixes"] else checks.motor_kw
            mkw = which(tid_ld, name_ld, float(ld["rated_kw"]))
            if mkw:
                motors.append(
                    {
                        "id": str(ld.get("id") or ""),
                        "building": i,
                        "type_id": tid_ld,
                        "type": name_ld or tid_ld,
                        "motor_kw": mkw,
                        "three_phase": bool(ld.get("three_phase")),
                        "mill": checks.is_mill(tid_ld, name_ld),
                        **({} if units_ld == 1.0 else {"units": units_ld}),
                        **(
                            {"from_year": runs_from.get(str(ld.get("id")), 1)}
                            if p7["motor_start_fixes"]
                            else {}
                        ),
                    }
                )
            if ld.get("status") in ("pinned", "anchor"):
                exempt[i] = True
            if ld.get("three_phase"):
                three[i] = True
                meters_3ph[i] += 1
            if kind[i] == "residential":
                kind[i] = "residential+productive"
    prob[always] = 1.0
    if grown_loads:
        # whole meters for the businesses, along the route's order (every one at one index)
        from gisele.core.block7.growth import meters_of

        for three_ph in (False, True):
            some = [x for x in grown_loads if x[2] is three_ph]
            if some:
                whole = meters_of(np.ones(len(some)), range(len(some)), some[0][1])
                for (i, _u, _t), m_ in zip(some, whole, strict=True):
                    meters[i] += int(m_) - 1
                    meters_3ph[i] += int(m_) - 1 if three_ph else 0

    order = sorted(
        np.flatnonzero(residential & ~always).tolist(),
        key=lambda j: (-prob[j], str(route_ids[j])),
    )
    if index:
        # Whole meters along the order the set is drawn in; households in expectation
        from gisele.core.block7.growth import meters_of

        first = np.flatnonzero(residential & always).tolist()
        meters += meters_of(hh, [*first, *order], h_dy)
        hh = hh * h_dy
    sets: dict[str, np.ndarray] = {}
    counted: dict[str, float] = {}
    for q in ("p50", "p90"):
        members = always.copy()
        cum = float(hh[residential & always].sum())
        goal = float(np.floor(target[q] + 0.5))
        for j in order:
            if cum >= goal:
                break
            members[j] = True
            cum += hh[j]
        sets[q] = members
        counted[q] = cum
    # block 4's new micro-businesses have no address: their load is spread over the
    # connected households at the small types' rated power and the load factor
    by_year = b4.get("by_year") or []
    new_ent = (
        float(by_year[min(dy, len(by_year)) - 1]["new_entrepreneurs"]["p50"]) if by_year else 0.0
    )
    small_kw = small_type_kw(state) * lf
    info = {
        "design_year": dy,
        "growth_factor": round(grow, 6),
        "new_entrepreneurs": round(new_ent, 3),
        "new_entrepreneur_kw": round(small_kw, 4),
    }
    set_info = {
        "rule": "block 3's P50 (P90) connected households in the design year, the likeliest "
        "buildings first, plus every productive user of block 4 and every public facility "
        "placed on the map",
        "design_year": dy,
        "households_block3_p50": round(target["p50"], 3),
        "households_block3_p90": round(target["p90"], 3),
        "households_in_set_p50": int(counted["p50"]),
        "households_in_set_p90": int(counted["p90"]),
        "households_potential": int(hh.sum()),
        "productive_users": n_prod,
        "public_facilities": n_pub,
        "new_entrepreneurs_no_meter": round(new_ent, 3),
    }
    ent_kw = new_ent * small_kw
    if hours is not None:
        ent_kw = hours.entrepreneurs_hour
        set_info["design_load"] = {
            **hours.record,
            "productive_at_load_factor_kw": round(float(prod_kw.sum()) + new_ent * small_kw, 3),
        }
    horizon_set, horizon_kw, h_info = (
        _horizon_set(
            state,
            route_ids,
            row_of,
            res_kw,
            peak,
            # the households of the horizon's year, where the population grows
            hh * (index[-1] / h_dy) if index else hh,
            residential,
            always,
            by_year,
            small_kw,
            index[-1] if index else 1.0,
        )
        if horizon
        else (None, None, {})
    )
    two_hours: dict[str, np.ndarray] = {}
    if hours is not None:
        two_hours["hour_kw"] = peak - prod_kw + hour_prod
        two_hours["hour_productive_kw"] = hour_prod
        if horizon_set is not None:
            two_hours.update(
                _horizon_hours(state, b4, route_ids, pub_kw, lf, h_info),
            )
    h_info.pop("horizon_households_kw", None)
    return (
        Customers(
            ids=np.asarray(route_ids, dtype=object),
            lonlat=lonlat,
            kind=kind,
            households=hh,
            peak_kw=peak,
            meters=meters,
            meters_3ph=meters_3ph,
            three_phase=three,
            probability=prob,
            p50=sets["p50"],
            p90=sets["p90"],
            exempt=exempt,
            productive_users=n_prod_b,
            productive_kw=prod_kw,
            public_facilities=n_pub_b,
            horizon=horizon_set,
            horizon_kw=horizon_kw,
            public_kw=pub_kw,
            motors=tuple(motors),
            connections=tuple(connections),
            **two_hours,
        ),
        {
            **info,
            "sets": set_info,
            "new_entrepreneur_total_kw": ent_kw,
            **h_info,
        },
    )


def _design_hours(state: Any, b4: dict[str, Any], active: list[dict[str, Any]], year: int) -> Any:
    """The design hour and the daytime hour of block 4's hourly `year`, with each active productive
    load's kW in both, from block 4's day by activity (its year 5 from year 5 on, its year 1
    before)."""
    from gisele.core.block7.design_load import design_hours

    table = pq.read_table(pa.BufferReader(state.results["block4"].files["load_8760.parquet"]))
    at = table["year"].to_numpy() == year
    days = b4.get("daily_by_activity_kw") or {}
    return design_hours(
        table["residential_public_kw"].to_numpy().astype(np.float64)[at],
        table["productive_kw"].to_numpy().astype(np.float64)[at],
        days.get("year5" if year >= 5 else "year1") or {},
        active,
    )


def _horizon_hours(
    state: Any,
    b4: dict[str, Any],
    route_ids: np.ndarray,
    pub_kw: np.ndarray,
    lf: float,
    h_info: dict[str, Any],
) -> dict[str, np.ndarray]:
    """Each building's kW at the design horizon in the design hour and in the daytime hour, and its
    largest machine's running kW above its value in the latter. The household businesses' totals in
    `h_info` follow."""
    from gisele.api.productive_population import active_loads

    year = int(h_info["horizon_case"]["year"])
    active = active_loads(state, b4.get("loads") or [], year)
    hours = _design_hours(state, b4, active, year)
    res = np.asarray(h_info["horizon_households_kw"], dtype=np.float64)
    at = {str(uid): i for i, uid in enumerate(route_ids)}
    n = len(route_ids)
    hour, day, extra = np.zeros(n), np.zeros(n), np.zeros(n)
    for ld in active:
        i = at.get(str(ld.get("building_id") or ld["id"]))
        if i is None:
            i = at.get(str(ld["id"]))
        if i is None:
            continue
        one = hours.at_daytime.get(str(ld["id"]), 0.0)
        hour[i] += max(hours.at_hour.get(str(ld["id"]), 0.0), FLOOR_KW)
        day[i] += max(one, FLOOR_KW)
        running = float(ld["rated_kw"]) * lf
        extra[i] = max(extra[i], running - one / float(ld.get("units") or 1.0))
    h_info["horizon_new_entrepreneur_total_kw"] = hours.entrepreneurs_hour
    h_info["day_new_entrepreneur_total_kw"] = hours.entrepreneurs_daytime
    h_info["horizon_case"]["design_load"] = hours.record
    return {
        "hour_horizon_kw": res + pub_kw + hour,
        "day_kw": res * hours.household_share + pub_kw + day,
        "day_productive_kw": day,
        "run_extra_kw": extra,
    }


def _horizon_set(
    state: Any,
    route_ids: np.ndarray,
    row_of: dict[str, int],
    res_kw: np.ndarray,
    peak: np.ndarray,
    hh: np.ndarray,
    residential: np.ndarray,
    always: np.ndarray,
    by_year: list[dict[str, Any]],
    small_kw: float,
    h_last: float = 1.0,
) -> tuple[np.ndarray | None, np.ndarray | None, dict[str, Any]]:
    """The design-horizon set and each building's kW then: the final design year of the run's own
    growth bundle at P90 (central by default), or of the high demand-growth bundle under the named
    sensitivity horizon_high_growth. Its households connect in the order of that bundle's
    probabilities until they reach its P90 connected households in that year; each household's peak
    is that bundle's, grown at its rate to that year; public facilities and productive users as in
    the design year; block 4's new entrepreneurs at their P90 in the final year. None when the run
    has no such bundle."""
    from gisele.api.runner import output_json, run_bundle, run_tariff

    p7 = values(resolve(N_PARAMS, state.params.for_block("block7"), "block7"))
    which = str(p7["horizon_bundle"])
    if which == "high":
        src = output_json(state, "block3_high") if "block3_high" in state.results else {}
        if not src.get("bundles"):
            return None, None, {}
        name = "high" if "high" in src["bundles"] else next(iter(src["bundles"]))
        what = "the high demand-growth bundle"
    else:
        src = output_json(state, "block3")
        name = run_bundle(state.params)
        name = name if name in src["bundles"] else next(iter(src["bundles"]))
        what = f"the run's own growth bundle ({name})"
    hb = src["bundles"][name]
    hrows = {r["id"]: r for r in hb["buildings"]}
    h_growth = float(hb["parameters"]["growth"]["value"])
    h_years = int(src["parameters"]["growth_years"]["value"])
    last = hb["by_year"][-1]
    year = int(last["year"])
    grow = (1 + h_growth) ** min(year - 1, h_years)
    n = len(route_ids)
    kw = np.asarray(peak, dtype=np.float64) - np.asarray(res_kw, dtype=np.float64)
    from gisele.core.block4 import population

    if population.is_on(state.params.assumptions):
        from gisele.api.productive_population import active_loads

        always = always.copy()
        all_loads = output_json(state, "block4").get("loads") or []
        design_year, _ = design_year_load(state)
        design = {ld["id"]: ld for ld in active_loads(state, all_loads, design_year)}
        final = {ld["id"]: ld for ld in active_loads(state, all_loads, year)}
        route = {str(uid): i for i, uid in enumerate(route_ids)}
        for ld in all_loads:
            i = route.get(str(ld.get("building_id") or ld["id"]))
            if i is not None:
                change = int(ld["id"] in final) - int(ld["id"] in design)
                kw[i] += change * float(ld["rated_kw"]) * float(p7["productive_load_factor"])
                # The businesses a load stands for, beyond one, in each year
                more = [
                    float(y[ld["id"]].get("units") or 1.0) - 1.0 if ld["id"] in y else 0.0
                    for y in (final, design)
                ]
                if more[0] != more[1]:
                    kw[i] += (
                        (more[0] - more[1])
                        * float(ld["rated_kw"])
                        * float(p7["productive_load_factor"])
                    )
                if change < 0:
                    # Population placements never share public/found-business buildings.
                    always[i] = False
                if ld["id"] in final:
                    always[i] = True
    prob = np.ones(n)
    households_kw = np.zeros(n)
    for i, uid in enumerate(str(x) for x in route_ids):
        row = hrows.get(uid) if uid in row_of else None
        if row is not None and row["customer_class"] == "residential":
            pc = float(row["connection_probability"])
            prob[i] = pc
            households_kw[i] = float(row["peak_kw"]) / pc * grow * h_last if pc > 0 else 0.0
            kw[i] += households_kw[i]
    prob[always] = 1.0
    goal = float(np.floor(float(last["connected"]["p90"]) + 0.5))
    members = always.copy()
    cum = float(hh[residential & always].sum())
    order = sorted(
        np.flatnonzero(residential & ~always).tolist(),
        key=lambda j: (-prob[j], str(route_ids[j])),
    )
    for j in order:
        if cum >= goal:
            break
        members[j] = True
        cum += hh[j]
    ent = (
        float(by_year[-1]["new_entrepreneurs"].get("p90", by_year[-1]["new_entrepreneurs"]["p50"]))
        if by_year
        else 0.0
    )
    case = {
        "bundle": name,
        "sensitivity": "horizon_high_growth" if which == "high" else None,
        "year": year,
        "growth_per_year": h_growth,
        "growth_years": h_years,
        "peak_growth_factor": round(grow, 6),
        "households_block3_p90": round(float(last["connected"]["p90"]), 3),
        "households_in_set": int(cum),
        "new_entrepreneurs_p90": round(ent, 3),
        "label": f"the final design year ({year}) of {what} at P90: "
        f"{int(cum)} households connected, each household's peak grown {grow:.2f} times "
        f"({h_growth:.0%} a year over {h_years} years), plus the public facilities and "
        "productive users",
        # at the offer, before the loop: conservative where it ends higher
        "tariff_usd_kwh": round(run_tariff(state), 6),
        "tariff_basis": "the run's offer tariff, before the affordability loop: where the "
        "loop's fixed point is higher, fewer households connect, so this load overstates the "
        "one the loop settles on and the voltage and thermal checks are conservative",
    }
    return (
        members,
        kw,
        {
            "horizon_case": case,
            "horizon_new_entrepreneur_total_kw": ent * small_kw,
            "horizon_households_kw": households_kw,
        },
    )


# ------------------------------------------------------------------ the parallel search

_ROUTES: dict[int, Any] = {}


def design_bytes(route_bytes: bytes, job: DesignJob | MvJob) -> DesignPair | MvDesign:
    """One feeder count, or one transformer count of the MV option, from the serialised
    route (a worker process or a container)."""
    key = hash(route_bytes)
    r = _ROUTES.get(key)
    if r is None:
        if len(_ROUTES) >= 8:  # the power house's route and block 5's other plots
            _ROUTES.clear()
        r = _ROUTES[key] = route_from_bytes(route_bytes)
    return design_job(r, job)


def _design_star(args: tuple[bytes, DesignJob | MvJob]) -> DesignPair | MvDesign:
    return design_bytes(*args)


_POOL: ProcessPoolExecutor | None = None


def workers() -> int:
    raw = os.environ.get("GISELE_BLOCK7_WORKERS")
    if raw is not None:
        return max(int(raw), 0)
    return max(1, min(8, os.cpu_count() or 1))


def _pool() -> ProcessPoolExecutor:
    global _POOL
    if _POOL is None:
        import atexit

        from gisele.api.pools import spawn_pool

        _POOL = spawn_pool(workers())
        atexit.register(_close_pool)  # a stopped server leaves no worker processes behind
    return _POOL


def _close_pool() -> None:
    global _POOL
    if _POOL is not None:
        from gisele.api.pools import close_pool

        close_pool(_POOL)
        _POOL = None


def search_mapper(how: dict[str, Any]) -> Any:
    """The map over feeder counts and the MV option's transformer counts on a route,
    in worker processes (GISELE_BLOCK7_WORKERS=0 runs them one after the other). The route goes to
    them serialised, once per route. `how` records which ran."""
    serialised: dict[int, tuple[Route, bytes]] = {}

    def as_bytes(r: Route) -> bytes:
        if id(r) not in serialised:
            serialised[id(r)] = (r, route_to_bytes(r))
        return serialised[id(r)][1]

    def mapper(r: Route | list[Route], jobs: list[Any]) -> list[Any]:
        """One route for the batch, or each job on its own route (block 5's other plots)."""
        routes = r if isinstance(r, list) else [r] * len(jobs)
        each = [as_bytes(x) for x in routes]
        key = "plots" if isinstance(r, list) else "search"
        if workers() > 1 and len(jobs) > 1:
            out = list(_pool().map(_design_star, list(zip(each, jobs, strict=True))))
            how[key] = f"{len(jobs)} designs on {workers()} worker processes"
            return out
        how[key] = f"{len(jobs)} designs one after the other"
        return [design_bytes(b, j) for b, j in zip(each, jobs, strict=True)]

    return mapper


# the operating model that leads under each lens: the planner's public agency with the connection
# cost cap off, the investor's local private developer with it on
LENS_MODEL = {"planner": "public", "investor": "private_local"}
LENS_MODEL_BASIS = (
    "the operating model that leads under the lens: public under the planner, "
    "a local private developer under the investor; block 9 computes the four side by side"
)


def _model_edit(params: Any) -> str | None:
    edit = params.assumptions.get("block9.operating_model")
    if not edit:
        return None
    return str(edit["value"] if isinstance(edit, dict) and "value" in edit else edit)


def lens_model(lens: str | None) -> str:
    """The operating model that leads under a lens, before any edit; block 9's own default for a run
    without one."""
    from gisele.core.block9.model import PARAMS as P9

    return LENS_MODEL.get(str(lens), str(P9["operating_model"].value))


def operating_model(params: Any, lens: str | None = None) -> str:
    """The operating model that leads, which also sets block 7's cost cap and block 8's staffing
    unless the user edits them: the user's `block9.operating_model` under both lenses, else the
    lens's."""
    return _model_edit(params) or lens_model(lens)


def lead_models(params: Any, lens: str | None) -> dict[str, tuple[str, str]]:
    """The operating model the run hands blocks 8 and 9 as their default, with its basis:
    block 9 the lens's, which its own edit overrides; block 8 the one block 9 leads with,
    the user's edit of block 9 included, which block 8's own edit overrides."""
    edit = _model_edit(params)
    b8 = (
        (edit, "block 9's operating model, as the user set it for both lenses")
        if edit
        else (lens_model(lens), LENS_MODEL_BASIS)
    )
    return {"block9": (lens_model(lens), LENS_MODEL_BASIS), "block8": b8}


def mv_standard(state: Any) -> dict[str, Any]:
    """The country table's network standards where it has them (columns mv_system, mv_kv,
    swer_allowed, and the LV supply tolerance lv_voltage_tolerance); block 7's defaults
    otherwise (33 kV three-phase, no SWER, 10%)."""
    row, _ = state.data.get("country")
    out: dict[str, Any] = {}
    if not row:
        return out
    if row.get("lv_voltage_tolerance"):
        out["lv_voltage_tolerance"] = float(row["lv_voltage_tolerance"])
    if row.get("mv_system"):
        out["mv_system"] = str(row["mv_system"])
    if row.get("mv_kv"):
        out["mv_kv"] = float(row["mv_kv"])
    if str(row.get("swer_allowed") or "").strip().lower() in ("true", "yes", "1"):
        out["swer_allowed"] = True
    return out


def _to_lonlat(crs: str) -> Any:
    def to_lonlat(xy: np.ndarray) -> np.ndarray:
        pts = project(shapely.points(xy[:, 0], xy[:, 1]), crs, WGS84)
        return np.column_stack([shapely.get_x(pts), shapely.get_y(pts)])

    return to_lonlat


def block7_unit_costs(state: Any) -> dict[str, float]:
    """The unit costs block 7 prices and only those, its declared rows (the cables, lv_, and
    gisele.core.block7.pricing's list): an edit of any other row can never reach its designs, and
    its key reads exactly these."""
    from gisele.api.runner import cost_catalogue
    from gisele.core.block7.pricing import BLOCK7_ROWS

    cat = cost_catalogue(state)
    return {rid: cat[rid].value() for rid in cat if rid.startswith("lv_") or rid in BLOCK7_ROWS}


def mv_package_rows(state: Any) -> frozenset[str]:
    """The MV line rows the run's catalogue prices as sourced printed totals for a whole line: block
    7 adds no conductor step on them. The named v5 mode has none, so its lines keep the step. The
    catalogue mode is in block 7's key."""
    from gisele.api.runner import cost_catalogue
    from gisele.core.block7.catalogue import MV_LINE_ROW

    cat = cost_catalogue(state)
    return frozenset(
        rid for rid in MV_LINE_ROW.values() if rid in cat and cat[rid].status == "sourced"
    )


def block7_coincidence(state: Any) -> Any:
    """Block 7's peak multiplier c(N) (block7.peak_multiplier): today's placeholder rule by default,
    or a curve derived from RAMP groups (gisele.data.peak_multiplier)."""
    from gisele.data.peak_multiplier import coincidence_for

    p7 = values(resolve(N_PARAMS, state.params.for_block("block7"), "block7"))
    return coincidence_for(str(p7["peak_multiplier"]))


def block7_connect(state: Any) -> Any:
    """The connection cost cap on the routed tree, as soon as the route and blocks 3 and 4 are
    there: block 6 serves, and block 7 designs for, the customers it keeps."""
    from gisele.api.runner import BlockOutput, lens_of, output_json

    coincidence = block7_coincidence(state)
    rsum = output_json(state, "block7_route")
    r = route_from_bytes(state.results["block7_route"].files["route.npz"])
    cu, _ = customers(state, r.building_ids)
    unit_costs = block7_unit_costs(state)
    result, _ = connection_cap(
        state.card.site_id,
        r,
        cu,
        unit_costs,
        coincidence,
        state.params.for_block("block7"),
        mv_standard(state),
        _to_lonlat(str(rsum["crs"])),
        operating_model(state.params, lens_of(state)),
    )
    layer = not_connected_layer(result.not_connected)
    return BlockOutput(output=result, layers={"not_connected": layer} if layer else {})


def not_connected_layer(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The customers the cap leaves out, as points (at their connection pole)."""
    placed = [x for x in rows if x.get("lon") is not None]
    if not placed:
        return None
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [x["lon"], x["lat"]]},
                "properties": {
                    "id": x["id"],
                    "kind": x["kind"],
                    "expected_connections": x["expected_connections"],
                    "cost_per_connection_usd": x["cost_per_connection_usd"],
                    "reason": x["reason"],
                },
            }
            for x in placed
        ],
    }


def excluded_mask(state: Any, r: Route) -> tuple[np.ndarray | None, list[dict[str, Any]]]:
    """The buildings block7_connect left out, in the route's order."""
    from gisele.api.runner import output_json

    if "block7_connect" not in state.results:
        return None, []
    out = output_json(state, "block7_connect")
    rows = out.get("not_connected") or []
    if out.get("status") != "computed":
        return None, []
    ids = {str(x["id"]) for x in rows}
    return np.isin(np.asarray(r.building_ids, dtype=str), sorted(ids)), rows


def _inputs(
    state: Any, mapper: Any = None, plant: bool = False
) -> tuple[NetworkInputs, dict[str, Any]]:
    """Block 7's inputs from the run, without the lens's rate: the routed tree, the customers, the
    cost cap's exclusions and the load the supply serves after the cap (block 7's losses on its
    design year's, block 6's too), the operating model that leads under the lens; and what the
    design adds to the routing record. With `plant`, for the kept design that reports the losses,
    also the plant's year and its load (`losses_year`, 13 Dec 2026); the searches do not read it."""
    from gisele.api.runner import lens_of, output_json, served_load

    coincidence = block7_coincidence(state)
    rsum = output_json(state, "block7_route")
    r = route_from_bytes(state.results["block7_route"].files["route.npz"])
    cu, info = customers(state, r.building_ids, horizon=True)
    excluded, not_connected = excluded_mask(state, r)
    dy, _ = design_year_load(state)
    years, total = served_load(state)
    by_year = {int(y): total[years == y] for y in sorted(set(years.tolist()))}
    year = losses_year(state) if plant else None
    unit_costs = block7_unit_costs(state)
    _, _, not_placed = placed(state)
    placed_ids = {str(x) for x in r.building_ids}
    for uid, pin in units(state.params.pins):
        if pin.building_id is not None and str(pin.building_id) not in placed_ids:
            not_placed.append(
                {"id": uid, "kind": pin.kind, "reason": "its building is not in the twin"}
            )
    inp = NetworkInputs(
        site_id=state.card.site_id,
        route=r,
        customers=cu,
        coincidence=coincidence,
        unit_costs=unit_costs,
        hourly_load_kw=by_year.get(dy, next(iter(by_year.values()), None)),
        losses_load_kw=by_year.get(year) if year is not None else None,
        losses_year=year if year in by_year else None,
        configuration=state.params.supply.configuration,
        assumptions=state.params.for_block("block7"),
        to_lonlat=_to_lonlat(str(rsum["crs"])),
        seed=state.params.seed,
        mapper=mapper,
        not_placed=not_placed,
        new_entrepreneur_kw=float(info.pop("new_entrepreneur_total_kw")),
        sets=info.pop("sets"),
        mv_country=mv_standard(state),
        mv_package_rows=mv_package_rows(state),
        excluded=excluded,
        not_connected=not_connected,
        operating_model=operating_model(state.params, lens_of(state)),
        load_by_year=by_year,
        horizon_new_entrepreneur_kw=float(info.pop("horizon_new_entrepreneur_total_kw", 0.0)),
        day_new_entrepreneur_kw=float(info.pop("day_new_entrepreneur_total_kw", 0.0)),
        motor_equipment=_motor_equipment(state),
        horizon_case=info.pop("horizon_case", {}),
    )
    return inp, info


def _motor_equipment(state: Any) -> tuple[Any, ...]:
    """The listed units that fix a motor's start, with block7.motor_start_fixes on."""
    from gisele.data import motor_equipment

    p7 = values(resolve(N_PARAMS, state.params.for_block("block7"), "block7"))
    return motor_equipment.load() if p7["motor_start_fixes"] else ()


def life_for(state: Any) -> Lifetime:
    """The lens's side of block 7's choice: a kW of each kind of loss in present value, at the run's
    discount rate over the project's years, the energy valued at the supply preview's generation
    cost, on the served load by year."""
    from gisele.api.runner import loss_value, run_discount_rate, served_load
    from gisele.core import finance

    dy, _ = design_year_load(state)
    years, total = served_load(state)
    by_year = {int(y): total[years == y] for y in sorted(set(years.tolist()))}
    return lifetime_of(
        loss_value(state),
        LOSS_VALUE_BASIS,
        by_year.get(dy, next(iter(by_year.values()), None)),
        by_year,
        float(run_discount_rate(state).value or 0.0),
        finance.project_years(state.params.for_block("finance")),
    )


LOSS_VALUE_BASIS = (
    "the supply preview's generation cost: block 6 on the meters' load, on its representative days"
)


def candidates(state: Any) -> dict[str, Any]:
    """The search's table with its floats exact, what the choice reads."""
    table: dict[str, Any] = json.loads(state.results["block7_search"].files["candidates.json"])
    return table


def chosen_design(state: Any) -> dict[str, Any]:
    """Which design the lens keeps, what the kept design's details are cached on. Where the plant's
    year is set before the load (year 20 with ageing on), the details also follow it: the losses
    they report are read on it (`losses_year`, 13 Dec 2026)."""
    table = candidates(state)
    life = life_for(state)
    kept = choose(table, life).design(table)
    if kept.get("kind") == "lv_only" and economic_on(state):
        kept = {
            **kept,
            "economic_usd_per_peak_kw": float(life.peak_load_usd_per_kw),
            "economic_ref_kw": float(life.ref_kw),
        }
    plant = losses_year(state)
    if plant is not None:
        kept = {**kept, "losses_year": plant}
    return kept


def economic_on(state: Any) -> bool:
    """Whether the run takes the economic conductor pass (block 7's parameter)."""
    from gisele.core.block7.network import PARAMS
    from gisele.core.params import resolve

    edits = state.params.for_block("block7")
    return bool(resolve(PARAMS, edits, "block7")["economic_conductors"].value)


def block7_search(state: Any) -> Any:
    """Every candidate design on the loads alone: in worker processes locally, in parallel remote
    functions where a server has them. Keyed without the lens, so a lens switch finds it in the
    cache."""
    from gisele.api.runner import BlockOutput

    t0 = time.perf_counter()
    how: dict[str, Any] = {}
    inp, _ = _inputs(state, search_mapper(how))
    prep_s = time.perf_counter() - t0
    found = search_designs(inp)
    timings = {**found.timings, "prepare_s": round(prep_s, 3), **how}
    files = {
        "candidates.json": json.dumps(found.table, sort_keys=True).encode(),
        "summaries.json": json.dumps(found.summaries).encode(),
        "designs.pkl": designs_to_bytes(found.pairs, found.mv_designs),
        "timings.json": json.dumps(timings, sort_keys=True).encode(),
    }
    return BlockOutput(output=SearchResult.model_validate(found.table), files=files)


def block7_chosen(state: Any) -> Any:
    """The design the lens keeps, in full: its bill, its checks, its losses, the spread
    and the map, with nothing the lens changes (keyed on which design it is)."""
    from gisele.api.runner import BlockOutput

    t0 = time.perf_counter()
    inp, info = _inputs(state, plant=True)
    table = candidates(state)
    choice = choose(table, life_for(state))
    search_files = state.results["block7_search"].files
    pairs, mv_designs = designs_from_bytes(search_files["designs.pkl"])
    prep_s = time.perf_counter() - t0
    result = design_result(inp, Search(table, pairs, mv_designs), choice)
    result.routing.update(info)
    serial = result.serial
    timings = {
        **json.loads(search_files.get("timings.json") or b"{}"),
        **result.timings,
        "chosen_prepare_s": round(prep_s, 3),
    }
    files = {"timings.json": json.dumps(timings, sort_keys=True).encode()}
    if serial is not None:
        files["design.npz"] = serial_to_bytes(serial)
    layers = dict(result.layers)
    gone = not_connected_layer(result.not_connected)
    if gone:
        layers["not_connected"] = gone
    out = result.model_copy(update={"layers": {}, "serial": None, "timings": {}})
    return BlockOutput(output=out, layers=layers, files=files)


def supply_source_kw(state: Any) -> tuple[float | None, str]:
    """What carries a motor's start: the supply preview's battery inverter and generator together,
    the sources that can take a surge (the PV inverters follow the grid); None before the
    preview."""
    from gisele.api.runner import output_json

    if "block6_preview" not in state.results:
        return None, "the supply preview has not sized the system"
    out = output_json(state, "block6_preview")
    if out.get("status") != "computed":
        return None, "the supply preview sized nothing"
    sizes = out.get("sizes") or {}

    def kw(key: str) -> float:
        v = sizes.get(key)
        return float((v or {}).get("value") or 0.0) if isinstance(v, dict) else float(v or 0.0)

    inv, gen = kw("battery_inverter_kw"), kw("genset_kw")
    if inv > 0 and gen > 0:
        return round(inv + gen, 4), "the supply preview's battery inverter and generator"
    if inv > 0:
        return round(inv, 4), "the supply preview's battery inverter"
    if gen > 0:
        return round(gen, 4), "the supply preview's generator (no battery sized)"
    return None, "the supply preview sized no battery inverter or generator"


def block7(state: Any) -> Any:
    """Block 7's choice: the lifetime cost of every design at the run's discount rate and the
    preview's generation cost, on the kept design's details; each motor's start against what forms
    the grid. The one part of block 7 a lens switch re-runs."""
    from gisele.api.runner import BlockOutput, output_json

    table = candidates(state)
    choice = choose(table, life_for(state))
    out = output_json(state, "block7_chosen")
    if table["status"] == "computed":
        summaries = json.loads(state.results["block7_search"].files["summaries.json"])
        summary = None if choice.mv is None else summaries[choice.mv]
        out.update(choice_fields(out["search"], out["mv_option"], table, choice, summary))
        # whether block 5's other plots are weighed, after the verdict
        out = with_plot_search_gate(out)
    el = dict(out.get("electrical") or {})
    if el.get("motor_starting"):
        p7 = values(resolve(N_PARAMS, state.params.for_block("block7"), "block7"))
        kw, basis = supply_source_kw(state)
        surge = starters.with_fixes if p7["motor_start_fixes"] else checks.with_surge
        el["motor_starting"] = surge(el["motor_starting"], kw, p7, basis)
        out["electrical"] = el
        costed = el["motor_starting"].get("costed")
        if costed:  # What starts them, in the bill of quantities
            units: dict[str, float] = {}
            for x in costed["items"]:
                units[x["line"]] = units.get(x["line"], 0.0) + float(x["units"])
            out["bill"] = {
                **(out.get("bill") or {}),
                **{
                    k: Value(value=round(n, 3), unit="units", tag=Tag.DEFAULT)
                    for k, n in sorted(units.items())
                },
            }
    # how water divides the potential customers, from the routing step, for the pages
    out["river_split"] = output_json(state, "block7_route").get("river_split")
    chosen = state.results["block7_chosen"]
    return BlockOutput(
        output=NetworkResult.model_validate(out),
        layers=dict(chosen.layers),
        files=dict(chosen.files),
    )


def plots_access(state: Any) -> tuple[dict[int, float] | None, float]:
    """Each of block 5's plots' access track at the run's catalogue price, by rank, and the kept
    plot's: what the plot ranking adds to each lifetime cost."""
    from gisele.api.runner import cost_catalogue, output_json
    from gisele.core.block5.siting import priced_access_m

    b5 = output_json(state, "block5")
    p5 = b5.get("parameters") or {}
    rule = p5.get("road_exclusion")
    if (rule.get("value") if isinstance(rule, dict) else rule) is True:
        return None, 0.0
    row = cost_catalogue(state).get("access_track")
    per_km = float(row.central) if row is not None else 0.0

    def usd(plot: dict[str, Any] | None) -> float:
        m = priced_access_m((plot or {}).get("access_road_m"), p5)
        return 0.0 if m is None else m / 1000.0 * per_km

    access = {int(c["rank"]): usd(c) for c in b5.get("candidates") or []}
    return access, usd(output_json(state, "block5_pick").get("chosen"))


def block7_plots(state: Any) -> Any:
    """Block 5's other plots, after the verdict: nothing when block 7's gate says they cannot
    matter; otherwise each plot that passes its land checks routed, its LV-only network designed in
    parallel across plots (the worker pool, or remote functions where a server has them) and
    ranked on lifetime cost against the design kept at the power house. Blocks 6 to 9 and the
    verdict never wait for it."""
    from gisele.api.runner import BlockOutput, output_json

    t0 = time.perf_counter()
    b7 = output_json(state, "block7")
    ph = b7.get("power_house") or {}
    gate = (b7.get("choice") or {}).get("plot_search") or plot_search_gate(b7)
    batch = bool(getattr(state.params, "batch", False))
    res = PlotSearchResult(
        site_id=state.card.site_id,
        status=str(gate["status"]),
        reason=gate.get("reason"),
        gate=dict(gate),
        reach_m=ph.get("reach_m"),
        kept_lifetime_usd=ph.get("kept_lifetime_usd"),
        min_saving=ph.get("min_saving"),
        move=MOVE_IN_BATCH if batch else MOVE_BY_USER,
    )
    timings: dict[str, Any] = {}
    if gate["status"] == "needed":
        lon, lat, _ = root_point(state)
        plots, why = other_plots(state, output_json(state, "block5"), lon, lat)
        if not plots:
            res = res.model_copy(update={"status": "not considered", "reason": why})
        else:
            t_route = time.perf_counter()
            route_at, _ctx = _router(state)
            routes = [(plot, route_at(plot["lon"], plot["lat"])) for plot in plots]
            timings["plots_route_s"] = round(time.perf_counter() - t_route, 3)
            how: dict[str, Any] = {}
            inp, _ = _inputs(state, search_mapper(how))
            inp = replace(inp, plot_routes=routes, plots_record={"status": "routed"})
            t_design = time.perf_counter()
            found = search_plots(inp, inp.route, float(ph.get("reach_m") or 0.0))
            timings["plots_search_s"] = round(time.perf_counter() - t_design, 3)
            timings.update(how)
            if found["status"] != "considered":
                res = res.model_copy(
                    update={
                        "status": found["status"],
                        "reason": found["reason"],
                        "plots": found["plots"],
                    }
                )
            else:
                access, kept_access = plots_access(state)
                ranked = rank_plots(
                    found,
                    life_for(state),
                    ph.get("kept_lifetime_usd"),
                    float(ph.get("min_saving") or 0.0),
                    access,
                    kept_access,
                )
                res = res.model_copy(update={"status": "considered", **ranked})
    timings["total_s"] = round(time.perf_counter() - t0, 3)
    return BlockOutput(
        output=res, files={"timings.json": json.dumps(timings, sort_keys=True).encode()}
    )


def move_to(
    params: Any, run_id: str, b7: dict[str, Any], plots: dict[str, Any], pick: dict[str, Any]
) -> tuple[Any, dict[str, Any]] | None:
    """The run's parameters with block 7's recommended plot pinned, as a drag of the power house
    would pin it, and the move's record for both runs' manifests; None when there is no move to
    make. The guards: at most one move a run (a run that continues a move never moves again), a
    power house the user placed or pinned never moves, and never back to a plot already tried."""
    rec = (plots or {}).get("recommended_plot")
    if not rec or getattr(params, "power_house_move", None):
        return None
    if params.root_point is not None or params.plot_rank is not None:
        return None
    here = int((pick.get("chosen") or {}).get("rank") or 1)
    tried = {here, *params.power_house_tried}
    if int(rec["rank"]) in tried:
        return None
    ph = b7.get("power_house") or {}
    move = {
        "from_run": run_id,
        "from_plot_rank": here,
        "to_plot_rank": int(rec["rank"]),
        "tried_plots": sorted({*tried, int(rec["rank"])}),
        "from_lifetime_usd": ph.get("kept_lifetime_usd"),
        "to_lifetime_usd": rec.get("lifetime_usd"),
        "saves_usd": rec.get("saves_usd"),
        "saves_share": rec.get("saves_share"),
        "min_saving": rec.get("min_saving"),
        "reach_m": ph.get("reach_m"),
        "power_house_farthest_m": ph.get("farthest_m"),
        "plot_farthest_m": rec.get("farthest_m"),
        "rule": plots.get("move"),
    }
    moved = params.model_copy(update={"plot_rank": int(rec["rank"]), "power_house_move": move})
    return moved, move
