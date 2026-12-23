"""The business case per activity.

The common skeleton for processing:

    R_avail  = supply in the catchment x share to this activity           (t/yr)
    Q_cap    = capacity per hour x 8 hours x operating days                (t/yr)
    D_local  = what the households of the service area would bring        (t/yr)
    Q        = min(Q_cap, R_avail, D_local)
    E        = Q x specific electricity use                               (kWh/yr)
    s_export = s_min + (s_max - s_min) x 2^(-travel time / half-life)
    Revenue  = Q x unit value (fee, or buy-process-sell)
    Opex     = E x tariff + labour + maintenance
    Payback  = capex / (margin / 12), flagged outside Table 3.4's range

The fee is never tuned to pass: where a mill misses the Handbook's 6 to 12 months the case says so
and prints the throughput and the tariff at which it would pass. Services (welding, a salon, a bar,
a shop) report electricity use, the bill and the fuel it replaces only, never a profit, because
PRODUSE found none on average. Every figure is a potential.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from pydantic import BaseModel, Field

from gisele.core.block4.v2 import POTENTIAL
from gisele.core.block4.v2.scoring import Feature
from gisele.core.block4.v2.tables import Catalogue, Level

# Q_cap is sized as Q_cap = cap x 8 h x d_op; the catalogue's own hours_day for each machine is read
# first, and 8 h is only the fallback for a row without one
HOURS_MAX = 8.0


class Line(BaseModel):
    """One input a case used, with its source."""

    name: str
    value: float | str | None
    unit: str = ""
    source: str = ""
    quality: str = ""


class Parts(BaseModel):
    """A case's figures that don't move with the tariff, unrounded, so a reader prices the stored
    case at any tariff with the arithmetic it was built with (`priced`): the run stores the case
    once and every page and the report show it at the tariff the user is billed, with no block run
    again."""

    kind: str  # venture (a margin), service, dryer, anchor, public
    kwh_year: float = 0.0
    revenue_usd: float | None = None  # ventures: the year's revenue, net of the capped bill
    labour_usd: float = 0.0  # ventures: labour (a share of revenue, or persons x days)
    maintenance_usd: float = 0.0  # ventures: the maintenance share of capex
    capex_usd: float | None = None
    # processing and ice: the throughput per operating day for margin zero and for a
    # 12-month payback move with the tariff through the margin per tonne
    net_usd_t: float | None = None  # the price per tonne net of labour's share
    kwh_t: float | None = None
    days: float | None = None
    month_kwh: float | None = None  # services: the bill is the month's energy at the tariff
    fuel_usd_month: float | None = None  # services: the generator spend it would replace, low


class BusinessCase(BaseModel):
    activity_id: str
    name: str
    model: str
    label: str = POTENTIAL
    status: str = "computed"  # computed, not_computed
    note: str = ""
    unit: str = ""
    production: float | None = None
    capacity: float | None = None
    binding: str | None = None  # capacity, supply, demand
    local_share: float | None = None
    export_share: float | None = None
    revenue_usd: float | None = None
    electricity_usd: float | None = None
    opex_usd: float | None = None
    margin_usd: float | None = None
    kwh_year: float = 0.0
    daily_kwh: float = 0.0
    peak_kw: float = 0.0
    hours_day: float | None = None
    capex_usd: float | None = None
    payback_months: float | None = None  # None: the margin never pays it back
    payback_ref_months: tuple[float | None, float | None] = (None, None)
    outside_ref: bool | None = None
    breakeven_tariff_usd_kwh: float | None = None  # margin zero
    tariff_for_12_months_usd_kwh: float | None = None
    breakeven_per_day: float | None = None  # throughput for margin zero, per operating day
    for_12_months_per_day: float | None = None  # throughput for a 12-month payback
    per_day_unit: str = ""
    payback_at_tariffs: dict[str, float | None] = Field(default_factory=dict)
    count_supported: float | None = None
    bill_usd_month: float | None = None
    fuel_spend_usd_month: tuple[float, float] | None = None
    switches: bool | None = None  # services: the bill undercuts the fuel spend
    payment_models: str = ""
    tariff_usd_kwh: float = 0.0
    monthly_factor: list[float] = Field(default_factory=list)  # 12 months, mean 1
    season_note: str = ""
    inputs: list[Line] = Field(default_factory=list)
    # the machine's catalogue life, and whether the simple payback runs past it
    # (simple payback stays the headline, the life beside it)
    lifetime_years: float | None = None
    beyond_life: bool | None = None
    parts: Parts | None = None


class _Ctx:
    def __init__(self, cat: Catalogue, act: str, level: Level) -> None:
        self.cat = cat
        self.act = act
        self.level = level
        self.lines: list[Line] = []

    def p(self, param: str, act: str | None = None, default: float | None = None) -> float:
        a = act or self.act
        t = self.cat.get(a, param)
        v = None if t is None else t.at(self.level)
        if v is None:
            if default is None:
                raise KeyError(f"{a}.{param}")
            self.lines.append(
                Line(name=param, value=default, source="engine default", quality="ASSUMPTION")
            )
            return default
        assert t is not None
        self.lines.append(
            Line(
                name=f"{a}.{param}" if a != self.act else param,
                value=v,
                unit=t.unit,
                source=t.source,
                quality=t.quality,
            )
        )
        return float(v)

    def feat(self, feats: Mapping[str, Feature], key: str) -> float | None:
        f = feats.get(key)
        if f is None or f.value is None:
            self.lines.append(Line(name=key, value=None, source="unknown", quality=""))
            return None
        self.lines.append(
            Line(
                name=key,
                value=float(f.value),
                unit=f.unit or "",
                source=", ".join(f.sources),
                quality=(f.tag.value if f.tag else ""),
            )
        )
        return float(f.value)


def export_share(cat: Catalogue, act: str, tt50: float | None, level: Level = "central") -> float:
    s_max = cat.f(act, "export_max", level, 0.05)
    s_min = cat.f("_common", "export_min", level, 0.0)
    half = cat.f("_common", "export_half_life_h", level, 2.0)
    if tt50 is None:
        return round(s_min + (s_max - s_min) * 0.5, 4)
    return round(s_min + (s_max - s_min) * 2 ** (-tt50 / half), 4)


def _payback(capex: float, margin: float) -> float | None:
    return round(capex / (margin / 12.0), 2) if margin > 0 else None


def _refs(case: BusinessCase, cat: Catalogue) -> None:
    case.payback_ref_months = (
        cat.v(case.activity_id, "payback_ref_months", "low"),
        cat.v(case.activity_id, "payback_ref_months", "high"),
    )


def _price(case: BusinessCase, parts: Parts, tariff: float) -> BusinessCase:
    """Every figure of `case` that moves with the tariff, from its parts at `tariff`: the
    electricity, the operating cost, the margin and the payback of a venture, the bill of a
    service or the dryer, an anchor's revenue. The builders call it, so a stored case
    priced again at the tariff it was built at gives its figures to the cent."""
    t = tariff
    case.tariff_usd_kwh = t
    if parts.kind == "venture" and parts.revenue_usd is not None:
        elec = parts.kwh_year * t
        opex = elec + parts.labour_usd + parts.maintenance_usd
        margin = parts.revenue_usd - opex
        case.electricity_usd = round(elec, 2)
        case.opex_usd = round(opex, 2)
        capex = parts.capex_usd or 0.0
        case.capex_usd = round(capex, 2)
        case.margin_usd = round(margin, 2)
        case.payback_months = _payback(capex, margin)
        lo, hi = case.payback_ref_months
        if lo is not None and hi is not None:
            pb = case.payback_months
            case.outside_ref = pb is None or pb < lo or pb > hi
        if parts.net_usd_t is not None and parts.kwh_t is not None and parts.days:
            unit_margin = parts.net_usd_t - parts.kwh_t * t  # USD per t
            case.breakeven_per_day = case.for_12_months_per_day = None
            if unit_margin > 0:
                case.breakeven_per_day = round(
                    parts.maintenance_usd / unit_margin * 1000.0 / parts.days, 2
                )
                case.for_12_months_per_day = round(
                    (capex + parts.maintenance_usd) / unit_margin * 1000.0 / parts.days, 2
                )
    elif parts.kind == "service" and parts.month_kwh is not None:
        case.bill_usd_month = round(parts.month_kwh * t, 2)
        if parts.fuel_usd_month is not None:
            case.switches = case.bill_usd_month < parts.fuel_usd_month
    elif parts.kind == "dryer":
        case.bill_usd_month = round(parts.kwh_year * t / 12.0, 2)
    elif parts.kind == "anchor":
        case.revenue_usd = round(parts.kwh_year * t, 2)
    life = case.lifetime_years
    pb = case.payback_months
    case.beyond_life = None if life is None or pb is None else pb / 12.0 > life
    return case


def priced(
    case: BusinessCase | Mapping[str, object],
    tariff: float,
    tariffs: Mapping[str, float] | None = None,
) -> BusinessCase:
    """A stored case at another tariff, with the payback at each of `tariffs` beside it; a case
    without parts (not computed) keeps its figures, at the tariff it is shown at."""
    c = (
        case.model_copy(deep=True)
        if isinstance(case, BusinessCase)
        else BusinessCase.model_validate(case)
    )
    if c.parts is None:
        c.tariff_usd_kwh = tariff
        return c
    _price(c, c.parts, tariff)
    if tariffs is not None:
        c.payback_at_tariffs = {
            label: _price(c.model_copy(deep=True), c.parts, t).payback_months
            for label, t in tariffs.items()
        }
    return c


def processing(
    cat: Catalogue,
    act: str,
    feats: Mapping[str, Feature],
    tariff: float,
    supply_key: str,
    level: Level = "central",
    demand_bound: bool = False,
) -> BusinessCase:
    """A fee-for-service machine (the hammer mill, the grater, the huller, the sheller)."""
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act,
        name=a.name,
        model=a.model,
        unit="t/yr",
        per_day_unit="kg/day",
        tariff_usd_kwh=tariff,
    )
    supply = x.feat(feats, supply_key)
    share = x.p("share_processed_locally")
    cap_kg_h = x.p("throughput_kg_h")
    days = x.p("days_year", default=300.0)
    sec = x.p("sec_kwh_t")
    fee = x.p("fee_usd_kg")
    capex = x.p("capex_usd")
    ls = x.p("labour_share_revenue", default=0.05)
    maint = x.p("maintenance_share_capex", default=0.02)
    rated = x.p("rated_kw")
    hours = x.p("hours_day", default=HOURS_MAX)
    q_cap = cap_kg_h * hours * days / 1000.0
    r_avail = None if supply is None else supply * share
    candidates = {"capacity": q_cap}
    if r_avail is not None:
        candidates["supply"] = r_avail
    if demand_bound:
        hh = x.feat(feats, "households") or 0.0
        per_mill = x.p("households_per_mill")
        c_hh = x.p("staple_t_per_household")
        s_mill = x.p("share_mill_ground")
        candidates["demand"] = min(hh, per_mill) * c_hh * s_mill
        case.count_supported = round(hh / per_mill, 2) if per_mill > 0 else None
    binding = min(candidates, key=lambda k: (candidates[k], k))
    q = candidates[binding]
    notes = []
    if supply is None:
        notes.append(f"the crop supply is unknown, so the case runs on {binding} alone")
    if not demand_bound:
        notes.append(
            "no sourced figure for what a person buys of this product, so local demand does "
            "not cap "
            "it: a gap to close before the numbers are used"
        )
    case.note = "; ".join(notes)
    e = q * sec
    revenue = q * 1000.0 * fee
    parts = Parts(
        kind="venture",
        kwh_year=e,
        revenue_usd=revenue,
        labour_usd=ls * revenue,
        maintenance_usd=maint * capex,
        capex_usd=capex,
        net_usd_t=1000.0 * fee * (1 - ls),  # USD per t, less the tariff's share below
        kwh_t=sec,
        days=days,
    )
    case.production = round(q, 3)
    case.capacity = round(q_cap, 3)
    case.binding = binding
    case.revenue_usd = round(revenue, 2)
    case.kwh_year = round(e, 2)
    case.daily_kwh = round(e / days, 4) if days else 0.0
    case.peak_kw = rated
    case.hours_day = round(q * 1000.0 / (cap_kg_h * days), 3) if cap_kg_h and days else None
    _refs(case, cat)
    case.parts = parts
    _price(case, parts, tariff)
    if e > 0:
        case.breakeven_tariff_usd_kwh = round((revenue * (1 - ls) - maint * capex) / e, 4)
        case.tariff_for_12_months_usd_kwh = round(
            (revenue * (1 - ls) - maint * capex - capex) / e, 4
        )
    case.inputs = x.lines
    return case


def expeller(
    cat: Catalogue, act: str, feats: Mapping[str, Feature], tariff: float, level: Level = "central"
) -> BusinessCase:
    """Buy seed, press, sell oil and cake (the dominant model)."""
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act,
        name=a.name,
        model=a.model,
        unit="t seed/yr",
        per_day_unit="kg seed/day",
        tariff_usd_kwh=tariff,
    )
    supply = x.feat(feats, "oilseed_t_5km")
    share = x.p("share_processed_locally")
    cap = x.p("throughput_kg_h")
    days = x.p("days_year")
    sec = x.p("sec_kwh_t")
    y_oil = x.p("oil_yield")
    y_cake = x.p("cake_yield")
    p_oil = x.p("oil_price_usd_l")
    p_cake = x.p("cake_price_usd_kg")
    p_seed = x.p("seed_price_usd_kg")
    dens = x.p("oil_density_kg_l")
    capex = x.p("capex_usd")
    ls = x.p("labour_share_revenue", default=0.05)
    maint = x.p("maintenance_share_capex", default=0.02)
    q_cap = cap * HOURS_MAX * days / 1000.0
    cands = {"capacity": q_cap}
    if supply is not None:
        cands["supply"] = supply * share
    binding = min(cands, key=lambda k: (cands[k], k))
    q = cands[binding]
    value_per_t = 1000.0 * (y_oil / dens * p_oil + y_cake * p_cake - p_seed)
    revenue = q * value_per_t
    e = q * sec
    parts = Parts(
        kind="venture",
        kwh_year=e,
        revenue_usd=revenue,
        labour_usd=ls * max(revenue, 0.0),
        maintenance_usd=maint * capex,
        capex_usd=capex,
    )
    case.production = round(q, 3)
    case.capacity = round(q_cap, 3)
    case.binding = binding
    case.revenue_usd = round(revenue, 2)
    case.kwh_year = round(e, 2)
    case.daily_kwh = round(e / days, 4)
    case.peak_kw = x.p("rated_kw")
    case.hours_day = round(q * 1000.0 / (cap * days), 3)
    case.local_share = None
    _refs(case, cat)
    case.parts = parts
    _price(case, parts, tariff)
    if e > 0:
        case.breakeven_tariff_usd_kwh = round((revenue * (1 - ls) - maint * capex) / e, 4)
        case.tariff_for_12_months_usd_kwh = round(
            (revenue * (1 - ls) - maint * capex - capex) / e, 4
        )
    case.note = (
        "revenue is the oil and cake sold less the seed bought (value added, not turnover); "
        "no sourced "
        "figure for oil bought per person, so local demand does not cap it"
    )
    case.inputs = x.lines
    return case


def _fish_catch(x: _Ctx, feats: Mapping[str, Feature]) -> tuple[float, str]:
    """The settlement's catch a year: its boats (households x persons per household over people per
    boat, the engine's `fishing_vessels`) times the catch per boat (by settlement, not the national
    average fishing centre)."""
    boats = x.feat(feats, "fishing_vessels")
    per = x.p("catch_t_per_vessel", "_fish")
    if boats is None:
        boats = x.p("vessels_per_centre", "_fish")
        return boats * per, (
            f"{boats:g} boats, the national average fishing centre (households unknown), "
            f"at {per:g} t a boat"
        )
    return boats * per, (
        f"{boats:.1f} boats from the settlement's households at "
        f"{x.p('people_per_vessel', '_fish'):g} people a boat, {per:g} t a boat"
    )


def _fish_fresh(x: _Ctx, feats: Mapping[str, Feature]) -> tuple[float, str]:
    catch, how = _fish_catch(x, feats)
    return catch * x.p("share_fresh", "_fish"), how


def ice(
    cat: Catalogue, act: str, feats: Mapping[str, Feature], tariff: float, level: Level = "central"
) -> BusinessCase:
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act,
        name=a.name,
        model=a.model,
        unit="t ice/yr",
        per_day_unit="kg ice/day",
        tariff_usd_kwh=tariff,
    )
    fresh, how = _fish_fresh(x, feats)
    demand = fresh * x.p("share_iced_potential", "_fish") * x.p("ice_per_kg_fish")
    days = x.p("days_year")
    cap = x.p("capacity_kg_day") * days / 1000.0
    cands = {"capacity": cap, "demand": demand}
    binding = min(cands, key=lambda k: (cands[k], k))
    q = cands[binding]
    sec = x.p("sec_kwh_t")
    price = x.p("ice_price_usd_kg")
    capex = x.p("capex_usd")
    ls = x.p("labour_share_revenue", default=0.05)
    maint = x.p("maintenance_share_capex", default=0.02)
    e = q * sec
    revenue = q * 1000.0 * price
    parts = Parts(
        kind="venture",
        kwh_year=e,
        revenue_usd=revenue,
        labour_usd=ls * revenue,
        maintenance_usd=maint * capex,
        capex_usd=capex,
        net_usd_t=1000.0 * price * (1 - ls),
        kwh_t=sec,
        days=days,
    )
    case.production = round(q, 3)
    case.capacity = round(cap, 3)
    case.binding = binding
    case.revenue_usd = round(revenue, 2)
    case.kwh_year = round(e, 2)
    case.daily_kwh = round(e / days, 4)
    case.peak_kw = x.p("rated_kw")
    case.hours_day = 24.0
    _refs(case, cat)
    case.parts = parts
    _price(case, parts, tariff)
    if e > 0:
        case.breakeven_tariff_usd_kwh = round((revenue * (1 - ls) - maint * capex) / e, 4)
        case.tariff_for_12_months_usd_kwh = round(
            (revenue * (1 - ls) - maint * capex - capex) / e, 4
        )
    case.note = (
        f"fish volume: {how} (2022 artisanal census, tagged default: no keyless catch dataset "
        "exists); the machine's price is flagged in its source column"
    )
    case.inputs = x.lines
    return case


def cold_room(
    cat: Catalogue, act: str, feats: Mapping[str, Feature], tariff: float, level: Level = "central"
) -> BusinessCase:
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act,
        name=a.name,
        model=a.model,
        unit="t-days stored/yr",
        per_day_unit="kg stored",
        tariff_usd_kwh=tariff,
    )
    fresh, how = _fish_fresh(x, feats)
    held = x.p("days_held")
    demand = fresh * x.p("share_stored", "_fish") * held
    storage = x.p("storage_t")
    cap = storage * 365.0
    cands = {"capacity": cap, "demand": demand}
    binding = min(cands, key=lambda k: (cands[k], k))
    q = cands[binding]
    fee = x.p("fee_usd_kg_day")
    daily = x.p("daily_kwh")
    capex = x.p("capex_usd")
    maint = x.p("maintenance_share_capex", default=0.02)
    e = daily * 365.0  # the measured holding load dominates (RMI24: 34 kWh/day at 8% use)
    revenue = q * 1000.0 * fee
    labour = x.p("labour_persons") * x.p("labour_usd_day", "_common") * 365.0
    parts = Parts(
        kind="venture",
        kwh_year=e,
        revenue_usd=revenue,
        labour_usd=labour,
        maintenance_usd=maint * capex,
        capex_usd=capex,
    )
    case.production = round(q, 3)
    case.capacity = round(cap, 3)
    case.binding = binding
    case.revenue_usd = round(revenue, 2)
    case.kwh_year = round(e, 2)
    case.daily_kwh = round(daily, 4)
    case.peak_kw = x.p("rated_kw")
    case.hours_day = 24.0
    _refs(case, cat)
    case.parts = parts
    _price(case, parts, tariff)
    if e > 0:
        case.breakeven_tariff_usd_kwh = round((revenue - labour - maint * capex) / e, 4)
        case.tariff_for_12_months_usd_kwh = round((revenue - labour - maint * capex - capex) / e, 4)
    case.note = (
        f"a storage fee per kg and day on the settlement's fresh landings ({how}), energy at "
        "the measured holding load"
    )
    case.inputs = x.lines
    return case


def fish_dryer(
    cat: Catalogue, act: str, feats: Mapping[str, Feature], tariff: float, level: Level = "central"
) -> BusinessCase:
    """The dryer's use and bill, no profit: neither a drying fee nor a dried-fish price has a
    source, so a revenue would be invented. The volume is the settlement's catch to be dried,
    bounded by the dryer's capacity."""
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act,
        name=a.name,
        model=a.model,
        unit="t fresh fish dried/yr",
        per_day_unit="kg/day",
        tariff_usd_kwh=tariff,
    )
    catch, how = _fish_catch(x, feats)
    demand = catch * x.p("share_dried", "_fish")
    rated = x.p("rated_kw")
    sec = x.p("sec_kwh_kg")
    hours = x.p("hours_day")
    days = x.p("days_year")
    cap = rated * hours * x.p("duty_cycle") / sec * days / 1000.0
    cands = {"capacity": cap, "demand": demand}
    binding = min(cands, key=lambda k: (cands[k], k))
    q = cands[binding]
    e = q * 1000.0 * sec
    case.production = round(q, 3)
    case.capacity = round(cap, 3)
    case.binding = binding
    case.kwh_year = round(e, 2)
    case.daily_kwh = round(e / days, 4)
    case.peak_kw = rated
    case.hours_day = hours
    case.capex_usd = x.p("capex_usd")
    _refs(case, cat)
    case.parts = Parts(kind="dryer", kwh_year=e, capex_usd=case.capex_usd)
    _price(case, case.parts, tariff)
    units = demand / cap if cap > 0 else 0.0
    case.note = (
        f"use and bill only: no sourced drying fee or dried-fish price, so no revenue is "
        f"shown; the settlement dries {demand:.1f} t a year ({how}), {units:.0f} dryers' "
        f"worth at {cap:.2f} t each (A2EI20's 0.5 to 1 kW household unit)"
    )
    case.inputs = x.lines
    return case


def milk(
    cat: Catalogue, act: str, feats: Mapping[str, Feature], tariff: float, level: Level = "central"
) -> BusinessCase:
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act,
        name=a.name,
        model=a.model,
        unit="L/yr",
        per_day_unit="L/day",
        tariff_usd_kwh=tariff,
    )
    density = x.feat(feats, "cattle_per_km2_5km")
    if density is None:
        case.status = "not_computed"
        case.note = "cattle density unknown (GLW4 not reachable): no milk volume to chill"
        case.inputs = x.lines
        return case
    r = x.p("catchment_km")
    cows = density * math.pi * r * r * x.p("share_cows_in_milk")
    milk_l = cows * x.p("yield_l_cow_day") * 365.0
    marketed = milk_l * x.p("share_marketed")
    days = 365.0
    cap = x.p("capacity_l_day") * days
    cands = {"capacity": cap, "supply": marketed * x.p("share_to_centre")}
    binding = min(cands, key=lambda k: (cands[k], k))
    q = cands[binding]
    sec = x.p("sec_kwh_l")
    farmgate = x.p("farmgate_usd_l")
    value = q * farmgate * (x.p("loss_avoided") + x.p("price_uplift"))
    capex = x.p("capex_usd")
    maint = x.p("maintenance_share_capex", default=0.02)
    e = q * sec
    labour = x.p("labour_persons") * x.p("labour_usd_day", "_common") * days
    parts = Parts(
        kind="venture",
        kwh_year=e,
        revenue_usd=value,
        labour_usd=labour,
        maintenance_usd=maint * capex,
        capex_usd=capex,
    )
    case.production = round(q, 1)
    case.capacity = round(cap, 1)
    case.binding = binding
    case.revenue_usd = round(value, 2)
    case.kwh_year = round(e, 2)
    case.daily_kwh = round(e / days, 4)
    case.peak_kw = x.p("rated_kw")
    case.hours_day = 24.0
    _refs(case, cat)
    case.parts = parts
    _price(case, parts, tariff)
    case.note = "revenue is the community's value added (loss avoided and price uplift)"
    case.inputs = x.lines
    return case


def irrigation(
    cat: Catalogue, act: str, feats: Mapping[str, Feature], tariff: float, level: Level = "central"
) -> BusinessCase:
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act,
        name=a.name,
        model=a.model,
        unit="ha irrigated",
        per_day_unit="ha",
        tariff_usd_kwh=tariff,
    )
    ha = x.feat(feats, "cropland_ha_near_water")
    if ha is None or ha <= 0:
        case.status = "not_computed"
        case.note = "no cropland within 1 km of perennial water"
        case.inputs = x.lines
        return case
    area = ha * x.p("share_irrigated")
    per_pump = x.p("area_ha_per_pump")
    pumps = max(1, math.ceil(area / per_pump))
    days = x.p("days_year")
    v = area * x.p("water_m3_ha_day") * days
    e = v * x.p("hydraulic_kwh_m3_m", "_common") * x.p("head_m") / x.p("wire_to_water")
    revenue = area * x.p("net_margin_usd_ha_yr")
    capex = pumps * x.p("capex_usd")
    maint = x.p("maintenance_share_capex", default=0.02)
    parts = Parts(
        kind="venture",
        kwh_year=e,
        revenue_usd=revenue,
        maintenance_usd=maint * capex,
        capex_usd=capex,
    )
    case.production = round(area, 3)
    case.capacity = round(pumps * per_pump, 3)
    case.binding = "supply"
    case.revenue_usd = round(revenue, 2)
    case.kwh_year = round(e, 2)
    case.daily_kwh = round(e / days, 4)
    case.peak_kw = round(pumps * x.p("rated_kw"), 3)
    case.hours_day = x.p("hours_day")
    case.count_supported = float(pumps)
    _refs(case, cat)
    case.parts = parts
    _price(case, parts, tariff)
    if e > 0:
        case.breakeven_tariff_usd_kwh = round((revenue - maint * capex) / e, 4)
    case.note = "revenue is the net margin gain per irrigated hectare; pumps sized by area"
    case.inputs = x.lines
    return case


def water_kiosk(
    cat: Catalogue, act: str, feats: Mapping[str, Feature], tariff: float, level: Level = "central"
) -> BusinessCase:
    """Water sold by the 20 L jerrycan: the households that buy at a kiosk (a share, tagged default)
    times persons per household times the litres a person uses a day, at a sourced Mozambican
    standpipe price, the bill capped at a share of household spending (tagged default until 0b's
    income)."""
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act,
        name=a.name,
        model=a.model,
        unit="m3/yr",
        per_day_unit="m3/day",
        tariff_usd_kwh=tariff,
    )
    hh = x.feat(feats, "households") or 0.0
    buyers = hh * x.p("share_buying")
    pph = x.p("persons_per_household", "_common")
    demand = buyers * pph * x.p("lpcd") * 365.0 / 1000.0
    cap = x.p("capacity_m3_day") * 365.0
    cands = {"capacity": cap, "demand": demand}
    binding = min(cands, key=lambda k: (cands[k], k))
    q = cands[binding]
    price_mzn = x.p("price_mzn_20l")
    price = x.p("price_usd_20l")
    revenue = q * 1000.0 / 20.0 * price
    # the bill a buying household pays a month, capped at a share of its spending
    x.p("household_spending_mzn_month")
    cap_month = x.p("bill_cap_share") * x.p("household_spending_usd_month")
    bill = revenue / 12.0 / buyers if buyers > 0 else 0.0
    notes = []
    if bill > cap_month:
        revenue = cap_month * 12.0 * buyers
        notes.append(f"the bill capped at USD {cap_month:.2f} a month per buying household")
    e = q * x.p("hydraulic_kwh_m3_m", "_common") * x.p("head_m") / x.p("wire_to_water") + q * x.p(
        "sec_treatment_kwh_m3"
    )
    capex = x.p("capex_usd")
    ls = x.p("labour_share_revenue")
    maint = x.p("maintenance_share_capex")
    parts = Parts(
        kind="venture",
        kwh_year=e,
        revenue_usd=revenue,
        labour_usd=ls * revenue,
        maintenance_usd=maint * capex,
        capex_usd=capex,
    )
    case.production = round(q, 2)
    case.capacity = round(cap, 2)
    case.binding = binding
    case.revenue_usd = round(revenue, 2)
    case.kwh_year = round(e, 2)
    case.daily_kwh = round(e / 365.0, 4)
    case.peak_kw = x.p("rated_kw")
    case.hours_day = x.p("hours_day")
    # the water a buying household pays for a month, not its electricity (the reader
    # keeps it as the case defines it)
    case.bill_usd_month = round(min(bill, cap_month), 2)
    case.count_supported = round(buyers, 1)
    _refs(case, cat)
    case.parts = parts
    _price(case, parts, tariff)
    pu = cat.get(act, "price_usd_20l")
    pm = cat.get(act, "price_mzn_20l")
    notes.insert(
        0,
        f"{buyers:.0f} buying households at {x.p('lpcd'):g} L a person a day, at "
        f"{price_mzn:g} {pm.unit if pm else 'MZN per 20 L'} = {price:.4f} "
        f"{pu.unit if pu else 'USD per 20 L'}, an urban proxy",
    )
    case.note = "; ".join(notes)
    case.inputs = x.lines
    return case


def service(
    cat: Catalogue, act: str, feats: Mapping[str, Feature], tariff: float, level: Level = "central"
) -> BusinessCase:
    """Electricity use, the bill and the fuel it would replace; no profit (PRODUSE)."""
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act, name=a.name, model=a.model, unit="kWh/month", tariff_usd_kwh=tariff
    )
    obs = cat.get(act, "kwh_month_observed")
    if obs is not None and obs.central is not None:
        month = x.p("kwh_month_observed")
        how = "metered or surveyed use"
    elif cat.get(act, "daily_kwh") is not None:
        month = x.p("daily_kwh") * 365.0 / 12.0
        how = "the catalogue's daily energy"
    else:
        rated = x.p("rated_kw")
        hours = x.p("hours_day")
        duty = x.p("duty_cycle", default=1.0)
        days = x.p("days_year", default=365.0)
        month = rated * hours * duty * days / 12.0
        how = "rated power x hours x duty cycle"
    case.production = round(month, 3)
    case.kwh_year = round(month * 12.0, 2)
    case.daily_kwh = round(month * 12.0 / 365.0, 4)
    case.peak_kw = x.p("rated_kw")
    lo = x.p("generator_spend_usd_month", "_common")
    hi = cat.f("_common", "generator_spend_usd_month", "high", lo)
    case.fuel_spend_usd_month = (lo, hi)
    case.capex_usd = x.p("capex_usd", default=0.0) if cat.get(act, "capex_usd") else None
    _refs(case, cat)
    case.parts = Parts(kind="service", kwh_year=month * 12.0, month_kwh=month, fuel_usd_month=lo)
    _price(case, case.parts, tariff)
    case.note = (
        f"energy from {how}; a service reports its use, its bill and the generator spend it "
        "would replace, never a profit: PRODUSE found no measurable profit gain on average"
    )
    case.inputs = x.lines
    return case


def public(
    cat: Catalogue, act: str, feats: Mapping[str, Feature], tariff: float, level: Level = "central"
) -> BusinessCase:
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act, name=a.name, model=a.model, unit="kWh/yr", tariff_usd_kwh=tariff
    )
    if cat.get(act, "daily_kwh") is not None:
        daily = x.p("daily_kwh")
    else:
        daily = x.p("rated_kw") * x.p("hours_day") * x.p("duty_cycle", default=1.0)
    days = x.p("days_year", default=365.0)
    case.kwh_year = round(daily * days, 2)
    case.daily_kwh = round(daily * days / 365.0, 4)
    case.peak_kw = x.p("rated_kw")
    case.capex_usd = x.p("capex_usd", default=0.0) if cat.get(act, "capex_usd") else None
    case.parts = Parts(kind="public", kwh_year=daily * days)
    case.note = (
        "a public service: energy only, paid from a budget (block 3 carries the facilities "
        "it finds)"
    )
    case.inputs = x.lines
    return case


def anchor(
    cat: Catalogue,
    act: str,
    feats: Mapping[str, Feature],
    tariff: float,
    level: Level = "central",
    kw: float | None = None,
) -> BusinessCase:
    x = _Ctx(cat, act, level)
    a = cat.activities[act]
    case = BusinessCase(
        activity_id=act, name=a.name, model=a.model, unit="kWh/yr", tariff_usd_kwh=tariff
    )
    if kw is None:
        t = cat.get(act, "rated_kw")
        if t is None or t.central is None:
            case.status = "not_computed"
            case.note = "a user pin only: give the load to cost it"
            case.inputs = x.lines
            return case
        kw = x.p("rated_kw")
    duty = x.p("duty_cycle", default=0.9)
    e = kw * 24.0 * 365.0 * duty
    case.kwh_year = round(e, 2)
    case.daily_kwh = round(e / 365.0, 4)
    case.peak_kw = kw
    case.parts = Parts(kind="anchor", kwh_year=e)
    _price(case, case.parts, tariff)
    if cat.get(act, "energy_opex_usd_year") is not None:
        bill = x.p("energy_opex_usd_year")
        case.note = (
            f"today's diesel energy bill, USD {bill:,.0f} a year (GSMA 2014), caps the price "
            "it would pay"
        )
    else:
        case.note = "an anchor under contract; the user confirms it"
    case.inputs = x.lines
    return case


SEASONAL = ("staple_harvest", "rice_harvest", "harvest_weeks")


def seasonality(
    cat: Catalogue, act: str, calendar: Mapping[str, object] | None, level: Level = "central"
) -> tuple[list[float], str]:
    """Monthly factors (mean 1, so a year's energy is unchanged) from the harvest window:
    a mill runs at the off-season factor outside it, a sheller or dryer only in it."""
    sid = cat.activities[act].seasonality_id
    if sid not in SEASONAL:
        return [], ""
    if not calendar or not calendar.get("harvest_months"):
        return [], "no harvest calendar for this place: flat through the year"
    months = [int(m) for m in calendar["harvest_months"]]  # type: ignore[attr-defined]
    if sid == "harvest_weeks":
        raw = [1.0 if m in months else 0.0 for m in range(1, 13)]
    else:
        off = cat.f(act, "offseason_factor", level, 0.825)
        raw = [1.0 if m in months else off for m in range(1, 13)]
    mean = sum(raw) / 12.0
    return [
        round(r / mean, 4) for r in raw
    ], f"main harvest months {months}: {calendar.get('source', '')}"


def build(
    cat: Catalogue,
    act: str,
    feats: Mapping[str, Feature],
    tariff: float,
    level: Level = "central",
    tariffs: Mapping[str, float] | None = None,
    calendar: Mapping[str, object] | None = None,
) -> BusinessCase:
    model = cat.activities[act].model

    def one(t: float) -> BusinessCase:
        if model == "mill":
            return processing(cat, act, feats, t, "staple_t_10km", level, demand_bound=True)
        if model == "grater":
            return processing(cat, act, feats, t, "cassava_t_10km", level)
        if model == "huller":
            return processing(cat, act, feats, t, "rice_t_10km", level)
        if model == "sheller":
            return processing(cat, act, feats, t, "maize_t_10km", level)
        if model == "expeller":
            return expeller(cat, act, feats, t, level)
        if model == "ice":
            return ice(cat, act, feats, t, level)
        if model == "cold_room":
            return cold_room(cat, act, feats, t, level)
        if model == "milk":
            return milk(cat, act, feats, t, level)
        if model == "irrigation":
            return irrigation(cat, act, feats, t, level)
        if model == "water_kiosk":
            return water_kiosk(cat, act, feats, t, level)
        if model == "public":
            return public(cat, act, feats, t, level)
        if model == "anchor":
            return anchor(cat, act, feats, t, level)
        if act == "fish_dryer":
            return fish_dryer(cat, act, feats, t, level)
        return service(cat, act, feats, t, level)

    case = one(tariff)
    tt50 = feats.get("tt_50k_h")
    ex = export_share(
        cat, act, None if tt50 is None or tt50.value is None else float(tt50.value), level
    )
    if case.status == "computed" and model not in ("public", "anchor"):
        case.export_share = ex
        case.local_share = round(1.0 - ex, 4)
    life = cat.v(act, "lifetime_years", level)
    case.lifetime_years = None if life is None else float(life)
    if case.parts is not None:
        _price(case, case.parts, tariff)
    for label, t in (tariffs or {}).items():
        other = one(t)
        case.payback_at_tariffs[label] = other.payback_months
    pm = cat.get(act, "payment_models")
    case.payment_models = pm.text if pm is not None else ""
    case.monthly_factor, case.season_note = seasonality(cat, act, calendar, level)
    return case
