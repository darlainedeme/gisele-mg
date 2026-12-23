"""The opt-in population envelope and its stored placement evidence (the population plan)."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.spatial import cKDTree

from gisele.core.block4 import bricks, business_sources
from gisele.core.block4 import population as rule
from gisele.core.block4.productive import ProductiveLoad
from gisele.core.params import resolve
from gisele.core.types import Tag

FILE = "population_productive.json"
PREVIEW = "productive_preview.json"
SURFACE = "productive_surface.json"
# what a run prints where v2's resource-sized candidates stand beside the plan: 8; a run without one
# keeps 7's bytes and prints `rule.CODE_VERSION`
MACHINES_VERSION = "productive-population/8"
# the record's words for them
MACHINES_NOTE = (
    "v2's candidates of the activities with no household density (those sized from the "
    "cropland, the harvest, the fish or the water: mills, hullers, dryers, graters, cold rooms, "
    "ice makers, water kiosks, irrigation pumps; and the services v2 sizes from people or "
    "sites) stay beside the population plan, as a run with it off places them, every year: "
    "they are not in its household total and take none of its places, and no place of the "
    "plan is on their buildings."
)


def encoded(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


@dataclass
class Plan:
    loads: list[ProductiveLoad]
    preview: dict[str, Any]
    surface: dict[str, Any]
    record: dict[str, Any]
    days: dict[str, dict[str, np.ndarray]]
    entrepreneurs: dict[str, np.ndarray]
    load_days: dict[str, dict[str, np.ndarray]]
    # v2's resource-sized candidates kept beside the plan (`productive_wiring.kept_machines`)
    machines: list[ProductiveLoad] = field(default_factory=list)
    machine_info: dict[str, Any] = field(default_factory=dict)

    @property
    def growth(self) -> dict[str, float]:
        """The businesses each of the plan's stands for, by year; empty without population
        growth."""
        return dict((self.record.get("growth") or {}).get("by_year") or {})


# What the plan does as the population grows
GROWTH_RULE = (
    "with population growth the plan keeps today's places and their mix, and each of its "
    "businesses, found and added, and each household entrepreneur stands for as many as the "
    "year's households are of today's. The fixed order the plan places its businesses in would "
    "otherwise reach its rare, heavy ones (a brick press, say) as the households grow"
)


# the record's version with the package on; off, 7 or 8 as before
PACKAGE_VERSION = "productive-population/9"


def _growth(state: Any, twin: Any, poly_ll: Any, ring_ll: Any) -> tuple[Any, Any, Any, str]:
    """Open Buildings 2.5D Temporal's building counts a year over the outline and its ring,
    and the twin's footprints' first year seen, as the site's history reads them; None for
    what cannot be read, with why."""
    from concurrent.futures import ThreadPoolExecutor

    from gisele.core import history as h
    from gisele.data import history as dh

    iso3 = state.aoi.iso3 or ""
    hctx = dh.history_context(state.data.ctx)
    thr = float(h.site_params(None)["ob_presence_threshold"].value)
    lon = twin.column("lon").astype(float)
    lat = twin.column("lat").astype(float)
    pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="gisele-bricks")
    why = []
    try:
        site = dh.ob_counts(hctx, poly_ll, iso3, pool)
        ring = dh.ob_counts(hctx, ring_ll, iso3, pool)
        seen = dh.ob_first_seen(hctx, lon, lat, iso3, pool, thr)
    finally:
        pool.shutdown(wait=False)
    for name, art in (("outline", site), ("ring", ring), ("footprints", seen)):
        if not getattr(art, "available", True) or not art.payload:
            why.append(f"{name}: {getattr(art, 'note', '') or 'unavailable'}")
    first = (seen.payload or {}).get("first_seen") if seen.payload else None
    return site.payload or None, ring.payload or None, first, "; ".join(why)


def _presses(
    state: Any,
    result: Any,
    preview: dict[str, Any],
    surface: dict[str, Any],
    cat: Any,
    twin: Any,
    ids: np.ndarray,
    lon: np.ndarray,
    lat: np.ndarray,
    building_xy: np.ndarray,
    nearest: np.ndarray,
    taken: set[str],
    households: float,
    series: dict[int, float],
    years: list[int],
    found_presses: int,
) -> tuple[list[ProductiveLoad], dict[str, np.ndarray], dict[str, Any], dict[str, Any]]:
    """The brick presses a site's demand for bricks fills, placed beside the plan as v2's machines
    are, with their average day and their dry season; and the record of how many and why."""
    import shapely

    from gisele.api import productive_v2 as pv
    from gisele.api.productive_wiring import _province
    from gisele.api.score_surface import roads_of
    from gisele.core.geometry import project

    edits = state.params.assumptions
    p = resolve(bricks.PARAMS, edits, "block4")
    level = str(result.scenario)
    poly_ll = state.aoi.shape()
    poly_m = project(np.asarray([poly_ll], dtype=object), "EPSG:4326", state.aoi.crs)[0]
    ring_m = shapely.buffer(poly_m, float(p["brick_market_ring_m"].value))
    ring_ll = project(np.asarray([ring_m], dtype=object), state.aoi.crs, "EPSG:4326")[0]
    ob_site, ob_ring, first, why = _growth(state, twin, poly_ll, ring_ll)
    klass = twin.column("class").astype(str)
    hh = twin.column("households").astype(float)
    area = twin.column("area_m2").astype(float)
    homes = (klass == "residential") & (hh > 0)
    house_m2 = float(np.median(area[homes])) if homes.any() else None
    fallback = None
    if len(years) >= 2 and series.get(years[0]):
        fallback = households * (series.get(years[1], series[years[0]]) / series[years[0]] - 1.0)
    calendar = pv.calendar_for(state.data.ctx, state.aoi, _province(state))
    wall_basis = None
    if business_sources.is_on(edits) and "block4.brick_wall_share" not in edits:
        # IOF 2019/20's share for the site's province, a proxy
        rows = resolve(business_sources.PARAMS, edits, "block4")["brick_wall_share_by_province"]
        table = {k: float(v) for k, v in dict(rows.value).items() if k != "rural (national)"}
        share, wall_basis = business_sources.wall_share(_province(state), table)
        p = dict(p)
        p["brick_wall_share"] = p["brick_wall_share"].model_copy(
            update={
                "value": dict.fromkeys(("low", "central", "high"), share),
                "tag": Tag.PROXY,
                "basis": f"{business_sources.WALL_NOTE} Used: {wall_basis}.",
                "sources": (business_sources.IOF,),
            }
        )
    b = bricks.demand(
        p,
        level,
        ob_site={int(k): v for k, v in (ob_site or {}).items()} if ob_site else None,
        ob_ring={int(k): v for k, v in (ob_ring or {}).items()} if ob_ring else None,
        first_seen=first,
        households=households,
        buildings=len(twin),
        house_m2=house_m2,
        calendar=calendar,
        found=found_presses,
        fallback_growth=fallback,
    )
    rec: dict[str, Any] = {
        **b.record(),
        "code_version": bricks.CODE_VERSION,
        "unread": why,
        "calendar_zone": calendar.get("zone"),
        "wall_share_from": wall_basis,
        "parameters": {k: v.as_value().model_dump(mode="json") for k, v in p.items()},
        "placements": [],
    }
    loads: list[ProductiveLoad] = []
    by_activity: dict[str, np.ndarray] = {}
    season: dict[str, Any] = {}
    if not b.placed:
        return loads, by_activity, season, rec
    # a building within reach of a road trucks can use, not taken, best by the press's score
    roads = roads_of(state.data.ctx, state.aoi, poly_m)
    usable = roads.geoms[np.asarray(roads.access) > 0] if len(roads.geoms) else roads.geoms
    reach = float(p["brick_road_m"].value)
    if len(usable):
        tree = shapely.STRtree(usable)
        pts = shapely.points(building_xy)
        near_road = np.zeros(len(ids), dtype=bool)
        hit = tree.query(pts, predicate="dwithin", distance=reach)
        near_road[np.unique(hit[0])] = True
    else:
        near_road = np.zeros(len(ids), dtype=bool)
    act = surface["activities"].get(bricks.PRESS) or {}
    scores = np.asarray(act.get("score") or np.ones(len(surface["cells"])))[nearest]
    order = sorted(
        (i for i in range(len(ids)) if near_road[i] and str(ids[i]) not in taken),
        key=lambda i: (-float(scores[i]), str(ids[i])),
    )[: b.placed]
    rec["placed_buildings"] = len(order)
    rec["eligible_buildings"] = int(sum(1 for i in range(len(ids)) if near_road[i]))
    if not order:
        rec["note"] = f"{b.note}; no building within {reach:g} m of a road: none placed"
        return loads, by_activity, season, rec
    per_day = b.kwh_year / len(order) / 365.0
    shapes = {r["activity_id"]: r for r in preview.get("loads") or []}
    shape = (
        np.asarray(shapes[bricks.PRESS]["kw"], dtype=float)
        if bricks.PRESS in shapes
        else np.asarray(cat.shapes.get(bricks.PRESS, np.full(24, 1 / 24)), dtype=float)
    )
    one = bricks.day(shape, per_day)
    # within its rated power on a dry-season day, where its year is carried
    top = max(b.factors) if b.factors else 1.0
    worked, dropped = bricks.capped(one * top, b.rated_kw)
    one = worked / top
    for i in order:
        uid = f"bricks:{bricks.PRESS}:{ids[i]}"
        rec["placements"].append(
            {
                "id": uid,
                "building_id": str(ids[i]),
                "lon": float(lon[i]),
                "lat": float(lat[i]),
                "score": float(scores[i]),
            }
        )
        loads.append(
            ProductiveLoad(
                id=uid,
                type_id=bricks.PRESS,
                type_name=cat.activities[bricks.PRESS].name,
                status="candidate_v2",
                building_id=str(ids[i]),
                lon=float(lon[i]),
                lat=float(lat[i]),
                rated_kw=float(b.rated_kw),
                daily_kwh_year1=float(one.sum()),
                three_phase=cat.text(bricks.PRESS, "three_phase") == "yes",
                genset_probability=0.0,
                litres_per_day_if_genset=0.0,
                revealed_wtp_usd_day_if_genset=0.0,
                tag=Tag.DEFAULT,
                rule=f"demand for bricks: {b.note}; within {reach:g} m of a road trucks can use; "
                f"suitability {float(scores[i]):.4f}",
            )
        )
    by_activity[bricks.PRESS] = one * len(order)
    months = ", ".join(str(m) for m in b.dry_months)
    season[bricks.PRESS] = {
        "kind": "bricks",
        "factors": list(b.factors),
        "months": list(b.dry_months),
        "zone": calendar.get("zone"),
        "province": calendar.get("province"),
        "daily_kwh": float(one.sum()),
        "dropped_kwh_day": round(dropped / top, 4),
        "words": f"the dry season only, months {months} of the {calendar.get('zone')} zone "
        f"(FEWS NET: from the main harvest to the month before planting), "
        f"{b.kwh_year:,.0f} kWh a year at {b.kwh_block:.3f} kWh a block",
    }
    return loads, by_activity, season, rec


def prepare(state: Any, result: Any) -> Plan:
    from gisele.api import productive_v2 as pv
    from gisele.api import score_surface
    from gisele.api.network_run import potential_customers
    from gisele.api.productive_wiring import FOUND, MACHINES_RULING, _province, kept_machines
    from gisele.api.runner import grown_households, household_size_of, output_json, twin_table
    from gisele.core.geometry import project_xy

    edits = state.params.assumptions
    p = resolve(rule.PARAMS, edits, "block4")
    pkg = bricks.is_on(edits)
    rates = p["productive_users_per_100_households"].value
    bundle = result.scenario
    found = [ld for ld in result.loads if ld.status in FOUND]
    raw = pv.preview_b4(result.model_dump_json().encode())
    twin_bytes = state.results["block2"].files["buildings.parquet"]
    preview = pv.compute(
        state.data.ctx,
        state.aoi,
        state.card.site_id,
        twin_bytes,
        raw,
        pins=tuple(state.params.pins),
        seed=state.params.seed,
        productive_tariff_ratio=float(edits.get("block9.productive_tariff_ratio", 1.0)),
        province=_province(state),
        household_size=household_size_of(state),
        package=pkg,
        bp3=business_sources.is_on(edits),
    )
    surface = score_surface.compute(
        state.data.ctx,
        state.aoi,
        twin_bytes,
        raw,
        tuple(state.params.pins),
        preview,
    )
    surface = {
        **surface,
        "code_version": rule.CODE_VERSION,
        "criteria_version": preview["criteria_version"],
        "catalogue_version": preview["catalogue_version"],
        "sources": preview["sources"],
        "unit": "suitability score",
        "range": [0, 1],
    }
    cat, _, _ = pv.tables(state.data.ctx)
    if pkg:
        cat = bricks.catalogue(cat)
    if business_sources.is_on(edits):
        cat = business_sources.catalogue(cat)
    b2 = output_json(state, "block2")
    # Use the unrounded household denominator already recorded with population, not
    # a second estimate made from roofs or the rounded displayed population.
    households = float(b2["summary"]["households"]["value"])
    years = [yt.year for yt in result.by_year]
    # each year's households: block 2's count grown as block 3's own yearly households grow, the
    # households present, not connected
    b3: dict[str, Any] = output_json(state, "block3").get("bundles") or {}
    own: dict[str, Any] = b3.get(bundle) or next(iter(b3.values()), None) or {}
    series = {int(r["year"]): float(r["households"]) for r in own.get("by_year") or []}
    by_year_households = rule.households_by_year(households, series, years)
    # The plan of today's households, its loads scaled with them (GROWTH_RULE)
    grown = grown_households(output_json(state, "block3"))
    scale = {y: grown[min(y, len(grown)) - 1] for y in years} if grown else {}
    if grown:
        by_year_households = dict.fromkeys(years, households)
    ent_on = result.parameters["household_entrepreneurs"].value is True
    # Household entrepreneurs are a share of the users (half by default), not lever 2's share of
    # connected households, which stays 0%; an explicit switch off sets none. They come from the
    # shop-like places alone: see below
    ent_share = float(p["household_entrepreneur_share"].value) if ent_on else 0.0
    counts = rule.counts(
        by_year_households,
        float(rates[bundle]),
        years,
        len(found),
        ent_share,
        float(result.parameters["logistic_years"].value),
    )
    shapes = {r["activity_id"]: r for r in preview["loads"]}
    cases = {r["activity_id"]: r for r in preview["business_cases"]}
    candidates = {r["activity_id"]: r for r in preview["candidates"]}
    twin = twin_table(state)
    keep = potential_customers(twin)
    # Public facilities and existing businesses already carry their own loads.
    keep &= np.isin(twin.column("class"), ["residential", "commercial"])
    ids = twin.column("id").astype(str)[keep]
    lon = twin.column("lon").astype(float)[keep]
    lat = twin.column("lat").astype(float)[keep]
    cells = np.asarray(surface["cells"])
    cell_xy = np.column_stack(project_xy(cells[:, 0], cells[:, 1], "EPSG:4326", state.aoi.crs))
    building_xy = np.column_stack(project_xy(lon, lat, "EPSG:4326", state.aoi.crs))
    nearest = cKDTree(cell_xy).query(building_xy)[1] if len(ids) else np.zeros(0, dtype=int)
    occupied = {str(ld.building_id) for ld in found if ld.building_id is not None}
    # v2's resource-sized candidates, as a run with the population plan off places them, stay beside
    # the plan: outside its total, and no business of the plan on their buildings (a pump's on the
    # field edge, a mill's)
    machines, machine_info = kept_machines(state, result)
    occupied |= {str(ld.building_id) for ld in machines if ld.building_id is not None}
    printed = MACHINES_VERSION if machines else rule.CODE_VERSION
    surface["code_version"] = printed
    locations: dict[str, list[tuple[str, float]]] = {}
    weights: dict[str, float] = {}
    for act, candidate in candidates.items():
        weight = cat.f(act, "units_per_1000_households", bundle)
        if not candidate["gates_passed"] or weight <= 0 or act not in shapes:
            continue
        if pkg and act in bricks.OUT_OF_SPLIT:
            continue  # the press is placed by demand, the barber is the hair salon's
        scores = np.asarray(surface["activities"][act]["score"])[nearest]
        locations[act] = [(str(bid), float(score)) for bid, score in zip(ids, scores, strict=True)]
        weights[act] = weight
    # every added user is placed; each year the household entrepreneurs then take the
    # shop-like places among its added ones, and every other place keeps its business
    # the package's fix 2: a found business holds its type's seat in the split
    held: Counter[str] | None = None
    if pkg:
        from gisele.core.block4.v2.engine import V0_TO_V2

        held = Counter(bricks.v2_type(ld.type_id, V0_TO_V2) for ld in found)
    order = rule.allocate(
        weights,
        locations,
        max(c["added"] for c in counts.values()),
        occupied,
        held,
    )
    dropped = set(p["productive_dropped_placements"].value)
    index_of = {bid: i for i, bid in enumerate(ids)}
    uids = [f"population:{act}:{ids[index_of[building]]}" for act, building in order]
    act_of = dict(zip(uids, (act for act, _ in order), strict=True))
    roles: dict[str, tuple[set[str], set[str]]] = {}
    for y, c in counts.items():
        home_ids, firm_ids = rule.split(list(act_of.items()), c["added"], c["half"], dropped)
        roles[y] = set(home_ids), set(firm_ids)
    placed: list[dict[str, Any]] = []
    loads = []
    used: Counter[str] = Counter()
    for (act, building), uid in zip(order, uids, strict=True):
        i = index_of[building]
        used[act] += 1
        candidate, shape = candidates[act], shapes[act]
        active = [int(y) for y, (_, firms) in roles.items() if uid in firms]
        home_years = [int(y) for y, (home_set, _) in roles.items() if uid in home_set]
        score = surface["activities"][act]["score"][int(nearest[i])]
        placed.append(
            {
                "id": uid,
                "activity_id": act,
                "building_id": str(ids[i]),
                "cell": int(nearest[i]),
                "score": score,
                "years": active,
                # the years this shop-like place is a household entrepreneur's home with a
                # shop: no business load of its own, no extra meter
                "entrepreneur_years": home_years,
                "kept": uid not in dropped,
                "lon": float(lon[i]),
                "lat": float(lat[i]),
            }
        )
        if uid in dropped or not active:
            continue
        loads.append(
            ProductiveLoad(
                id=uid,
                type_id=act,
                type_name=candidate["name"],
                status="candidate_v2",
                building_id=str(ids[i]),
                lon=float(lon[i]),
                lat=float(lat[i]),
                rated_kw=float(cases[act]["peak_kw"]),
                daily_kwh_year1=float(shape["daily_kwh"]) if 1 in active else 0.0,
                three_phase=cat.text(act, "three_phase") == "yes",
                genset_probability=0.0,
                litres_per_day_if_genset=0.0,
                revealed_wtp_usd_day_if_genset=0.0,
                tag=Tag.PROXY,
                rule=f"Population envelope, {rates[bundle]:g} per 100 households; "
                f"{candidate['group']} activity; suitability {score:.4f}, "
                f"{surface['activities'][act]['rule']}; {rule.NOTE}",
            )
        )
    bricks_record: dict[str, Any] | None = None
    if pkg:
        taken = occupied | {str(building) for _, building in order}
        found_presses = (held or Counter()).get(bricks.PRESS, 0)
        press_loads, press_days, press_season, bricks_record = _presses(
            state, result, preview, surface, cat, twin, ids, lon, lat, building_xy, nearest,
            taken, households, series, years, found_presses,
        )  # fmt: skip
        if press_loads:
            # beside the plan as the machines are: every year, one each, outside its total
            machines = [*machines, *press_loads]
            info = dict(machine_info) if machine_info else {}
            info["by_activity"] = {**(info.get("by_activity") or {}), **press_days}
            info["day_kw"] = sum(info["by_activity"].values(), np.zeros(24))
            info["spread"] = dict(info.get("spread") or {})
            info["season"] = {**(info.get("season") or {}), **press_season}
            machine_info = info
        printed = PACKAGE_VERSION
        surface["code_version"] = printed
    days: dict[str, dict[str, np.ndarray]] = {}
    ent: dict[str, np.ndarray] = {}
    one_entrepreneur = np.asarray(result.hourly_per_entrepreneur or np.zeros(24), dtype=float)
    load_days = {
        row["id"]: {
            str(y): np.asarray(shapes[row["activity_id"]]["kw"]) * (y in row["years"])
            for y in years
        }
        for row in placed
    }
    for yt in result.by_year:
        y = str(yt.year)
        days[y] = {
            act: sum(
                (load_days[row["id"]][y] for row in placed if row["activity_id"] == act),
                np.zeros(24),
            )
            for act in used
        }
        homes, firms = roles[y]
        tally = counts[y]
        tally["entrepreneurs"] = len(homes)
        tally["candidates"] = len(firms)
        # the year's kept shop-like places, the entrepreneurs' ceiling
        tally["shop_like"] = sum(act_of[uid] in rule.SHOP_LIKE for uid in homes | firms)
        tally["unplaced"] = tally["added"] - tally["entrepreneurs"] - tally["candidates"]
        tally["users"] = sum(tally[k] for k in ("found", "entrepreneurs", "candidates"))
        tally["businesses"] = tally["found"] + tally["candidates"]
        if machines:
            # beside the plan's total, every year: users and businesses count them too
            tally["machines"] = len(machines)
            tally["users"] += len(machines)
            tally["businesses"] += len(machines)
        # each household entrepreneur draws lever 2's small-type day, block 4's own
        ent[y] = one_entrepreneur * tally["entrepreneurs"]
        if grown:
            days[y] = {act: day * scale[yt.year] for act, day in days[y].items()}
            ent[y] = ent[y] * scale[yt.year]
    if grown:
        load_days = {
            uid: {y: day * scale[int(y)] for y, day in by.items()} for uid, by in load_days.items()
        }
    record = {
        "code_version": printed,
        "tag": p["productive_users_per_100_households"].tag.value,
        "sources": list(rule.SOURCES),
        "note": rule.NOTE,
        "rates": rates,
        # the parameter's sourced default, which the page states as the reference range
        "reference_rates": rule.PARAMS["productive_users_per_100_households"].value,
        "bundle": bundle,
        "rate": rates[bundle],
        "households": households,
        "households_by_year": {str(y): h for y, h in by_year_households.items()},
        "target_year": rule.TARGET_YEAR,
        "population": b2["summary"]["persons"],
        "household_size": b2["household_size"],
        "household_source": b2["summary"]["households"],
        "household_entrepreneurs": ent_on,
        "entrepreneur_share": ent_share,
        # Where they come from, and any cap
        "shop_like": sorted(rule.SHOP_LIKE),
        "entrepreneurs_note": rule.SHOPS_LINE,
        "entrepreneurs_cap": rule.cap_note(counts),
        "by_year": counts,
        "placements": placed,
        "community_type": preview["archetypes"],
        "mix_weights": weights,
        "mix_sources": {a: cat.params[(a, "units_per_1000_households")].source for a in weights},
        "ramp": {
            "full_by": result.parameters["logistic_years"].value,
            "tag": "D",
            "note": "Existing logistic uptake scenario, 95% by full_by; only additional "
            "users ramp, toward year 5's target, which year 5 meets; from year 5 the target "
            "follows each year's households. Whole users rounded half up. Found businesses stay.",
        },
        "limitations": [
            "The activity mix and spatial scores are proxies requiring field review.",
            "One additional business per eligible building is a D capacity assumption.",
            "Activities without a catalogue household density are not extrapolated.",
            "Unplaceable users are reported, never silently added to demand.",
        ],
    }
    if pkg:
        record["package"] = {
            "switch": bricks.SWITCH,
            "source": bricks.OWNER,
            "code_version": bricks.CODE_VERSION,
            "found_held": dict(sorted((held or Counter()).items())),
            "merged": {"barber": "hair_salon", "name": bricks.MERGED_NAME},
            "out_of_split": sorted(bricks.OUT_OF_SPLIT),
            "carpentry": bricks.CARPENTRY_SOURCE,
            "cap": "every activity's hourly day within its rated power",
        }
        record["bricks"] = bricks_record
    if grown:
        record["growth"] = {"rule": GROWTH_RULE, "by_year": {str(y): s for y, s in scale.items()}}
    if machines:
        record["machines"] = {
            "note": MACHINES_NOTE,
            "source": MACHINES_RULING,
            "count": len(machines),
            "by_activity": dict(sorted(Counter(ld.type_id for ld in machines).items())),
            "ids": [ld.id for ld in machines],
        }
    return Plan(loads, preview, surface, record, days, ent, load_days, machines, machine_info)


def record_classes(plan: Plan, result: Any) -> None:
    """Store the final class ledger after finance; seasonality preserves annual energy."""
    for y, row in plan.record["by_year"].items():
        groups = result.hourly_by_group[y]
        classes = {
            "found": np.asarray(result.hourly_found[y]),
            "candidates": sum(
                (np.asarray(v) for k, v in groups.items() if k.startswith("candidate, ")),
                np.zeros(24),
            ),
            "household_entrepreneurs": np.asarray(result.hourly_new_entrepreneurs[y]),
        }
        if "appliance finance" in groups:
            classes["appliance_finance"] = np.asarray(groups["appliance finance"])
        row["daily_by_class_kw"] = {k: v.tolist() for k, v in classes.items()}
        row["kwh_by_class"] = {k: float(v.sum()) * 365 for k, v in classes.items()}
        row["active_ids"] = [r["id"] for r in plan.record["placements"] if int(y) in r["years"]]
        row["entrepreneur_ids"] = [
            r["id"] for r in plan.record["placements"] if int(y) in r["entrepreneur_years"]
        ]


def finance_extra(before: Any, after: Any) -> tuple[dict[str, dict[str, float]], set[str]]:
    """Actual per-unit annual uplift, including units that first open after year one."""
    from gisele.core.block4.v2.engine import V0_TO_V2

    extra: dict[str, dict[str, float]] = {}
    financed = set()
    for ld in before.loads:
        act = ld.type_id if ld.status == "candidate_v2" else V0_TO_V2.get(ld.type_id, ld.type_id)
        key = f"candidate:{act}" if ld.status == "candidate_v2" else f"found:{act}"
        for y, day in before.hourly_loads.get(ld.id, {}).items():
            delta = np.asarray(after.hourly_loads[ld.id][y]) - np.asarray(day)
            energy = float(delta.sum()) * 365
            if energy > 0:
                financed.add(act)
                row = extra.setdefault(y, {})
                row[key] = row.get(key, 0.0) + energy
    return extra, financed


def first_years(state: Any) -> dict[str, int]:
    """The first year each of the plan's businesses runs; the others run from year 1."""
    if not rule.is_on(state.params.assumptions):
        return {}
    record = json.loads(state.results["block4"].files[FILE])
    return {r["id"]: min(r["years"]) for r in record["placements"] if r["years"]}


def active_loads(state: Any, loads: list[dict[str, Any]], year: int) -> list[dict[str, Any]]:
    """The network reads the same yearly unit selection as energy and billing."""
    if not rule.is_on(state.params.assumptions):
        return loads
    record = json.loads(state.results["block4"].files[FILE])
    active = {r["id"]: year in r["years"] for r in record["placements"]}
    kept = [ld for ld in loads if active.get(ld["id"], True)]
    growth = (record.get("growth") or {}).get("by_year") or {}
    if not growth:
        return kept
    # The businesses each one stands for; v2's resource-sized machines stay one
    units = float(growth[str(min(year, max(int(y) for y in growth)))])
    machines = set((record.get("machines") or {}).get("ids") or [])
    return [ld if ld["id"] in machines else {**ld, "units": units} for ld in kept]
