"""Block 4, productive use: layer one (what is there now) and layer three (uptake) on the central
bundle, with profiles into the site's hourly year.

Layer one. Commercial and industrial buildings of the twin, and markets, map to one of the sixteen
types: a building tag first (a mill, an entertainment building), then an Overture place inside the
footprint (a restaurant, a barber, a tailor), then retail for a tagged shop. Buildings the twin
called commercial from shape and roadside position alone get a type drawn per Monte Carlo draw from
the sector shares (AMDA's order, trade then services then light manufacturing, until the archetype
library brings the district's shares). Machinery (mills, welders, carpentry) is not in the shares:
it enters only where the twin finds it or the user pins it. Pinned loads carry the U tag and their
source, and are taken at the rating and hours the user gives (or the type's placeholders): the price
response does not apply to them. Each user carries a generator baseline: the chance it runs a genset
(the Enterprise Survey rate scaled by type) and, if it does, the fuel it burns, which prices its
electricity today (the revealed willingness to pay, the ceiling on the commercial tariff in block
9).

The density target (12 productive users per 100 connected households by year 3, from AMDA's 10 to
15% of connections) counts every productive user: layer one's and the new entrepreneurs of lever 2.
Expected users, placed on the roadside houses, fill only what is left of it (before, the new
entrepreneurs came on top).

Calibration. The trade and services types' daily energy (the sector mix and the small types,
machinery excluded) is scaled by one factor so the sector-mix mean equals AMDA 2024's commercial
consumption per user in the site's region at that region's average commercial tariff (table 7 and p.
51): 13.1 kWh a month at USD 0.38 per kWh in Eastern and Southern Africa, 39.8 kWh at USD 0.25 in
Western and Central Africa (AMDA's 2023 prices; the price response's scenario reads them at 2025
prices, USD 0.4015 and 0.2641). The portfolio's "just over 26" (p. 50) mixes the two regions, whose
tariffs differ, so the regional pair is used. Machinery and the other equipment types keep their
placeholders.

Layer three, central bundle: 5% of connected households start a small business by year 5 (lever 2,
the evidence review's central share), following a logistic that reaches its level by year 3; the
anchor pinned by the user runs from year 1; appliance financing is off.

Price response. Off by default: the elasticity is 0, so productive volume does not move with the
tariff, as households' does not (block 3's consumption elasticity is 0). The named scenario, -0.5
with the range -0.2 to -1.0 beside it, scales productive volume as the ratio of the per-kWh tariff
to the reference tariff (the calibration tariff) to the power of the elasticity, bounded to 0.5 and
2 (the cap is editable): no small-business estimate for sub-Saharan Africa or a comparable setting
was reachable, and the all-customer mini-grid evidence brackets it (-1 before). Anchors
buy under contract and do not respond, and pins are taken as given. Households are block 3's and are
not price-elastic here.

Profiles. Block 3's residential and public hours plus these give the site's hourly year, and the
daytime share (06:00 to 18:00) is what block 6 cares about. Public facilities stay block 3's, so
nothing is counted twice.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict, Field

from gisele.core.amda import AMDA_2024, by_region
from gisele.core.block3.demand import band
from gisele.core.block4.anchor import Anchor
from gisele.core.params import Param, param, resolve
from gisele.core.pins import Pin, productive_pins, units
from gisele.core.types import Band, FeatureSet, Tag, Value

CODE_VERSION = "block4/38"
OUTPUT_VERSION = "block4/20"
# what a run with a spread or irrigation case prints (28's format, byte for byte)
IRRIGATION_OUTPUT_VERSION = "block4/28"
# A fixed format of its own, above the current cache version (23).
FACILITIES_OUTPUT_VERSION = "block4/24"
SPEC = "docs/methods/05-productive-use.md"


ELASTICITY_EVIDENCE = (
    "no small-business estimate for sub-Saharan Africa or a comparable setting was reachable; "
    "central -0.5, range -0.2 to -1.0. The all-customer mini-grid evidence brackets it: "
    "Mueller, Thompson and Gadgil (2018), Development Engineering 3, 12-22, doi "
    "10.1016/j.deveng.2017.12.001, about -0.15 (Nepal micro-hydro); RMI's Toto case, about -0.2 "
    "short run (Nigeria, one site); CrossBoundary Sierra Leone 2024, tariff -41%, consumption "
    "+58% against +6% in the control, about -0.76; CrossBoundary Tanzania, USD 0.93 of each "
    "dollar saved re-spent, about -0.9"
)
# the price response's named scenario: the elasticity the Study options switch sets when on; off,
# the default, the elasticity is 0
ELASTICITY_SCENARIO = -0.5
PRICE_RESPONSE_OFF = "off by default, as households' is (block3.consumption_elasticity is 0)"
YEARS = 20
DAY_START, DAY_END = 6, 18

# lever 2, the share of connected households that start a small business by year 5.
UPTAKE_REVIEW = "docs/methods/05-productive-use.md"
LEVER2_SCENARIO = (
    "No additional businesses: 0% of connected households start a small business by year 5"
)
LEVER2_NOTE = (
    "No study at rural mini-grid sites yet supports a positive share; this figure is the "
    "user's own."
)
LEVER2_BASIS = (
    f"{LEVER2_SCENARIO}, the named default scenario. No study at rural "
    "mini-grid sites supports a positive share: Lee, Miguel and Wolfram 2020, the one "
    "randomised trial, find no significant effect of a connection on business ownership "
    "(+2.9 points, s.e. 2.2, Kenya); Masselus et al. 2025 measure grid households that use "
    'electric appliances to earn money (4.5% after up to ten years, Rwanda) and find "no '
    'indication for noteworthy enterprise creation"; Carabajal et al. 2024 have no '
    f"comparison group ({UPTAKE_REVIEW}, rows 4a to 4d)"
)
LEVER2_SOURCES = (
    "Lee, Miguel and Wolfram 2020, JPE 128(4), Table 3, row C1: no significant effect of a "
    "connection on business ownership, +2.9 points (s.e. 2.2), Kenya; cited for the 0%",
    "Levine et al. 2022",
    "Masselus et al. 2025, Nature Communications 16, 10942: 4.5% of grid-connected households "
    'in rural Rwanda use electric appliances to earn money after up to ten years, and "no '
    'indication for noteworthy enterprise creation"; a different measure, not a business '
    "start rate",
    "Carabajal et al. 2024, ERIS 4, 025005: an operator's before-after study of mini-grid "
    "customers in Kenya and Nigeria with no comparison group, so a business cannot be "
    "attributed to the connection",
)


def lever2_with_note(share: Param) -> Param:
    """Lever 2's share as the run used it: a share the user entered (tagged theirs by `resolve`)
    carries the note wherever it shows."""
    if share.tag is Tag.DEFAULT:
        return share
    return share.model_copy(update={"basis": f"{share.basis}. {LEVER2_NOTE}"})


PARAMS: dict[str, Param] = {
    "sector_shares": param(
        {
            "retail_shop": 0.40,
            "bar_restaurant": 0.12,
            "phone_charging": 0.10,
            "hair_salon": 0.10,
            "tailoring": 0.10,
            "guest_house": 0.04,
        },
        "share",
        "trade first, then services, then light manufacturing "
        "(AMDA fallback), weights normalised in use; the split is a placeholder until the "
        "archetype library's district sector shares (INDGEN) exist. Machinery (carpentry 6%, "
        "welding 4%, milling 4%) are out of the mix",
    ),
    "machinery_types": param(
        ["milling", "welding", "carpentry"],
        "types",
        "machinery enters only where the twin finds it or the user pins it, and stays outside "
        "the calibration",
    ),
    "amda_commercial_kwh_month": param(
        {"ESA": 13.1, "WCA": 39.8},
        "kWh per user per month",
        f"the calibration target for the sector-mix mean, by AMDA region: {AMDA_2024}, table 7, "
        "p. 51 (commercial ACPU, Eastern and Southern 13.1, Western and Central 39.8)",
    ),
    "household_entrepreneurs": param(
        False,
        None,
        "new micro-businesses among connected households, on the small types' profiles, at the "
        "share of connected households that start one by year 5 (the bundle's lever2_share). "
        "That share is 0% unless the user enters one, the named default scenario: no study at "
        "rural mini-grid sites supports a positive share. With productive use v2 sized into the "
        "run (the default) the productive users are the activities found on the ground and v2's "
        "strong-band candidates; on, these new micro-businesses come back on top of them; off, "
        "the default, they stay out. Block 4 on its own (v2 off) always counts them",
        sources=LEVER2_SOURCES,
    ),
    "machine_working_days": param(
        True,
        None,
        ""
        "Productive use v2 works out a machine's energy over the days its case runs (a hammer "
        "mill 300, a rice huller 200, a thresher 50) and its day is that energy over those days. "
        "Off, the load repeats that working day on all 365, so its year is above the case's (a "
        "mill's by 22%). On, the day in the load is the year's average, so the load's year is the "
        "case's, and the machine's rating and working day stay as they are; the irrigation case "
        "already does this. It acts with productive use v2 sized into the run, and is reported "
        "only when on",
    ),
    "productive_seasonality": param(
        True,
        None,
        f"{SPEC} (seasonality from the crop calendar for milling, pressing, drying and "
        "pumping) and the seasonal calendar: on, each "
        "business found on the ground or among productive use v2's candidates whose activity "
        "follows the harvest in v2's catalogue (a hammer mill or a rice huller at its "
        "off-season factor outside the main harvest, a sheller or a dryer only in it) takes "
        "v2's monthly factors for the site's zone of FEWS NET's Mozambique seasonal calendar "
        "in the hourly year the supply is sized on, scaled so its year's energy is unchanged, "
        "the default; off, block 4 repeats one productive day all year, as before the "
        "switch. It acts with productive use v2 sized into the run (on "
        "or found only), whose tables carry the calendar",
        sources=(
            "FEWS NET, Mozambique Seasonal Calendar (October 2024), "
            "https://fews.net/southern-africa/mozambique: main harvest mid-March to May in the "
            "south, April to mid-June in the centre, May to mid-July in the north; reused under "
            "the FEWS NET data and information use and attribution policy, credit FEWS NET",
            "E4I20 Annex 2: a mill's off-season throughput 80 to 85% of the harvest months' "
            "(productive use v2's catalogue, central 0.825)",
        ),
    ),
    "small_type_shares": param(
        {"retail_shop": 0.45, "phone_charging": 0.20, "tailoring": 0.20, "hair_salon": 0.15},
        "share",
        f"{SPEC} lever 2: new micro-entrepreneurs take the small types; split a placeholder",
    ),
    "density_per_100_households": param(
        12.0,
        "users per 100 connected households",
        f"{SPEC}: AMDA's 10 to 15% of connections commercial on operating "
        "mini-grids, until the IAES aggregates",
    ),
    "baseline_min_households": param(
        50, "households", "the expected baseline applies to sites with a road or 50 households"
    ),
    "es_generator_rate": param(
        0.25,
        "share of firms",
        "Enterprise Survey generator ownership, placeholder: the country table does not yet "
        "carry Mozambique's figure",
    ),
    "genset_kwh_per_litre": param(
        2.0, "kWh/litre", "a small generator at part load, placeholder, source to find"
    ),
    "reference_tariff_usd_kwh": param(
        {"ESA": 0.4015, "WCA": 0.2641},
        "USD/kWh",
        f"{SPEC}, the calibration tariff: the tariff at which the calibrated types' daily "
        f"energy holds, AMDA's average commercial tariff by region, {AMDA_2024}, p. 51 (Eastern "
        "and Southern USD 0.38, Western and Central USD 0.25, at 2023 prices), at 2025 prices: "
        "times d23 = 1.056583, USD 0.4015 and 0.2641. Only the price response's named scenario "
        "reads it; off, the default, it moves nothing",
    ),
    "elasticity": param(
        0.0,
        None,
        f"the price response, {PRICE_RESPONSE_OFF}: the businesses found and the expected users "
        f"keep their energy at any tariff. The named scenario is {ELASTICITY_SCENARIO:g}, with the "
        "range -1.0 to -0.2 beside it: their daily energy times (tariff / the reference "
        "tariff)^elasticity, within the volume bounds, never on anchors or pins (the Study options "
        f'switch "Productive price response" sets it). {SPEC}: {ELASTICITY_EVIDENCE}',
    ),
    "elasticity_range": param(
        [-1.0, -0.2],
        None,
        f"the range reported beside the named scenario's {ELASTICITY_SCENARIO:g} (the price "
        "response is off by default)",
    ),
    "volume_bounds": param([0.5, 2.0], "multiplier", f"{SPEC}; the cap stays editable at 2.0"),
    "three_phase_kw": param(5.0, "kW", f"{SPEC}: loads above a 5 kW rated motor"),
    "anchor_kw": param(25.0, "kW", f"{SPEC}: above 25 kW a load is an anchor"),
    "anchor_load_factor": param(
        0.7, "share", "an anchor draws 70% of its rated power over its hours, placeholder"
    ),
    "logistic_years": param(
        3,
        "years",
        f"{SPEC}: lever 2 reaches its level by year 3 (lever 1, the generic growth of the "
        "businesses found, is removed)",
    ),
}

SCENARIOS: dict[str, dict[str, Param]] = {
    name: {
        "lever2_share": param(
            0.0, "share of connected households", LEVER2_BASIS, sources=LEVER2_SOURCES
        ),
        "candidates_realised": param(c, "candidates", f"{SPEC} lever 3, {name}"),
        "income_feedback": param(f, "share", f"{SPEC}, {name}: +{f:.0%} monthly budget"),
    }
    for name, c, f in (
        ("low", 0, 0.0),
        ("central", 1, 0.10),
        ("high", 2, 0.20),
    )
}
FINANCING_MULTIPLIER = param(
    1.48, None, f"{SPEC} lever 5: CrossBoundary, +48% per user on financed sites"
)

# place categories inside a commercial building, first match wins
PLACE_TYPES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("mill",), "milling"),
    (("bakery",), "small_manufacturing"),
    (("restaurant", "bar", "cafe", "pub", "night", "food"), "bar_restaurant"),
    (("barber", "salon", "beauty", "hair"), "hair_salon"),
    (("hotel", "lodging", "guest", "hostel", "motel", "inn"), "guest_house"),
    (("tailor", "clothing", "fashion", "sewing", "textile"), "tailoring"),
    (("phone", "mobile", "electronic", "internet", "cyber", "computer", "print"), "phone_charging"),
    (("carpent", "furniture", "wood", "timber"), "carpentry"),
    (("weld", "metal", "mechanic", "garage", "auto_repair", "car_repair"), "welding"),
    (("water",), "water_pumping"),
)


@dataclass(frozen=True)
class UseType:
    type_id: str
    name: str
    appliances: str
    rated_kw: float
    daily_kwh: float
    start_hour: int
    end_hour: int
    three_phase: bool
    sector: str
    small_type: bool
    genset_multiplier: float
    crop_seasonal: bool
    shape: np.ndarray
    source: str


def load_types(text: str) -> dict[str, UseType]:
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        shape = np.array([float(v) for v in r["shape_24h"].split(";")], dtype=np.float64)
        out[r["type_id"]] = UseType(
            type_id=r["type_id"],
            name=r["name"],
            appliances=r["appliances"],
            rated_kw=float(r["rated_kw"]),
            daily_kwh=float(r["daily_kwh"]),
            start_hour=int(r["start_hour"]),
            end_hour=int(r["end_hour"]),
            three_phase=r["three_phase"] == "true",
            sector=r["sector"],
            small_type=r["small_type"] == "true",
            genset_multiplier=float(r["genset_multiplier"]),
            crop_seasonal=r["crop_seasonal"] == "true",
            shape=shape / shape.sum(),
            source=f"placeholder, source to check: {r['source_to_check']}",
        )
    return out


class SurveyedBusiness(BaseModel):
    """One row of a surveyed business list: tagged measured."""

    model_config = ConfigDict(frozen=True)

    name: str
    type_id: str
    kw: float | None = None
    kwh_day: float | None = None
    hours_per_day: float | None = None
    building_id: str | None = None
    lon: float | None = None
    lat: float | None = None


class ProductiveLoad(BaseModel):
    id: str
    type_id: str
    type_name: str
    status: str  # existing, existing_untyped, expected, surveyed, pinned, anchor
    building_id: str | None
    lon: float | None
    lat: float | None
    rated_kw: float
    daily_kwh_year1: float
    three_phase: bool
    genset_probability: float
    litres_per_day_if_genset: float
    revealed_wtp_usd_day_if_genset: float
    tag: Tag
    rule: str


class YearTotals(BaseModel):
    year: int
    users: Band
    kwh: Band
    new_entrepreneurs: Band
    peak_kw: Band
    daytime_share: float


class ProductiveResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    site_id: str
    aoi_hash: str
    scenario: str
    tariff_usd_kwh: Value
    price_multiplier: Value
    calibration: dict[str, Any]
    financing: bool
    loads: list[ProductiveLoad]
    users_by_type: dict[str, float]
    by_year: list[YearTotals]
    kwh_year: Value
    peak_kw: Value
    daytime_share: Value
    daytime_share_site: Value
    daily_profile_kw: dict[str, list[float]]
    genset: dict[str, Value]
    anchors: list[dict[str, Any]]
    candidates: Value
    interview_list: list[dict[str, str]]
    three_phase_loads: int
    parameters: dict[str, Value]
    warnings: list[str]
    code_version: str = OUTPUT_VERSION
    # the placed irrigation pumps, counted apart from the connections
    # (`productive_wiring.irrigation_points`); absent where no irrigation case is placed
    irrigation_points: dict[str, Any] | None = Field(default=None, exclude_if=lambda v: v is None)
    layers: dict[str, Any] = Field(default_factory=dict, exclude=True)
    # per-year hourly productive P50 (24 values) for the 8760, not serialised
    hourly: dict[str, Any] = Field(default_factory=dict, exclude=True)
    # the same, the activities found on the ground only (existing typed and untyped, pins, anchors):
    # without the expected baseline and the new entrepreneurs, for productive use v2's sized-in
    # loads; not serialised
    hourly_found: dict[str, Any] = Field(default_factory=dict, exclude=True)
    # the same, lever 2's new micro-entrepreneurs alone, for the household-entrepreneur switch; not
    # serialised
    hourly_new_entrepreneurs: dict[str, Any] = Field(default_factory=dict, exclude=True)
    # one new micro-entrepreneur's hourly day (lever 2's small-type mix at the run's price and
    # financing), the same every year: the population plan counts its own household entrepreneurs
    # and needs their day where lever 2's share is 0%; not serialised
    hourly_per_entrepreneur: list[float] = Field(default_factory=list, exclude=True)
    # with productive seasonality on: the found typed users' and pins' hourly day by type, year by
    # year, the parts of `hourly_found` whose type is known; not serialised
    hourly_found_by_type: dict[str, dict[str, Any]] = Field(default_factory=dict, exclude=True)
    # the same: the parts of `hourly` that follow the harvest, each with its day by year
    # ("day") and v2's twelve monthly factors ("factors"), which the run's 8760 scales by
    # month (`season.year_8760`); filled by productive use v2's wiring, not serialised
    seasonal: list[dict[str, Any]] = Field(default_factory=list, exclude=True)
    # per-draw productive kWh by year (draws x years), for block 9 and the loop
    draws: Any = Field(default=None, exclude=True)
    # Each found load's existing day, only when appliance finance needs it; never stored.
    hourly_loads: dict[str, dict[str, Any]] = Field(default_factory=dict, exclude=True)
    # `hourly` and `hourly_found` by activity, year by year, each adding up to its day; productive
    # use v2's wiring and appliance finance carry them on; not serialised
    hourly_by_group: dict[str, dict[str, Any]] = Field(default_factory=dict, exclude=True)
    hourly_by_group_found: dict[str, dict[str, Any]] = Field(default_factory=dict, exclude=True)
    # The productive day of years 1 and 5 by activity, adding up to `daily_profile_kw`'s productive
    # days
    daily_by_activity_kw: dict[str, dict[str, list[float]]] = Field(default_factory=dict)


@dataclass
class ProductiveInputs:
    site_id: str
    aoi_hash: str
    buildings: FeatureSet  # the twin table
    places: FeatureSet
    types: dict[str, UseType]
    connected_by_year: np.ndarray  # draws x years, connected households (block 3)
    residential_daily_kw: dict[str, list[float]]  # block 3's year1_p50 and year5_p50
    tariff_usd_kwh: float
    diesel_usd_l: float | None
    has_road: bool = True
    anchors: tuple[Anchor, ...] = ()
    survey: tuple[SurveyedBusiness, ...] = ()
    financing: bool = False
    scenario: str = "central"
    seed: int = 20260924
    assumptions: dict[str, Any] = field(default_factory=dict)
    pins: tuple[Pin, ...] = ()  # facilities the user pins; block 4 reads the productive ones
    region: str = "ESA"  # AMDA's region of the site, for the calibration pair
    public_building_ids: frozenset[str] = frozenset()
    public_pin_kinds: frozenset[str] = frozenset()


# --------------------------------------------------------------------------- helpers


def logistic_ramp(years: np.ndarray, full_by: float) -> np.ndarray:
    """0 to 1, reaching 95% of the level by `full_by`."""
    k = np.log(19.0) / (full_by / 2.0)
    out: np.ndarray = 1.0 / (1.0 + np.exp(-k * (years - full_by / 2.0)))
    return out


def price_multiplier(
    tariff: float, p: dict[str, Param], elasticity: float | None = None, region: str = "ESA"
) -> float:
    """The productive volume's multiplier at the tariff: exactly 1 with the elasticity at 0, at any
    tariff, 0 or below included; otherwise (tariff / the region's reference tariff)^elasticity
    within the volume bounds, the upper bound at a free tariff."""
    e = float(p["elasticity"].value) if elasticity is None else float(elasticity)
    if e == 0.0:
        return 1.0
    ref = by_region(p["reference_tariff_usd_kwh"].value, region)
    lo, hi = (float(v) for v in p["volume_bounds"].value)
    if tariff <= 0:
        return hi
    return float(np.clip((tariff / ref) ** e, lo, hi))


def type_of_place(basic: Any, category: Any) -> str | None:
    text = f"{basic or ''} {category or ''}".lower()
    for words, tid in PLACE_TYPES:
        if any(w in text for w in words):
            return tid
    return None


def _anchor_shape(a: Anchor) -> np.ndarray:
    s = np.zeros(24)
    for h in range(round(a.hours_per_day)):
        s[(a.start_hour + h) % 24] = 1.0
    if s.sum() == 0:
        s[a.start_hour % 24] = 1.0
    out: np.ndarray = s / s.sum()
    return out


def _mean_type(shares: dict[str, float], types: dict[str, UseType]) -> tuple[float, np.ndarray]:
    """Mean daily kWh and mean hourly shape of a type mix."""
    total = sum(shares.values())
    kwh = sum(w * types[t].daily_kwh for t, w in shares.items()) / total
    shape = sum(w * types[t].daily_kwh * types[t].shape for t, w in shares.items()) / (total * kwh)
    return float(kwh), np.asarray(shape, dtype=np.float64)


def calibrate(
    types: dict[str, UseType], p: dict[str, Param], region: str = "ESA"
) -> tuple[dict[str, UseType], dict[str, Any]]:
    """The trade and services types (the sector mix and the small types, machinery
    excluded) scaled by one factor, so the sector-mix mean daily energy at the
    calibration tariff equals AMDA 2024's commercial consumption per user in the
    site's region."""
    machinery = {str(t) for t in p["machinery_types"].value}
    mix = {
        t: float(w)
        for t, w in dict(p["sector_shares"].value).items()
        if t in types and t not in machinery
    }
    small = [t for t in dict(p["small_type_shares"].value) if t in types and t not in machinery]
    target_month = by_region(p["amda_commercial_kwh_month"].value, region)
    tariff = by_region(p["reference_tariff_usd_kwh"].value, region)
    target_day = target_month * 12.0 / 365.0
    raw_mean = _mean_type(mix, types)[0] if mix else 0.0
    factor = target_day / raw_mean if raw_mean > 0 else 1.0
    scaled = sorted(set(mix) | set(small))
    out = {
        tid: (replace(t, daily_kwh=t.daily_kwh * factor) if tid in scaled else t)
        for tid, t in types.items()
    }
    info = {
        "factor": Value(
            value=round(factor, 6),
            unit="multiplier",
            tag=Tag.DEFAULT,
            note="on the placeholder daily energy of the trade and services types, so the "
            "sector-mix mean equals the target at the calibration tariff",
        ),
        "region": region,
        "target_kwh_month": Value(
            value=target_month,
            unit="kWh per user per month",
            tag=p["amda_commercial_kwh_month"].tag,
            note=p["amda_commercial_kwh_month"].basis,
        ),
        "tariff_usd_kwh": Value(
            value=tariff,
            unit="USD/kWh",
            tag=p["reference_tariff_usd_kwh"].tag,
            note=p["reference_tariff_usd_kwh"].basis,
        ),
        "mix_mean_kwh_month_before": Value(
            value=round(raw_mean * 365.0 / 12.0, 4), unit="kWh per user per month", tag=Tag.DEFAULT
        ),
        "types": {
            tid: {
                "daily_kwh_placeholder": types[tid].daily_kwh,
                "daily_kwh_calibrated": round(out[tid].daily_kwh, 6),
                "kwh_month_calibrated": round(out[tid].daily_kwh * 365.0 / 12.0, 4),
            }
            for tid in scaled
        },
        "not_calibrated": sorted(t for t in types if t not in scaled),
    }
    return out, info


# --------------------------------------------------------------------------- layer one


@dataclass
class LayerOne:
    fixed: list[ProductiveLoad]  # typed users (tag, place, survey, anchors)
    untyped: list[ProductiveLoad]  # commercial by shape or position: type drawn per draw
    roadside: list[tuple[str, float, float]]  # houses for expected users, nearest road first


def layer_one(inp: ProductiveInputs, p: dict[str, Param]) -> LayerOne:
    b = inp.buildings
    types = inp.types
    n = len(b)
    fixed: list[ProductiveLoad] = []
    untyped: list[ProductiveLoad] = []
    rate = float(p["es_generator_rate"].value)
    kwh_l = float(p["genset_kwh_per_litre"].value)
    diesel = inp.diesel_usd_l or 0.0

    def load(
        uid: str,
        tid: str,
        status: str,
        bid: str | None,
        lon: float | None,
        lat: float | None,
        tag: Tag,
        rule: str,
        kw: float | None = None,
        kwh: float | None = None,
    ) -> ProductiveLoad:
        t = types[tid]
        kwh_day = float(kwh if kwh is not None else t.daily_kwh)
        rated = float(kw if kw is not None else t.rated_kw)
        return ProductiveLoad(
            id=uid,
            type_id=tid,
            type_name=t.name,
            status=status,
            building_id=bid,
            lon=None if lon is None else round(lon, 7),
            lat=None if lat is None else round(lat, 7),
            rated_kw=rated,
            daily_kwh_year1=round(kwh_day, 4),
            three_phase=bool(t.three_phase or rated >= float(p["three_phase_kw"].value)),
            genset_probability=round(min(1.0, rate * t.genset_multiplier), 4),
            litres_per_day_if_genset=round(kwh_day / kwh_l, 3),
            revealed_wtp_usd_day_if_genset=round(kwh_day / kwh_l * diesel, 3),
            tag=tag,
            rule=rule,
        )

    surveyed_buildings = {s.building_id for s in inp.survey if s.building_id}
    surveyed_buildings |= {
        pin.building_id for pin in productive_pins(inp.pins) if pin.building_id is not None
    }
    for k, s in enumerate(inp.survey):
        if s.type_id not in types:
            continue
        kwh = s.kwh_day
        if kwh is None and s.kw is not None and s.hours_per_day is not None:
            kwh = s.kw * s.hours_per_day
        fixed.append(
            load(
                f"survey:{k}",
                s.type_id,
                "surveyed",
                s.building_id,
                s.lon,
                s.lat,
                Tag.MEASURED,
                "surveyed business list",
                s.kw,
                kwh,
            )
        )
    if n:
        klass = b.column("class").astype(str)
        sub = b.column("subtype").astype(str)
        rule = b.column("class_rule").astype(str)
        ids = b.column("id").astype(str)
        served = b.column("served").astype(bool)
        lon = b.column("lon").astype(float)
        lat = b.column("lat").astype(float)
        prod = (
            (
                np.isin(klass, ["commercial", "industrial"])
                | ((klass == "public") & (sub == "market"))
            )
            & ~served
            & ~np.isin(ids, list(surveyed_buildings))
            & ~np.isin(ids, sorted(inp.public_building_ids))
        )
        place_type: dict[int, str] = {}
        pl = inp.places
        if len(pl) and prod.any():
            idx = np.flatnonzero(prod)
            tree = shapely.STRtree(b.geometry[idx])
            pi, bi = tree.query(pl.geometry, predicate="within")
            for p_i, b_i in sorted(zip(pi.tolist(), bi.tolist(), strict=True)):
                tid = type_of_place(pl.column("basic_category")[p_i], pl.column("category")[p_i])
                if tid is not None and int(idx[b_i]) not in place_type:
                    place_type[int(idx[b_i])] = tid
        for i in np.flatnonzero(prod):
            tagged = rule[i].startswith("tag:")
            if sub[i] == "mill":
                tid, why = "milling", "tag: mill"
            elif klass[i] == "industrial":
                tid, why = place_type.get(int(i), "small_manufacturing"), "tag: industrial"
            elif sub[i] == "entertainment":
                tid, why = "bar_restaurant", "tag: entertainment"
            elif sub[i] == "market":
                tid, why = "retail_shop", "tag: market (stalls as one retail load)"
            elif int(i) in place_type:
                tid, why = place_type[int(i)], "Overture place inside the building"
            elif tagged:
                tid, why = "retail_shop", "tag: shop"
            else:
                untyped.append(
                    load(
                        f"b:{ids[i]}",
                        "retail_shop",
                        "existing_untyped",
                        ids[i],
                        lon[i],
                        lat[i],
                        Tag.PROXY,
                        f"twin rule {rule[i]}: type drawn from the sector shares",
                    )
                )
                continue
            fixed.append(
                load(f"b:{ids[i]}", tid, "existing", ids[i], lon[i], lat[i], Tag.PROXY, why)
            )
    for uid, pin in units(productive_pins(inp.pins)):
        if pin.kind in inp.public_pin_kinds:
            continue
        if pin.kind in types:
            kwh = pin.kwh_day
            if kwh is None and pin.kw is not None and pin.hours_per_day is not None:
                kwh = pin.kw * pin.hours_per_day
            fixed.append(
                load(
                    uid,
                    pin.kind,
                    "pinned",
                    pin.building_id,
                    pin.lon,
                    pin.lat,
                    Tag.USER,
                    f"pinned by the user: {pin.source}; taken as given"
                    + (f"; placed to +-{pin.precision_m:g} m" if pin.precision_m else ""),
                    pin.kw,
                    kwh,
                )
            )
    for k, a in enumerate(inp.anchors):
        kwh = a.kw * a.hours_per_day * float(p["anchor_load_factor"].value)
        t = ProductiveLoad(
            id=f"anchor:{k}",
            type_id=a.type_id if a.type_id in types else "anchor",
            type_name=a.name,
            status="anchor",
            building_id=a.building_id,
            lon=a.lon,
            lat=a.lat,
            rated_kw=a.kw,
            daily_kwh_year1=round(kwh, 4),
            three_phase=a.kw >= float(p["three_phase_kw"].value),
            genset_probability=1.0,
            litres_per_day_if_genset=round(kwh / kwh_l, 3),
            revealed_wtp_usd_day_if_genset=round(kwh / kwh_l * diesel, 3),
            tag=Tag.MEASURED,
            rule="pinned by the user" + (" under contract" if a.contract else ""),
        )
        fixed.append(t)
    # roadside houses, for the expected users (nearest the main road first)
    roadside: list[tuple[str, float, float]] = []
    if n:
        res = (b.column("class").astype(str) == "residential") & ~b.column("served").astype(bool)
        d = (
            b.column("dist_main_road_m").astype(float)
            if "dist_main_road_m" in b.columns
            else np.zeros(n)
        )
        d = np.where(np.isfinite(d), d, 1e9)
        order = np.lexsort((b.column("id").astype(str), d))
        roadside = [
            (str(b.column("id")[i]), float(b.column("lon")[i]), float(b.column("lat")[i]))
            for i in order
            if res[i]
        ]
    return LayerOne(fixed=fixed, untyped=untyped, roadside=roadside)


# --------------------------------------------------------------------------- the block


def run_productive(inp: ProductiveInputs) -> ProductiveResult:
    from gisele.core.block4.appliance_finance import model_of

    p = resolve(PARAMS, inp.assumptions, "block4")
    sc = resolve(SCENARIOS[inp.scenario], inp.assumptions, "block4")
    sc["lever2_share"] = lever2_with_note(sc["lever2_share"])
    types, calibration = calibrate(inp.types, p, inp.region)
    inp = replace(inp, types=types)
    warnings: list[str] = []
    for pin in productive_pins(inp.pins):
        if pin.kind not in types:
            warnings.append(f"pin '{pin.kind}' is neither a productive type nor a public building")
    rng = np.random.default_rng([inp.seed, 4])
    conn = np.asarray(inp.connected_by_year, dtype=np.float64)
    if conn.ndim == 1:
        conn = conn[None, :]
    draws, years = conn.shape
    yrs = np.arange(1, years + 1, dtype=np.float64)
    ramp = logistic_ramp(yrs, float(p["logistic_years"].value))
    price = price_multiplier(inp.tariff_usd_kwh, p, region=inp.region)
    ref_tariff = by_region(p["reference_tariff_usd_kwh"].value, inp.region)
    finance = float(FINANCING_MULTIPLIER.value) if inp.financing else 1.0
    lever2_share = float(sc["lever2_share"].value) * ramp  # (years,)

    one = layer_one(inp, p)
    machinery = {str(t) for t in p["machinery_types"].value}
    sector = {t: w for t, w in dict(p["sector_shares"].value).items() if t not in machinery}
    small = {t: w for t, w in dict(p["small_type_shares"].value).items() if t not in machinery}
    dropped = sorted(
        t
        for t in {**dict(p["sector_shares"].value), **dict(p["small_type_shares"].value)}
        if t in machinery
    )
    if dropped:
        warnings.append(
            f"the shares name machinery ({', '.join(dropped)}), which enters only where the twin "
            "finds it or the user pins it: edit machinery_types to draw it"
        )
    sector_ids = [t for t in sector if t in types]
    sector_w = np.array([sector[t] for t in sector_ids], dtype=np.float64)
    sector_w = sector_w / sector_w.sum()
    kwh_sector, shape_sector = _mean_type({t: sector[t] for t in sector_ids}, types)
    kwh_small, shape_small = _mean_type({t: small[t] for t in small if t in types}, types)

    # existing typed users (the price response when on), pins (as the user gives them) and
    # anchors (contract): the last two are fixed
    typed = [u for u in one.fixed if u.status not in ("anchor", "pinned")]
    pinned = [u for u in one.fixed if u.status == "pinned"]
    anchors = [u for u in one.fixed if u.status == "anchor"]
    kwh_typed = sum(u.daily_kwh_year1 for u in typed)
    shape_typed = (
        sum(u.daily_kwh_year1 * types[u.type_id].shape for u in typed) / kwh_typed
        if kwh_typed > 0
        else np.zeros(24)
    )
    kwh_pinned = sum(u.daily_kwh_year1 for u in pinned)
    shape_pinned = (
        sum(u.daily_kwh_year1 * types[u.type_id].shape for u in pinned) / kwh_pinned
        if kwh_pinned > 0
        else np.zeros(24)
    )
    kwh_anchor = sum(u.daily_kwh_year1 for u in anchors)
    shape_anchor = np.zeros(24)
    for k, a in enumerate(inp.anchors):
        shape_anchor += anchors[k].daily_kwh_year1 * _anchor_shape(a)
    shape_anchor = shape_anchor / kwh_anchor if kwh_anchor > 0 else np.zeros(24)

    # untyped commercial buildings: a type per building and draw
    n_u = len(one.untyped)
    kwh_by_type = np.array([types[t].daily_kwh for t in sector_ids])
    if n_u:
        pick = rng.choice(len(sector_ids), size=(draws, n_u), p=sector_w)
        kwh_untyped = kwh_by_type[pick].sum(axis=1)  # (draws,)
    else:
        pick = np.zeros((draws, 0), dtype=np.int64)
        kwh_untyped = np.zeros(draws)

    # lever 2: new micro-entrepreneurs among connected households
    new_ent = lever2_share[None, :] * conn  # (draws, years)

    # expected baseline where the site has fewer productive users than the density target by year 3:
    # the target counts layer one's users and the new entrepreneurs, the expected users fill the
    # rest
    n_layer1 = len(typed) + len(pinned) + n_u
    density = float(p["density_per_100_households"].value) / 100.0
    y3 = min(2, years - 1)
    applies = inp.has_road or float(np.median(conn[:, y3])) >= float(
        p["baseline_min_households"].value
    )
    expected = (
        np.maximum(np.round(density * conn[:, y3] - n_layer1 - new_ent[:, y3]), 0.0)
        if applies
        else np.zeros(draws)
    )

    # daily kWh by draw and year: what was found and the expected users keep their energy year after
    # year (no generic growth); the new entrepreneurs follow lever 2's ramp
    elastic_existing = (kwh_typed + kwh_untyped + expected * kwh_sector)[:, None]  # (draws, 1)
    elastic_new = new_ent * kwh_small
    daily = (elastic_existing + elastic_new) * price * finance + kwh_anchor + kwh_pinned
    kwh_year = daily * 365.0
    users = n_layer1 + expected[:, None] + new_ent + len(anchors)

    # the P50 composition's hourly profile, per year
    med = int(np.argsort(kwh_year[:, min(4, years - 1)], kind="stable")[draws // 2])
    # the businesses found take their own P50 draw, the median of their own kWh (the untyped
    # buildings' drawn types; the rest of what was found is the same in every draw): ranked on block
    # 4's total it moved with lever 2 and the expected baseline, so a share changed the hourly day
    # productive use v2 sizes the run on, with the household-entrepreneur switch off
    med_found = int(np.argsort(kwh_untyped, kind="stable")[draws // 2]) if n_u else med
    hourly: dict[str, np.ndarray] = {}
    hourly_found: dict[str, np.ndarray] = {}
    hourly_new: dict[str, np.ndarray] = {}
    peaks = np.zeros((draws, years))
    shares_day = []
    for y in range(years):
        comp = (
            kwh_typed * price * finance * shape_typed
            + (kwh_untyped[med] * price * finance) * shape_sector
            + expected[med] * kwh_sector * price * finance * shape_sector
            + new_ent[med, y] * kwh_small * price * finance * shape_small
            + kwh_anchor * shape_anchor
            + kwh_pinned * shape_pinned
        )
        hourly[str(y + 1)] = comp
        hourly_new[str(y + 1)] = new_ent[med, y] * kwh_small * price * finance * shape_small
        hourly_found[str(y + 1)] = (
            kwh_typed * price * finance * shape_typed
            + (kwh_untyped[med_found] * price * finance) * shape_sector
            + kwh_anchor * shape_anchor
            + kwh_pinned * shape_pinned
        )
        tot = comp.sum()
        shape_mix = comp / tot if tot > 0 else np.zeros(24)
        peaks[:, y] = daily[:, y] * float(shape_mix.max()) if tot > 0 else 0.0
        shares_day.append(float(comp[DAY_START:DAY_END].sum() / tot) if tot > 0 else 0.0)

    # productive seasonality: the found typed users and pins by type, the same terms as
    # `hourly_found`'s, for the wiring to scale the harvest's by month
    seasonal_on = bool(p["productive_seasonality"].value)
    found_by_type: dict[str, dict[str, np.ndarray]] = {}
    if seasonal_on:
        elastic_kwh: dict[str, float] = {}
        given_kwh: dict[str, float] = {}
        for u in typed:
            elastic_kwh[u.type_id] = elastic_kwh.get(u.type_id, 0.0) + u.daily_kwh_year1
        for u in pinned:
            given_kwh[u.type_id] = given_kwh.get(u.type_id, 0.0) + u.daily_kwh_year1
        for tid in sorted(set(elastic_kwh) | set(given_kwh)):
            el, given = elastic_kwh.get(tid, 0.0), given_kwh.get(tid, 0.0)
            found_by_type[tid] = {
                str(y + 1): (el * price * finance + given) * types[tid].shape for y in range(years)
            }

    # The productive day by activity, year by year, on the same terms as `hourly` (the P50
    # composition) and `hourly_found` (the businesses found at their own P50 draw), so each adds up
    # to its day: the businesses found by type (typed and pinned), the found buildings whose
    # activity is not typed (the sector mix), each anchor, the users the density target expects and
    # the household businesses
    def found_groups(untyped_draw: int) -> dict[str, np.ndarray]:
        g: dict[str, np.ndarray] = {}
        for u in typed:
            k = f"found, {u.type_id}"
            g[k] = g.get(k, 0.0) + u.daily_kwh_year1 * price * finance * types[u.type_id].shape
        for u in pinned:
            k = f"found, {u.type_id}"
            g[k] = g.get(k, 0.0) + u.daily_kwh_year1 * types[u.type_id].shape
        if n_u:
            g["found, activity not typed"] = (
                kwh_untyped[untyped_draw] * price * finance
            ) * shape_sector
        for u, a in zip(anchors, inp.anchors, strict=True):
            k = f"anchor, {u.type_name}"
            g[k] = g.get(k, 0.0) + u.daily_kwh_year1 * _anchor_shape(a)
        return g

    by_group: dict[str, dict[str, np.ndarray]] = {}
    by_group_found: dict[str, dict[str, np.ndarray]] = {}
    for y in range(years):
        g = found_groups(med)
        if expected[med] > 0:
            g["expected from the density target"] = (
                expected[med] * kwh_sector * price * finance * shape_sector
            )
        if new_ent[med, y] > 0:
            g["household businesses"] = new_ent[med, y] * kwh_small * price * finance * shape_small
        by_group[str(y + 1)] = g
        by_group_found[str(y + 1)] = found_groups(med_found)

    by_year = [
        YearTotals(
            year=y + 1,
            users=band(users[:, y]),
            kwh=band(kwh_year[:, y]),
            new_entrepreneurs=band(new_ent[:, y]),
            peak_kw=band(peaks[:, y]),
            daytime_share=round(shares_day[y], 4),
        )
        for y in range(years)
    ]

    # generator baseline across all layer-one users (pinned ones included), per draw
    typed = typed + pinned
    rate = float(p["es_generator_rate"].value)
    kwh_l = float(p["genset_kwh_per_litre"].value)
    p_typed = np.array([min(1.0, rate * types[u.type_id].genset_multiplier) for u in typed])
    has_gen_typed = (
        rng.random((draws, len(typed))) < p_typed[None, :]
        if len(typed)
        else np.zeros((draws, 0), bool)
    )
    p_untyped = np.array([min(1.0, rate * types[t].genset_multiplier) for t in sector_ids])
    has_gen_u = rng.random((draws, n_u)) < p_untyped[pick] if n_u else np.zeros((draws, 0), bool)
    litres = (
        (has_gen_typed * np.array([u.daily_kwh_year1 for u in typed])[None, :]).sum(axis=1)
        + (has_gen_u * kwh_by_type[pick]).sum(axis=1)
    ) / kwh_l
    n_gen = has_gen_typed.sum(axis=1) + has_gen_u.sum(axis=1)
    diesel = inp.diesel_usd_l
    genset = {
        "users_with_genset": _banded(n_gen.astype(float), "users", Tag.DEFAULT),
        "litres_per_day": _banded(litres, "litres/day", Tag.DEFAULT),
        "revealed_wtp_usd_kwh": (
            Value(
                value=round(diesel / kwh_l, 4),
                unit="USD/kWh",
                tag=Tag.DEFAULT,
                note=f"diesel USD {diesel}/litre (country table) over {kwh_l} kWh a litre: what "
                "a genset user pays per kWh today, the ceiling on the commercial tariff (block 9)",
            )
            if diesel
            else Value.unavailable("no diesel price in the country table")
        ),
        "revealed_wtp_usd_day": _banded(litres * (diesel or 0.0), "USD/day", Tag.DEFAULT),
    }

    # the load table: typed users, the P50 draw's untyped types, expected users on roadside houses
    loads = list(one.fixed)
    for j, u in enumerate(one.untyped):
        # the found loads' types, from the draw their own day comes from (v2 keeps these)
        tid = sector_ids[int(pick[med_found, j])] if n_u else u.type_id
        t = types[tid]
        loads.append(
            u.model_copy(
                update={
                    "type_id": tid,
                    "type_name": t.name,
                    "daily_kwh_year1": t.daily_kwh,
                    "rated_kw": t.rated_kw,
                    "three_phase": t.three_phase,
                    "genset_probability": round(min(1.0, rate * t.genset_multiplier), 4),
                    "litres_per_day_if_genset": round(t.daily_kwh / kwh_l, 3),
                    "revealed_wtp_usd_day_if_genset": round(t.daily_kwh / kwh_l * (diesel or 0), 3),
                }
            )
        )
    n_exp = int(expected[med])
    for k, (bid, lon, lat) in enumerate(one.roadside[:n_exp]):
        loads.append(
            ProductiveLoad(
                id=f"expected:{k}",
                type_id="mix",
                type_name="expected user (sector mix)",
                status="expected",
                building_id=bid,
                lon=round(lon, 7),
                lat=round(lat, 7),
                rated_kw=round(sum(sector[t] * types[t].rated_kw for t in sector_ids), 3),
                daily_kwh_year1=round(kwh_sector, 4),
                three_phase=False,
                genset_probability=round(
                    float(
                        np.dot(
                            sector_w,
                            [min(1, rate * types[t].genset_multiplier) for t in sector_ids],
                        )
                    ),
                    4,
                ),
                litres_per_day_if_genset=round(kwh_sector / kwh_l, 3),
                revealed_wtp_usd_day_if_genset=round(kwh_sector / kwh_l * (diesel or 0), 3),
                tag=Tag.PROXY,
                rule=f"density target: {p['density_per_100_households'].value:g} productive users "
                "per 100 connected households by year 3 (AMDA), less layer one's users and the new "
                "entrepreneurs",
            )
        )
    if n_exp > len(one.roadside):
        warnings.append("more expected users than roadside houses to place them on")
    loads.sort(key=lambda u: u.id)
    users_by_type: dict[str, float] = {
        k: float(v) for k, v in sorted(Counter(u.type_id for u in loads).items())
    }
    users_by_type["new_entrepreneurs"] = round(float(new_ent[med, min(4, years - 1)]), 2)
    interview = [
        {"id": u.id, "type": u.type_name, "building": u.building_id or "", "reason": u.rule}
        for u in loads
        if u.status in ("existing", "surveyed", "pinned", "anchor", "existing_untyped")
    ]
    y5 = min(4, years - 1)
    res5 = np.asarray(inp.residential_daily_kw.get("year5_p50") or np.zeros(24), dtype=np.float64)
    res1 = np.asarray(inp.residential_daily_kw.get("year1_p50") or np.zeros(24), dtype=np.float64)
    total5 = res5 + hourly[str(y5 + 1)]
    site_day = float(total5[DAY_START:DAY_END].sum() / total5.sum()) if total5.sum() > 0 else 0.0
    if not loads:
        warnings.append(
            "no productive user found and no expected baseline: productive load is zero"
        )
    hourly_loads: dict[str, dict[str, Any]] = {}
    if model_of(inp.assumptions) != "off":
        anchor_days = {
            ld.id: ld.daily_kwh_year1 * _anchor_shape(a)
            for ld, a in zip(anchors, inp.anchors, strict=True)
        }
        for ld in loads:
            if ld.status == "expected":
                continue
            if ld.status == "anchor":
                day = anchor_days[ld.id]
            else:
                shape = shape_sector if ld.status == "existing_untyped" else types[ld.type_id].shape
                factor = 1.0 if ld.status == "pinned" else price * finance
                day = ld.daily_kwh_year1 * factor * shape
            hourly_loads[ld.id] = {str(y + 1): day for y in range(years)}
    return ProductiveResult(
        code_version=FACILITIES_OUTPUT_VERSION
        if inp.public_building_ids or inp.public_pin_kinds
        else OUTPUT_VERSION,
        site_id=inp.site_id,
        aoi_hash=inp.aoi_hash,
        scenario=inp.scenario,
        tariff_usd_kwh=Value(value=inp.tariff_usd_kwh, unit="USD/kWh", tag=Tag.DEFAULT),
        price_multiplier=Value(
            value=round(price, 4),
            unit="multiplier",
            tag=p["elasticity"].tag,
            note=_price_note(inp.tariff_usd_kwh, p, ref_tariff, inp.region),
        ),
        calibration=calibration,
        financing=inp.financing,
        loads=loads,
        users_by_type=users_by_type,
        by_year=by_year,
        kwh_year=_banded(kwh_year[:, y5], "kWh/year", Tag.DEFAULT, "year 5, central bundle"),
        peak_kw=_banded(peaks[:, y5], "kW", Tag.DEFAULT, "year 5, hourly average"),
        daytime_share=Value(
            value=round(shares_day[y5], 4),
            unit="share",
            tag=Tag.DEFAULT,
            note="productive energy between 06:00 and 18:00, year 5",
        ),
        daytime_share_site=Value(
            value=round(site_day, 4),
            unit="share",
            tag=Tag.DEFAULT,
            note="all energy (residential, public, productive) between 06:00 and 18:00, year 5",
        ),
        daily_profile_kw={
            "year1_productive": [round(float(v), 6) for v in hourly["1"]],
            f"year{y5 + 1}_productive": [round(float(v), 6) for v in hourly[str(y5 + 1)]],
            "year1_residential_public": [round(float(v), 6) for v in res1],
            f"year{y5 + 1}_residential_public": [round(float(v), 6) for v in res5],
        },
        genset=genset,
        anchors=[
            {
                "id": u.id,
                "name": u.type_name,
                "kw": u.rated_kw,
                "kwh_day": u.daily_kwh_year1,
                "contract": "contract" in u.rule,
            }
            for u in anchors
        ],
        candidates=Value.not_yet(
            "what the place could support (crops, water, livestock, markets) is not computed here"
        ),
        interview_list=interview,
        three_phase_loads=int(sum(u.three_phase for u in loads)),
        parameters={
            # the seasonality switch is reported only when on, so a run with it off stores what it
            # stored before the switch, byte for byte; its Assumptions row comes from PARAMS either
            # way
            **{
                k: v.as_value()
                for k, v in p.items()
                if (k != "productive_seasonality" or seasonal_on)
                # reported only when on, so a run with it off keeps its bytes
                and (k != "machine_working_days" or bool(v.value))
            },
            **{f"{inp.scenario}.{k}": v.as_value() for k, v in sc.items()},
            "financing_multiplier": FINANCING_MULTIPLIER.as_value(),
        },
        warnings=warnings,
        layers=_layers(loads),
        hourly=dict(hourly),
        hourly_found=dict(hourly_found),
        hourly_new_entrepreneurs=dict(hourly_new),
        hourly_per_entrepreneur=[float(x) for x in kwh_small * price * finance * shape_small],
        hourly_found_by_type=found_by_type,
        hourly_loads=hourly_loads,
        hourly_by_group=by_group,
        hourly_by_group_found=by_group_found,
        daily_by_activity_kw=daily_by_activity(by_group, ("1", str(y5 + 1))),
        draws=kwh_year,
    )


def daily_by_activity(
    by_group: dict[str, dict[str, Any]], years: tuple[str, ...]
) -> dict[str, dict[str, list[float]]]:
    """The stored day by activity of `years`, each group's 24 hourly kW, under the keys
    `daily_profile_kw` uses ("year1", "year5")."""
    return {
        f"year{y}": {
            k: [round(float(v), 6) for v in np.asarray(day, dtype=float)]
            for k, day in sorted(by_group.get(y, {}).items())
        }
        for y in years
    }


def _price_note(tariff: float, p: dict[str, Param], ref_tariff: float, region: str) -> str:
    """The price multiplier's note: the run's rule, and beside it the named scenario's multiplier
    and the range ends' at the run's tariff (off, the default, is x1)."""
    e = float(p["elasticity"].value)
    bounds = p["volume_bounds"].value
    scenario = price_multiplier(tariff, p, ELASTICITY_SCENARIO, region)
    ends = " and ".join(
        f"{x:g}: x{price_multiplier(tariff, p, x, region):.3f}"
        for x in sorted((float(v) for v in p["elasticity_range"].value), reverse=True)
    )
    if e == 0.0:
        return (
            f"x1: the price response is {PRICE_RESPONSE_OFF}. The named scenario, (tariff / USD "
            f"{ref_tariff}) ^ {ELASTICITY_SCENARIO:g} bounded to {bounds}, gives "
            f"x{scenario:.3f} here; at the range ends {ends}"
        )
    return (
        f"(tariff / USD {ref_tariff}) ^ {e:g}, bounded to {bounds}; the named scenario "
        f"{ELASTICITY_SCENARIO:g}: x{scenario:.3f}; at the range ends {ends}; off, the default"
        ", x1"
    )


def _banded(values: np.ndarray, unit: str, tag: Tag, note: str | None = None) -> Value:
    b = band(values)
    return Value(value=round(b.p50, 6), unit=unit, tag=tag, band=b, note=note)


def _layers(loads: list[ProductiveLoad]) -> dict[str, Any]:
    from gisele.core.geojson import feature_collection

    pts = [u for u in loads if u.lon is not None and u.lat is not None]
    return {
        "loads": feature_collection(
            [shapely.Point(float(u.lon or 0.0), float(u.lat or 0.0)) for u in pts],
            {
                "id": [u.id for u in pts],
                "type_id": [u.type_id for u in pts],
                "type_name": [u.type_name for u in pts],
                "status": [u.status for u in pts],
                "rated_kw": [u.rated_kw for u in pts],
                "daily_kwh": [u.daily_kwh_year1 for u in pts],
                "three_phase": [u.three_phase for u in pts],
                "genset_probability": [u.genset_probability for u in pts],
                "tag": [u.tag.value for u in pts],
            },
        )
    }
