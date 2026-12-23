"""Productive use v2 sized into the run.

Block 4 stays the one door productive load goes through: its loads, its per-year totals and
its hourly day feed block 7's customers, the 8760 blocks 6 and MicroGridsPy size on, and
block 9's productive bills. With `productive_v2` on, this module rewrites block 4's result:

- "on" (the default): the activities found on the ground (block 4's loads that are
  existing, surveyed, pinned or an anchor) plus the v2 candidates that pass their gates and
  score in the strong band, one unit each (the central uptake); block 4's modelled
  expected loads and new entrepreneurs leave.
- "found_only": the found activities alone, a sensitivity line.
- "none": no productive load, a sensitivity line.

The household-entrepreneur switch (block 4's `household_entrepreneurs`, off by default) brings block
4's new micro-entrepreneurs back on top of "on" or "found_only": lever 2's share of connected
households, by year, with their hourly day on the small types' profiles. They are households already
connected, so block 9 counts no extra connection for them, and block 7 spreads their load over the
connected households as it does with v2 off. Off, the result is the one before the switch.

The productive seasonality switch (block 4's `productive_seasonality`) keeps each business's year of
energy but moves it into the harvest: each found type and each strong candidate whose activity
follows the harvest in v2's catalogue takes v2's monthly factors for the site's zone of FEWS NET's
calendar, which the run's 8760 applies by month (`gisele.core.block4.season`). Off, nothing here
runs.

With v2 "on" the run stores each activity's business case beside block 4's output
(`business_cases.json`), in parts that don't move with the tariff, and the kWh by activity and year
the run sizes on, so any reader prices each case and each activity's bill at the tariff the user is
billed (`gisele.api.productive_cases`). Nothing block 4 outputs moves.

Each candidate is a customer on its placed point's building (or the nearest building block 7
routes), with the hourly shape of its central business case. The found loads keep block 4's
own hourly day for them, year by year (its `hourly_found`: existing typed and untyped users,
pins and anchors, without the expected baseline and the new entrepreneurs). The v2 engine
prices at the run's offer tariff: inside the run the verdict tariff does not exist yet.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from typing import Any

import numpy as np

from gisele.api.productive_population import Plan
from gisele.core import canonical
from gisele.core.block4.productive import (
    DAY_END,
    DAY_START,
    ProductiveLoad,
    YearTotals,
    daily_by_activity,
)
from gisele.core.block4.productive import (
    IRRIGATION_OUTPUT_VERSION as BLOCK4_VERSION,
)
from gisele.core.types import AOI, Band, Tag, Value

# what places a placement on the ground, kept out of the business cases file
PLACE_KEYS = frozenset({"building_id", "lat", "lon", "geometry", "x", "y"})


def without_places(record: dict[str, Any]) -> dict[str, Any]:
    """The population plan's record as the business cases file carries it: the placements without
    the building or coordinates that place them (the population plan's own file keeps those)."""
    return {
        **record,
        "placements": [
            {k: v for k, v in r.items() if k not in PLACE_KEYS}
            for r in record.get("placements") or []
        ],
    }


# block 4's statuses that are activities found on the ground or given by the user
FOUND = ("existing", "existing_untyped", "surveyed", "pinned", "anchor")
STRONG_SCORE = 0.75
# units of each strong candidate a site takes: the central uptake, a default
UNITS_PER_CANDIDATE = 1
WIRING_VERSION = "7"
# the activities whose case is many units that each serve a share of the area: an irrigation case
# sizes `count_supported` pumps over the irrigable cropland within 1 km of perennial water. Placed,
# it is one pump to a building, each its own connection, on the potential customers nearest the
# field-edge point and within `SPREAD_REACH_M` of it, nearest first, up to the case's pump count;
# each pump is the case's per-pump rating (its `rated_kw`, peak over pumps) and its share of the
# day. The area the placed pumps cannot reach is not served, and the note says so. Before, the whole
# case was one load on the one building nearest the point
SPREAD = ("irrigation_pump",)
# the reach of the field edge: the case's own cropland is the area within 1 km of perennial
# water (`business.irrigation`), so a pump stands within 1 km of the edge (a proxy, tag P)
SPREAD_REACH_M = 1000.0
# the file the cases are stored in, beside block 4's output
CASES_FILE = "business_cases.json"
# the activities that run only on their case's own days, in the dry season: an irrigation case sizes
# its energy over `days_year` days (150 by default) at its daily kWh, which block 4 had repeated on
# all 365. Its candidate's day is now the year's
# average, and with productive seasonality on its days are the `days_year` days that end the day
# before the site's calendar zone starts planting (FEWS NET; the case carries no months and no
# rainfall reaches block 4), at the case's daily kWh on each
DRY_SEASON = ("irrigation_pump",)
# the calendar where the site's own has no planting months: Zambezia's (FEWS NET, central
# zone), a proxy named in the note
SEASON_FALLBACK_PROVINCE = "Zambezia"
# what the irrigation points are called beside the connections: each placed pump's meter stays in
# the design, the costs and the load, but is not a connection behind the grant per connection, the
# take-up or any per-connection comparison
POINTS_LABEL = "irrigation points on field-edge buildings"
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")  # fmt: skip


def irrigation_season(days: float, calendar: Mapping[str, Any]) -> dict[str, Any]:
    """An irrigation case's `days` days, ending the day before the calendar's first planting
    month, as twelve monthly factors: each month's share of its days in the season. The
    season's year is the case's days x its daily kWh, at its daily kWh on each full month."""
    from gisele.core.block4.season import MONTH_DAYS

    n = min(max(round(float(days)), 1), 365)
    first = int(calendar["planting_months"][0])
    end = int(MONTH_DAYS[: first - 1].sum())  # day of the year (from 0) planting starts
    on = np.arange(end - n, end) % 365
    month_of = np.repeat(np.arange(12), MONTH_DAYS)
    counts = np.bincount(month_of[on], minlength=12)
    starts = np.r_[0, np.cumsum(MONTH_DAYS)[:-1]]

    def date(d: int) -> str:
        m = int(month_of[d])
        return f"{d - int(starts[m]) + 1} {MONTHS[m]}"

    return {
        "days": n,
        "factors": [float(c) / float(md) for c, md in zip(counts, MONTH_DAYS, strict=True)],
        "first_day": date(int(on[0])),
        "last_day": date(int(on[-1])),
        "planting_months": list(calendar["planting_months"]),
        "zone": calendar.get("zone"),
        "province": calendar.get("province"),
    }


def machine_working_days(result: Any) -> bool:
    """Whether block 4's `machine_working_days` is on, as block 4 resolved it (reported only when
    on)."""
    v = (result.parameters or {}).get("machine_working_days")
    return bool(v.value) if isinstance(v, Value) else False


def _year_share(case: Mapping[str, Any]) -> float:
    """What a case's year is of its day repeated 365 times: 300 / 365 for a mill, 1 where the
    case's day is already the year's average (a service's). From the case's own two energies,
    never its `days_year` input, which a service's day already carries."""
    daily, year = float(case.get("daily_kwh") or 0.0), float(case.get("kwh_year") or 0.0)
    return min(year / (daily * 365.0), 1.0) if daily > 0 and year > 0 else 1.0


def _case_days(case: Mapping[str, Any]) -> float:
    """A case's days a year: its `days_year` input, else its year over its day."""
    for line in case.get("inputs") or []:
        if isinstance(line, Mapping) and line.get("name") == "days_year":
            v = line.get("value")
            if isinstance(v, Mapping):
                v = v.get("value")
            if v is not None:
                return float(v)
    daily, year = float(case.get("daily_kwh") or 0.0), float(case.get("kwh_year") or 0.0)
    return year / daily if daily > 0 and year > 0 else 365.0


def _season_calendar(state: Any, out: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
    """The calendar the dry season reads (v2's for the site), and whether it is Zambezia's
    in its place (the site's has no planting months)."""
    from gisele.api import productive_v2 as pv

    calendar = dict(out.get("calendar") or {})
    if calendar.get("planting_months"):
        return calendar, False
    return pv.calendar_for(state.data.ctx, state.aoi, SEASON_FALLBACK_PROVINCE), True


def v2_digest(ctx: Any, aoi: AOI) -> str:
    """Productive use v2's datasets (its own catalogue namespace), its package tables and
    its code version: what a run with v2 on reads beyond the shared catalogue."""
    from gisele.api.productive_v2 import v2_catalogue
    from gisele.core.block4.v2 import CODE_VERSION
    from gisele.data import adapters

    rows = [
        (e.dataset_id, e.version, e.iso3 or "", e.checksum or "")
        for e in v2_catalogue(ctx).entries
        if not e.superseded_by and (e.iso3 in (None, aoi.iso3))
    ]
    rows += [(t.id, t.version, "package", "") for t in adapters.PRODUCTIVE_V2_TABLES]
    rows.append(("code", CODE_VERSION, "", ""))
    rows.append(("wiring", WIRING_VERSION, "", ""))
    return canonical.digest(sorted(rows))


def _band(x: float) -> Band:
    return Band(p10=x, p50=x, p90=x)


def _nearest_building(state: Any, lon: float, lat: float) -> tuple[str | None, float, float]:
    """The building block 7 routes nearest a point (a candidate placed on a road, a shore or
    a field edge), so the candidate is a customer the network reaches."""
    from gisele.api.network_run import potential_customers
    from gisele.api.runner import twin_table

    t = twin_table(state)
    if not len(t):
        return None, lon, lat
    keep = potential_customers(t)
    if not keep.any():
        return None, lon, lat
    ids = t.column("id").astype(str)[keep]
    x = t.column("lon").astype(float)[keep]
    y = t.column("lat").astype(float)[keep]
    k = int(np.argmin((x - lon) ** 2 + ((y - lat) * 1.0) ** 2))
    return str(ids[k]), float(x[k]), float(y[k])


def _field_edge_buildings(
    state: Any, lon: float, lat: float, n: int
) -> list[tuple[str, float, float]]:
    """Up to `n` buildings for a spread case's pumps: the potential customers block 7 routes
    nearest the field-edge point and within `SPREAD_REACH_M` of it, nearest first (ties by
    id), one pump to a building."""
    from gisele.api.network_run import potential_customers
    from gisele.api.runner import twin_table

    t = twin_table(state)
    if not len(t):
        return []
    keep = potential_customers(t)
    if not keep.any():
        return []
    ids = t.column("id").astype(str)[keep]
    x = t.column("lon").astype(float)[keep]
    y = t.column("lat").astype(float)[keep]
    dx = (x - lon) * 111_320.0 * np.cos(np.radians(lat))
    dy = (y - lat) * 110_574.0
    d = np.hypot(dx, dy)
    near = np.flatnonzero(d <= SPREAD_REACH_M)
    order = near[np.lexsort((ids[near], d[near]))][:n]
    return [(str(ids[k]), float(x[k]), float(y[k])) for k in order]


def _n_candidates(cands: list[ProductiveLoad], spread: dict[str, dict[str, Any]]) -> int:
    """The candidates, a spread case counted once however many pumps it placed (each pump is its own
    load and connection): without a spread case, `len(cands)` as before."""
    pumps = sum(1 for ld in cands if ld.type_id in spread)
    return len(cands) - pumps + sum(1 for a in spread if any(ld.type_id == a for ld in cands))


def _three_phase_kw(result: Any) -> float:
    """Block 4's own threshold for a three-phase motor (`three_phase_kw`)."""
    v = (result.parameters or {}).get("three_phase_kw")
    x = v.value if isinstance(v, Value) else None
    return float(x) if isinstance(x, (int, float)) else 5.0


def v2_candidates(state: Any, result: Any) -> tuple[list[ProductiveLoad], dict[str, Any], dict]:
    """The strong candidates as block 4 loads, their hourly day (kW), and the v2 result."""
    from gisele.api import productive_v2 as pv
    from gisele.api.runner import household_size_of
    from gisele.core.block4 import bricks, business_sources
    from gisele.core.pins import Pin

    data = state.data
    twin_bytes = state.results["block2"].files["buildings.parquet"]
    b4_bytes = result.model_dump_json().encode()
    ratio = float(state.params.assumptions.get("block9.productive_tariff_ratio", 1.0))
    province = _province(state)
    pins = tuple(p for p in state.params.pins if isinstance(p, Pin))
    out = pv.compute(
        data.ctx,
        state.aoi,
        state.card.site_id,
        twin_bytes,
        b4_bytes,
        pins,
        {},
        seed=state.params.seed,
        verdict_tariffs=None,
        productive_tariff_ratio=ratio,
        province=province,
        household_size=household_size_of(state),
        package=bricks.is_on(state.params.assumptions),
        bp3=business_sources.is_on(state.params.assumptions),
    )
    cat, _, _ = pv.tables(data.ctx)
    shapes = {ld["activity_id"]: ld for ld in out.get("loads", [])}
    cases = {c["activity_id"]: c for c in out.get("business_cases", [])}
    loads: list[ProductiveLoad] = []
    day = np.zeros(24)
    by_activity: dict[str, np.ndarray] = {}
    spread: dict[str, dict[str, Any]] = {}
    season: dict[str, dict[str, Any]] = {}
    working_days = machine_working_days(result)
    for c in out.get("candidates", []):
        act = c["activity_id"]
        if not c.get("gates_passed") or float(c.get("score") or 0.0) < STRONG_SCORE:
            continue
        shape = shapes.get(act)
        if shape is None or float(shape.get("daily_kwh") or 0.0) <= 0:
            continue
        p = c.get("placement") or {}
        bid = p.get("building_id")
        lon, lat = p.get("lon"), p.get("lat")
        if bid is None and lon is not None and lat is not None:
            bid, lon, lat = _nearest_building(state, float(lon), float(lat))
        kw = np.asarray(shape["kw"], dtype=float)
        case = cases.get(act, {})
        pumps = int(float(case.get("count_supported") or 1))
        peak_day = float(kw.max())  # a load's rating reads its working day, not the year's
        if act in DRY_SEASON:
            # the case's own days only: the day is the year's average, and the seasonal part puts
            # the case's daily kWh on its days
            calendar, fallback = _season_calendar(state, out)
            days = _case_days(case)
            season[act] = {**irrigation_season(days, calendar), "fallback": fallback,
                           "daily_kwh": float(shape["daily_kwh"])}  # fmt: skip
            kw = kw * (season[act]["days"] / 365.0)
        elif working_days:
            # The year's average day, so the load's year is the case's
            kw = kw * _year_share(case)
        if act in SPREAD and pumps > 1 and p.get("lon") is not None and p.get("lat") is not None:
            # One pump to a building over the field edge, each its own connection
            sites = _field_edge_buildings(state, float(p["lon"]), float(p["lat"]), pumps)
            rated = round(float(case.get("peak_kw") or peak_day) / pumps, 4)
            three = cat.text(act, "three_phase") == "yes" or rated >= _three_phase_kw(result)
            for i, (sbid, slon, slat) in enumerate(sites):
                loads.append(
                    ProductiveLoad(
                        id=f"v2:{act}:0:{i}",
                        type_id=act,
                        type_name=str(c.get("name", act)),
                        status="candidate_v2",
                        building_id=sbid,
                        lon=slon,
                        lat=slat,
                        rated_kw=rated,
                        daily_kwh_year1=float(shape["daily_kwh"]) / pumps,
                        three_phase=three,
                        genset_probability=0.0,
                        litres_per_day_if_genset=0.0,
                        revealed_wtp_usd_day_if_genset=0.0,
                        tag=Tag.DEFAULT,
                        rule=f"productive use v2 candidate, score {float(c['score']):.2f} "
                        f"(strong band, at least {STRONG_SCORE:g}), one of the case's {pumps} "
                        f"pumps, on the building {i + 1} nearest the field edge within "
                        f"{SPREAD_REACH_M:g} m",
                    )
                )
            share = kw * (len(sites) / pumps)
            day += share
            by_activity[act] = by_activity.get(act, np.zeros(24)) + share
            area = float(case.get("production") or 0.0)
            spread[act] = {
                "pumps": pumps,
                "placed": len(sites),
                "rated_kw": rated,
                "three_phase": three,
                "area_ha": round(area, 3),
                "area_served_ha": round(area * len(sites) / pumps, 3),
            }
            continue
        for u in range(UNITS_PER_CANDIDATE):
            loads.append(
                ProductiveLoad(
                    id=f"v2:{act}:{u}",
                    type_id=act,
                    type_name=str(c.get("name", act)),
                    status="candidate_v2",
                    building_id=bid,
                    lon=lon,
                    lat=lat,
                    rated_kw=float(case.get("peak_kw") or peak_day),
                    daily_kwh_year1=float(shape["daily_kwh"]),
                    three_phase=cat.text(act, "three_phase") == "yes",
                    genset_probability=0.0,
                    litres_per_day_if_genset=0.0,
                    revealed_wtp_usd_day_if_genset=0.0,
                    tag=Tag.DEFAULT,
                    rule=f"productive use v2 candidate, score {float(c['score']):.2f} "
                    f"(strong band, at least {STRONG_SCORE:g}), placed by the "
                    f"{p.get('rule', 'centre of gravity')} rule",
                )
            )
            day += kw
            by_activity[act] = by_activity.get(act, np.zeros(24)) + kw
    return (
        loads,
        {"day_kw": day, "by_activity": by_activity, "spread": spread, "season": season},
        out,
    )


# The population plan counts the small businesses from the population, and v2's candidates sized
# from the cropland, the harvest, the fish or the water stay beside them, outside the household
# total
MACHINES_RULING = "docs/methods/05-productive-use.md"
# the catalogue parameter the population plan counts by: an activity with it is a small business the
# population plan places from the households; one without it only v2 places. In catalogue v2.2 that
# is 20 activities: 15 sized from the cropland, the harvest, the fish, the livestock, the forest, a
# mine or the water (the mills, hullers, dryers, graters, cold rooms, ice makers, water kiosks,
# irrigation pumps and the rest), and five services v2 sizes from people or sites (guest house,
# school ICT, street lighting, telecom tower, vaccine fridge)
HOUSEHOLD_DENSITY = "units_per_1000_households"


def v2_only(cat: Any, act: str) -> bool:
    """Whether only v2 places `act` (no household density in the catalogue), so the population plan
    never counts it and keeps v2's own candidate beside its plan."""
    return (act, HOUSEHOLD_DENSITY) not in cat.params


def found_activities(result: Any) -> set[str]:
    """The v2 activities of block 4's found businesses (`FOUND`, by `V0_TO_V2`): the population
    plan's side of the check, since each found business counts in its household total."""
    from gisele.core.block4.v2.engine import V0_TO_V2

    return {V0_TO_V2.get(ld.type_id, ld.type_id) for ld in result.loads if ld.status in FOUND}


def kept_machines(state: Any, result: Any) -> tuple[list[ProductiveLoad], dict[str, Any]]:
    """v2's strong candidates of the activities only v2 places (`v2_only`: the mills, hullers,
    dryers, graters, cold rooms, ice makers, water kiosks, irrigation pumps and the rest, and the
    five services v2 sizes from people or sites), exactly as a run with the population plan off
    places them, with their day by activity, spread and season. With the population plan on they
    stay beside the population plan's small businesses.

    No activity is counted twice in a study: the population plan places only the activities with a
    household density, so its placements share none with this list; and an activity the study
    already has as a found business, which counts on the population plan's side, is left out of it,
    the found ones kept (beside which v2 placed a sixth)."""
    from gisele.api import productive_v2 as pv

    cat, _, _ = pv.tables(state.data.ctx)
    loads, info, _ = v2_candidates(state, result)
    found = found_activities(result)
    kept = [ld for ld in loads if v2_only(cat, ld.type_id) and ld.type_id not in found]
    acts = {ld.type_id for ld in kept}
    by_activity = {a: v for a, v in info["by_activity"].items() if a in acts}
    return kept, {
        "day_kw": sum(by_activity.values(), np.zeros(24)),
        "by_activity": by_activity,
        "spread": {a: v for a, v in info["spread"].items() if a in acts},
        "season": {a: v for a, v in info["season"].items() if a in acts},
    }


def machines_note(machines: list[ProductiveLoad], info: Mapping[str, Any]) -> str:
    """The productive_v2 note's words for the machines kept beside the population plan's plan."""
    spread = info.get("spread") or {}
    acts = sorted({ld.type_id for ld in machines})
    note = (
        f"; v2's own candidates kept beside the population plan, outside its "
        f"household total: "
        f"{_n_candidates(machines, spread)} in the strong band ({', '.join(acts)})"
    )
    for act, sp in sorted(spread.items()):
        note += (
            f"; {act}: {sp['placed']} of the case's {sp['pumps']} pumps placed, one a "
            f"building within {SPREAD_REACH_M:g} m of the field edge"
        )
    for act, se in sorted((info.get("season") or {}).items()):
        note += f"; {act}: {season_words(se)}"
    return note


def season_words(se: Mapping[str, Any]) -> str:
    """The dry season in the parameters' note."""
    if se.get("kind") == "bricks":
        return str(se["words"])
    where = (
        f"Zambezia's calendar (FEWS NET, {se.get('zone')} zone), the site's having no planting "
        "months"
        if se.get("fallback")
        else f"the site's calendar zone (FEWS NET, {se.get('zone')})"
    )
    months = ", ".join(MONTHS[m - 1] for m in se["planting_months"])
    return (
        f"its case's {se['days']} days a year only, {se['first_day']} to {se['last_day']}, "
        f"the days before planting ({months}) in {where}, at the case's "
        f"{float(se['daily_kwh']):.2f} kWh on each full month's days, "
        f"{float(se['daily_kwh']) * se['days']:,.0f} kWh a year where it had run every day "
        ""
    )


def irrigation_points(
    cands: list[ProductiveLoad], season: Mapping[str, Any]
) -> dict[str, Any] | None:
    """The placed irrigation pumps: each one's meter stays in the design, the costs and the load,
    and is counted here apart from the connections. None where no irrigation case is placed, so such
    a run keeps its bytes."""
    n = sum(1 for ld in cands if ld.type_id in DRY_SEASON)
    if not n:
        return None
    return {
        "points": n,
        "label": f"{n} {POINTS_LABEL}",
        "rule": "each placed irrigation pump's meter is in the network, the costs and the "
        "load, and not a connection behind the grant per connection, the take-up or any "
        "per-connection comparison",
        "activities": sorted({ld.type_id for ld in cands if ld.type_id in DRY_SEASON}),
        "season": {
            a: {k: v for k, v in se.items() if k != "factors"}
            for a, se in season.items()
            if a in DRY_SEASON
        },
    }


def _province(state: Any) -> str | None:
    """The site's province, which picks its zone of the harvest calendar."""
    prov = getattr(state.card, "province", None)
    province = getattr(prov, "value", None) if prov is not None else None
    return str(province) if province else None


def household_entrepreneurs(result: Any) -> bool:
    """Whether the household-entrepreneur switch is on, as block 4 resolved it."""
    v = (result.parameters or {}).get("household_entrepreneurs")
    return bool(v.value) if isinstance(v, Value) else False


def productive_seasonality(result: Any) -> bool:
    """Whether the productive seasonality switch is on, as block 4 resolved it (block 4
    reports the switch only when it is on)."""
    v = (result.parameters or {}).get("productive_seasonality")
    return bool(v.value) if isinstance(v, Value) else False


def seasonal_parts(
    state: Any,
    found_by_type: dict[str, dict[str, Any]],
    candidates: dict[str, np.ndarray],
    years: list[str],
    candidates_by_year: dict[str, dict[str, np.ndarray]] | None = None,
    dry: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    """The parts of the productive day that follow the harvest: each found type (by v2's activity
    for it) and each strong candidate whose activity has a harvest-linked seasonality in v2's
    catalogue, with its day by year and v2's monthly factors for the site's zone of the calendar;
    the calendar; and the parts' names. With lever 3 on a kept candidate's day changes by year:
    `candidates_by_year`. A candidate in `dry` (its dry season, `irrigation_season`) takes its
    season's factors."""
    from gisele.api import productive_v2 as pv
    from gisele.core.block4.v2.business import seasonality
    from gisele.core.block4.v2.engine import V0_TO_V2

    ctx = state.data.ctx
    cat, _, _ = pv.tables(ctx)
    calendar = pv.calendar_for(ctx, state.aoi, _province(state))
    named: list[tuple[str, str | None, dict[str, Any]]] = [
        (f"found:{tid}", V0_TO_V2.get(tid), days) for tid, days in sorted(found_by_type.items())
    ]
    named += [
        (
            f"v2:{act}",
            act,
            dict.fromkeys(years, kw)
            if candidates_by_year is None
            else {y: candidates_by_year[y][act] for y in years},
        )
        for act, kw in candidates.items()
    ]
    parts: list[dict[str, Any]] = []
    names: list[str] = []
    for pid, act, days in named:
        if act is None or act not in cat.activities:
            continue
        if pid.startswith("v2:") and act in (dry or {}):
            parts.append({"id": pid, "activity": act, "day": days,
                          "factors": list((dry or {})[act]["factors"])})  # fmt: skip
            names.append(f"{cat.activities[act].name.split(' (')[0].lower()} ({pid})")
            continue
        factors, _why = seasonality(cat, act, calendar)
        if not factors:
            continue  # no harvest link, or no calendar for the place: it keeps its day
        parts.append({"id": pid, "activity": act, "day": days, "factors": factors})
        names.append(f"{cat.activities[act].name.split(' (')[0].lower()} ({pid})")
    return parts, calendar, names


def _season_note(
    parts: list[dict[str, Any]],
    calendar: dict[str, Any],
    names: list[str],
    hourly: dict[str, np.ndarray],
    y5: str,
) -> str:
    """What the switch did, for its row in block 4's parameters."""
    from gisele.core.block4.season import year_8760

    if not calendar.get("harvest_months"):
        return "on, but no harvest calendar covers this place: every load keeps its day"
    if not parts:
        return (
            "on, but no business found or among the candidates follows the harvest: every load "
            "keeps its day"
        )
    months = calendar["harvest_months"]
    day = np.asarray(hourly[y5], dtype=float)
    peak = float(year_8760(day, [(p["day"][y5], p["factors"]) for p in parts]).max())
    return (
        f"on: {', '.join(names)} follow the {calendar.get('zone')} zone's main harvest, months "
        f"{months[0]} to {months[-1]} ({calendar.get('source', 'FEWS NET')}), at v2's monthly "
        f"factors scaled to the 365 days, each year's energy unchanged; year {y5}'s "
        f"productive peak {float(day.max()):.2f} kW on the repeated day, {peak:.2f} kW in "
        "the hourly year"
    )


def _activity_kwh(
    found: list[ProductiveLoad],
    cands: list[ProductiveLoad],
    found_day: dict[str, np.ndarray],
    by_activity: dict[str, np.ndarray],
    ent_day: dict[str, np.ndarray],
    years: list[str],
    by_activity_year: dict[str, dict[str, np.ndarray]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """The kWh a year of each activity the run sizes on, year by year: the candidates' and
    the household entrepreneurs' own days, and the found day split over the found loads by
    their year-1 daily energy (block 4 grows them together), grouped by v2's activity for
    their type. Each year's rows add up to the run's productive day x 365."""
    from gisele.core.block4.v2.engine import V0_TO_V2

    groups: dict[str, dict[str, Any]] = {}
    weight = sum(float(ld.daily_kwh_year1) for ld in found)
    for ld in found:
        key = V0_TO_V2.get(ld.type_id, ld.type_id)
        g = groups.setdefault(
            f"found:{key}",
            {"key": key, "name": ld.type_name, "kind": "found", "units": 0, "w": 0.0},
        )
        g["units"] += 1
        g["w"] += float(ld.daily_kwh_year1)
    for ld in cands:
        g = groups.setdefault(
            f"candidate:{ld.type_id}",
            {"key": ld.type_id, "name": ld.type_name, "kind": "candidate", "units": 0, "w": 0.0},
        )
        g["units"] += 1
    out: dict[str, list[dict[str, Any]]] = {}
    for y in years:
        f_kwh = float(np.asarray(found_day.get(y, np.zeros(24))).sum()) * 365.0
        rows = []
        for gid, g in sorted(groups.items()):
            if g["kind"] == "found":
                kwh = f_kwh * g["w"] / weight if weight > 0 else 0.0
            else:
                act_day = by_activity if by_activity_year is None else by_activity_year[y]
                kwh = float(np.asarray(act_day.get(g["key"], np.zeros(24))).sum()) * 365.0
            rows.append(
                {k: g[k] for k in ("key", "name", "kind", "units")} | {"id": gid, "kwh": kwh}
            )
        e = float(np.asarray(ent_day.get(y, np.zeros(24))).sum()) * 365.0
        if e > 0:
            rows.append(
                {
                    "id": "new_entrepreneurs",
                    "key": "new_entrepreneurs",
                    "name": "Household entrepreneurs (lever 2)",
                    "kind": "entrepreneurs",
                    "units": None,
                    "kwh": e,
                }
            )
        out[y] = rows
    return out


def reference_note(lever3: dict[str, Any]) -> dict[str, Any]:
    """A kept candidate's case status with lever 3 on: its figures are the reference case."""
    u, first = float(lever3["retained_throughput"]), int(lever3["first_years"])
    return {
        "status": "reference throughput",
        "from_year": first + 1,
        "retained_throughput": u,
        "note": f"the case at reference throughput, from year {first + 1}; in years 1 to "
        f"{first} it runs at {u:.0%} of its variable throughput, so its margin and payback "
        "are not those years' (lever 3)",
    }


# the finance-on cases' own version, in block 4's key with appliance finance on only: 1, the
# financed energy in the kWh by activity and the pre-finance mark
FINANCE_CASES_VERSION = "finance-cases/1"
FINANCE_SOURCE = (
    "appliance finance (Lukuyu et al. 2021 p.6), with the first years and the finance kept coherent"
)


def finance_extra(before: Any, after: Any) -> tuple[dict[str, dict[str, float]], set[str]]:
    """What appliance finance added, by year and by the kWh-by-activity row it belongs to:
    each financed load's own extra energy (its hourly day after less before, times 365), and
    the financed activities. A financed load is one whose day finance raised."""
    from gisele.core.block4.appliance_finance import UPLIFT
    from gisele.core.block4.v2.engine import V0_TO_V2

    by_id = {ld.id: ld for ld in before.loads}
    extra: dict[str, dict[str, float]] = {}
    acts: set[str] = set()
    for ld in after.loads:
        old = by_id.get(ld.id)
        if old is None or ld.daily_kwh_year1 <= old.daily_kwh_year1:
            continue
        if ld.status == "candidate_v2":
            act, row = ld.type_id, f"candidate:{ld.type_id}"
        else:
            act = V0_TO_V2.get(ld.type_id, ld.type_id)
            row = f"found:{act}"
        acts.add(act)
        for y, day in (before.hourly_loads.get(ld.id) or {}).items():
            share = UPLIFT[after.scenario] * _decay(int(y))
            add = float(np.asarray(day, dtype=float).sum()) * 365.0 * share
            extra.setdefault(str(y), {})
            extra[str(y)][row] = extra[str(y)].get(row, 0.0) + add
    return extra, acts


def _decay(year: int) -> float:
    from gisele.core.block4.appliance_finance import decay

    return decay(year)


def with_finance(
    cases: bytes,
    extra: dict[str, dict[str, float]],
    financed: set[str],
    model: str,
    uplift: float,
) -> bytes:
    """The stored cases made coherent with the financed load: each financed row of the kWh by
    activity gains its own extra energy, so the bills still add up to the load block 9 bills; each
    financed activity's case says it is the pre-finance case, so no reader shows its electricity,
    margin, payback or bill as the financed user's; its parts are left as built, since extra kWh
    alone implies no extra sales. Off, never called."""
    from gisele.core.block4.appliance_finance import DECAY

    payload = json.loads(cases)
    for y, rows in (payload.get("kwh_by_activity") or {}).items():
        add = extra.get(str(y), {})
        for r in rows:
            r["kwh"] = float(r["kwh"]) + add.get(str(r.get("id")), 0.0)
    note = {
        "status": "pre-finance case",
        "model": model,
        "uplift": uplift,
        "note": f"the case's electricity, margin, payback and bill are its unfinanced use; "
        f"financed ({model}) use is {uplift:.0%} higher in year 1, half that in year 2 and a "
        "quarter from year 3, with no extra sales assumed, so they are withheld",
    }
    payload["cases"] = [
        {**c, "finance": note} if str(c.get("activity_id")) in financed else c
        for c in payload.get("cases") or []
    ]
    payload["finance"] = {
        "model": model,
        "uplift": uplift,
        "decay": DECAY,
        "financed_activities": sorted(financed),
        "source": FINANCE_SOURCE,
        "tag": "D",
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def cases_payload(
    out: dict[str, Any],
    found: list[ProductiveLoad],
    cands: list[ProductiveLoad],
    kwh_by_activity: dict[str, list[dict[str, Any]]],
    ratio: float,
    lever3: dict[str, Any] | None = None,
) -> bytes:
    """The business cases the run computed: each with its tariff-free parts, whether and how it is
    in the run, and the kWh by activity and year, as `CASES_FILE`. Deterministic: the same run
    writes the same bytes."""
    from gisele.core.block4.v2.engine import V0_TO_V2

    in_run: dict[str, dict[str, int]] = {}
    for ld in found:
        act = V0_TO_V2.get(ld.type_id, ld.type_id)
        in_run.setdefault(act, {"found": 0, "candidate": 0})["found"] += 1
    for ld in cands:
        in_run.setdefault(ld.type_id, {"found": 0, "candidate": 0})["candidate"] += 1
    cases = [
        {**c, "in_run": in_run.get(str(c.get("activity_id")), {"found": 0, "candidate": 0})}
        for c in out.get("business_cases", [])
    ]
    if lever3 is not None:
        # Off, no key
        kept = {r["id"] for r in lever3["ranked"] if r["kept"]}
        note = reference_note(lever3)
        cases = [
            {**c, "comparability": note} if str(c.get("activity_id")) in kept else c for c in cases
        ]
    payload = {
        "label": out.get("label"),
        "code_version": out.get("code_version"),
        "catalogue_version": out.get("catalogue_version"),
        "tariff_usd_kwh": out.get("tariff_usd_kwh"),
        "tariff_source": out.get("tariff_source"),
        "productive_tariff_ratio": ratio,
        "cases": cases,
        "kwh_by_activity": kwh_by_activity,
    }
    if lever3 is not None:
        payload["lever3"] = lever3
    # full precision (the parts are unrounded), keys sorted: the same run, the same bytes
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def realise(
    state: Any,
    result: Any,
    found: list[ProductiveLoad],
    cands: list[ProductiveLoad],
    by_activity: dict[str, np.ndarray],
    v2_out: dict[str, Any],
    years: list[str],
) -> tuple[list[ProductiveLoad], dict[str, dict[str, np.ndarray]], dict[str, Any]]:
    """Lever 3 on (`gisele.core.block4.lever3`): the strong candidates the bundle keeps, each kept
    activity's day by project year (its fixed part whole, its variable part at the retained
    throughput in the first years), and the record of what was kept."""
    from gisele.core.block4 import lever3 as l3
    from gisele.core.block4.v2.engine import V0_TO_V2

    p = l3.resolved(state.params.assumptions)
    bundle = str(result.scenario)
    u = float(dict(p["candidates_retained_throughput"].value)[bundle])
    first = int(p["candidates_first_years"].value)
    shares = {str(k): float(v) for k, v in dict(p["candidates_fixed_share"].value).items()}
    scores = {
        str(c["activity_id"]): float(c.get("score") or 0.0) for c in v2_out.get("candidates", [])
    }
    committed = sorted({V0_TO_V2.get(ld.type_id, ld.type_id) for ld in found})
    pool = []
    for act, kw in sorted(by_activity.items()):
        daily = float(np.asarray(kw).sum())
        fs = min(max(shares.get(act, 0.0), 0.0), 1.0)
        pool.append(l3.Candidate(act, scores.get(act, 0.0), daily * (1.0 - fs), daily * fs))
    keep = [c.id for c in l3.kept(pool, bundle, committed)]
    day_by_year = {
        y: {
            a: np.asarray(by_activity[a], dtype=float)
            * (
                min(max(shares.get(a, 0.0), 0.0), 1.0)
                + (1.0 - min(max(shares.get(a, 0.0), 0.0), 1.0)) * l3.factor(int(y), u, first)
            )
            for a in keep
        }
        for y in years
    }
    record = {
        "switch": "on",
        "bundle": bundle,
        "kept_count": l3.KEPT[bundle],
        "retained_throughput": u,
        "first_years": first,
        "committed": committed,
        "ranked": [
            {"id": c.id, "score": c.score, "kept": c.id in keep} for c in l3.ranked(pool, committed)
        ],
        "source": l3.SOURCE,
        "tag": "D",
    }
    return [ld for ld in cands if ld.type_id in keep], day_by_year, record


def apply_v2(
    state: Any, result: Any, mode: str, population: Plan | None = None
) -> tuple[Any, bytes | None]:
    """Block 4's result with productive use v2 sized in (see the module's note), and the
    business cases to store beside it with v2 "on" (None otherwise)."""
    if mode == "off":
        return result, None
    found = [ld for ld in result.loads if ld.status in FOUND] if mode != "none" else []
    cands: list[ProductiveLoad] = []
    extra = np.zeros(24)
    note = ""
    spread: dict[str, dict[str, Any]] = {}
    season: dict[str, dict[str, Any]] = {}
    by_activity: dict[str, np.ndarray] = {}
    v2_out: dict[str, Any] | None = None
    machines: list[ProductiveLoad] = []
    if population is not None:
        cands, v2_out = population.loads, population.preview
        by_activity = population.days[str(result.by_year[0].year)]
        note = "; population envelope, placed by activity suitability, active units vary by year"
        machines = population.machines
        if machines:
            cands = [*machines, *cands]
            by_activity = {**by_activity, **population.machine_info["by_activity"]}
            spread = dict(population.machine_info["spread"])
            season = dict(population.machine_info["season"])
            note += machines_note(machines, population.machine_info)
        extra = sum(by_activity.values(), np.zeros(24))
    elif mode == "on":
        cands, info, v2_out = v2_candidates(state, result)
        extra = info["day_kw"]
        by_activity = info["by_activity"]
        spread = info.get("spread") or {}
        season = info.get("season") or {}
        note = f"; {_n_candidates(cands, spread)} v2 candidates in the strong band"
        for act, sp in sorted(spread.items()):
            note += (
                f"; {act}: {sp['placed']} of the case's {sp['pumps']} pumps placed, one a "
                f"building within {SPREAD_REACH_M:g} m of the field edge, "
                f"{sp['rated_kw']:g} kW {'three' if sp['three_phase'] else 'single'}-phase "
                f"each, {sp['area_served_ha']:g} of {sp['area_ha']:g} ha irrigated"
                + ("" if sp["placed"] >= sp["pumps"] else ", the rest not served")
                + ""
            )
        for act, se in sorted(season.items()):
            note += f"; {act}: {season_words(se)}"
    # the found activities' own hourly day by year (block 4 without its expected baseline
    # and new entrepreneurs), plus the candidates, flat over the years
    years = [str(yt.year) for yt in result.by_year] or ["1"]
    # lever 3, on only: the bundle's kept candidates, their day by year
    from gisele.core.block4 import lever3 as l3

    lever: dict[str, Any] | None = None
    act_year: dict[str, dict[str, np.ndarray]] | None = None
    extra_year = dict.fromkeys(years, extra)
    if population is not None:
        act_year = population.days
        if machines:
            # the machines run every year, flat, as with the population plan off
            kept_days = population.machine_info["by_activity"]
            act_year = {y: {**population.days[y], **kept_days} for y in years}
        extra_year = {y: sum(act_year[y].values(), np.zeros(24)) for y in years}
    if mode == "on" and v2_out is not None and l3.is_on(state.params.assumptions):
        cands, act_year, lever = realise(state, result, found, cands, by_activity, v2_out, years)
        by_activity = {a: by_activity[a] for a in act_year[years[0]]}
        extra_year = {y: sum(act_year[y].values(), np.zeros(24)) for y in years}
        kept = ", ".join(r["id"] for r in lever["ranked"] if r["kept"]) or "none"
        note += (
            f"; lever 3 on ({lever['bundle']}): {len(cands)} kept ({kept}) at "
            f"{lever['retained_throughput']:g} of variable throughput in years 1 to "
            f"{lever['first_years']}"
        )
    base = result.hourly_found or {}
    # The found businesses too stand for the year's, as the plan's do
    grown = population.growth if population is not None else {}
    if grown:
        base = {y: np.asarray(v, dtype=float) * grown.get(y, 1.0) for y, v in base.items()}
    hourly = {
        y: (np.asarray(base.get(y, np.zeros(24)), dtype=float) if found else np.zeros(24))
        + extra_year[y]
        for y in years
    }
    # the household-entrepreneur switch: block 4's new micro-entrepreneurs on top, by year
    with_ent = mode != "none" and household_entrepreneurs(result)
    ent_day = {
        y: np.asarray((result.hourly_new_entrepreneurs or {}).get(y, np.zeros(24)), dtype=float)
        if with_ent
        else np.zeros(24)
        for y in years
    }
    if population is not None:
        ent_day = population.entrepreneurs
    hourly = {y: v + ent_day[y] for y, v in hourly.items()}
    users = len(found) + len(cands)
    by_year = []
    for yt in result.by_year:
        dayk = hourly[str(yt.year)]
        kwh = float(dayk.sum()) * 365.0
        daytime = float(dayk[DAY_START:DAY_END].sum() / dayk.sum()) if dayk.sum() > 0 else 0.0
        ent = yt.new_entrepreneurs if with_ent else _band(0.0)
        if population is not None:
            counts = population.record["by_year"][str(yt.year)]
            users = counts["businesses"]
            ent = _band(float(counts["entrepreneurs"]))
            if grown:
                s_y = grown[str(yt.year)]
                users = (users - len(machines)) * s_y + len(machines)
                ent = _band(float(counts["entrepreneurs"]) * s_y)
        by_year.append(
            YearTotals(
                year=yt.year,
                users=Band(p10=users + ent.p10, p50=users + ent.p50, p90=users + ent.p90),
                kwh=_band(kwh),
                new_entrepreneurs=ent,
                peak_kw=_band(float(dayk.max())),
                daytime_share=daytime,
            )
        )
    # year 5, as block 4 reports its totals
    y5 = hourly[years[min(4, len(years) - 1)]]
    daily = dict(result.daily_profile_kw)
    for k in list(daily):
        if not k.endswith("_productive"):
            continue  # the residential and public day stays block 3's
        year = k.removeprefix("year").removesuffix("_productive")
        if year in hourly:
            daily[k] = [round(float(v), 5) for v in hourly[year]]
    loads = [*found, *cands]
    if with_ent and by_year:
        last = by_year[-1]
        note += (
            f"; block 4's new micro-entrepreneurs "
            f"{'within the total' if population is not None else 'on top'}, "
            f"{last.new_entrepreneurs.p50:.2f} by "
            f"year {last.year}"
        )
    params = dict(result.parameters)
    if population is not None:
        from gisele.core.block4 import population as pop
        from gisele.core.params import resolve

        params.update(
            {
                k: v.as_value()
                for k, v in resolve(pop.PARAMS, state.params.assumptions, "block4").items()
            }
        )
        share = params["productive_users_per_100_households"]
        params["productive_users_rate"] = share.model_copy(
            update={"value": population.record["rate"]}
        )
        if "block4.household_entrepreneurs" not in state.params.assumptions:
            params["household_entrepreneurs"] = Value(
                value=True,
                tag=Tag.DEFAULT,
                sources=(
                    pop.SOURCE,
                    pop.RULING,
                    pop.HOME_SHARE,
                    pop.CENSUS_HOME_SHOPS,
                    pop.SHOPS_RULING,
                ),
                note=pop.ENTREPRENEURS_NOTE,
            )
        # where the shop-like places are fewer than the half, the class's and the share's notes say
        # so
        cap = population.record["entrepreneurs_cap"]
        if cap:
            for key in ("household_entrepreneurs", "household_entrepreneur_share"):
                params[key] = params[key].model_copy(
                    update={"note": f"{params[key].note or ''} {cap}".strip()}
                )
    # productive seasonality: the found types' and the candidates' harvest parts, which the run's
    # 8760 scales by month; off, none
    seasonal: list[dict[str, Any]] = []
    if productive_seasonality(result):
        by_type = (result.hourly_found_by_type or {}) if found else {}
        if grown:
            by_type = {
                t: {y: np.asarray(v, dtype=float) * grown.get(y, 1.0) for y, v in by.items()}
                for t, by in by_type.items()
            }
        parts, calendar, names = seasonal_parts(
            state,
            by_type,
            by_activity,
            years,
            act_year,
            season,
        )
        seasonal = parts
        y5_key = years[min(4, len(years) - 1)]
        sw = params["productive_seasonality"]
        params["productive_seasonality"] = sw.model_copy(
            update={
                "note": f"{_season_note(parts, calendar, names, hourly, y5_key)}. {sw.note or ''}"
            }
        )
    params["productive_v2"] = Value(
        value=mode,
        tag=Tag.DEFAULT,
        note=f"{len(found)} found activities kept of {len(result.loads)} block 4 loads"
        f"{note}"
        + (f"; strong band at a score of {STRONG_SCORE:g} (default)" if population is None else ""),
    )
    if lever is not None:
        params["candidates_realised"] = Value(
            value="on",
            tag=Tag.DEFAULT,
            note=f"lever 3, {lever['bundle']}: the top {lever['kept_count']} uncommitted strong "
            f"candidates by v2's score at {lever['retained_throughput']:g} of variable "
            f"throughput in years 1 to {lever['first_years']}, reference throughput after; "
            f"D scenario constants ({lever['source']}), not adoption probabilities",
        )
    # the list the run sizes, by type, one per load: block 4's own counts carried its new
    # entrepreneurs, which leave with v2 on unless the switch brings them back
    users_by_type = {k: float(v) for k, v in sorted(Counter(ld.type_id for ld in loads).items())}
    hourly_loads = {
        ld.id: result.hourly_loads[ld.id] for ld in found if ld.id in result.hourly_loads
    }
    if grown:
        hourly_loads = {
            i: {y: np.asarray(v, dtype=float) * grown.get(y, 1.0) for y, v in by.items()}
            for i, by in hourly_loads.items()
        }
    if (
        result.hourly_loads
        or state.params.assumptions.get("ws03.appliance_finance", "off") != "off"
    ):
        # each load its share of its activity's day: one unit a candidate, or one pump of a spread
        # case
        units = Counter(ld.type_id for ld in cands)
        for ld in cands:
            n_units = units[ld.type_id] if ld.type_id in spread else UNITS_PER_CANDIDATE
            hourly_loads[ld.id] = (
                dict.fromkeys(years, by_activity[ld.type_id] / n_units)
                if act_year is None
                else {y: act_year[y][ld.type_id] / n_units for y in years}
            )
    if with_ent:
        users_by_type["new_entrepreneurs"] = float(
            result.users_by_type.get("new_entrepreneurs", 0.0)
        )
    if population is not None:
        y5_key = years[min(4, len(years) - 1)]
        active = {r["id"] for r in population.record["placements"] if int(y5_key) in r["years"]}
        # the machines kept beside the plan are active every year
        active |= {ld.id for ld in machines}
        users_by_type = dict(
            Counter(ld.type_id for ld in loads if ld.status in FOUND or ld.id in active)
        )
        users_by_type["new_entrepreneurs"] = float(
            population.record["by_year"][y5_key]["entrepreneurs"]
        )
        hourly_loads.update(population.load_days)
    cases = None
    if v2_out is not None:
        found_day = {y: v - extra_year[y] - ent_day[y] for y, v in hourly.items()}
        ratio = float(state.params.assumptions.get("block9.productive_tariff_ratio", 1.0))
        cases = cases_payload(
            v2_out,
            found,
            cands,
            _activity_kwh(found, cands, found_day, by_activity, ent_day, years, act_year),
            ratio,
            lever,
        )
        if population is not None:
            payload = json.loads(cases)
            # the machines kept beside the plan count every year, one a load (each pump of a
            # spread case its own), as with the population plan off
            kept_units = Counter(ld.type_id for ld in machines)
            for y, rows in payload["kwh_by_activity"].items():
                units = kept_units + Counter(
                    r["activity_id"]
                    for r in population.record["placements"]
                    if int(y) in r["years"]
                )
                for row in rows:
                    if row["kind"] == "candidate":
                        row["units"] = units[row["key"]]
                    elif row["kind"] == "entrepreneurs":
                        row["units"] = population.record["by_year"][y]["entrepreneurs"]
                if not any(row["kind"] == "entrepreneurs" for row in rows):
                    rows.append(
                        {
                            "id": "new_entrepreneurs",
                            "key": "new_entrepreneurs",
                            "name": "Household entrepreneurs",
                            "kind": "entrepreneurs",
                            "units": 0,
                            "kwh": 0.0,
                        }
                    )
            # the cases file carries businesses and activities only, never a place: a placement can
            # be a home with a shop, so its building and coordinates stay in the population plan's
            # own file (`population_productive.json`)
            payload["population_productive"] = without_places(population.record)
            year5 = years[min(4, len(years) - 1)]
            active_counts = kept_units + Counter(
                r["activity_id"]
                for r in population.record["placements"]
                if int(year5) in r["years"]
            )
            for case in payload["cases"]:
                case["in_run"]["candidate"] = active_counts[case["activity_id"]]
                case["in_run_year"] = int(year5)
            cases = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    # The day by activity as it is composed here, adding up to `hourly`: the businesses found (block
    # 4's own groups, at their P50 draw), each v2 candidate activity and the household businesses
    # while their switch brings them back
    by_group: dict[str, dict[str, Any]] = {}
    for y in years:
        g: dict[str, Any] = (
            {
                k: np.asarray(v, dtype=float) * grown.get(y, 1.0)
                if grown
                else np.asarray(v, dtype=float)
                for k, v in result.hourly_by_group_found.get(y, {}).items()
            }
            if found
            else {}
        )
        for act, kw in sorted((act_year[y] if act_year is not None else by_activity).items()):
            g[f"candidate, {act}"] = np.asarray(kw, dtype=float)
        if with_ent:
            g["household businesses"] = ent_day[y]
        by_group[y] = g
    stored = tuple(
        k.removeprefix("year").removesuffix("_productive")
        for k in daily
        if k.endswith("_productive")
    )
    updated = result.model_copy(
        update={
            "code_version": BLOCK4_VERSION if spread or season else result.code_version,
            "irrigation_points": irrigation_points(cands, season),
            "loads": loads,
            "hourly_loads": hourly_loads,
            "users_by_type": users_by_type,
            "by_year": by_year,
            "hourly": hourly,
            "hourly_found": {y: v - extra_year[y] - ent_day[y] for y, v in hourly.items()},
            "hourly_by_group": by_group,
            "daily_by_activity_kw": daily_by_activity(by_group, stored),
            "daily_profile_kw": daily,
            "kwh_year": Value(
                value=round(float(y5.sum()) * 365.0, 1), unit="kWh/yr", tag=Tag.DEFAULT
            ),
            "peak_kw": Value(value=round(float(y5.max()), 3), unit="kW", tag=Tag.DEFAULT),
            "parameters": params,
            "seasonal": seasonal,
            "warnings": [
                *result.warnings,
                f"productive use v2 {mode}: {len(found)} found, "
                f"{_n_candidates(cands, spread)} candidates",
            ],
            "draws": None,
        }
    )
    if population is not None:
        from gisele.api.productive_population import MACHINES_VERSION
        from gisele.core.block4.population import CODE_VERSION
        from gisele.core.block4.productive import _layers

        site_day = y5 + np.asarray(daily.get("year5_residential_public", np.zeros(24)))
        updated = updated.model_copy(
            update={
                "code_version": population.record["code_version"]
                if "package" in population.record
                else (MACHINES_VERSION if machines else CODE_VERSION),
                "hourly_new_entrepreneurs": ent_day,
                "layers": _layers(loads),
                "three_phase_loads": sum(
                    ld.three_phase for ld in loads if ld.status in FOUND or ld.id in active
                ),
                "candidates": Value(
                    value=len(cands),
                    tag=Tag.PROXY,
                    note="Placed population-envelope businesses across the study years"
                    + (
                        f", and {len(machines)} of v2's resource-sized candidates beside them, "
                        "every year"
                        if machines
                        else ""
                    ),
                ),
                "daytime_share": Value(
                    value=float(y5[DAY_START:DAY_END].sum() / y5.sum()) if y5.sum() else 0.0,
                    tag=Tag.PROXY,
                ),
                "daytime_share_site": Value(
                    value=float(site_day[DAY_START:DAY_END].sum() / site_day.sum())
                    if site_day.sum()
                    else 0.0,
                    tag=Tag.PROXY,
                ),
            }
        )
    return updated, cases
