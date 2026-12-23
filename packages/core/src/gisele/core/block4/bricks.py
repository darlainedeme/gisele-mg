"""Brick presses placed by demand for bricks, and four fixes to the population plan's activities.

One switch, `block4.productive_fixes_bp2`, on by default; off, every run is as before.
On, the population plan changes in five ways:

1. Brick presses leave the plan's D'Hondt split. A site gets presses only where demand for bricks
   fills them: new houses a year (Open Buildings 2.5D Temporal's growth, 2018 to 2023, checked
   against the twin's footprints first seen in those years) x the share of houses with pressed-block
   or fired-brick walls x the blocks a house needs. A press is placed when that demand fills at
   least `brick_press_trigger` of one press's dry season, up to `brick_press_cap` a site, found
   presses counting against both, on a building within `brick_road_m` of a road trucks can use.
   Presses stand beside the plan, as v2's machines do: outside its household total, every year, one
   each. They work in the dry season only, from the first month of the zone's main harvest to the
   month before planting (FEWS NET's calendar, which the engine holds), at the energy a block needs.
2. Found businesses reduce the plan's placed ones of the same type: the split counts them as
   seats already held (6 found bars at one site against 2 bars per 1,000 households).
3. Hair salons and barbers are one activity, `hair_salon`, "Hair salon or barber": PRODUSE's 8
   hairdressers per 1,000 households, counted once.
4. Carpentry's monthly energy keeps NREL and E4I's 18 kWh a month (Table 11, p.30, kWh/month,
   a lathe's reference case, illustrative), which Figure 15 confirms at about 200 kWh a year;
   a first reading's 15 kWh a day misread the unit, so the high end is no longer 450 kWh a month.
5. Every activity's hourly day is capped at its rated power, the excess moved into its other
   open hours; energy that does not fit is dropped and said.

No I/O: the API reads the buildings, roads and calendar and hands them in.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from gisele.core.params import Param, param, resolve
from gisele.core.types import Tag

CODE_VERSION = "productive-fixes-bp2/1"
SWITCH = "block4.productive_fixes_bp2"
OWNER = "one package behind one switch"
NOTE_FILE = "docs/methods/05-productive-use.md"
E4C = (
    "Engineering for Change, Hydraform M7E 380 (stationary, 7.5 kW, three-phase): about 1,500 "
    "blocks per 8-hour shift, 40 to 50 m2 of wall a day, "
    "https://www.engineeringforchange.org/solutions/product/hydraform-m7e380/"
)
HB22 = "ESMAP 2022, Mini Grids for Half a Billion People, Table 3.4 (C-brick maker, 9 kW)"
OB = (
    "Google Open Buildings 2.5D Temporal v1 (2016 to 2023, annual, about 4 m effective), "
    "CC BY 4.0 or ODbL 1.0; counts less stable before 2018 (fewer Sentinel-2 frames, the "
    "dataset's FAQ)"
)
FEWS = "FEWS NET, Mozambique Seasonal Calendar (October 2024), the zone's main harvest and planting"
NREL18 = (
    "Booth et al. 2018, Table 11 p.30: Business Case for Carpentry Tools, energy consumption 18 "
    "kWh/month, the reference case for a lathe machine (illustrative, E4I data); Figure 15 "
    "p.35, carpentry about 200 kWh a year"
)
NREL18_SAW = (
    "Booth et al. 2018, Table 4 p.23: table saw 1,600 to 1,800 W; x 2 h a day x 26 days, ASSUMPTION"
)
# the activities the package takes out of the plan's split: the press is placed by demand,
# the barber is the hair salon's
OUT_OF_SPLIT = frozenset({"brick_press", "barber"})
MERGED = {"barber": "hair_salon"}
MERGED_NAME = "Hair salon or barber"
PRESS = "brick_press"
OPEN_YEARS = (2018, 2023)

PARAMS: dict[str, Param] = {
    "productive_fixes_bp2": param(
        True,
        None,
        "brick presses by demand for bricks, found businesses counted in the split, hair salon "
        "and barber as one, carpentry's energy as its source prints it, hourly loads within "
        "rated power. On by default; off, the plan as before.",
        sources=(NOTE_FILE,),
    ),
    "brick_wall_share": param(
        {"low": 0.05, "central": 0.10, "high": 0.25},
        "share of new houses",
        "Placeholder, assumed: houses built with block walls (cement block or fired brick). "
        "Neither INE's 2017 census tables nor the DHS 2022-23 report had been read when this "
        "was set (14 Dec 2026). The range "
        "follows IOF 2014/15's blocks share of households as UN-Habitat's Housing Profile "
        "reprints it (2018, Table 21 p.110): Nampula 9.0%, Zambezia 15.6%, Cabo Delgado 7.4%, "
        "national 26.3%, rural about 15%. Check it on the field visit.",
    ),
    "brick_market_ring_m": param(
        2000.0,
        "m",
        "The ring around the outline whose new houses a site's presses serve. Placeholder.",
    ),
    "brick_wall_height_m": param(2.4, "m", "A house's wall height. Placeholder."),
    "brick_openings_share": param(
        0.15, "share of wall area", "Doors and windows, no blocks. Placeholder."
    ),
    "brick_blocks_per_m2": param(
        1500.0 / 45.0,
        "blocks per m2 of wall",
        "1,500 blocks make 40 to 50 m2 of wall, at the middle 45 m2.",
        tag=Tag.PROXY,
        sources=(E4C,),
    ),
    "brick_press_kw": param(
        7.5,
        "kW",
        "A motorised interlocking block press, three-phase; ESMAP's C-brick maker is 9 kW.",
        tag=Tag.PROXY,
        sources=(E4C, HB22),
    ),
    "brick_press_blocks_per_hour": param(
        187.5, "blocks an hour", "1,500 blocks per 8-hour shift.", tag=Tag.PROXY, sources=(E4C,)
    ),
    "brick_press_shift_h": param(
        8.0, "h a day", "One shift a day at most.", tag=Tag.PROXY, sources=(E4C,)
    ),
    "brick_press_load_factor": param(
        {"low": 0.5, "central": 0.7, "high": 0.9},
        "share of rated power while pressing",
        "Placeholder, assumed: no source found; metered use of a press on a mini-grid would "
        "replace it.",
    ),
    "brick_working_days_month": param(
        22.0, "days a month", "Working days in a dry-season month. Placeholder."
    ),
    "brick_press_trigger": param(
        0.3,
        "share of one press's season",
        "A press is placed only where demand fills at least this share of its dry season. "
        "Placeholder.",
    ),
    "brick_press_cap": param(2, "presses a site", "At most this many a site. Placeholder."),
    "brick_road_m": param(
        100.0,
        "m",
        "A press's building within this distance of a road trucks can use (any road but a "
        "path), for cement in and blocks out. Placeholder.",
    ),
}
KEYS = tuple(f"block4.{k}" for k in PARAMS)


def is_on(edits: Mapping[str, Any] | None) -> bool:
    return resolve(PARAMS, edits or {}, "block4")["productive_fixes_bp2"].value is True


def validate(edits: Mapping[str, Any]) -> None:
    p = resolve(PARAMS, edits, "block4")
    if not isinstance(p["productive_fixes_bp2"].value, bool):
        raise ValueError(f"{SWITCH} must be true or false")
    for name in ("brick_wall_share", "brick_press_load_factor"):
        v = p[name].value
        if not isinstance(v, dict) or set(v) != {"low", "central", "high"}:
            raise ValueError(f"block4.{name} needs low, central and high")
        xs = [v[k] for k in ("low", "central", "high")]
        if any(
            isinstance(x, bool) or not isinstance(x, int | float) or not 0 <= x <= 1 for x in xs
        ) or xs != sorted(xs):
            raise ValueError(f"block4.{name} must be ordered shares between 0 and 1")
    for name in (
        "brick_market_ring_m",
        "brick_wall_height_m",
        "brick_blocks_per_m2",
        "brick_press_kw",
        "brick_press_blocks_per_hour",
        "brick_press_shift_h",
        "brick_working_days_month",
        "brick_road_m",
    ):
        x = p[name].value
        if isinstance(x, bool) or not isinstance(x, int | float) or not math.isfinite(x) or x < 0:
            raise ValueError(f"block4.{name} must be a non-negative number")
    for name, hi in (("brick_openings_share", 1.0), ("brick_press_trigger", 1.0)):
        x = p[name].value
        if isinstance(x, bool) or not isinstance(x, int | float) or not 0 <= x <= hi:
            raise ValueError(f"block4.{name} must be between 0 and {hi:g}")
    cap = p["brick_press_cap"].value
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
        raise ValueError("block4.brick_press_cap must be a whole number of presses")


def v2_type(type_id: str, v0_to_v2: Mapping[str, str]) -> str:
    """A found business's activity in the plan's terms: block 4's v0 id mapped to v2's, the
    barber the hair salon's."""
    act = v0_to_v2.get(type_id, type_id)
    return MERGED.get(act, act)


# ----------------------------------------------------------------------------------- growth


def trend(counts: Mapping[int, float | None], years: tuple[int, int] = OPEN_YEARS) -> float | None:
    """Buildings added a year: the least-squares slope of Open Buildings' counts over the
    years, at least three of them read; never below 0. None when fewer than three."""
    pts = [(y, float(v)) for y, v in counts.items() if years[0] <= y <= years[1] and v is not None]
    if len(pts) < 3:
        return None
    x = np.array([p[0] for p in pts], dtype=float)
    yv = np.array([p[1] for p in pts], dtype=float)
    slope = float(np.polyfit(x, yv, 1)[0])
    return max(slope, 0.0)


def seen(first_seen: Sequence[int | None], years: tuple[int, int] = OPEN_YEARS) -> float:
    """The twin's footprints first seen in the years, a year."""
    n = sum(1 for y in first_seen if y is not None and years[0] <= int(y) <= years[1])
    return n / float(years[1] - years[0] + 1)


def dry_months(calendar: Mapping[str, Any] | None) -> list[int]:
    """The dry season's months, 1 to 12: from the main harvest's first month to the month
    before planting's first, wrapping round the year. Empty without both."""
    if not calendar:
        return []
    harvest = calendar.get("harvest_months") or calendar.get("main_harvest_months")
    planting = calendar.get("planting_months")
    if not harvest or not planting:
        return []
    start, stop = int(harvest[0]), int(planting[0])
    out: list[int] = []
    m = start
    while m != stop and len(out) < 12:
        out.append(m)
        m = m % 12 + 1
    return out


def house_perimeter(area_m2: float, aspect: float = 1.2) -> float:
    """A rectangular house's perimeter, its sides in the aspect given (5 by 6 m at 30 m2)."""
    a = max(float(area_m2), 0.0)
    return 2.0 * (math.sqrt(a * aspect) + math.sqrt(a / aspect))


# ----------------------------------------------------------------------------------- demand


@dataclass
class Bricks:
    """The demand for bricks, its presses and their energy, with the numbers that made them."""

    status: str  # "computed", or why not
    new_buildings_site: float | None = None
    new_buildings_seen: float | None = None
    new_buildings_ring: float | None = None
    growth_source: str = ""
    buildings_per_household: float | None = None
    new_houses: float = 0.0
    house_m2: float | None = None
    blocks_per_house: float = 0.0
    wall_share: float = 0.0
    blocks_a_year: float = 0.0
    blocks_served: float = 0.0  # by the presses placed, at most their season's capacity
    dry_months: list[int] = field(default_factory=list)
    working_days: float = 0.0
    capacity: float = 0.0
    use_of_one: float = 0.0
    needed: int = 0
    found: int = 0
    placed: int = 0
    kwh_block: float = 0.0
    kwh_year: float = 0.0
    blocks_a_day: float = 0.0
    hours_a_day: float = 0.0
    kwh_working_day: float = 0.0
    rated_kw: float = 0.0
    factors: list[float] = field(default_factory=list)
    note: str = ""

    def record(self) -> dict[str, Any]:
        out = dict(self.__dict__)
        for k, v in out.items():
            if isinstance(v, float):
                out[k] = round(v, 4)
        return out


def demand(
    p: Mapping[str, Param],
    level: str,
    *,
    ob_site: Mapping[int, float | None] | None,
    ob_ring: Mapping[int, float | None] | None,
    first_seen: Sequence[int | None] | None,
    households: float,
    buildings: int,
    house_m2: float | None,
    calendar: Mapping[str, Any] | None,
    found: int,
    fallback_growth: float | None = None,
) -> Bricks:
    """The presses a site's demand for bricks fills, and their energy (the note's 2.1 to 2.4).

    New buildings a year at the site: the lower of Open Buildings' trend over the outline and
    the twin's footprints first seen, 2018 to 2023; over the market ring, the ring's trend
    scaled by the same ratio. Without Open Buildings, block 3's household growth a year
    (`fallback_growth`, households) x the twin's buildings a household."""
    share = float(p["brick_wall_share"].value[level])
    lf = float(p["brick_press_load_factor"].value[level])
    kw = float(p["brick_press_kw"].value)
    rate = float(p["brick_press_blocks_per_hour"].value)
    shift = float(p["brick_press_shift_h"].value)
    per_m2 = float(p["brick_blocks_per_m2"].value)
    wall_h = float(p["brick_wall_height_m"].value)
    openings = float(p["brick_openings_share"].value)
    days_month = float(p["brick_working_days_month"].value)
    trigger = float(p["brick_press_trigger"].value)
    cap = int(p["brick_press_cap"].value)
    months = dry_months(calendar)
    b = Bricks(status="computed", wall_share=share, rated_kw=kw, found=int(found))
    b.dry_months = months
    if not months:
        b.status = "no calendar"
        b.note = "no seasonal calendar covers this place: no press is placed by demand"
        return b
    per_hh = buildings / households if households > 0 else None
    b.buildings_per_household = per_hh
    site_t = trend(ob_site or {})
    ring_t = trend(ob_ring or {})
    seen_t = seen(first_seen) if first_seen is not None else None
    b.new_buildings_site, b.new_buildings_seen = site_t, seen_t
    if site_t is not None and ring_t is not None:
        lows = [x for x in (site_t, seen_t) if x is not None]
        low = min(lows)
        ratio = low / site_t if site_t > 0 else 1.0
        b.new_buildings_ring = ring_t * min(ratio, 1.0)
        b.growth_source = (
            "Open Buildings over the outline and its ring, 2018 to 2023, at the lower of the "
            "outline's trend and its footprints first seen"
        )
    elif fallback_growth is not None and per_hh is not None:
        b.new_buildings_ring = max(float(fallback_growth), 0.0) * per_hh
        b.growth_source = (
            "no Open Buildings counts here: the demand step's households added a year x the "
            "twin's buildings a household, the outline only"
        )
    else:
        b.status = "no growth"
        b.note = "no building growth could be read: no press is placed by demand"
        return b
    b.new_houses = b.new_buildings_ring / per_hh if per_hh else 0.0
    b.house_m2 = house_m2
    area = float(house_m2) if house_m2 and house_m2 > 0 else 30.0
    b.blocks_per_house = house_perimeter(area) * wall_h * (1.0 - openings) * per_m2
    b.blocks_a_year = b.new_houses * share * b.blocks_per_house
    b.working_days = days_month * len(months)
    b.capacity = rate * shift * b.working_days
    b.use_of_one = b.blocks_a_year / b.capacity if b.capacity > 0 else 0.0
    needed = 0 if b.use_of_one < trigger else math.ceil(b.blocks_a_year / b.capacity - 1e-9)
    b.needed = min(needed, cap)
    b.placed = max(b.needed - b.found, 0)
    b.kwh_block = kw / rate * lf if rate > 0 else 0.0
    # what the needed presses can make in their season, at most; the placed ones carry their
    # share of it, the found ones the rest
    made = min(b.blocks_a_year, b.needed * b.capacity)
    served = made * (b.placed / b.needed) if b.needed else 0.0
    b.blocks_served = served
    b.kwh_year = served * b.kwh_block
    if b.placed:
        b.blocks_a_day = served / b.placed / b.working_days if b.working_days else 0.0
        b.hours_a_day = min(b.blocks_a_day / rate, shift) if rate else 0.0
        b.kwh_working_day = b.blocks_a_day * b.kwh_block
    raw = [1.0 if m in months else 0.0 for m in range(1, 13)]
    mean = sum(raw) / 12.0
    b.factors = [round(r / mean, 4) for r in raw] if mean > 0 else []
    b.note = (
        f"{b.new_houses:,.0f} new houses a year ({b.growth_source}) x {share:g} with block "
        f"walls x {b.blocks_per_house:,.0f} blocks a house = {b.blocks_a_year:,.0f} blocks a "
        f"year; one press makes {b.capacity:,.0f} in its dry season ({len(months)} months), so "
        f"demand fills {b.use_of_one:.2f} of one; "
        + (
            f"{b.needed} press{'es' if b.needed != 1 else ''} needed (at most {cap}), "
            f"{b.found} found, {b.placed} placed, making {served:,.0f} blocks a year"
            if b.needed
            else f"below {trigger:g} of one, so no press"
        )
    )
    return b


def day(shape: Sequence[float] | np.ndarray, kwh_day: float) -> np.ndarray:
    """A press's average day (kW): its shape's hours carrying `kwh_day`; the season's factors
    then move the year's energy into the dry months."""
    s = np.asarray(shape, dtype=float)
    total = float(s.sum())
    if total <= 0 or kwh_day <= 0:
        return np.zeros(24)
    out: np.ndarray = s * (kwh_day / total)
    return out


# ------------------------------------------------------------------------------------ cap


def capped(kw: Sequence[float] | np.ndarray, rated_kw: float) -> tuple[np.ndarray, float]:
    """An hourly day within its rated power: each hour above it is cut to it, and the excess
    goes into the day's other open hours (those drawing power) in proportion to their draw,
    as long as they have room; what has no room is dropped. Returns the day and the kWh
    dropped. A day already within its rating is returned as it is."""
    d = np.asarray(kw, dtype=float).copy()
    if rated_kw <= 0 or float(d.max(initial=0.0)) <= rated_kw + 1e-12:
        return d, 0.0
    open_h = d > 0
    for _ in range(48):
        excess = float(np.clip(d - rated_kw, 0.0, None).sum())
        if excess <= 1e-12:
            break
        d = np.minimum(d, rated_kw)
        room = np.where(open_h & (d < rated_kw - 1e-12), rated_kw - d, 0.0)
        weight = np.where(room > 0, d, 0.0)
        if float(room.sum()) <= 1e-12:
            return d, excess
        if float(weight.sum()) <= 0:
            weight = room
        d = d + excess * weight / float(weight.sum())
    over = float(np.clip(d - rated_kw, 0.0, None).sum())
    return np.minimum(d, rated_kw), over


# ------------------------------------------------------------------------------ catalogue

CARPENTRY_SOURCE = (
    "NREL/E4I Table 11 p.30 (18 kWh/month, a lathe's reference case, illustrative; Figure 15 "
    "p.35 confirms about 200 kWh a year), the central; PRO13 Table 20 (15, lighting only, not "
    "re-read), the low; the high, a table saw of 1.6 to 1.8 kW (NREL18 Table 4 p.23) at 2 h a "
    "day on 26 days, ASSUMPTION. Annex A's 15 kWh a day misread Table 11's unit"
)


def catalogue(cat: Any) -> Any:
    """The package's catalogue: carpentry's monthly energy as its source prints it (the high
    end a sawing shop, no longer a misread 450), and the hair salon named for the
    barber too. The version says so."""
    from dataclasses import replace

    from gisele.core.block4.v2.tables import Catalogue

    params = dict(cat.params)
    key = ("carpentry", "kwh_month_observed")
    if key in params:
        params[key] = replace(
            params[key],
            low=15.0,
            central=18.0,
            high=90.0,
            source=CARPENTRY_SOURCE,
            quality="reported industry",
        )
    # the annex's other two readings of Table 11: it gives no rating and no hours; the values stand,
    # their sources said as they are
    for name, text in (
        (
            "rated_kw",
            "HB22 Table 3.4 (circular saw 1 to 2 kW, plane 200 to 300 W, jigsaw 400 W, drill "
            "400 W) and NREL18 Table 4 p.23 (table saw 1.6 to 1.8 kW, three-phase): a saw with "
            "a hand tool, about 2.5 kW, derived; NREL18 Table 11 gives no rating",
        ),
        ("hours_day", "ASSUMPTION; NREL18 Table 11 gives no hours"),
    ):
        k = ("carpentry", name)
        if k in params:
            params[k] = replace(params[k], source=text)
    acts = dict(cat.activities)
    if "hair_salon" in acts:
        acts["hair_salon"] = replace(acts["hair_salon"], name=MERGED_NAME)
    return Catalogue(
        version=f"{cat.version}+bp2",
        activities=acts,
        params=params,
        shapes=cat.shapes,
        shape_seeds=dict(cat.shape_seeds),
    )
