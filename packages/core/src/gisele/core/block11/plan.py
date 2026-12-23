"""Block 11, the field verification plan.

What has to be checked on the ground, by whom, in what order, with what forms, and how the answers
get back into the model. The plan is derived from the run: every item links to the output or
parameter it would replace, and to the override slot the field answer goes into. Nothing here is
random and nothing is fetched; the API hands the run's outputs in as plain data and this module
orders them.

Ordering. Land tenure, community acceptance and the regulatory meeting come first as
prerequisites, whatever the tornado says, because no number matters if the land is not available.
The rest are ranked by the swing the item's parameter produces in the gap per connection in block
9's tornado. The swing is already the change across the range the parameter currently carries, so
the width of that range is shown beside it for information and is not multiplied in again (the
swing x width would count the range twice). Items with no quantitative link follow, in the
order.
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from gisele.core.block11.cells import HomeCells
from gisele.core.block11.cells import rule as cell_rule
from gisele.core.params import Param, param, resolve, values

CODE_VERSION = "block11/6"

PARAMS: dict[str, Param] = {
    "precision": param(0.10, "share", "plus or minus 10 points on the connection share"),
    "confidence": param(0.90, "share", "at 90% confidence"),
    "floor": param(15, "households", "a floor of 15 per section"),
    "interviews_per_day": param(
        8,
        "interviews/enumerator-day",
        "placeholder: a household interview of about 45 minutes with walking between "
        "homesteads, source to check against a field team's own rate",
    ),
    "days": param(5, "days", "the days the team has, a user input"),
    "team": param(4, "people", "the team size, a user input"),
    "per_diem_usd": param(
        40.0,
        "USD/person-day",
        "placeholder: per diem, the country table has no rate yet",
    ),
    "vehicle_usd_day": param(
        90.0,
        "USD/day",
        "placeholder: a hired 4x4 with driver and fuel, source to check against local rates",
    ),
    "trip_usd": param(
        250.0,
        "USD",
        "placeholder: the return trip from the nearest city, source to check",
    ),
    "budget_spread": param(
        0.30, "share", "placeholder: the budget printed as a range of plus or minus 30%"
    ),
    "building_sample": param(
        5,
        "buildings/class",
        "placeholder: buildings visited per twin class to check the classification and "
        "the roof material",
    ),
    "corner_angle_deg": param(
        35.0, "degrees", "a route corner: the line turns by more than this at a node"
    ),
    "max_points": param(
        120, "points", "placeholder: the most GPS points a team visits in the walk"
    ),
}

Kind = Literal["prerequisite", "survey", "interview", "observation", "price", "decision"]


class FieldItem(BaseModel):
    """One line of the plan, with the two numbers that rank it."""

    id: str
    title: str
    kind: Kind
    block: str  # the block whose output or parameter it checks
    method: str  # how it is checked on the ground
    sets: str  # the parameter or output the answer replaces
    returns_to: str  # the override slot the answer goes into
    form: str | None = None  # the form that collects it
    prerequisite: bool = False
    parameter: str | None = None  # block 9's tornado row it links to
    swing_usd: float | None = None  # per connection
    width: float | None = None  # the relative width of the range it carries
    width_basis: str | None = None
    score: float | None = None
    rank: int = 0
    dropped: bool = False
    team_days: float = 0.0


class SectionSample(BaseModel):
    section: int
    households: int
    sample: int
    rule: str


class Informant(BaseModel):
    who: str
    questions: list[str]
    sets: str
    returns_to: str


class Point(BaseModel):
    id: str
    kind: str  # "cell" for a 100 m cell of homes: lon and lat are then its centre
    lon: float
    lat: float
    label: str
    question: str
    # a cell's: the sampled homes to visit in it, the homes it holds, the rule for choosing
    # them on the ground, and its square (west, south, east, north)
    homes: int | None = None
    homes_in_cell: int | None = None
    rule: str | None = None
    bounds: list[float] | None = None


class PriceLine(BaseModel):
    line_id: str
    item: str
    unit: str
    model_value: float | None
    model_unit: str | None
    tag: str | None
    amount_usd: float | None
    share_of_capex: float | None
    note: str | None = None


class Decision(BaseModel):
    question: str
    block: str
    sets: str
    asked_at: str


class Day(BaseModel):
    day: int
    tasks: list[str]
    interviews: int = 0


class Budget(BaseModel):
    central_usd: float
    low_usd: float
    high_usd: float
    lines: list[dict[str, Any]]
    cap_usd: float | None = None
    within_cap: bool | None = None
    basis: str


class FieldPlan(BaseModel):
    site_id: str
    code_version: str = CODE_VERSION
    status: str = "computed"
    items: list[FieldItem]
    samples: list[SectionSample]
    sample_total: int
    informants: list[Informant]
    businesses: list[dict[str, Any]]
    points: list[Point]
    # the sampled homes, all given as cells, and every cell of homes on the site, so a household
    # survey answer anywhere can carry its cell's id
    home_sample: int = 0
    home_cells: list[dict[str, Any]] = Field(default_factory=list)
    # the granular view (the release switch, until the release): the sampled homes, and the
    # businesses at a home, are their points, not their cells
    home_points: bool = False
    prices: list[PriceLine]
    decisions: list[Decision]
    schedule: list[Day]
    budget: Budget
    desk_only: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, Any] = Field(default_factory=dict)


@dataclass
class FieldPlanInputs:
    site_id: str
    households_by_section: Mapping[int, int]
    connections: float  # the connections the tornado's per-connection gap is over
    tornado: Sequence[Mapping[str, Any]] = ()
    share_band: Mapping[str, float] | None = None  # block 3's connection share p10, p50, p90
    offer: Mapping[str, Any] = field(default_factory=dict)  # for the forms' pre-fill
    businesses: Sequence[Mapping[str, Any]] = ()  # block 4's existing users, with a point
    candidates: Sequence[Mapping[str, Any]] = ()  # block 4's ranked candidates
    candidates_note: str | None = None
    plots: Sequence[Mapping[str, Any]] = ()  # block 5's plots, the chosen one first
    plot_fit: Mapping[str, Any] | None = None  # block 5's fit record, the loop's pass only
    backbone: Sequence[Sequence[tuple[float, float]]] = ()  # block 7's lines
    unreachable: Sequence[Mapping[str, Any]] = ()  # id, lon, lat
    existing_lines: Sequence[Sequence[tuple[float, float]]] = ()  # block 2's
    buildings: Sequence[Mapping[str, Any]] = ()  # id, class, subtype, lon, lat, rule
    cost_lines: Sequence[Mapping[str, Any]] = ()  # block 8's capex and opex lines
    network_capex_share: float = 0.0
    productive_kwh_share: float = 0.0
    risks: Sequence[Mapping[str, Any]] | None = None  # block 10's register, when built
    # the site context lines' checks: id, item, why, field_check, sets
    context_checks: Sequence[Mapping[str, Any]] = ()
    licence: str | None = None  # block 6's licence category, when set
    country: str | None = None
    meeting: bool = True
    budget_cap_usd: float | None = None
    dropped: Sequence[str] = ()
    assumptions: Mapping[str, Any] | None = None


# ------------------------------------------------------------------ s3.2 sample size


def z_of(confidence: float) -> float:
    """The two-sided normal quantile, by bisection on erf (no scipy in core)."""
    target = 1.0 - (1.0 - confidence) / 2.0
    lo, hi = 0.0, 10.0
    for _ in range(100):
        mid = (lo + hi) / 2.0
        if 0.5 * (1.0 + math.erf(mid / math.sqrt(2.0))) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def sample_size(
    households: int, precision: float = 0.10, confidence: float = 0.90, floor: int = 15
) -> tuple[int, str]:
    """Households to interview in a section: the sample for a proportion at p = 0.5, with the
    finite-population correction against the section's households and a floor of 15. A section with
    fewer households than the floor is surveyed in full."""
    if households <= 0:
        return 0, "no households"
    z = z_of(confidence)
    n0 = z * z * 0.25 / (precision * precision)
    n = n0 / (1.0 + (n0 - 1.0) / households)
    k = math.ceil(n - 1e-9)
    if k < floor:
        if households <= floor:
            return (
                households,
                f"every household (the floor of {floor} is above the section's {households})",
            )
        return floor, f"the floor of {floor} (the formula gives {k})"
    return min(k, households), (
        f"{precision * 100:g} points at {confidence * 100:g}% confidence, finite-population "
        f"corrected against {households} households"
    )


# ------------------------------------------------------------------ s3.1 ranking


def range_width(text: str | None) -> float | None:
    """The relative width of a tornado row's range from its label: the last two signed
    numbers, in points or percent when the label says so ("-20% to +20%" is 0.40,
    "block 8's P10 to P90 (0.82 to 1.20)" is 0.38, "-3 to +3 points" is 0.06)."""
    if not text:
        return None
    nums = re.findall(r"[-+]?\d+(?:\.\d+)?", text)
    if len(nums) < 2:
        return None
    lo, hi = float(nums[-2]), float(nums[-1])
    w = abs(hi - lo)
    if "%" in text or "point" in text:
        w /= 100.0
    return round(w, 4)


def swing_per_connection(row: Mapping[str, Any], connections: float) -> float:
    """The swing of a tornado row in USD per connection: the capital gap's where it moves,
    else the NPV's spread over the connections."""
    gap = abs(
        float(row.get("capital_gap_high_usd") or 0) - float(row.get("capital_gap_low_usd") or 0)
    )
    npv = abs(float(row.get("npv_high_usd") or 0) - float(row.get("npv_low_usd") or 0))
    per = npv / connections if connections > 0 else 0.0
    return round(max(gap, per), 2)


def _land_items(inp: FieldPlanInputs) -> list[FieldItem]:
    """The plot-PV loop's row: where the plot found is short of the PV field and power house, find
    the rest; where no land was found, find a plot. Never on a run the loop did not continue."""
    fit = inp.plot_fit or {}
    step = fit.get("step")
    if step not in ("largest", "wider_largest", "none"):
        return []
    need = float(fit.get("need_m2") or 0.0)
    if step == "none":
        title = f"Find land for the PV field and power house, {need:,.0f} m2"
        sets = "block 5's plot: none was found on the desk"
    else:
        title = (
            f"Find the rest of the land for the PV field: {float(fit.get('short_m2') or 0.0):,.0f}"
            f" m2 beyond the {float(fit.get('plot_m2') or 0.0):,.0f} m2 plot"
        )
        sets = f"block 5's plot, short of the {need:,.0f} m2 the field and power house need"
    return [
        FieldItem(
            id="pv_land",
            title=title,
            kind="prerequisite",
            block="block5",
            method="a walk of the open ground around the site with the chief and the community "
            "representative, the land office's parcels, and a GPS outline of each parcel offered",
            sets=sets,
            returns_to="block5 PV area (user) and the key-informant file",
            form="key_informant",
            prerequisite=True,
            team_days=0.5,
        )
    ]


# the tornado's parameters the field can measure, and those it cannot (finance, desk)
FIELD_PARAMETERS = {"capex", "opex", "demand", "tariff", "connections", "payment_rate"}


def _items(
    inp: FieldPlanInputs, samples: list[SectionSample], p: Mapping[str, Any]
) -> list[FieldItem]:
    per_day = max(float(p["interviews_per_day"]), 1.0)
    n_hh = sum(s.sample for s in samples)
    n_biz = len(inp.businesses) + len(inp.candidates)
    plot = "the power-house plot" + (" and the other candidate plots" if len(inp.plots) > 1 else "")
    items = [
        FieldItem(
            id="land_tenure",
            title=f"Land tenure of {plot}",
            kind="prerequisite",
            block="block5",
            method="the chief's interview and the district's land office, then a walk of the plot "
            "with the community representative",
            sets="block 5's land status (tenure is a field item, always)",
            returns_to="block5 plot pin (user) and the key-informant file",
            form="key_informant",
            prerequisite=True,
            team_days=1.0,
        ),
        *_land_items(inp),
        FieldItem(
            id="community_acceptance",
            title="Community acceptance of a mini-grid, at the community meeting",
            kind="prerequisite",
            block="block10",
            method="the community meeting and the chief's interview",
            sets="block 10's acceptance row",
            returns_to="key-informant file (block 10's register)",
            form="key_informant",
            prerequisite=True,
            team_days=0.5,
        ),
        FieldItem(
            id="regulatory",
            title="Meetings with the district authority"
            + (" and the regulator" if inp.licence else "")
            + ", the permit steps",
            kind="prerequisite",
            block="block6",
            method="the district administrator and the district energy or planning officer"
            + (f", the regulator for the {inp.licence} licence" if inp.licence else ""),
            sets="the permit steps and the plan designation (block 1's class)",
            returns_to="key-informant file (block 1's grid-arrival inputs)",
            form="key_informant",
            prerequisite=True,
            team_days=0.5,
        ),
        FieldItem(
            id="household_survey",
            title=f"Household survey, {n_hh} households across {len(samples)} sections",
            kind="survey",
            block="block3",
            method="section-stratified household questionnaire, the offer pre-filled, the MTF "
            "willingness-to-pay block with randomised fee arms, the block-sale question",
            sets="block 3's connection share and consumption (surveyed demand)",
            returns_to="block3 surveyed households (measured)",
            form="household",
            parameter="connections",
            team_days=round(n_hh / per_day, 1),
        ),
        FieldItem(
            id="consumption",
            title="Current energy spend and appliances, in the household survey",
            kind="survey",
            block="block3",
            method="the household questionnaire's spend and appliance questions",
            sets="block 3's kWh per connected household",
            returns_to="block3 surveyed households (measured)",
            form="household",
            parameter="demand",
            team_days=0.0,
        ),
        FieldItem(
            id="tariff_acceptance",
            title="Tariff acceptance at the configured offer",
            kind="decision",
            block="block9",
            method="the community meeting, the chief's interview and the household survey's "
            "willingness-to-pay arms",
            sets="block 9's offer and the affordability ceiling",
            returns_to="block3 surveyed households and the key-informant file",
            form="household",
            parameter="tariff",
            team_days=0.0,
        ),
        FieldItem(
            id="business_survey",
            title=f"Business survey, {n_biz} users and candidates, and a walk of the "
            "commercial cluster",
            kind="survey",
            block="block4",
            method="the business questionnaire with each existing productive user; the "
            "candidates' interviews (buyer, operator, what it displaces)",
            sets="block 4's business list and loads",
            returns_to="block4 surveyed businesses (measured)",
            form="business",
            parameter="demand",
            team_days=round(max(n_biz, 1) / per_day + 0.5, 1),
        ),
        FieldItem(
            id="prices",
            title="Local prices for the cost lines on defaults",
            kind="price",
            block="block8",
            method="the price sheet with suppliers in the nearest town, diesel at the nearest "
            "pump, labour rates, poles and sand, a transport quote from the nearest city",
            sets="block 8's unit costs (quotes)",
            returns_to="block8 quotes, catalogue.<line> measured",
            form="prices",
            parameter="capex",
            team_days=1.0,
        ),
        FieldItem(
            id="staff_rates",
            title="Local wages for the operator's staff",
            kind="price",
            block="block8",
            method="the price sheet's labour lines, the district's minimum wage",
            sets="block 8's staffing table (operating costs)",
            returns_to="block8 quotes, catalogue.<line> measured",
            form="prices",
            parameter="opex",
            team_days=0.0,
        ),
        FieldItem(
            id="collection",
            title="Payment collection: mobile money coverage and agents",
            kind="interview",
            block="block9",
            method="mobile-money agents and the household survey's phone questions",
            sets="block 9's payment rate and collection channel",
            returns_to="key-informant file (block 9's operating model)",
            form="key_informant",
            parameter="payment_rate",
            team_days=0.25,
        ),
        FieldItem(
            id="network_walk",
            title="The walk of the routed network, corners and crossings",
            kind="observation",
            block="block7",
            method="GPS points at the route corners, the unreachable buildings, the existing "
            "poles and lines, on the last full day",
            sets="block 7's route and bill of quantities",
            returns_to="gps points file (block 7's surveyed network, block 2's overrides)",
            form="gps",
            parameter="capex",
            team_days=1.0,
        ),
        FieldItem(
            id="building_sample",
            title="A sample of buildings to check the classification and the roof material",
            kind="observation",
            block="block2",
            method="visit the sampled buildings, record class, use and roof material",
            sets="block 2's classes (and the classifier's roof sample)",
            returns_to="gps points file (block 2's overrides)",
            form="gps",
            team_days=0.5,
        ),
        FieldItem(
            id="operating_model",
            title="Who would run it, who collects, who guards",
            kind="decision",
            block="block9",
            method="the community meeting, the district, candidate operators",
            sets="block 9's operating model",
            returns_to="key-informant file (block 9's operating model)",
            form="key_informant",
            team_days=0.25,
        ),
        FieldItem(
            id="overhead_underground",
            title="Overhead or underground lines, and why",
            kind="decision",
            block="block7",
            method="asked at the community meeting and at the chief's interview, the reason "
            "recorded (theft of buried cable is the usual one)",
            sets="block 7's construction type",
            returns_to="key-informant file",
            form="key_informant",
            team_days=0.0,
        ),
    ]
    if inp.plots and any(pl.get("genset") for pl in inp.plots):
        items.append(
            FieldItem(
                id="existing_generator",
                title="Whether the existing generator is worth keeping",
                kind="decision",
                block="block6",
                method="inspect the generator, its hours and fuel log",
                sets="block 6's brownfield option",
                returns_to="key-informant file",
                form="key_informant",
            )
        )
    return items


# the register's own order (block 10), "review" a referral after the field items
RISK_ORDER = {
    "high": 0,
    "field": 1,
    "review": 2,
    "medium": 3,
    "low": 4,
    "not_assessed": 5,
    "none": 6,
}


def risk_items(inp: FieldPlanInputs) -> list[FieldItem]:
    """Block 10's field checks: one item per register row sent to the field,
    the highest level first. Land tenure and community acceptance are already the plan's
    prerequisites, so their rows are not repeated."""
    rows = sorted(
        (r for r in inp.risks or () if r.get("send_to_field", True)),
        key=lambda r: (RISK_ORDER.get(str(r.get("level")), 9), str(r.get("id"))),
    )
    out = []
    for r in rows:
        if r.get("id") in ("land_tenure", "community_acceptance"):
            continue
        out.append(
            FieldItem(
                id=f"risk:{r.get('id')}",
                title=f"{r.get('item')} ({r.get('level')} from the desk)",
                kind="observation",
                block="block10",
                method=str(r.get("field_check") or ""),
                sets=f"block 10's {r.get('item')} row",
                returns_to="key-informant file (block 10's register)",
                form="key_informant",
                team_days=0.0,
            )
        )
    return out


def context_items(inp: FieldPlanInputs) -> list[FieldItem]:
    """The site context lines' checks: an observation each, on the key-informant form, with no team
    days of its own (a phone in the hand during the visit)."""
    return [
        FieldItem(
            id=f"context:{c.get('id')}",
            title=f"{c.get('item')} ({c.get('why')})",
            kind="observation",
            block="context",
            method=str(c.get("field_check") or ""),
            sets=str(c.get("sets") or ""),
            returns_to="key-informant file (the site's context)",
            form="key_informant",
            team_days=0.0,
        )
        for c in inp.context_checks
    ]


def rank(items: list[FieldItem], inp: FieldPlanInputs) -> list[FieldItem]:
    """Prerequisites first, then the quantitative items by their swing (USD per connection
    across the parameter's range, which already spans it), then the rest. The range's width
    is kept on the item for information."""
    rows = {str(r.get("parameter")): r for r in inp.tornado}
    band = inp.share_band or {}
    for it in items:
        row = rows.get(it.parameter or "")
        if row is None or it.prerequisite:
            continue
        swing = swing_per_connection(row, inp.connections)
        width = range_width(str(row.get("range") or ""))
        basis = f"block 9's tornado range, {row.get('range')}"
        if it.parameter == "connections" and band.get("p50"):
            width = round((float(band["p90"]) - float(band["p10"])) / float(band["p50"]), 4)
            basis = "block 3's connection share, P10 to P90 over P50"
        if it.id == "network_walk":
            swing = round(swing * inp.network_capex_share, 2)
            basis += f", the network's {inp.network_capex_share:.0%} of the capital cost"
        if it.id == "business_survey":
            swing = round(swing * inp.productive_kwh_share, 2)
            basis += f", the businesses' {inp.productive_kwh_share:.0%} of the kWh"
        it.swing_usd, it.width, it.width_basis = swing, width, basis
        it.score = round(swing, 2)
    dropped = set(inp.dropped)
    for it in items:
        # a prerequisite is never dropped
        it.dropped = it.id in dropped and not it.prerequisite
    order = {k: i for i, k in enumerate(it.id for it in items)}
    ranked = sorted(
        items,
        key=lambda it: (
            0 if it.prerequisite else (1 if it.score is not None else 2),
            -(it.score or 0.0),
            order[it.id],
        ),
    )
    for i, it in enumerate(ranked, 1):
        it.rank = i
    return ranked


# ------------------------------------------------------------------ s3.4 key informants


def informants(inp: FieldPlanInputs) -> list[Informant]:
    kf = "key-informant file"
    rows = [
        Informant(
            who="The chief or community leader",
            questions=[
                "Would the community accept a mini-grid here?",
                "Is the power-house plot available, under whose tenure, on what terms?",
                "Can a community meeting be held, when and where?",
                "Overhead or underground lines, and why?",
            ],
            sets="blocks 5 and 10, block 7's construction type",
            returns_to=kf,
        ),
        Informant(
            who="The electrification commission or its equivalent, where one exists",
            questions=["Who speaks for the community on electricity?", "Who would guard the site?"],
            sets="block 9's operating model",
            returns_to=kf,
        ),
        Informant(
            who="The district administrator and the district energy or planning officer",
            questions=[
                "Is the place designated for the grid, a mini-grid or off-grid?",
                "Which permits does the licence category need, in what order?",
            ],
            sets="block 1's class and the permit steps",
            returns_to=kf,
        ),
        Informant(
            who="The utility's district office",
            questions=["Does the utility intend to reach this place, and when?"],
            sets="block 1's grid-arrival inputs, block 9's grid comparison",
            returns_to=kf,
        ),
        Informant(
            who="The school head and the health-facility manager",
            questions=["What loads, at what hours, and who would pay the bill?"],
            sets="block 3's public loads",
            returns_to=kf,
        ),
        Informant(
            who="The largest commercial users",
            questions=[
                "What is the largest load and when does it run?",
                "What would you sign for?",
            ],
            sets="block 4's loads",
            returns_to="business survey",
        ),
        Informant(
            who="Candidate operators for the top candidates",
            questions=["Is there a buyer?", "Who would operate it?", "What would it displace?"],
            sets="block 4's candidates",
            returns_to="business survey",
        ),
        Informant(
            who="Women's groups",
            questions=[
                "Cooking and small business: what would change with electricity?",
                "Who decides on the connection in the household, and who pays?",
            ],
            sets="block 3's gender split",
            returns_to=kf,
        ),
        Informant(
            who="Mobile-money agents",
            questions=["Coverage, fees and float: could bills be collected through you?"],
            sets="block 9's payment rate and collection channel",
            returns_to=kf,
        ),
    ]
    if inp.licence:
        rows.append(
            Informant(
                who="The regulator",
                questions=[f"The steps and the timeline for the {inp.licence} licence"],
                sets="the permit steps",
                returns_to=kf,
            )
        )
    return rows


# ------------------------------------------------------------------ s3.5 GPS points


def _turn(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    k = math.cos(math.radians(b[1]))
    v1 = ((b[0] - a[0]) * k, b[1] - a[1])
    v2 = ((c[0] - b[0]) * k, c[1] - b[1])
    n1, n2 = math.hypot(*v1), math.hypot(*v2)
    if n1 == 0 or n2 == 0:
        return 0.0
    cos = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
    return math.degrees(math.acos(cos))


def _straight(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    """The deflection at b in degrees, 0 for a straight line."""
    return _turn(a, b, c)


def route_points(
    lines: Sequence[Sequence[tuple[float, float]]], angle: float = 35.0
) -> list[tuple[float, float, str]]:
    """The route's junctions (three or more legs), line ends, and corners where the line
    turns by more than `angle` degrees. Nodes are keyed to 1e-7 degrees."""

    def key(pt: tuple[float, float]) -> tuple[float, float]:
        return (round(pt[0], 7), round(pt[1], 7))

    nbrs: dict[tuple[float, float], set[tuple[float, float]]] = {}
    for ln in lines:
        pts = [key(p) for p in ln]
        for a, b in itertools.pairwise(pts):
            if a != b:
                nbrs.setdefault(a, set()).add(b)
                nbrs.setdefault(b, set()).add(a)
    out: list[tuple[float, float, str]] = []
    for node in sorted(nbrs):
        adj = sorted(nbrs[node])
        if len(adj) >= 3:
            out.append((node[0], node[1], "junction"))
        elif len(adj) == 1:
            out.append((node[0], node[1], "line end"))
        elif _straight(adj[0], node, adj[1]) > angle:
            out.append((node[0], node[1], "corner"))
    return out


def _stable(ident: str) -> int:
    h = 2166136261
    for ch in ident.encode():
        h = ((h ^ ch) * 16777619) & 0xFFFFFFFF
    return h


def building_sample(
    buildings: Sequence[Mapping[str, Any]], per: int
) -> list[tuple[str, Mapping[str, Any]]]:
    """The building sample, stratified by the twin's classes ("class/subtype"), a stable draw
    by id: (class, building), the classes in order."""
    by: dict[str, list[Mapping[str, Any]]] = {}
    for b in buildings:
        by.setdefault(f"{b.get('class')}/{b.get('subtype')}", []).append(b)
    out: list[tuple[str, Mapping[str, Any]]] = []
    for klass in sorted(by):
        out += [(klass, b) for b in sorted(by[klass], key=lambda b: _stable(str(b["id"])))[:per]]
    return out


def _home_cells(buildings: Sequence[Mapping[str, Any]], per: int) -> HomeCells:
    sampled = [
        str(b["id"]) for _, b in building_sample(buildings, per) if b.get("class") == "residential"
    ]
    return HomeCells(buildings, sampled)


def field_cells(
    buildings: Sequence[Mapping[str, Any]], assumptions: Mapping[str, Any] | None = None
) -> HomeCells:
    """The site's homes in their 100 m cells, each cell's sampled homes first: the cells the plan
    gives, for the return path to apply a cell's answers to its homes. `buildings` is the plan's
    pool, as `FieldPlanInputs.buildings`."""
    per = int(values(resolve(PARAMS, assumptions, "block11"))["building_sample"])
    return _home_cells(buildings, per)


# what each kind of point asks when it stands at a home and goes into the home's cell
AT_A_HOME = {
    "business": (
        "business run from a home",
        "businesses run from a home",
        "the business questionnaire",
    ),
    "unreachable": (
        "unreachable home",
        "unreachable homes",
        "is there a path or crossing the routing missed?",
    ),
    "route": ("route point at a home", "route points at a home", "can a pole stand near it?"),
    "existing_line": (
        "existing line at a home",
        "existing lines at a home",
        "conductor, poles and condition: live or dead, whose?",
    ),
    "plot": (
        "power-house plot at a home",
        "power-house plots at a home",
        "whose land is it, is it available?",
    ),
    "building": ("other building at a home", "other buildings at a home", "what is it used for?"),
}


def _many(n: int, one: str, more: str) -> str:
    return f"{n} {one if n == 1 else more}"


def to_cells(pts: Sequence[Point], cells: HomeCells) -> tuple[list[Point], int]:
    """The points with every home taken out: a sampled home, and any point within `cells.NEAR_M` of
    a home's centre, goes into the home's 100 m cell, which carries the count of homes to visit and
    the rule for choosing them on the ground. Returns the points left, then the cells, and the
    sampled homes given as cells."""
    kept: list[Point] = []
    folded: dict[str, dict[str, int]] = {}
    for pt in pts:
        own = pt.id.removeprefix("building-") if pt.kind == "building" else None
        home: str | None = own if own is not None and own in cells.of else None
        what = "home" if home is not None else pt.kind
        if home is None:
            home = cells.home_at(pt.lon, pt.lat)
        if home is None:
            kept.append(pt)
            continue
        at = folded.setdefault(cells.of[home], {})
        at[what] = at.get(what, 0) + 1
    out: list[Point] = []
    sample = 0
    for cid, cell in cells.cells.items():  # the lattice's order, south-west first
        if cid not in folded:
            continue
        at = folded[cid]
        visit = at.get("home", 0)
        sample += visit
        held = len(cell.homes)
        parts = [f"{visit} of {held} homes to visit"] if visit else []
        asks = (
            [
                cell_rule(visit, held),
                "Each home: what is it used for? Roof material? Households living in it?",
            ]
            if visit
            else []
        )
        for kind, (one, more, ask) in AT_A_HOME.items():
            if at.get(kind):
                parts.append(_many(at[kind], one, more))
                asks.append(f"{_many(at[kind], one, more).capitalize()}: {ask}")
        lon, lat = cell.centre
        out.append(
            Point(
                id=cid,
                kind="cell",
                lon=lon,
                lat=lat,
                label=f"Cell {cid}: " + ", ".join(parts),
                question=" ".join(asks),
                homes=visit,
                homes_in_cell=held,
                rule=cell_rule(visit, held) or None,
                bounds=list(cell.bounds),
            )
        )
    return kept + out, sample


def _off_home(b: Mapping[str, Any], cells: HomeCells, k: int) -> dict[str, Any]:
    """A business or candidate as the plan lists it, the `k`th: one that stands at a home (within
    `NEAR_M` of a home's centre) gives its cell in place of its point and its building, and an id of
    its cell's."""
    out = dict(b)
    if out.get("lon") is None or out.get("lat") is None:
        return out
    home = cells.home_at(float(out["lon"]), float(out["lat"]))
    if home is not None:
        for key in ("lon", "lat", "building_id", "x", "y"):
            out.pop(key, None)
        out["cell"] = cells.of[home]
        out["id"] = f"{cells.of[home]}-business-{k}"
    return out


def points(inp: FieldPlanInputs, p: Mapping[str, Any]) -> tuple[list[Point], list[str]]:
    notes: list[str] = []
    pts: list[Point] = []
    for i, pl in enumerate(inp.plots):
        if pl.get("lon") is None:
            continue
        which = "the chosen plot" if i == 0 else f"candidate plot {i + 1}"
        pts.append(
            Point(
                id=f"plot-{i + 1}",
                kind="plot",
                lon=float(pl["lon"]),
                lat=float(pl["lat"]),
                label=f"Power house, {which}",
                question="Whose land is it, is it available, on what terms? "
                "Is the ground flat and dry?",
            )
        )
    route = route_points(inp.backbone, float(p["corner_angle_deg"]))
    cap = int(p["max_points"])
    if len(route) > cap // 2:
        notes.append(
            f"the route has {len(route)} corners, junctions and ends: the plan keeps "
            f"{cap // 2}, the junctions first"
        )
        route = sorted(route, key=lambda r: (r[2] != "junction", _stable(f"{r[0]}{r[1]}")))[
            : cap // 2
        ]
        route.sort()
    for j, (lon, lat, what) in enumerate(route, 1):
        pts.append(
            Point(
                id=f"route-{j}",
                kind="route",
                lon=lon,
                lat=lat,
                label=f"Route {what} {j}",
                question="Can a pole stand here? Trees, water, steep ground or a field in the way?",
            )
        )
    for k, u in enumerate(inp.unreachable[: max(cap // 6, 1)], 1):
        if u.get("lon") is None:
            continue
        pts.append(
            Point(
                id=f"unreachable-{k}",
                kind="unreachable",
                lon=float(u["lon"]),
                lat=float(u["lat"]),
                label=f"Unreachable building {k}",
                question="Is there a path or crossing the routing missed?",
            )
        )
    if len(inp.unreachable) > max(cap // 6, 1):
        notes.append(f"{len(inp.unreachable)} unreachable buildings: the walk visits a sample")
    for m, ln in enumerate(inp.existing_lines[:10], 1):
        if not ln:
            continue
        lon, lat = ln[len(ln) // 2]
        pts.append(
            Point(
                id=f"line-{m}",
                kind="existing_line",
                lon=float(lon),
                lat=float(lat),
                label=f"Existing line {m}",
                question="Conductor, poles and condition. Live or dead? Whose?",
            )
        )
    for b in inp.businesses:
        if b.get("lon") is None:
            continue
        pts.append(
            Point(
                id=f"business-{b['id']}",
                kind="business",
                lon=float(b["lon"]),
                lat=float(b["lat"]),
                label=str(b.get("type") or "Business"),
                question="The business questionnaire",
            )
        )
    # the building sample, stratified by the twin's classes, a stable draw by id; its homes leave
    # the plan as cells
    for klass, b in building_sample(inp.buildings, int(p["building_sample"])):
        pts.append(
            Point(
                id=f"building-{b['id']}",
                kind="building",
                lon=float(b["lon"]),
                lat=float(b["lat"]),
                label=f"Building, twin says {klass}",
                question="What is it used for? Roof material? Households living in it?",
            )
        )
    return pts, notes


def _geometry(x: Point) -> dict[str, Any]:
    if x.kind == "cell" and x.bounds:
        w, s, e, n = x.bounds
        return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}
    return {"type": "Point", "coordinates": [round(x.lon, 7), round(x.lat, 7)]}


def geojson(pts: Sequence[Point], home_cells: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """The points to visit, a cell of homes as its square, then every other cell of homes with
    nothing to visit, so a household survey answer anywhere can name its cell."""
    features = [
        {
            "type": "Feature",
            "geometry": _geometry(x),
            "properties": {
                "id": x.id,
                "kind": x.kind,
                "label": x.label,
                "question": x.question,
                **(
                    {"homes_to_visit": x.homes, "homes": x.homes_in_cell, "rule": x.rule}
                    if x.kind == "cell"
                    else {}
                ),
            },
        }
        for x in pts
    ]
    visited = {x.id for x in pts if x.kind == "cell"}
    for c in home_cells:
        if c["id"] in visited:
            continue
        w, s, e, n = c["bounds"]
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]],
                },
                "properties": {
                    "id": c["id"],
                    "kind": "cell",
                    "label": f"Cell {c['id']}: {c['homes']} homes, none sampled",
                    "question": "A household survey answer from a home here carries "
                    "this cell's id.",
                    "homes_to_visit": 0,
                    "homes": c["homes"],
                    "rule": None,
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def _xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def gpx(pts: Sequence[Point], name: str) -> str:
    """GPX 1.1 waypoints, the label as the name and the question as the description."""
    wpts = "".join(
        f'<wpt lat="{x.lat:.7f}" lon="{x.lon:.7f}"><name>{_xml(x.label)}</name>'
        f"<desc>{_xml(x.question)}</desc><type>{_xml(x.kind)}</type></wpt>\n"
        for x in pts
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="GISEle-L" xmlns="http://www.topografix.com/GPX/1/1">\n'
        f"<metadata><name>{_xml(name)}</name></metadata>\n{wpts}</gpx>\n"
    )


# ------------------------------------------------------------------ s3.6 prices


def prices(inp: FieldPlanInputs) -> list[PriceLine]:
    """Every block 8 line that resolved to a default, the lines that move the total most
    first."""
    capex = sum(float(ln.get("amount_usd") or 0) for ln in inp.cost_lines if ln.get("capex"))
    out = []
    seen: set[str] = set()
    for ln in inp.cost_lines:
        if ln.get("tag") != "default" or ln["line"] in seen:
            continue
        # taxes and the shares of other lines are not prices anyone quotes in the field
        u = str(ln.get("unit_cost_unit") or "")
        if ln.get("group") == "taxes" or "%" in u or "share" in u:
            continue
        seen.add(str(ln["line"]))
        amt = ln.get("amount_usd")
        out.append(
            PriceLine(
                line_id=str(ln["line"]),
                item=str(ln.get("item") or ln["line"]),
                unit=str(ln.get("unit") or ""),
                model_value=ln.get("unit_cost"),
                model_unit=ln.get("unit_cost_unit"),
                tag="default",
                amount_usd=None if amt is None else round(float(amt), 2),
                share_of_capex=round(float(amt) / capex, 4)
                if amt and capex and ln.get("capex")
                else None,
                note=ln.get("note"),
            )
        )
    out.sort(key=lambda r: -(r.amount_usd or 0.0))
    return out


EXTRA_PRICES = (
    ("diesel", "Diesel at the nearest pump", "local currency per litre"),
    ("labour_day", "Unskilled labour, one day", "local currency per day"),
    ("labour_skilled_day", "Skilled labour (electrician), one day", "local currency per day"),
    ("pole_local", "A treated wooden pole from a local supplier", "local currency per pole"),
    ("sand", "Sand, delivered", "local currency per m3"),
    ("transport_city", "Transport of a truckload from the nearest city", "local currency per trip"),
)


# ------------------------------------------------------------------ s3.7 decisions


def decisions(inp: FieldPlanInputs) -> list[Decision]:
    rows = [
        Decision(
            question="Overhead or underground lines",
            block="block7",
            sets="the construction type and its cost lines",
            asked_at="community meeting and the chief's interview",
        ),
        Decision(
            question="The plot for the power house",
            block="block5",
            sets="the root point of the network",
            asked_at="the chief, the district land office and the walk",
        ),
        Decision(
            question="The operating model the community and the district prefer",
            block="block9",
            sets="block 9's leading operating model",
            asked_at="community meeting and the district",
        ),
        Decision(
            question="Tariff acceptance at the configured offer",
            block="block9",
            sets="the offer (tariff, connection fee, instalments)",
            asked_at="community meeting and the household survey",
        ),
    ]
    if any(pl.get("genset") for pl in inp.plots):
        rows.append(
            Decision(
                question="Whether the existing generator is worth keeping",
                block="block6",
                sets="the brownfield option",
                asked_at="inspection",
            )
        )
    return rows


# ------------------------------------------------------------------ s3.8 schedule, budget


def schedule(
    samples: Sequence[SectionSample],
    items: Sequence[FieldItem],
    days: int,
    team: int,
    per_day: float,
    meeting: bool,
    n_business: int,
) -> tuple[list[Day], list[str]]:
    """Prerequisites first, the survey spread across sections by sample size, the
    interviews around the community meeting, the walk on the last full day."""
    notes: list[str] = []
    days = max(int(days), 1)
    live = {it.id for it in items if not it.dropped}
    out = [Day(day=d, tasks=[]) for d in range(1, days + 1)]
    first = out[0]
    first.tasks += [
        "Courtesy visit to the chief or community leader: acceptance, land tenure of the plot",
        "District administrator and district energy or planning officer: plan designation, permits",
    ]
    if meeting:
        meet_day = out[min(1, days - 1)]
        meet_day.tasks.append(
            "Community meeting: acceptance, the offer and the tariff, overhead or underground, "
            "the operating model"
        )
    else:
        notes.append("no community meeting: acceptance and the tariff rest on the interviews alone")
    last = out[-1]
    survey_days = out[1:-1] if days >= 3 else out
    cap_day = int(max(team, 1) * per_day)
    queue: list[tuple[str, int]] = []
    if "household_survey" in live:
        queue = [(f"section {s.section}", s.sample) for s in samples if s.sample > 0]
    if "business_survey" in live and n_business:
        queue.append(("businesses", n_business))
    di = 0
    for what, n in queue:
        left = n
        while left > 0 and di < len(survey_days):
            d = survey_days[di]
            room = cap_day - d.interviews
            if room <= 0:
                di += 1
                continue
            k = min(room, left)
            d.interviews += k
            d.tasks.append(f"Survey {what}: {k} interviews")
            left -= k
        if left > 0:
            notes.append(
                f"{what}: {left} interviews do not fit in {days} days with a team of {team}; "
                "add days or people, or drop lower-ranked items"
            )
    # interviews around the meeting, the key informants on the survey days' margins
    ki = [
        "Utility district office: grid-arrival intentions",
        "School head and health-facility manager: public loads, who pays",
        "Women's groups: cooking, small business, who decides and pays",
        "Mobile-money agents: the collection channel",
        "Candidate operators and the largest commercial users",
    ]
    for j, t in enumerate(ki):
        (survey_days[j % len(survey_days)] if survey_days else first).tasks.append(t)
    walk = []
    if "network_walk" in live:
        walk.append(
            "Walk the routed network with the community representative: corners, "
            "crossings, existing lines, GPS points"
        )
    if "building_sample" in live:
        walk.append("Visit the building sample: class, use, roof material")
    if "prices" in live or "staff_rates" in live:
        walk.append("Price sheet with local suppliers, diesel at the pump, a transport quote")
    last.tasks += walk
    return out, notes


def budget(days: int, team: int, p: Mapping[str, Any], cap: float | None) -> Budget:
    pd = float(p["per_diem_usd"])
    car = float(p["vehicle_usd_day"])
    trip = float(p["trip_usd"])
    lines: list[dict[str, Any]] = [
        {
            "line": "per diem",
            "basis": f"{team} people x {days} days x USD {pd:g}",
            "usd": team * days * pd,
        },
        {"line": "vehicle", "basis": f"{days} days x USD {car:g}", "usd": days * car},
        {"line": "trip from the nearest city", "basis": "return", "usd": trip},
    ]
    central = sum(float(ln["usd"]) for ln in lines)
    s = float(p["budget_spread"])
    return Budget(
        central_usd=round(central, 2),
        low_usd=round(central * (1 - s), 2),
        high_usd=round(central * (1 + s), 2),
        lines=lines,
        cap_usd=cap,
        within_cap=None if cap is None else central * (1 + s) <= cap,
        basis="per diem, vehicle and the trip, placeholders tagged default until the country "
        "table carries the rates",
    )


# ------------------------------------------------------------------ the plan


def build_plan(inp: FieldPlanInputs, *, home_points: bool = False) -> FieldPlan:
    """The plan from the run's outputs. `home_points` is the granular view the server serves until
    the release (`gisele.api.release`): the sampled homes, and a business or candidate at a home,
    keep their points. Without it every home is its 100 m cell."""
    p_in = resolve(PARAMS, inp.assumptions, "block11")
    p = values(p_in)
    notes: list[str] = []
    samples = []
    for sec in sorted(inp.households_by_section):
        hh = int(inp.households_by_section[sec])
        n, rule = sample_size(hh, float(p["precision"]), float(p["confidence"]), int(p["floor"]))
        samples.append(SectionSample(section=int(sec), households=hh, sample=n, rule=rule))
    items = rank(_items(inp, samples, p) + risk_items(inp) + context_items(inp), inp)
    pts, pnotes = points(inp, p)
    notes += pnotes
    cells = _home_cells(inp.buildings, int(p["building_sample"]))
    if home_points:
        home_sample = sum(
            1 for x in pts if x.kind == "building" and x.id.removeprefix("building-") in cells.of
        )
        if home_sample:
            notes.append(
                f"the {home_sample} sampled homes are given as their points, the granular view "
                "until the release; at the release each is given as its 100 m cell"
            )
    else:
        pts, home_sample = to_cells(pts, cells)
        if home_sample:
            notes.append(
                f"the {home_sample} sampled homes are given as their 100 m cells, with how many "
                "to visit in each and the rule for choosing them on the ground"
            )
    days, team = int(p["days"]), int(p["team"])
    sched, snotes = schedule(
        samples,
        items,
        days,
        team,
        float(p["interviews_per_day"]),
        inp.meeting,
        len(inp.businesses) + len(inp.candidates),
    )
    notes += snotes
    desk = [
        {
            "parameter": str(r.get("parameter")),
            "range": r.get("range"),
            "swing_usd": swing_per_connection(r, inp.connections),
            "why": "a finance or tax parameter: checked at the desk, not in the field",
        }
        for r in inp.tornado
        if str(r.get("parameter")) not in FIELD_PARAMETERS
    ]
    if inp.risks is None:
        notes.append(
            "block 10's register is not built yet: its field checks join this list when it lands"
        )
    if inp.candidates_note:
        notes.append(f"block 4's candidates: {inp.candidates_note}")
    listed = [*inp.businesses, *({**dict(c), "candidate": True} for c in inp.candidates[:2])]
    biz = [dict(b) if home_points else _off_home(b, cells, k) for k, b in enumerate(listed, 1)]
    return FieldPlan(
        site_id=inp.site_id,
        items=items,
        samples=samples,
        sample_total=sum(s.sample for s in samples),
        informants=informants(inp),
        businesses=biz,
        points=pts,
        home_sample=home_sample,
        home_points=home_points,
        home_cells=[
            {"id": cid, "bounds": list(c.bounds), "homes": len(c.homes)}
            for cid, c in cells.cells.items()
        ],
        prices=prices(inp),
        decisions=decisions(inp),
        schedule=sched,
        budget=budget(days, team, p, inp.budget_cap_usd),
        desk_only=desk,
        notes=notes,
        parameters={k: v.as_value().model_dump(mode="json") for k, v in p_in.items()},
        inputs={
            "connections": inp.connections,
            "meeting": inp.meeting,
            "dropped": sorted(inp.dropped),
            "country": inp.country,
        },
    )
