"""Block 3, the defaults edition: who connects at the offered price, and the load.

Per draw: households per building (jittered around the twin's estimate), each household's appliance
level, its connection and monthly willingness to pay, then `decide`. Buildings already served (HREA
and an existing line) are a separate customer class and stay out of the decision. The hourly year
comes from the RAMP archetypes (profiles.py): each service level's energy on its tier's shape, the
public buildings on the facility shapes. Public facilities the user pins (a school, a health centre
the twin did not find) join the twin's, connected, on block 3's placeholders, tagged U with their
source.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from gisele.core import draws as keyed
from gisele.core import household_size as hsz
from gisele.core import wealth as cw
from gisele.core.amda import by_region
from gisele.core.block1.served import tag_of_tiers
from gisele.core.block3 import cooking, household_edits
from gisele.core.block3 import critical as crit
from gisele.core.block3 import facilities as fac
from gisele.core.block3 import model as m
from gisele.core.block3 import profiles as prof
from gisele.core.block3.households import capture
from gisele.core.params import resolve, values
from gisele.core.pins import Pin, public_pins, units
from gisele.core.types import Band, FeatureSet, Tag, Value

CODE_VERSION = m.CODE_VERSION
TARIFF_GRID = (0.02, 0.05, 0.08, 0.10, 0.14, 0.20, 0.30, 0.40, 0.50, 0.75, 1.00, 1.50)
FEE_GRID = (0.0, 5.0, 10.0, 20.0, 40.0, 60.0, 80.0, 100.0, 150.0, 200.0, 300.0)
PUBLIC_SUBTYPES = ("school", "health", "admin", "religious")


def _override_connections(
    model: m.Decision,
    full: m.Decision,
    active: np.ndarray,
    pinned: np.ndarray,
    quantile: np.ndarray,
    share: float,
) -> m.Decision:
    """A reproducible sizing case on the same households, without new draws.

    Surveyed and pinned connections set a floor, then modelled connections and WTP
    rank decide the rest. Added households use the everyone-connects service choice.
    """
    target = np.floor(active.sum(axis=1) * share + 0.5).astype(int)
    target = np.maximum(target, (active & pinned).sum(axis=1))
    score = np.where(active, pinned * 4 + model.connected * 2 + quantile, -np.inf)
    order = np.argsort(-score, axis=1, kind="stable")
    rank = np.argsort(order, axis=1)
    connected = active & (rank < target[:, None])
    level = np.where(model.connected, model.level, full.level)
    energy = np.where(model.connected, model.kwh_month, full.kwh_month)
    financed = None
    if model.financed is not None:
        financed = connected & model.financed
    return m.Decision(
        connected=connected,
        level=np.where(connected, level, -1),
        kwh_month=np.where(connected, energy, 0.0),
        financed=financed,
    )


# the quantiles of the connected households' monthly kWh kept for the payment: P10 to P90 for the
# band, P20, P50 and P80 to match the consumption quantiles
PAYMENT_QS = (10, 20, 50, 80, 90)


def band(values: np.ndarray) -> Band:
    p10, p50, p90 = np.percentile(np.asarray(values, dtype=np.float64), [10, 50, 90])
    return Band(p10=float(p10), p50=float(p50), p90=float(p90))


def banded(
    values: np.ndarray,
    unit: str,
    sources: tuple[str, ...] = (),
    note: str | None = None,
    tag: Tag = Tag.DEFAULT,
) -> Value:
    b = band(values)
    return Value(value=round(b.p50, 6), unit=unit, tag=tag, band=b, sources=sources, note=note)


class YearRow(BaseModel):
    year: int
    households: float
    connected: Band
    connection_share: Band
    residential_kwh: Band
    public_kwh: float
    peak_kw: Band
    peak_kw_with_margin_and_losses: Band


class BuildingRow(BaseModel):
    id: str
    customer_class: str
    households: int
    connection_probability: float
    modal_level_w: float | None
    kwh_day: float
    peak_kw: float
    section: int


class PinnedFacility(BaseModel):
    """A public facility the user pinned: connected, on block 3's placeholders."""

    id: str
    kind: str
    name: str | None
    size_class: str
    kwh_day: float
    peak_kw: float
    shape: str
    building_id: str | None
    lon: float | None
    lat: float | None
    precision_m: float | None = None  # the pin's point is good to +- this many metres
    source: str
    tag: Tag = Tag.USER


class ListedFacility(BaseModel):
    """A public facility an official list placed, with its selected energy rule."""

    id: str
    kind: str
    name: str | None
    source: str
    basis: str  # the selected energy's value, class and evidence, or legacy scaling
    kwh_day: float
    tag: Tag = Tag.DEFAULT
    note: str | None = None


class Compound(BaseModel):
    """An institutional compound's customer: the buildings that belong to it and their roofed area,
    beside the load it runs on, which is its own footprint's size class (or its list's scaling) as
    for any facility."""

    id: str
    kind: str
    buildings: int
    area_m2: float
    size_class: str  # its own footprint's, the one its load uses
    kwh_day: float


class Curve(BaseModel):
    x: list[float]
    share: list[Band]
    current_x: float
    current_share: Band


class HouseholdKwh(BaseModel):
    """Each connected household's monthly kWh at the offer, pooled over every draw: the household's
    monthly payment at a tariff is that tariff's bill of these. At the service level it buys, before
    the year's growth."""

    quantiles: dict[str, float]  # p10, p20, p50, p80, p90
    household_draws: int  # connected households summed over the draws, not households
    draws: int


class BundleResult(BaseModel):
    bundle: str
    parameters: dict[str, Value]
    connected_households: Value
    connection_share: Value
    households_residential: Value
    public_facilities: int
    public_kwh_day: Value
    pinned_facilities: list[PinnedFacility]
    listed_facilities: list[ListedFacility] = []
    # the institutional compounds among the facilities: each one's buildings and roofed area
    compounds: list[Compound] = []
    # Public loads do not vary by growth bundle. Persist them once on DemandResult.
    facility_loads: list[fac.FacilityLoad] = Field(default_factory=list, exclude=True)
    kwh_per_connection_month: Value
    plateau_check: dict[str, Any]
    arpu_usd_month: Value
    arpu_at_calibration_tariff: Value
    household_kwh_month: HouseholdKwh | None = None
    by_year: list[YearRow]
    daily_profile_kw: dict[str, list[float]]  # year1_p50, year5_p50, year1_p10, year1_p90
    # Year1_p50's and year5_p50's day by customer class, which add up to them
    daily_by_class_kw: dict[str, dict[str, list[float]]] = Field(default_factory=dict)
    section_kwh_day: dict[str, float]
    affordability_tariff: Curve
    affordability_fee: Curve
    mtf_tiers: dict[str, float]
    level_shares: dict[str, float] = {}  # the P50 draw's connected households by level
    buildings: list[BuildingRow]
    # named sensitivities on the same draws: the other buildings of a homestead wired at USD 25
    # each, where the site has homesteads of several buildings
    sensitivities: dict[str, Any] = {}
    # The bundle's cooking participants and energy, only while block3.ecooking is on and its case is
    # evaluated (the default's bytes otherwise)
    ecooking: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    # "Everyone connects from year N", only while it is on: the year, who would choose to connect at
    # the offer (reported, never enforced) and the notice (the default's bytes otherwise)
    everyone_connects: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    connection_override: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)


class WhoConnects(BaseModel):
    """Aggregate connection shares by wealth fifth, at the offer, paired on the same draws."""

    rho: float
    fifths: list[str]
    share_connected: list[float]
    share_connected_rho_0: list[float]
    basis: str


class DemandResult(BaseModel):
    site_id: str
    aoi_hash: str
    offer: dict[str, Any]
    bundles: dict[str, BundleResult]
    facility_loads: list[fac.FacilityLoad] = Field(default_factory=list, exclude_if=lambda v: not v)
    parameters: dict[str, Value]
    household_source: dict[str, str]
    connection_curve: dict[str, Any]
    load_shapes: dict[str, Any]
    already_served: Value
    served_incremental: Value
    gender_split: Value
    warnings: list[str]
    code_version: str = m.OUTPUT_CODE_VERSION
    # The households of each year over today's and their source; left out of the output without
    # population growth
    household_growth: dict[str, Any] | None = Field(default=None, exclude_if=lambda v: v is None)
    # where the wealth score came from, and the site's households' consumption (P20, P50 and P80
    # households) that block 9's affordable tariff reads
    wealth: dict[str, Any] | None = None
    who_connects: WhoConnects | None = None
    # The public facilities' critical subset, only while block3.critical_screen is on (left out of
    # the output otherwise: the default's bytes)
    critical: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    # The electric cooking case, only while block3.ecooking is on (left out of the output otherwise:
    # the default's bytes)
    ecooking: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    # per bundle, draws x years: connected households and residential kWh (for block 4
    # and the affordability loop); written as draws.parquet, not serialised here
    draws: dict[str, dict[str, Any]] = Field(default_factory=dict, exclude=True)
    # per bundle, the hourly year of the P10, P50 and P90 draws (residential, year 1
    # before growth and the ramp), the public buildings' hourly year and the yearly
    # factor, for profile_8760.parquet; not serialised here
    series: dict[str, dict[str, Any]] = Field(default_factory=dict, exclude=True)
    households: dict[str, dict[str, Any]] = Field(default_factory=dict, exclude=True)
    # the unrounded annual shape of each timing profile the facility records
    # name (`facility_loads`), by profile, so a facility's year is kwh_day x 365 x shape, the
    # arithmetic of the public load. Reporting only, never serialised.
    facility_shapes: dict[str, Any] = Field(default_factory=dict, exclude=True)


@dataclass
class DemandInputs:
    site_id: str
    aoi_hash: str
    buildings: (
        FeatureSet  # the twin's buildings (class, subtype, households, served, area, section)
    )
    offer: m.Offer
    bundles: tuple[str, ...] = ("central",)
    household_source: m.HouseholdSource = field(default_factory=m.DefaultHouseholdSource)
    stratum: str | None = None
    draws: int = 200
    seed: int = 20260924
    pinned: dict[str, bool] = field(default_factory=dict)
    # the household survey's answers (block 11's return path, measured): a building whose
    # household said yes connects, as a pinned one does, and one that said no stays out
    surveyed: Mapping[str, bool] = field(default_factory=dict)
    offer_is_default: bool = False
    archetypes: prof.Archetypes | None = None  # RAMP series for the site, None: placeholders
    assumptions: Mapping[str, Any] | None = None  # the user's edits, "block3.<name>"
    pins: tuple[Pin, ...] = ()  # facilities the user pins; block 3 reads the public ones
    region: str = "ESA"  # AMDA's region of the site (blocks 3 and 4 calibrate on it)
    offer_note: str | None = None  # where the default offer's tariff comes from
    offer_source: str | None = None  # the same, short, for the offer's label
    offer_year: str | None = None  # the year the tariff as set took effect
    offer_sensitivities: tuple[dict[str, Any], ...] = ()  # named alternative tariffs
    # the relative wealth index at the buildings' cells and their footprint ranks, the
    # consumption distribution, the province's households by size, and block 1's share of wealth
    # variance between cells
    wealth: cw.SiteWealthInputs | None = None
    consumption: cw.ConsumptionDistribution | None = None
    household_size: cw.HouseholdSize | None = None
    # the one persons per household block 2 resolved and recorded, which block 3 uses in place of
    # the DHS read above; None where block 2 kept its own value (no census or survey for the
    # country), and block 3 then keeps the DHS read
    persons_per_household: hsz.PersonsPerHousehold | None = None
    # block 2's own value, the country table's, which the consumption read alone takes where neither
    # the size above nor the survey covers the country
    own_household_size: hsz.PersonsPerHousehold | None = None
    wealth_between_share: float = 0.5
    # block 1's fill_wealth_from_site: the households the census fill puts on a homestead beyond its
    # own take the site's spread of wealth, not its roof's
    fill_wealth_from_site: bool = False
    # block 1's wealth_rank_run_tables: a homestead ranked among its cell's homesteads of the run's
    # own tables, not the catalogue's
    wealth_rank_run_tables: bool = False
    offer_local_per_kwh: float | None = None  # the default tariff as set, local currency
    currency: str | None = None  # the country's
    fx_per_usd: float | None = None
    fx_basis: str | None = None
    curves: bool = True  # the connection share against the tariff and the fee
    # Fixed additions from the first pass's cases, per owning building's slot zero, by bundle: each
    # bundle at its own share (low 0, central 0.10, high 0.20)
    income_monthly: Mapping[str, Mapping[str, float]] | None = None
    facility_points: tuple[fac.FacilityPoint, ...] = ()
    household_index: Sequence[float] | None = None
    household_index_record: Mapping[str, Any] | None = None


def _local(offer: m.Offer, inp: DemandInputs, tag: Tag) -> dict[str, Any]:
    """The tariff as set in the country's currency, beside USD, and the offer's label. Tariffs are
    set in the country's currency, so the local figure shows only where a source gives it; a figure
    converted from USD is never shown as the tariff."""
    usd = f"USD {offer.tariff_usd_per_kwh:g}"
    if not inp.offer_is_default:
        return {"label": f"{usd} (your offer)", "status": "the offer is set in USD"}
    label = f"{usd} ({inp.offer_source or 'country table'})"
    cur = inp.currency
    if not cur:
        return {"label": label, "status": "no currency in the country table"}
    out: dict[str, Any] = {"currency": cur, "fx_per_usd": inp.fx_per_usd, "fx_basis": inp.fx_basis}
    local = inp.offer_local_per_kwh
    if local is None:
        pending = f"{cur} value pending source"
        return {**out, "label": f"{label}. {pending}", "status": pending}
    rate = f", the USD figure is this at {cur} {inp.fx_per_usd:g} per USD" if inp.fx_per_usd else ""
    since = f" since {inp.offer_year}" if inp.offer_year else ""
    return {
        **out,
        "label": f"{label}, {cur} {local:g}/kWh as set{since}",
        "tariff_per_kwh": Value(
            value=local,
            unit=f"{cur}/kWh",
            tag=tag,
            note=f"as set in {cur} ({inp.offer_source or 'country table'}){rate}",
        ),
    }


def _decide_draws(
    o: m.Offer,
    conn_wtp: np.ndarray,
    month_wtp: np.ndarray,
    hh: m.HouseholdDraw,
    active: np.ndarray,
    pinned: np.ndarray,
    kwh_levels: np.ndarray,
    p: Mapping[str, Any],
    diag: dict[str, np.ndarray] | None = None,
    t_cal: float | None = None,
    extra_price: np.ndarray | None = None,
) -> m.Decision:
    """`decide` for every draw, with pinned buildings connected, inactive slots removed and the
    plateau held in every draw. `diag`, when given, receives the connections of every draw before
    and after the trim and the cap. With a consumption elasticity (off by default), the connected
    households' kWh follow the tariff relative to the calibration tariff `t_cal`: the intensive
    margin.

    The latent draws already put the plateau on the curve (households above it have
    no finite value), so take-up sits at the plateau on average when the price is
    low. On a finite site a draw can land a little above it; there the connected
    households with the lowest connection WTP are dropped until the draw is at the
    cap. Pinned buildings stay connected.
    """
    extra = None
    if extra_price is not None:
        extra = extra_price * o.wiring_shares()[0]
    dec = m.decide(o, conn_wtp, month_wtp, hh.desired_level, hh.tenant, p, extra)
    if pinned.any():
        dec.connected[:, pinned] = True
        lvl = np.maximum(dec.level[:, pinned], 0)
        dec.level[:, pinned] = lvl
        dec.kwh_month[:, pinned] = kwh_levels[lvl]
    dec.connected &= active
    limit = np.floor(float(p["plateau"]) * active.sum(axis=1) + 1e-9).astype(np.int64)
    before = dec.connected.sum(axis=1)
    over = np.flatnonzero(before > limit)
    if len(over):
        key = np.where(hh.tenant, conn_wtp * float(p["landlord_factor"]), conn_wtp)
        for d in over:
            idx = np.flatnonzero(dec.connected[d] & ~pinned)
            k = min(int(dec.connected[d].sum() - limit[d]), len(idx))
            if k <= 0:
                continue
            drop = idx[np.argpartition(key[d, idx], k - 1)[:k]]
            dec.connected[d, drop] = False
    if diag is not None:
        diag["before"] = before
        diag["after"] = dec.connected.sum(axis=1)
        diag["limit"] = limit
    dec.level = np.where(dec.connected, dec.level, -1)
    dec.kwh_month = np.where(dec.connected, dec.kwh_month, 0.0)
    if dec.financed is not None:
        dec.financed &= dec.connected
    eps = float(p.get("consumption_elasticity") or 0.0)
    if eps and t_cal and o.tariff_usd_per_kwh > 0:
        dec.kwh_month = dec.kwh_month * (o.tariff_usd_per_kwh / t_cal) ** eps
    if "_household_demand" in p:
        energy = np.asarray(p["_household_demand"])
        dec.kwh_month = np.where(
            np.isnan(energy), dec.kwh_month, np.where(dec.connected, energy, 0.0)
        )
    return dec


def _plateau_check(
    diag: dict[str, np.ndarray],
    no_cap: np.ndarray,
    households: np.ndarray,
    cap: float,
) -> dict[str, Any]:
    """How the plateau acted on this run: take-up the offer alone gives (no plateau), take-up with
    the plateau on the latent draws but before the per-draw trim, and after it; the draws trimmed;
    and whether the run is plateau-bound (the offer alone would pass the cap) or offer-bound."""

    def share(x: np.ndarray) -> np.ndarray:
        out: np.ndarray = np.divide(
            x.astype(float), households, out=np.zeros(len(x)), where=households > 0
        )
        return out

    offer_only = share(no_cap)
    removed = diag["before"] - diag["after"]
    bound = "plateau" if float(np.median(offer_only)) > cap else "offer"
    return {
        "cap_share": cap,
        "cap_households": band(diag["limit"].astype(float)),
        "draws": len(households),
        "draws_trimmed": int((removed > 0).sum()),
        "households_trimmed": band(removed.astype(float)),
        "draws_at_cap": int((diag["after"] == diag["limit"]).sum()),
        "share_offer_only": band(offer_only),
        "share_before_trim": band(share(diag["before"])),
        "share_after_trim": band(share(diag["after"])),
        "bound": bound,
        "note": (
            "plateau-bound: the offer alone would connect more than the cap, the plateau "
            "sets the connections"
            if bound == "plateau"
            else "offer-bound: the offer connects fewer than the cap, the plateau does not bind"
        ),
    }


def _wealth(area: np.ndarray) -> np.ndarray:
    """Footprint-area percentile within the site (0 poorest, 1 richest), a proxy for wealth:
    the score without the wealth index, and its fallback where no cell has an index."""
    if len(area) == 0:
        return area
    order = np.argsort(np.argsort(area, kind="stable"), kind="stable")
    return (order + 0.5) / len(area)


def _wealth_scores(
    inp: DemandInputs,
    p: Mapping[str, Any],
    ids: np.ndarray,
    area: np.ndarray,
    res_idx: np.ndarray,
    hh_est: np.ndarray,
    wealth_b: np.ndarray,
    warnings: list[str],
    homestead: np.ndarray,
    filled: np.ndarray | None = None,
) -> dict[str, Any] | None:
    """Fill `wealth_b` for the residential buildings and say where the scores came from, with the
    site's households' consumption. `area` is what the rank within the site reads (a homestead's
    roofed area at its household's building), and a building of `homestead` takes its homestead's
    rank in the index cell. `filled` marks the homesteads of more than one household, each counted
    once in the consumption (None: every household counted, as before)."""
    site_rank = _wealth(area[res_idx]) if len(res_idx) else np.empty(0)
    source = str(p["wealth_source"])
    w = inp.wealth
    if source != "rwi" or w is None or not len(res_idx):
        if len(res_idx):
            wealth_b[res_idx] = site_rank
        if source == "rwi" and w is None:
            warnings.append(
                "no relative wealth index here: the wealth score is the footprint's rank within "
                "the site, which depends on the polygon drawn"
            )
        return {"source": "site", "rule": "the footprint area's rank within the site"}
    pos = {str(k): i for i, k in enumerate(w.ids.tolist())}
    at = np.array([pos.get(str(ids[b]), -1) for b in res_idx], dtype=np.int64)
    home_at = np.zeros(len(w.ids), dtype=bool)
    home_at[at[(at >= 0) & homestead[res_idx]]] = True
    w = w.on_homesteads(home_at, inp.wealth_rank_run_tables)
    bw = cw.building_wealth(w, float(inp.wealth_between_share), inp.consumption)
    score = np.where(at >= 0, bw.rural[np.maximum(at, 0)], np.nan)
    fallback = np.isnan(score)
    score = np.where(fallback, site_rank, score)
    wealth_b[res_idx] = score
    if fallback.any():
        warnings.append(
            f"{int(fallback.sum())} residential buildings have no relative wealth index within "
            "two cells: their wealth score is the footprint's rank within the site"
        )
    out: dict[str, Any] = {
        "source": "rwi",
        "rule": "the relative wealth index at the building's cell and its footprint's rank "
        "among every residential building of the cell (precomputed classes), a homestead's "
        "household its homestead's roofed area among the cell's kept homesteads, joined by a "
        "Gaussian copula with block 1's share of variance between cells, read as the "
        "percentile among the country's rural people",
        "homestead_buildings": int(home_at.sum()),
        **(
            {"ranked_among_tables": w.run_tables}
            if inp.wealth_rank_run_tables and w.run_tables
            else {}
        ),
        "between_share": float(inp.wealth_between_share),
        "buildings": len(res_idx),
        "fallback_buildings": int(fallback.sum()),
        "rural_percentile": [round(float(x), 4) for x in np.percentile(score, [10, 50, 90])],
        "sources": list(w.sources),
    }
    ok = at >= 0
    nat = bw.national[at[ok]]
    if ok.any() and not np.all(np.isnan(nat)):
        out["national_percentile"] = [
            round(float(x), 4) for x in np.nanpercentile(nat, [10, 50, 90])
        ]
    dist, hs, size = inp.consumption, inp.household_size, inp.persons_per_household
    persons = size.value if size is not None else (hs.mean if hs is not None else None)
    if persons is None and inp.own_household_size is not None:
        # no census or survey for the country: its own row of the country table
        size = inp.own_household_size
        persons = size.value
    weights = hh_est[res_idx][ok].astype(float)
    if filled is not None:
        weights = cw.first_household_weights(weights, filled[res_idx][ok])
    cons = (
        cw.household_consumption(bw.per_person_ppp_day[at[ok]], weights, dist, persons)
        if dist is not None
        and persons is not None
        and hsz.usable_size(persons) is not None
        and ok.any()
        else None
    )
    if cons is not None and not cw.consumption_usable(cons):
        # every building without a consumption per person (none has an index cell within two cells):
        # no household consumption, so block 9 keeps the take-up rule
        warnings.append(
            "no residential building has a consumption per person (none has a relative "
            "wealth index cell within two cells), so the households' consumption is unavailable"
        )
        cons = None
    if cons is not None and dist is not None:
        out["consumption"] = {
            **cons,
            **(
                {
                    "persons_source": size.describe(),
                    "persons_tag": size.tag.value,
                    "persons_level": size.level,
                    "residence_basis": size.residence_basis,
                }
                if size is not None
                else {"persons_source": f"{hs.label}, {hs.source}" if hs else ""}
            ),
            "distribution": dist.survey,
            "rule": "each household's consumption is its building's consumption per person "
            "(the national percentile read against PIP's distribution) times "
            + (
                "the country table's persons per household for the site's country, block 2's "
                "own value, where no census or survey covers the country"
                if size is not None and size.own
                else "the site's persons per household, the one block 2 resolved"
                if size is not None
                else "the province's persons per household"
            )
            + (
                "; the quantiles weigh buildings by their households"
                if filled is None or not filled.any()
                else "; the quantiles weigh buildings by their households, a homestead once: the "
                f"{int((hh_est[filled] - 1).sum())} households the census fill added take the "
                "site's spread, not their homestead's roof (block1.fill_wealth_from_site)"
            )
            + ". Consumption, not income: PIP measures consumption",
        }
    return out


def _kenya_fit(p: Mapping[str, Any]) -> dict[str, Any]:
    """The connection curve in use against the four Lee, Miguel and Wolfram points, their 2014
    prices at 2025 prices (times 1.359924) as the curve holds them."""
    pts = []
    for price, observed in m.KENYA_POINTS:
        at_2025 = round(price * m.USD2014_TO_USD2025, 6)
        fitted = float(m.connection_takeup(at_2025, p))
        pts.append(
            {
                "price_usd": at_2025,
                "price_usd2014": price,
                "observed": observed,
                "fitted": round(fitted, 6),
                "miss_points": round(100 * (fitted - observed), 4),
            }
        )
    if p["conn_curve"] == "price":
        form = "a / (1 + exp(s (P - m)))"
        fitted_params = {
            "a": p["conn_price_top"],
            "s": p["conn_price_slope"],
            "m": p["conn_price_mid"],
        }
    else:
        form = "a / (1 + exp(s (log(P + c) - mu)))"
        fitted_params = {
            "a": p["conn_top"],
            "c": p["conn_offset_usd"],
            "s": p["conn_log_slope"],
            "mu": p["conn_log_mu"],
        }
    return {
        "curve": p["conn_curve"],
        "form": form,
        "price": "effective price P, connection fee plus in-house wiring (USD at 2025 prices; "
        "the experiment's 2014 prices times 1.359924)",
        "parameters": fitted_params,
        "plateau": p["plateau"],
        "kenya_points": pts,
        "largest_miss_points": round(max(abs(x["miss_points"]) for x in pts), 4),
        "source": m.LMW,
    }


def _shares_by_fifth(connected: np.ndarray, active: np.ndarray, fifth: np.ndarray) -> list[float]:
    """Mean of each draw's connected share, with zero for an empty fifth."""
    shares: list[float] = []
    for f in range(5):
        members = fifth == f
        households = active[:, members].sum(axis=1)
        counts = connected[:, members].sum(axis=1)
        per_draw = np.divide(counts, households, out=np.zeros(len(active)), where=households > 0)
        shares.append(round(float(per_draw.mean()), 4))
    return shares


def run_demand(inp: DemandInputs) -> DemandResult:
    b = inp.buildings
    n = len(b)
    ids = b.column("id").astype(str) if n else np.empty(0, dtype=str)
    klass = b.column("class") if n else np.empty(0, dtype=object)
    subtype = b.column("subtype") if n else np.empty(0, dtype=object)
    hh_est = b.column("households").astype(np.int64) if n else np.empty(0, dtype=np.int64)
    # a surveyed building holds the one household that answered (block 11's return path)
    surveyed = np.isin(ids, list(inp.surveyed)) if inp.surveyed and n else np.zeros(n, bool)
    if surveyed.any():
        hh_est = np.where(surveyed, 1, hh_est)
    served = b.column("served").astype(bool) if n else np.empty(0, dtype=bool)
    area = b.column("area_m2").astype(float) if n else np.empty(0)
    size_class = b.column("size_class") if n else np.empty(0, dtype=object)
    section = (
        b.column("section").astype(np.int64)
        if n and "section" in b.columns
        else np.zeros(n, np.int64)
    )
    parameter_defaults = m.PARAMS
    if inp.offer.instalment_months == 0:
        parameter_defaults = {**m.PARAMS, "instalment_wtp_multiplier": m.CASH_INSTALMENT_PARAM}
    params_in = resolve(parameter_defaults, inp.assumptions, "block3")
    p = values(params_in)
    rho = float(p["wealth_link_rho"])
    if not 0.0 <= rho <= 1.0:
        raise ValueError("wealth_link_rho must be between 0 and 1")
    # Every household connects from this year (0, the default: who is likely to)
    year_value = p[m.EVERYONE_KEY]
    if (
        isinstance(year_value, bool)
        or not isinstance(year_value, int | float)
        or not np.isfinite(year_value)
        or int(year_value) != year_value
        or not 0 <= year_value <= int(p["horizon_years"])
    ):
        raise ValueError(f"{m.EVERYONE_KEY} must be 0 or a year of the horizon")
    every_from = int(year_value)
    override_share = m.connection_share(p[m.CONNECTION_SHARE_KEY])
    override_on = override_share >= 0
    arch = inp.archetypes
    sourced_health = bool(p["health_energy_02"])
    health_by_class = bool(p["health_shape_by_class"])
    all_facilities = fac.switch_value(p[fac.KEY])
    selected_pins = (
        tuple(pin for pin in inp.pins if fac.public_pin(pin))
        if all_facilities
        else public_pins(inp.pins)
    )
    # The critical screen (off by default)
    critical_on = bool(p["critical_screen"])
    unclassed_health = float(p["critical_unclassed_health_share"])
    # Electric cooking (off by default)
    cook_on = bool(p["ecooking"])
    # The option A: the cooking allowance, only with cooking on (off by default)
    allow_on = cook_on and bool(p["ecooking_power_allowance"])

    warnings: list[str] = []
    if inp.offer_is_default:
        warnings.append(
            "the offer is a placeholder (the national domestic tariff, no connection fee, "
            f"wiring at the USD {float(p['wiring_usd']):.0f} default): enter the tariff and fee "
            "actually charged"
        )
    if arch is None:
        warnings.append(
            "the RAMP archetype library was unavailable: hourly shapes are placeholders"
        )
    residential = (klass == "residential") & ~served & (hh_est > 0)
    said_no = [k for k, v in inp.surveyed.items() if not v]
    if said_no:
        residential &= ~np.isin(ids, said_no)
    pinned_ids = {**inp.pinned, **{k: True for k, v in inp.surveyed.items() if v}}
    if inp.surveyed:
        yes = sum(1 for v in inp.surveyed.values() if v)
        warnings.append(
            f"the household survey is in (measured): {yes} surveyed households connect and "
            f"{len(inp.surveyed) - yes} stay out; the others are modelled"
        )
    res_idx = np.flatnonzero(residential)
    public = (klass == "public") & ~served
    if not all_facilities:
        public &= np.isin(subtype, PUBLIC_SUBTYPES)
    # a building that is part of a listed facility counts on the facility's main building
    part = b.column("facility_part").astype(bool) if n and "facility_part" in b.columns else None
    if part is not None:
        public &= ~part
    listed_src = b.column("class_source") if n and "class_source" in b.columns else None
    rooms = b.column("classrooms").astype(float) if n and "classrooms" in b.columns else None
    fclass = b.column("facility_class") if n and "facility_class" in b.columns else None
    fname = b.column("facility_name") if n and "facility_name" in b.columns else None
    # an institutional compound's buildings and roofed area, carried beside its customer's load; the
    # load stays on its own footprint or its list
    inst_area = (
        b.column("institution_area_m2").astype(float)
        if n and "institution_area_m2" in b.columns
        else None
    )
    inst_n = (
        b.column("institution_buildings").astype(np.int64)
        if n and "institution_buildings" in b.columns
        else None
    )
    inst_seed = (
        b.column("institution_role").astype(str) == "seed"
        if n and "institution_role" in b.columns
        else None
    )
    # the user's pin of the same kind over a listed facility stands for it (the user wins)
    pinned_over: set[int] = set()
    if listed_src is not None:
        pins_at = [
            (pin.kind, pin.lon, pin.lat, float(pin.precision_m or 500.0))
            for pin in selected_pins
            if pin.lon is not None and pin.lat is not None
        ]
        lon_b, lat_b = b.column("lon").astype(float), b.column("lat").astype(float)
        for i in np.flatnonzero(public):
            if not listed_src[i]:
                continue
            for kind, plon, plat, prec in pins_at:
                dx = (lon_b[i] - plon) * 111_320.0 * np.cos(np.radians(plat))
                dy = (lat_b[i] - plat) * 110_574.0
                if (fac.kind_of(kind) or kind) == str(subtype[i]) and float(
                    np.hypot(dx, dy)
                ) <= prec:
                    pinned_over.add(int(i))
                    break
        public[list(pinned_over)] = False
    if all_facilities:
        # An explicit building reference wins without a list source or coordinates.
        for i in np.flatnonzero(public):
            if any(pin.building_id == str(ids[i]) for pin in selected_pins):
                pinned_over.add(int(i))
                public[i] = False
    pub_idx = np.flatnonzero(public)

    # slots: each residential building gets households + 1 slots, active per draw
    slots_per = hh_est[res_idx] + 1
    slot_building = np.repeat(res_idx, slots_per)
    slot_rank = (
        np.concatenate([np.arange(k) for k in slots_per])
        if len(slots_per)
        else np.empty(0, np.int64)
    )
    n_slots = len(slot_building)
    n_draws = int(inp.draws)
    # every draw is keyed by its building, or its household in the building, and not by its
    # position: a building's households draw the same numbers whichever buildings run beside them,
    # so scenarios compare without that noise
    building_keys = keyed.keys(ids[res_idx])
    slot_keys = keyed.sub_keys(np.repeat(building_keys, slots_per), slot_rank)

    def draws(stream: str, column_keys: np.ndarray) -> keyed.KeyedDraws:
        return keyed.KeyedDraws(inp.seed, 3, stream, column_keys)

    # a homestead's household is ranked on its homestead's roofed area, and wires its other
    # buildings off the main house
    fixed = (
        b.column("households_fixed").astype(bool)
        if n and "households_fixed" in b.columns
        else np.zeros(n, dtype=bool)
    )
    fixed = fixed | surveyed  # no jitter on a household that answered
    household_demand = household_edits.read(inp.assumptions)
    if household_demand:
        # Fixed/surveyed counts and zero jitter cannot activate the spare slot.
        extra_slot = ~fixed[slot_building] & (float(p["households_jitter"]) > 0)
        eligible = slot_rank < hh_est[slot_building] + extra_slot
        energy, dropped = household_edits.slot_values(household_demand, slot_keys, eligible)
        if dropped:
            warnings.append(
                f"Skipped {dropped} household demand edits because no matching eligible "
                "household remains after building edits, the household survey and served rules."
            )
        if dropped < len(household_demand):
            p["_household_demand"] = energy
            warnings.append(household_edits.BASIS)
    home_area = (
        b.column("homestead_area_m2").astype(float)
        if n and "homestead_area_m2" in b.columns
        else np.zeros(n)
    )
    home_n = (
        b.column("homestead_buildings").astype(np.int64)
        if n and "homestead_buildings" in b.columns
        else np.ones(n, dtype=np.int64)
    )
    area_w = np.where(fixed & (home_area > 0), home_area, area)
    wealth_b = np.zeros(n)
    # the homesteads a census fill gave more than one household: the added ones take the site's
    # spread of wealth (block 1's fill_wealth_from_site); a surveyed count stays the user's
    home_b = fixed & ~surveyed & (home_area > 0)
    filled = home_b & (hh_est > 1) if inp.fill_wealth_from_site else None
    wealth_info = _wealth_scores(
        inp, p, ids, area_w, res_idx, hh_est, wealth_b, warnings, fixed & (home_area > 0), filled
    )
    wealth_s = wealth_b[slot_building] if n_slots else np.empty(0)
    if filled is not None and filled.any():
        added_s = filled[slot_building] & (slot_rank >= 1) & (slot_rank < hh_est[slot_building])
        wealth_s[added_s] = cw.spread_scores(wealth_b[res_idx[home_b[res_idx]]], slot_keys[added_s])
    extra_b = np.where(fixed, np.maximum(home_n - 1, 0), 0) * float(p["wiring_extra_building_usd"])
    extra_s = extra_b[slot_building] if n_slots else np.empty(0)

    # the offer, with the wiring default (or the user's edit of it) where the offer has none
    # the wiring cost, who pays it and the subsidised share come from the parameters
    # (so the Assumptions drawer can change them) wherever the offer does not set them
    from_params = {
        k: p[k]
        for k in ("wiring_usd", "wiring_payer", "wiring_subsidy_share")
        if k not in inp.offer.model_fields_set
    }
    offer = m.Offer.model_validate({**inp.offer.model_dump(exclude_unset=True), **from_params})
    offer = offer.model_copy(update={"tag": inp.offer.tag})
    kwh_levels = offer.monthly_kwh()
    power_levels = np.array([r.power_w for r in offer.blocks])
    ramp = list(p["adoption_ramp"])
    horizon = int(p["horizon_years"])
    growth_years = int(p["growth_years"])
    # The households of each year over today's; empty without population growth
    grown = [float(x) for x in inp.household_index] if inp.household_index is not None else []
    if grown and (len(grown) < horizon or min(grown) <= 0):
        raise ValueError(
            f"the household index needs {horizon} years above 0, not {len(grown)} from {min(grown)}"
        )
    margin = float(p["safety_margin"])
    losses = float(p["technical_losses"])
    uplift = (1 + margin) / (1 - losses)
    cal_tariff = by_region(p["calibration_tariff_usd_kwh"], inp.region)
    t_cal = float(cal_tariff)  # the elasticity's reference (off by default)
    cal_arpu = by_region(p["arpu_target_usd_month"], inp.region)
    cal_kwh = by_region(p["residential_kwh_month"], inp.region)
    calib_offer = offer.model_copy(update={"tariff_usd_per_kwh": cal_tariff})

    # hourly shapes: one per service level (8760 shares of its annual energy)
    level_shapes = np.stack([prof.household_year_shape(arch, float(w)) for w in power_levels])
    level_peak_share = level_shapes.max(axis=1)

    # The one selected cooking case, its take-up and its record
    cook_rec: dict[str, Any] = {}
    cook_kwh = cook_share = cook_q = 0.0
    if cook_on:
        size_, hs_ = inp.persons_per_household, inp.household_size
        persons = size_.value if size_ is not None else (hs_.mean if hs_ is not None else None)
        cook_case = cooking.case_energy(str(p["ecooking_case"]), persons, p, params_in)
        cook_share, share_tag, share_basis = cooking.takeup(p)
        levels_set = not inp.offer_is_default and "blocks" in inp.offer.model_fields_set
        cook_rec = cooking.record(
            cook_case,
            p,
            cook_share,
            share_tag,
            share_basis,
            top_level_w=float(power_levels.max()) if len(power_levels) else 0.0,
            top_level_tag=inp.offer.tag if levels_set else Tag.DEFAULT,
            top_level_basis=(
                "the offer's highest service level, as entered"
                if levels_set
                else f"the offer's highest service level, the default menu: {m.BLOCKS_BASIS}"
            ),
            params=params_in,
            allowance=allow_on,
            levels_w=tuple(float(w) for w in power_levels),
        )
        cook_q = float(p["ecooking_eligible_share"])
        if cook_rec["status"] == "computed" and cook_case.kwh_day is not None:
            cook_kwh = float(cook_case.kwh_day)
            warnings.append(
                f"electric cooking is on ({cook_case.name}, take-up {cook_share:.0%}): a "
                "sensitivity, not a forecast, on the connected households block 3 decides"
            )
        else:
            warnings.append(f"electric cooking is on but not evaluated: {cook_rec['reason']}")
    cook_live = bool(cook_rec) and cook_rec["status"] == "computed"
    cook_year = cooking.year_shape() if cook_live else np.zeros(0)

    # public facilities: connected by default, energy by subtype and size class,
    # hourly shape from the facility archetypes
    pub_kwh = np.zeros(n)
    pub_shape_key: dict[int, str] = {}
    pub_shape_name: dict[int, str] = {}  # a building whose shape its listed class names
    pub_energy: dict[str, float] = {}
    pub_shapes: dict[str, np.ndarray] = {}
    pub_by_kind: dict[str, Any] = {}  # Each facility kind's hourly year, kWh
    listed: list[ListedFacility] = []
    compounds: list[Compound] = []
    facility_loads: list[fac.FacilityLoad] = []
    crit_energy: dict[str, float] = {}  # the critical subset's energy by shape
    crit_rows: list[dict[str, Any]] = []
    not_designated = 0

    def screened(
        fid: str, kind: str, fclass_: str | None, kwh_: float, key_: str, pin: bool
    ) -> None:
        """A facility's critical share on its own shape, and its record."""
        nonlocal not_designated
        sc_ = crit.screen(kind, fclass_, unclassed_health)
        crit_energy[key_] = crit_energy.get(key_, 0.0) + sc_.share * kwh_ * 365.0
        if kind != "health":
            not_designated += 1
            return
        crit_rows.append(
            {
                "id": fid,
                "kind": kind,
                "class": fclass_,
                "pinned": pin,
                "share": sc_.share,
                "kwh_day": round(kwh_, 4),
                "critical_kwh_day": round(sc_.share * kwh_, 4),
                "basis": sc_.basis,
                "tag": Tag.DEFAULT.value,
            }
        )

    for i in pub_idx:
        st, sc = str(subtype[i]), str(size_class[i])
        listed_class = (
            str(fclass[i])
            if listed_src is not None and listed_src[i] and fclass is not None and fclass[i]
            else None
        )
        energy_info: tuple[str, str | None] = ("", None)
        if all_facilities:
            kwh, basis, energy_source = fac.energy(
                st,
                sc,
                listed_class,
                None if rooms is None else float(rooms[i]),
                sourced_health=sourced_health,
            )
            energy_info = basis, energy_source
        else:
            kwh = float(prof.FACILITY_KWH_DAY[st].value) * prof.SIZE_MULTIPLIER.get(sc, 1.0)
        if listed_src is not None and listed_src[i]:
            scaled = prof.listed_kwh_day(
                st,
                None if rooms is None else float(rooms[i]),
                listed_class,
                sourced_health=sourced_health,
            )
            if scaled is not None:
                kwh = scaled[0]
            listed.append(
                ListedFacility(
                    id=str(ids[i]),
                    kind=st,
                    name=None if fname is None or fname[i] is None else str(fname[i]),
                    source=str(listed_src[i]),
                    basis=scaled[1]
                    if scaled
                    else f"the list says nothing to scale by: {sc} footprint",
                    kwh_day=round(kwh, 4),
                    note=prof.health_class_note(
                        listed_class, sourced_health=sourced_health, by_class=health_by_class
                    )
                    if st == "health"
                    else None,
                )
            )
        pub_kwh[i] = kwh
        if inst_seed is not None and inst_area is not None and inst_n is not None and inst_seed[i]:
            compounds.append(
                Compound(
                    id=str(ids[i]),
                    kind=st,
                    buildings=int(inst_n[i]),
                    area_m2=round(float(inst_area[i]), 1),
                    size_class=sc,
                    kwh_day=round(kwh, 4),
                )
            )
        if all_facilities:
            shape, key, source, url, note = fac.timing(
                arch,
                st,
                sc,
                listed_class,
                by_class=health_by_class,
            )
            geom = b.geometry[i].centroid
            facility_loads.append(
                fac.record(
                    id=str(ids[i]),
                    kind=st,
                    label=str(fname[i])
                    if fname is not None and fname[i]
                    else fac.LABELS.get(st, st),
                    source=str(listed_src[i])
                    if listed_src is not None and listed_src[i]
                    else "Run's building classification",
                    kwh=kwh,
                    shape=shape,
                    timing_info=(key, source, url, note),
                    energy_info=energy_info,
                    building_id=str(ids[i]),
                    lon=float(b.column("lon")[i]) if "lon" in b.columns else geom.x,
                    lat=float(b.column("lat")[i]) if "lat" in b.columns else geom.y,
                    facility_class=listed_class,
                )
            )
        else:
            shape, key = prof.facility_year_shape(
                arch, st, sc, listed_class, by_class=health_by_class
            )
        pub_shape_key[int(i)] = key
        if prof.listed_archetype(st, listed_class, by_class=health_by_class) is not None:
            pub_shape_name[int(i)] = f"{st}: {listed_class}"  # the shape its class names
        pub_shapes[key] = shape
        pub_energy[key] = pub_energy.get(key, 0.0) + kwh * 365.0
        # The public load by facility kind, the same energies on the same shapes
        pub_by_kind[st] = pub_by_kind.get(st, 0.0) + kwh * 365.0 * shape
        if critical_on:
            screened(str(ids[i]), st, listed_class, kwh, key, False)
    pinned: list[PinnedFacility] = []
    pin_units = units(inp.pins) if all_facilities else units(selected_pins)
    for uid, pin in pin_units:
        if pin not in selected_pins:
            continue
        sc = pin.size_class if pin.size_class in prof.SIZE_MULTIPLIER else "small"
        kind = (fac.kind_of(pin.kind) or pin.kind) if all_facilities else pin.kind
        if all_facilities:
            kwh, basis, energy_source = fac.energy(
                kind, sc, None, None, sourced_health=sourced_health
            )
            own_energy = pin.kwh_day is not None or (
                pin.kw is not None and pin.hours_per_day is not None
            )
            if own_energy:
                kwh = (
                    float(pin.kwh_day)
                    if pin.kwh_day is not None
                    else float(pin.kw or 0) * float(pin.hours_per_day or 0)
                )
                basis, energy_source = f"User input: {pin.source}", None
            shape, key, source, url, note = fac.timing(
                arch, kind, sc, None, by_class=health_by_class
            )
            lon, lat = pin.lon, pin.lat
            matches = (
                np.flatnonzero(ids == pin.building_id)
                if pin.building_id
                else np.empty(0, dtype=int)
            )
            if len(matches) and (lon is None or lat is None):
                centre = b.geometry[matches[0]].centroid
                lon, lat = float(centre.x), float(centre.y)
            facility_loads.append(
                fac.record(
                    id=uid,
                    kind=kind,
                    label=pin.name or fac.LABELS.get(kind, kind),
                    source=pin.source,
                    kwh=kwh,
                    shape=shape,
                    timing_info=(key, source, url, note),
                    energy_info=(basis, energy_source),
                    building_id=pin.building_id,
                    lon=lon,
                    lat=lat,
                    # the pin's place is the user's; its energy is theirs only when they
                    # gave one, else the kind's estimate keeps its own tag and basis
                    tag=Tag.USER if own_energy else None,
                    place_tag=Tag.USER,
                )
            )
        else:
            kwh = (
                float(pin.kwh_day)
                if pin.kwh_day is not None
                else float(prof.FACILITY_KWH_DAY[pin.kind].value) * prof.SIZE_MULTIPLIER[sc]
            )
            shape, key = prof.facility_year_shape(arch, pin.kind, sc)
        pub_shapes[key] = shape
        pub_energy[key] = pub_energy.get(key, 0.0) + kwh * 365.0
        pub_by_kind[kind] = pub_by_kind.get(kind, 0.0) + kwh * 365.0 * shape
        if critical_on:
            screened(uid, kind, None, kwh, key, True)
        pinned.append(
            PinnedFacility(
                id=uid,
                kind=pin.kind,
                name=pin.name,
                size_class=sc,
                kwh_day=kwh if all_facilities else round(kwh, 4),
                peak_kw=round(kwh * 365.0 * float(shape.max()), 4),
                shape=key,
                building_id=pin.building_id,
                lon=pin.lon,
                lat=pin.lat,
                precision_m=pin.precision_m,
                source=pin.source,
            )
        )
    if all_facilities:
        for point in inp.facility_points:
            kwh, basis, energy_source = fac.energy(
                point.kind,
                "small",
                point.facility_class,
                None,
                sourced_health=sourced_health,
            )
            shape, key, source, url, note = fac.timing(
                arch,
                point.kind,
                "small",
                point.facility_class,
                by_class=health_by_class,
            )
            row = fac.record(
                id=point.id,
                kind=point.kind,
                label=point.label,
                source=point.source,
                kwh=kwh,
                shape=shape,
                timing_info=(key, source, url, note),
                energy_info=(basis, energy_source),
                lon=point.lon,
                lat=point.lat,
                facility_class=point.facility_class,
            )
            facility_loads.append(row)
            # Point loads use the existing routed point-customer contract.
            pinned.append(
                PinnedFacility(
                    id=point.id,
                    kind=point.kind,
                    name=point.label,
                    size_class="small",
                    kwh_day=kwh,
                    peak_kw=row.peak_kw,
                    shape=key,
                    building_id=None,
                    lon=point.lon,
                    lat=point.lat,
                    source=point.source,
                    tag=row.tag,
                )
            )
            pub_shapes[key] = shape
            pub_energy[key] = pub_energy.get(key, 0.0) + kwh * 365
            pub_by_kind[point.kind] = pub_by_kind.get(point.kind, 0.0) + kwh * 365 * shape
            if critical_on:
                screened(point.id, point.kind, point.facility_class, kwh, key, False)
    pub_series = np.zeros(prof.HOURS)
    for key, e in sorted(pub_energy.items()):
        pub_series += e * pub_shapes[key]
    pub_day = float(pub_kwh.sum()) + sum(f.kwh_day for f in pinned)
    crit_series: np.ndarray | None = None
    if critical_on:
        crit_series = np.zeros(prof.HOURS)
        for key, e in sorted(crit_energy.items()):
            crit_series += e * pub_shapes[key]
        crit.check(crit_series, pub_series)
    pub_peak = float(pub_series.max()) if len(pub_idx) or pinned else 0.0
    public_note = None
    if all_facilities:
        public_note = (
            "Every public facility counted once; each stored profile names its timing "
            "source separately from its daily-energy basis. Proxy schedules and energies "
            "without a published source are labelled in the facility record."
        )

    bundles: dict[str, BundleResult] = {}
    per_draw: dict[str, dict[str, Any]] = {}
    per_series: dict[str, dict[str, Any]] = {}
    per_household: dict[str, dict[str, Any]] = {}
    who_connects: WhoConnects | None = None
    who_bundle = (
        "central" if "central" in inp.bundles else (inp.bundles[0] if inp.bundles else None)
    )
    for name in inp.bundles:
        bundle_in = m.bundle_params(name, inp.assumptions)
        bp = values(bundle_in)
        # the same households in every bundle (common random numbers): bundles differ
        # only in their monthly median and growth, so low <= central <= high holds in
        # every draw, and a bundle's result does not depend on which others run beside it
        # (each bundle's streams start afresh from the same keys)
        #
        # households per building this draw: the estimate, one more or one fewer.
        # Symmetric, so the twin's count stays the mean: a one-household building
        # can hold none (a kitchen or a store the size rules took for a house).
        jit = float(p["households_jitter"])
        u = draws("households", building_keys).random((n_draws, len(res_idx)))
        delta = np.where(u < jit, -1, np.where(u > 1 - jit, 1, 0))
        # a homestead is one household by construction, calibrated to the census: no jitter
        delta[:, fixed[res_idx]] = 0
        hh_draw = np.maximum(hh_est[res_idx][None, :] + delta, 0)
        # a building the user pinned as connected always holds its household
        pinned_b = np.array([pinned_ids.get(ids[b], False) for b in res_idx], dtype=np.int64)
        hh_draw = np.maximum(hh_draw, pinned_b[None, :])
        building_pos = np.repeat(np.arange(len(res_idx)), slots_per)
        active = (
            slot_rank[None, :] < hh_draw[:, building_pos]
            if n_slots
            else np.zeros((n_draws, 0), bool)
        )
        hh = inp.household_source.draw(
            draws("household", slot_keys),
            n_draws,
            n_slots,
            wealth_s,
            inp.stratum,
            float(p["tenant_share"]),
            region=inp.region,
        )
        # the latent connection WTP, and the same draws without the plateau for the check
        u_conn = draws("connection", slot_keys).random((n_draws, n_slots))
        u_conn_rho_0 = u_conn
        if rho != 0.0:
            noise = draws("wealth_link", slot_keys).standard_normal((n_draws, n_slots))
            u_conn = m.wealth_linked_quantiles(u_conn, wealth_s, rho, noise, active)
        p_no_cap = {**p, "plateau": 1.0}
        conn_wtp_no_cap = m.wtp_at_quantile(u_conn, p_no_cap)
        conn_wtp = np.where(u_conn >= float(p["plateau"]), -np.inf, conn_wtp_no_cap)
        month_wtp = m.draw_monthly_wtp(
            draws("monthly", slot_keys),
            (n_draws, n_slots),
            by_region(bp["monthly_median_usd"], inp.region),
            wealth_s,
            p,
        )

        pinned_mask = np.array(
            [pinned_ids.get(ids[bidx], False) for bidx in slot_building], dtype=bool
        )

        def run(
            o: m.Offer,
            conn_wtp: np.ndarray = conn_wtp,
            month_wtp: np.ndarray = month_wtp,
            hh: m.HouseholdDraw = hh,
            active: np.ndarray = active,
            pinned_mask: np.ndarray = pinned_mask,
        ) -> m.Decision:
            return _decide_draws(
                o,
                conn_wtp,
                month_wtp,
                hh,
                active,
                pinned_mask,
                kwh_levels,
                p,
                t_cal=t_cal,
                extra_price=extra_s,
            )

        diag: dict[str, np.ndarray] = {}
        dec = _decide_draws(
            offer,
            conn_wtp,
            month_wtp,
            hh,
            active,
            pinned_mask,
            kwh_levels,
            p,
            diag,
            t_cal,
            extra_price=extra_s,
        )
        baseline_dec = dec
        # Every active household connected, at the level it would choose or the lowest, on the same
        # draws; the model's decision stays beside it, reported
        all_pinned = np.ones(n_slots, dtype=bool)
        full_base = (
            _decide_draws(
                offer,
                conn_wtp,
                month_wtp,
                hh,
                active,
                all_pinned,
                kwh_levels,
                p,
                t_cal=t_cal,
                extra_price=extra_s,
            )
            if every_from or override_on
            else None
        )
        fdec_base = full_base if every_from else None
        # this bundle's own additions: a bundle with none (the low share, 0) takes exactly
        # the first pass's path
        added = (inp.income_monthly or {}).get(name) or {}
        if added:
            income = np.array(
                [
                    added.get(str(ids[b]), 0.0) if slot_rank[s] == 0 else 0.0
                    for s, b in enumerate(slot_building)
                ]
            )
            month_wtp += income[None, :]
            dec = _decide_draws(
                offer,
                conn_wtp,
                month_wtp,
                hh,
                active,
                pinned_mask,
                kwh_levels,
                p,
                diag,
                t_cal,
                extra_price=extra_s,
            )
        full = full_base
        if full is not None and added:
            full = _decide_draws(
                offer,
                conn_wtp,
                month_wtp,
                hh,
                active,
                all_pinned,
                kwh_levels,
                p,
                t_cal=t_cal,
                extra_price=extra_s,
            )
        fdec = full if every_from else None
        if name == who_bundle:
            rank = np.empty(n_slots, dtype=np.int64)
            rank[np.argsort(wealth_s, kind="stable")] = np.arange(n_slots)
            fifth = rank * 5 // max(n_slots, 1)
            share_linked = _shares_by_fifth(dec.connected, active, fifth)
            share_rho_0 = share_linked
            if rho != 0.0:
                dec_rho_0 = run(offer, conn_wtp=m.wtp_at_quantile(u_conn_rho_0, p))
                share_rho_0 = _shares_by_fifth(dec_rho_0.connected, active, fifth)
            who_connects = WhoConnects(
                rho=rho,
                fifths=[
                    "poorest fifth",
                    "second fifth",
                    "middle fifth",
                    "fourth fifth",
                    "richest fifth",
                ],
                share_connected=share_linked,
                share_connected_rho_0=share_rho_0,
                basis=f"{who_bundle} bundle at the offer; "
                "wealth-score rank fifths of household slots, mean connected share over "
                "draws of active households; rho 0 on the same draws beside the rho in use. "
                "Empty fifths have share 0. Rho 0.3 is a labelled assumption",
            )
        dec_no_cap = _decide_draws(
            offer,
            conn_wtp_no_cap,
            month_wtp,
            hh,
            active,
            pinned_mask,
            kwh_levels,
            p_no_cap,
            extra_price=extra_s,
        )
        n_households = active.sum(axis=1).astype(float)
        plateau = _plateau_check(
            diag, dec_no_cap.connected.sum(axis=1), n_households, float(p["plateau"])
        )
        n_conn = dec.connected.sum(axis=1).astype(float)
        share = np.divide(n_conn, n_households, out=np.zeros(n_draws), where=n_households > 0)
        kwh_day_draw = dec.kwh_month.sum(axis=1) / (365.0 / 12.0)

        # the wiring sensitivity on the same draws: the other buildings of each homestead wired at
        # USD 25 each, or, where the run is at that already, at the default; the run's own passes of
        # the loop skip it
        sens: dict[str, Any] = {}
        if dec.financed is not None:
            sens["connection_payments"] = {
                "cash": banded((dec.connected & ~dec.financed).sum(axis=1), "households"),
                "instalments": banded(dec.financed.sum(axis=1), "households"),
                "rule": "choose more service; instalments on equal service",
            }
            if inp.curves:
                sens["connection_payments"]["by_household"] = [
                    {
                        "building_id": str(ids[b]),
                        "slot": int(slot_rank[s]),
                        "cash_draws": np.flatnonzero(
                            dec.connected[:, s] & ~dec.financed[:, s]
                        ).tolist(),
                        "instalment_draws": np.flatnonzero(dec.financed[:, s]).tolist(),
                    }
                    for s, b in enumerate(slot_building)
                ]
        if inp.curves and n_slots and bool((fixed & (home_n > 1)).any()):
            now_usd = float(p["wiring_extra_building_usd"])
            at_usd = (
                m.WIRING_EXTRA_SENSITIVITY_USD
                if now_usd != m.WIRING_EXTRA_SENSITIVITY_USD
                else float(m.PARAMS["wiring_extra_building_usd"].value)
            )
            extra_alt = (np.where(fixed, np.maximum(home_n - 1, 0), 0) * at_usd)[slot_building]
            d_alt = _decide_draws(
                offer,
                conn_wtp,
                month_wtp,
                hh,
                active,
                pinned_mask,
                kwh_levels,
                p,
                t_cal=t_cal,
                extra_price=extra_alt,
            )
            c_alt = d_alt.connected.sum(axis=1).astype(float)
            s_alt = np.divide(c_alt, n_households, out=np.zeros(n_draws), where=n_households > 0)
            spec = m.SENSITIVITIES["wiring_extra_building_25"]
            sens["wiring_extra_building"] = {
                "label": spec["label"]
                if at_usd == m.WIRING_EXTRA_SENSITIVITY_USD
                else "The main house wired only (the default)",
                "wiring_extra_building_usd": at_usd,
                "edits": {"block3.wiring_extra_building_usd": at_usd},
                "basis": spec["basis"],
                "connected_p50": round(float(np.median(c_alt)), 1),
                "share_p50": round(float(np.median(s_alt)), 4),
                "connected_p50_run": round(float(np.median(n_conn)), 1),
                "share_p50_run": round(float(np.median(share)), 4),
            }

        model_n_conn, model_share = n_conn, share
        override_note = None
        if override_on:
            assert full is not None
            assert full_base is not None
            override_note = "Connections set by the user's sizing assumption, not modelled uptake."
            floor_draws = int(
                (
                    (active & pinned_mask).sum(axis=1)
                    > np.floor(n_households * override_share + 0.5)
                ).sum()
            )
            if floor_draws:
                override_note += (
                    " Surveyed or pinned connections set a floor above the chosen share in "
                    f"{floor_draws} of {n_draws} draws."
                )
            for key in ("connection_payments", "wiring_extra_building"):
                if key in sens:
                    sens[key]["modelled_only"] = True
                    sens[key]["note"] = (
                        "Modelled uptake before the connection-share override; "
                        "these figures do not describe the imposed sizing case."
                    )
            dec = _override_connections(dec, full, active, pinned_mask, u_conn, override_share)
            baseline_dec = _override_connections(
                baseline_dec, full_base, active, pinned_mask, u_conn, override_share
            )
            n_conn = dec.connected.sum(axis=1).astype(float)
            share = np.divide(n_conn, n_households, out=np.zeros(n_draws), where=n_households > 0)
            kwh_day_draw = dec.kwh_month.sum(axis=1) / (365.0 / 12.0)

        # year-1 residential energy by service level and draw, on the level shapes
        e_level = np.stack(
            [
                np.where(dec.level == k, dec.kwh_month, 0.0).sum(axis=1) * 12.0
                for k in range(len(kwh_levels))
            ],
            axis=1,
        )
        res_series = e_level @ level_shapes  # (draws, 8760), kWh in each hour
        res_peak = res_series.max(axis=1) if n_draws else np.zeros(0)
        first_series = res_series
        first_e = e_level  # Year 1's energies by level, the first pass's where it lags
        first_conn, first_share, first_day, first_peak = n_conn, share, kwh_day_draw, res_peak
        if added:
            first_conn = baseline_dec.connected.sum(axis=1).astype(float)
            first_share = np.divide(
                first_conn, n_households, out=np.zeros(n_draws), where=n_households > 0
            )
            first_day = baseline_dec.kwh_month.sum(axis=1) / (365.0 / 12.0)
            first_levels = np.stack(
                [
                    np.where(baseline_dec.level == k, baseline_dec.kwh_month, 0.0).sum(axis=1)
                    * 12.0
                    for k in range(len(kwh_levels))
                ],
                axis=1,
            )
            first_series = first_levels @ level_shapes
            first_peak = first_series.max(axis=1) if n_draws else np.zeros(0)
            first_e = first_levels

        def sized(d: m.Decision) -> tuple[np.ndarray, ...]:
            """A decision's connections, share, daily kWh, hourly year and its peak."""
            c_ = d.connected.sum(axis=1).astype(float)
            s_ = np.divide(c_, n_households, out=np.zeros(n_draws), where=n_households > 0)
            day_ = d.kwh_month.sum(axis=1) / (365.0 / 12.0)
            lv_ = np.stack(
                [
                    np.where(d.level == k, d.kwh_month, 0.0).sum(axis=1) * 12.0
                    for k in range(len(kwh_levels))
                ],
                axis=1,
            )
            se_ = lv_ @ level_shapes
            return c_, s_, day_, se_, se_.max(axis=1) if n_draws else np.zeros(0)

        def by_level(d: m.Decision) -> np.ndarray:
            """A decision's yearly residential kWh by service level and draw."""
            return np.stack(
                [
                    np.where(d.level == k, d.kwh_month, 0.0).sum(axis=1) * 12.0
                    for k in range(len(kwh_levels))
                ],
                axis=1,
            )

        # From year `every_from` the run reads the forced decision, with no ramp
        f_main = sized(fdec) if fdec is not None else None
        f_first = sized(fdec_base) if fdec_base is not None and added else f_main
        # The same decisions' energies by level, for the day by customer class
        f_lv = by_level(fdec) if fdec is not None else e_level
        f_lv_first = by_level(fdec_base) if fdec_base is not None and added else f_lv
        # the same, never empty, for the years that read them
        m_main = (n_conn, share, kwh_day_draw, res_series, res_peak)
        fm = f_main if f_main is not None else m_main
        ff = f_first if f_first is not None else fm

        # Each draw's cooking participants, N_conn q a, before the ramp
        part = cooking.participants(n_conn, cook_q, cook_share) if cook_live else n_conn * 0.0
        part_first = cooking.participants(first_conn, cook_q, cook_share) if cook_live else part
        f_part = f_part_first = part
        if f_main is not None and f_first is not None and cook_live:
            f_part = cooking.participants(f_main[0], cook_q, cook_share)
            f_part_first = cooking.participants(f_first[0], cook_q, cook_share)

        # draws at the 10th, 50th and 90th percentile of residential energy
        order = np.argsort(kwh_day_draw, kind="stable")
        pick = {q: int(order[min(n_draws - 1, round(q * (n_draws - 1)))]) for q in (0.1, 0.5, 0.9)}

        def ramp_at(year: int) -> float:
            """The adoption ramp's share in `year`: 1 from the year everyone connects."""
            if override_on or (every_from and year >= every_from):
                return 1.0
            share_: float = ramp[min(year - 1, len(ramp) - 1)]
            return share_

        def forced(year: int) -> bool:
            return f_main is not None and year >= every_from

        def own_factor(year: int, bp: dict[str, Any] = bp) -> float:
            """A connected household's energy in `year` over year 1's, with the ramp."""
            g = (1 + float(bp["growth"])) ** min(year - 1, growth_years)
            return float(g * ramp_at(year))

        def households_at(year: int) -> float:
            """The site's households in `year` over today's; 1 without growth."""
            return float(grown[min(year, len(grown)) - 1]) if grown else 1.0

        def factor(year: int) -> float:
            f_ = own_factor(year)
            return f_ * households_at(year) if grown else f_

        by_year: list[YearRow] = []
        conn_draws = np.zeros((n_draws, horizon))
        kwh_draws = np.zeros((n_draws, horizon))
        for year in range(1, horizon + 1):
            f = factor(year)
            r = ramp_at(year)
            h = households_at(year)
            lagged = year == 1 and bool(added)
            # the year's connections, share, daily kWh, hourly year and peak: the model's, or from
            # year `every_from` the forced decision's
            if forced(year):
                c_, s_, day_, se_, pk_ = ff if lagged else fm
                pa_ = f_part_first if lagged else f_part
            elif lagged:
                c_, s_, day_, se_ = first_conn, first_share, first_day, first_series
                pk_ = first_peak
                pa_ = part_first
            else:
                c_, s_, day_, se_, pk_ = m_main
                pa_ = part
            conn_y = c_ * r * h if grown else c_ * r
            res_kwh_y = day_ * 365.0 * f
            if cook_live:
                # the participants follow the connections' ramp; their daily energy does
                # not grow with the households' consumption
                res_kwh_y = res_kwh_y + pa_ * cook_kwh * 365.0 * r * h
            conn_draws[:, year - 1] = conn_y
            kwh_draws[:, year - 1] = res_kwh_y
            coinc = np.array([prof.coincidence(max(int(c), 1)) for c in conn_y])
            peak = pk_ * f * coinc + pub_peak
            if cook_live:
                # the households' hour lifted by their coincidence, the cooking template's
                # energy beside it (an energy share, never lifted)
                cook_y = pa_ * cook_kwh * r * h
                res_y = se_ * (f * coinc)[:, None]
                peak = (res_y + cook_y[:, None] * cook_year[None, :]).max(axis=1) + pub_peak
            by_year.append(
                YearRow(
                    year=year,
                    households=float(np.median(n_households)) * h,
                    connected=band(conn_y),
                    connection_share=band(s_ * r),
                    residential_kwh=band(res_kwh_y),
                    public_kwh=pub_day * 365.0,
                    peak_kw=band(peak),
                    peak_kw_with_margin_and_losses=band(peak * uplift),
                )
            )

        first_order = np.argsort(first_day, kind="stable")
        first_pick = {
            q: int(first_order[min(n_draws - 1, round(q * (n_draws - 1)))]) for q in (0.1, 0.5, 0.9)
        }

        def picks(day_: np.ndarray) -> dict[float, int]:
            o_ = np.argsort(day_, kind="stable")
            return {q: int(o_[min(n_draws - 1, round(q * (n_draws - 1)))]) for q in (0.1, 0.5, 0.9)}

        # The forced decision's own percentile draws; the model's otherwise
        f_pick = picks(f_main[2]) if f_main is not None else pick
        f_first_pick = picks(f_first[2]) if f_first is not None else first_pick
        sdec = fdec if fdec is not None else dec

        # the income pass keeps no household record, as the affordability loop's passes do not: the
        # record is block 3's own draws
        if inp.curves and inp.income_monthly is None:
            per_household[name] = capture(
                active,
                sdec,
                hh.desired_level,
                power_levels,
                slot_keys,
                [float(ramp_at(y)) for y in range(1, horizon + 1)],
                [own_factor(y) for y in range(1, horizon + 1)],
                offer.tariff_usd_per_kwh,
                f_pick[0.5],
                before=dec if every_from > 1 else None,
                from_year=every_from,
            )

        def profile(q: float, year: int) -> list[float]:
            """The mean day of the draw at percentile `q` in `year`, the model's or, from year
            `every_from`, the forced decision's."""
            if forced(year):
                draw = (f_first_pick if year == 1 else f_pick)[q]
                series = (ff if year == 1 else fm)[3]
                parts = f_part_first if year == 1 else f_part
            else:
                draw = (first_pick if year == 1 else pick)[q]
                series = first_series if year == 1 else res_series
                parts = part_first if year == 1 else part
            day = prof.mean_day(series[draw] * factor(year) + pub_series)
            if cook_live:
                r_ = float(ramp_at(year)) * households_at(year)
                day = day + parts[draw] * cook_kwh * r_ * cooking.SHARES
            return [round(float(v), 6) for v in day]

        daily = {
            "year1_p50": profile(0.5, 1),
            "year5_p50": profile(0.5, 5),
            "year1_p10": profile(0.1, 1),
            "year1_p90": profile(0.9, 1),
        }

        def by_class(year: int) -> dict[str, list[float]]:
            """The P50 day of `year` by customer class, the same draw, energies and shapes as
            `profile(0.5, year)`, so the classes add up to it: the households at each service level,
            each kind of public building, and electric cooking while it is on. Households' load is
            built from service-level shapes, not appliances, so there is no split by end use."""
            if forced(year):
                draw = (f_first_pick if year == 1 else f_pick)[0.5]
                lv = f_lv_first if year == 1 else f_lv
                parts = f_part_first if year == 1 else f_part
            else:
                draw = (first_pick if year == 1 else pick)[0.5]
                lv = first_e if year == 1 else e_level
                parts = part_first if year == 1 else part
            out: dict[str, Any] = {}
            for k, w in enumerate(power_levels):
                out[f"households, {float(w):g} W"] = prof.mean_day(
                    lv[draw, k] * level_shapes[k] * factor(year)
                )
            for kind, ser in sorted(pub_by_kind.items()):
                out[f"public, {kind}"] = prof.mean_day(ser)
            if cook_live:
                out["electric cooking"] = (
                    parts[draw]
                    * cook_kwh
                    * float(ramp_at(year))
                    * households_at(year)
                    * cooking.SHARES
                )
            return {k: [round(float(v), 6) for v in day] for k, day in out.items()}

        daily_by_class = {"year1": by_class(1), "year5": by_class(5)}

        # per building, across draws: what the run is sized on (every household from year
        # `every_from`, which block 7's design year follows)
        slot_conn = sdec.connected
        rows: list[BuildingRow] = []
        conn_by_b = np.zeros((n_draws, n))
        hh_by_b = np.zeros((n_draws, n))
        kwh_by_b = np.zeros((n_draws, n))
        if n_slots:
            for d in range(n_draws):
                np.add.at(conn_by_b[d], slot_building, slot_conn[d])
                np.add.at(hh_by_b[d], slot_building, active[d])
                np.add.at(kwh_by_b[d], slot_building, sdec.kwh_month[d])
        peak_by_b: np.ndarray | None = None
        if bool(p[m.LEVEL_PEAK_KEY]):
            # Each household's energy at its own level's peak hour, the mean of the draws
            peak_by_b = np.zeros(n)
            if n_slots:
                for d in range(n_draws):
                    lv_d = sdec.level[d]
                    share_d = np.where(lv_d >= 0, level_peak_share[np.maximum(lv_d, 0)], 0.0)
                    np.add.at(peak_by_b, slot_building, sdec.kwh_month[d] * share_d)
            peak_by_b *= 12.0 / n_draws
        with np.errstate(divide="ignore", invalid="ignore"):
            p_conn = np.where(hh_by_b.sum(0) > 0, conn_by_b.sum(0) / hh_by_b.sum(0), 0.0)
        for i in res_idx:
            levels = sdec.level[:, slot_building == i].ravel()
            levels = levels[levels >= 0]
            modal = Counter(levels.tolist()).most_common(1)[0][0] if len(levels) else None
            kd = float(kwh_by_b[:, i].mean()) / (365.0 / 12.0)
            peak_share = float(level_peak_share[modal if modal is not None else 0])
            rows.append(
                BuildingRow(
                    id=str(ids[i]),
                    customer_class="residential",
                    households=int(hh_est[i]),
                    connection_probability=round(float(p_conn[i]), 4),
                    modal_level_w=float(power_levels[modal]) if modal is not None else None,
                    kwh_day=round(kd, 4),
                    peak_kw=round(
                        kd * 365.0 * peak_share if peak_by_b is None else float(peak_by_b[i]), 4
                    ),
                    section=int(section[i]),
                )
            )
        for i in pub_idx:
            shape_peak = float(pub_shapes[pub_shape_key[int(i)]].max())
            rows.append(
                BuildingRow(
                    id=str(ids[i]),
                    customer_class=f"public/{subtype[i]}",
                    households=0,
                    connection_probability=1.0,
                    modal_level_w=None,
                    kwh_day=round(float(pub_kwh[i]), 4),
                    peak_kw=round(float(pub_kwh[i]) * 365.0 * shape_peak, 4),
                    section=int(section[i]),
                )
            )
        rows.sort(key=lambda r: r.id)
        sec_kwh: dict[str, float] = {}
        for r_ in rows:
            sec_kwh[str(r_.section)] = round(
                sec_kwh.get(str(r_.section), 0.0) + r_.kwh_day * r_.connection_probability, 4
            )

        # affordability curves on the same draws
        def curve(xs: tuple[float, ...], field_: str, current: float) -> Curve:
            shares = []
            for x in xs:
                o = offer.model_copy(update={field_: x})
                d_ = run(o)
                c_ = d_.connected.sum(axis=1)
                shares.append(
                    band(np.divide(c_, n_households, out=np.zeros(n_draws), where=n_households > 0))
                )
            return Curve(
                x=list(xs), share=shares, current_x=current, current_share=band(model_share)
            )

        # the affordability loop's passes skip the curves (the tariff curve is the run's
        # own whatever the pass's tariff: only the tariff moves)
        aff_tariff = curve(
            TARIFF_GRID if inp.curves else (), "tariff_usd_per_kwh", offer.tariff_usd_per_kwh
        )
        aff_fee = curve(
            FEE_GRID if inp.curves else (), "connection_fee_usd", offer.connection_fee_usd
        )

        # implied MTF tiers of the P50 draw's connected households
        lv = sdec.level[f_pick[0.5]]
        lv = lv[lv >= 0]
        tiers = Counter(
            m.mtf_tier(float(power_levels[x]), float(kwh_levels[x]) / (365.0 / 12.0))
            for x in lv.tolist()
        )
        total_t = sum(tiers.values())
        mtf = (
            {f"tier{t}": round(c / total_t, 4) for t, c in sorted(tiers.items())} if total_t else {}
        )
        on_level = np.bincount(lv, minlength=len(power_levels)) / max(len(lv), 1)
        level_shares = (
            {f"{float(w):g} W": round(float(on_level[k]), 4) for k, w in enumerate(power_levels)}
            if len(lv)
            else {}
        )

        s_conn = f_main[0] if f_main is not None else n_conn
        s_share = f_main[1] if f_main is not None else share
        per_conn = np.divide(
            sdec.kwh_month.sum(axis=1), s_conn, out=np.zeros(n_draws), where=s_conn > 0
        )
        arpu = m.arpu(offer, sdec)
        arpu_cal = m.arpu(calib_offer, run(calib_offer))
        on_kwh = sdec.kwh_month[sdec.connected]
        household_kwh = (
            HouseholdKwh(
                quantiles={
                    f"p{q}": round(float(x), 6)
                    for q, x in zip(PAYMENT_QS, np.percentile(on_kwh, PAYMENT_QS), strict=True)
                },
                household_draws=int(on_kwh.size),
                draws=int(n_draws),
            )
            if on_kwh.size
            else None
        )
        per_draw[name] = {"connected": conn_draws, "residential_kwh": kwh_draws}
        per_series[name] = {
            "p10": res_series[pick[0.1]],
            "p50": res_series[pick[0.5]],
            "p90": res_series[pick[0.9]],
            "public": pub_series,
            "factor": np.array([factor(y) for y in range(1, horizon + 1)]),
            **({"household_index": np.array(grown)} if grown else {}),
        }
        # The breakdown keeps the selected level contributions for an estimated end-use split.
        # These arrays never feed back into the demand or its random streams.
        per_series[name]["reporting_levels"] = {
            "watts": power_levels,
            "shapes": level_shapes,
            "main": e_level[pick[0.5]],
            "first": first_e[first_pick[0.5]],
            "everyone": f_lv[f_pick[0.5]],
            "everyone_first": f_lv_first[f_first_pick[0.5]],
        }
        if crit_series is not None:
            per_series[name]["critical"] = crit_series
        if added:
            per_series[name]["first"] = {
                f"p{int(q * 100)}": first_series[first_pick[q]] for q in (0.1, 0.5, 0.9)
            }
        if f_main is not None and f_first is not None:
            # The forced decision's hourly years, which the profile reads from year `every_from`;
            # the yearly factor above already holds no ramp from then
            per_series[name]["everyone_from"] = every_from
            per_series[name]["everyone"] = {
                f"p{int(q * 100)}": f_main[3][f_pick[q]] for q in (0.1, 0.5, 0.9)
            }
            if added:
                per_series[name]["everyone_first"] = {
                    f"p{int(q * 100)}": f_first[3][f_first_pick[q]] for q in (0.1, 0.5, 0.9)
                }
        cook_bundle: dict[str, Any] = {}
        if cook_live:
            # the cooking year of the draw each percentile row takes, before the ramp
            per_series[name]["cooking"] = {
                f"p{int(q * 100)}": part[pick[q]] * cook_kwh * cook_year for q in (0.1, 0.5, 0.9)
            }
            per_series[name]["cooking_first"] = {
                f"p{int(q * 100)}": part_first[first_pick[q]] * cook_kwh * cook_year
                for q in (0.1, 0.5, 0.9)
            }
            per_series[name]["ramp"] = np.array([float(ramp_at(y)) for y in range(1, horizon + 1)])
            if f_main is not None:
                per_series[name]["everyone_cooking"] = {
                    f"p{int(q * 100)}": f_part[f_pick[q]] * cook_kwh * cook_year
                    for q in (0.1, 0.5, 0.9)
                }
                per_series[name]["everyone_cooking_first"] = {
                    f"p{int(q * 100)}": f_part_first[f_first_pick[q]] * cook_kwh * cook_year
                    for q in (0.1, 0.5, 0.9)
                }
            busiest = float(cooking.SHARES.max())
            c_part = f_part if f_main is not None else part
            cook_bundle = {
                "participants": banded(
                    c_part,
                    "households",
                    note="the connected households at the offer times the eligible share and "
                    "the take-up, before the adoption ramp",
                ),
                "kwh_day": banded(c_part * cook_kwh, "kWh/day", note="at the meters"),
                "evening_kwh_day": banded(
                    c_part * cook_kwh * float(cooking.SHARES[17:21].sum()),
                    "kWh/day",
                    note="17:00 to 21:00, the template's half of the day",
                ),
                "busiest_hour_kw": banded(
                    c_part * cook_kwh * busiest,
                    "kW",
                    note="the template's busiest hour, an hourly mean, not a peak",
                ),
                "bill_usd_month": cooking.value(
                    cook_kwh * 365.0 / 12.0 * offer.tariff_usd_per_kwh,
                    "USD/month",
                    Tag.DEFAULT,
                    "one participant's cooking energy at the offer's tariff, the energy charge "
                    "only: no appliance, finance or fuel saving",
                ),
            }
        bundles[name] = BundleResult(
            bundle=name,
            parameters={k: v.as_value() for k, v in bundle_in.items()},
            connected_households=banded(
                s_conn,
                "households",
                note=override_note,
                tag=Tag.USER if override_on else Tag.DEFAULT,
            ),
            connection_share=banded(
                s_share, "share", note=override_note, tag=Tag.USER if override_on else Tag.DEFAULT
            ),
            households_residential=banded(
                n_households,
                "households",
                note="households of the twin, one more or one fewer per building and draw",
            ),
            public_facilities=len(pub_idx) + len(pinned),
            public_kwh_day=Value(
                value=round(pub_day, 3),
                unit="kWh/day",
                tag=Tag.DEFAULT,
                note=public_note
                or "placeholder facility energies; shapes from RAMP"
                + (
                    f"; {len(listed)} from official lists, scaled by their classrooms or "
                    "class (placeholders)"
                    if listed
                    else ""
                )
                + (f"; {len(pinned)} pinned by the user (tag U)" if pinned else "")
                + (
                    f"; {len(pinned_over)} listed where the user pinned the same kind, "
                    "counted once, as the pin"
                    if pinned_over
                    else ""
                ),
            ),
            pinned_facilities=pinned,
            listed_facilities=listed,
            compounds=compounds,
            facility_loads=facility_loads,
            kwh_per_connection_month=banded(per_conn, "kWh/month"),
            plateau_check=plateau,
            arpu_usd_month=banded(
                arpu,
                "USD/month",
                note="energy revenue per connected household at the offer, connection-fee "
                "instalments excluded",
            ),
            household_kwh_month=household_kwh,
            arpu_at_calibration_tariff=banded(
                arpu_cal,
                "USD/month",
                note=f"the same households at USD {cal_tariff:.4g}/kWh, AMDA's {inp.region} "
                f"residential tariff, against AMDA 2024's USD {cal_arpu:.4g} household ARPU and "
                f"{cal_kwh:g} kWh a month there (tables 8 and 7, p. 51), the calibration target; "
                "money at 2025 prices, AMDA's 2023 figures times 1.056583 by default",
            ),
            everyone_connects=(
                {
                    "from_year": every_from,
                    "would_connect": banded(
                        model_n_conn,
                        "households",
                        note="who would choose to connect at the offer, the model's take-up: "
                        "computed and reported, not enforced",
                    ),
                    "would_connect_share": banded(model_share, "share"),
                    "notice": "This sizes the system for the whole community. It is unlikely "
                    f"that every household can pay from year {every_from}.",
                }
                if f_main is not None
                else {}
            ),
            connection_override=(
                {
                    "share": Value(
                        value=override_share,
                        unit="share",
                        tag=Tag.USER,
                        note=params_in[m.CONNECTION_SHARE_KEY].basis,
                    ),
                    "would_connect": banded(model_n_conn, "households"),
                    "would_connect_share": banded(model_share, "share"),
                    "notice": "The connection share is a user sizing assumption, not a "
                    "forecast of who can pay. It applies from year 1 without an adoption "
                    "ramp, rounded to the nearest household in each draw. " + str(override_note),
                }
                if override_on
                else {}
            ),
            by_year=by_year,
            daily_profile_kw=daily,
            daily_by_class_kw=daily_by_class,
            section_kwh_day=dict(sorted(sec_kwh.items(), key=lambda kv: int(kv[0]))),
            affordability_tariff=aff_tariff,
            affordability_fee=aff_fee,
            mtf_tiers=mtf,
            level_shares=level_shares,
            buildings=rows,
            sensitivities=sens,
            ecooking=cook_bundle,
        )
        if n_households.max() > 0 and n_conn.max() == 0:
            warnings.append(
                f"{name}: no household connects under the chosen share"
                if override_on
                else f"{name}: no household connects at this offer"
            )

    n_served = int(served.sum())
    served_by = b.columns.get("served_by") if n else None
    served_tag = (
        tag_of_tiers(served_by[served]) if served_by is not None and n_served else Tag.PROXY
    )
    params = {
        k: v.as_value()
        for k, v in params_in.items()
        if (critical_on or k not in crit.PARAM_KEYS)
        and (cook_on or k not in cooking.PARAM_KEYS)
        and (allow_on or k not in cooking.ALLOWANCE_KEYS)
        and (every_from or k != m.EVERYONE_KEY)
        and (override_on or k != m.CONNECTION_SHARE_KEY)
        and (all_facilities or k != fac.KEY)
        # Reported only with growth on, so a run without it keeps its bytes
        and (grown or k not in m.GROWTH_KEYS)
        # Reported only when on
        and (bool(v.value) or k != m.LEVEL_PEAK_KEY)
        and (bool(v.value) or k != m.GROWTH_CALIBRATED_KEY)
    }
    params["blocks"] = Value(
        value=str([(r.power_w, r.kwh_week) for r in offer.blocks]),
        tag=Tag.DEFAULT,
        note=m.BLOCKS_BASIS,
    )
    params["household_levels"] = Value(
        value=str(inp.household_source.shares(inp.region)),
        tag=Tag.DEFAULT,
        # the source's own basis; the default source's is the default's
        note=getattr(inp.household_source, "basis", m.DefaultHouseholdSource.basis),
    )
    params["facility_profiles"] = Value(
        value=str({k: v.value for k, v in prof.FACILITY_KWH_DAY.items()}),
        unit="kWh/day",
        tag=Tag.DEFAULT,
        note="placeholders by subtype, x1.5 medium and x2 large footprints; public source to find",
    )
    params["listed_facility_scaling"] = Value(
        value=str(
            {
                "school_reference_classrooms": prof.SCHOOL_REFERENCE_CLASSROOMS.value,
                **{k: v.value for k, v in prof.HEALTH_CLASS_FACTOR.items()},
            }
        ),
        tag=Tag.DEFAULT,
        note="a facility an official list places: a school's placeholder x its classrooms "
        "over four, a health unit's x a factor by its class; placeholders on the placeholders",
    )
    if sourced_health:
        params["health_energy_02_anchors"] = Value(
            value=str({cls: row[0] for cls, row in prof.HEALTH_KWH_DAY_02.items()}),
            unit="kWh/day",
            tag=Tag.DEFAULT,
            sources=(prof.HEALTH_WHO_02, prof.HEALTH_IRENA_02),
            note="sourced daily energies replace the six centre class factors; all other classes "
            "retain the legacy placeholders. "
            + "; ".join(
                f"{cls}: {kwh:g} kWh/day, {confidence} confidence ({source})"
                for cls, (kwh, confidence, source) in prof.HEALTH_KWH_DAY_02.items()
            ),
        )
    params["load_shape"] = Value(
        value="RAMP archetypes" if arch is not None else "placeholder daily shapes",
        tag=Tag.DEFAULT,
        sources=(arch.source,) if arch is not None else (),
        note=prof.RAMP_BASIS if arch is not None else prof.SHAPE_BASIS,
    )
    load_shapes: dict[str, Any] = {
        "source": arch.source if arch is not None else None,
        "latitude_zone": arch.zone if arch is not None else None,
        "cooling_regime": arch.cooling if arch is not None else None,
        "solar_to_standard_hours": arch.shift_hours if arch is not None else None,
        "levels": {
            f"{float(w):g} W": (
                f"HH_{arch.cooling}_{arch.zone}_{prof.tier_for_power(float(w))}"
                if arch is not None
                else "placeholder:residential"
            )
            for w in power_levels
        },
        "facilities": {
            **{
                pub_shape_name.get(i, f"{subtype[i]}/{size_class[i]}"): key
                for i, key in sorted(pub_shape_key.items())
            },
            **{f"{f.kind}/{f.size_class} (pinned)": f.shape for f in pinned},
        },
        "licence": "CC-BY-4.0" if arch is not None else None,
    }
    if all_facilities:
        load_shapes["public_sources"] = {
            "RAMP": {"url": fac.RAMP_URL, "licence": "CC-BY-4.0"},
            "REopt": {"url": fac.REOPT_URL, "licence": "Apache-2.0"},
        }
    offer_tag = Tag.DEFAULT if inp.offer_is_default else offer.tag

    def ftag(name: str) -> Tag:
        return offer.field_tag(name) if not inp.offer_is_default else Tag.DEFAULT

    def otag(name: str) -> Tag:
        """An offer field's tag: the parameter's when the offer left it to the default."""
        return params_in[name].tag if name in from_params else ftag(name)

    hh_wiring, op_wiring, sub_wiring = offer.wiring_split()
    # the other buildings of the site's homesteads, averaged over its households
    weights = hh_est[res_idx].astype(float)
    mean_extra = float(np.average(extra_b[res_idx], weights=weights)) if weights.sum() > 0 else 0.0
    sh_h, sh_o, sh_s = offer.wiring_shares()
    hh_wiring += mean_extra * sh_h
    op_wiring += mean_extra * sh_o
    sub_wiring += mean_extra * sh_s
    price_tag = Tag.DEFAULT if inp.offer_is_default else offer_tag
    offer_out = {
        "mode": offer.mode,
        "structure": offer.structure.value,
        "tariff_usd_per_kwh": Value(
            value=offer.tariff_usd_per_kwh,
            unit="USD/kWh",
            tag=offer_tag,
            note=inp.offer_note if inp.offer_is_default else None,
        ),
        "connection_fee_usd": Value(
            value=offer.connection_fee_usd, unit="USD", tag=ftag("connection_fee_usd")
        ),
        "wiring_usd": Value(
            value=offer.wiring_usd,
            unit="USD",
            tag=otag("wiring_usd"),
            note=params_in["wiring_usd"].basis if "wiring_usd" in from_params else None,
        ),
        "wiring_payer": Value(
            value=offer.wiring_payer.value,
            tag=otag("wiring_payer"),
            note=params_in["wiring_payer"].basis,
        ),
        "wiring_subsidy_share": Value(
            value=offer.wiring_subsidy_share,
            unit="share",
            tag=otag("wiring_subsidy_share"),
            note="applies when the payer is 'subsidised'",
        ),
        "wiring_household_usd": Value(
            value=round(hh_wiring, 6), unit="USD per connection", tag=otag("wiring_usd")
        ),
        "wiring_operator_usd": Value(
            value=round(op_wiring, 6),
            unit="USD per connection",
            tag=otag("wiring_usd"),
            note="carried to block 8 as a connection cost line",
        ),
        "wiring_subsidy_usd": Value(
            value=round(sub_wiring, 6),
            unit="USD per connection",
            tag=otag("wiring_usd"),
            note="paid by the subsidy, carried to block 8 and block 9's funding",
        ),
        "effective_price_usd": Value(
            value=round(offer.effective_price(), 6),
            unit="USD",
            tag=price_tag if "wiring_usd" not in from_params else otag("wiring_usd"),
            note="connection fee plus the wiring the household pays, what it weighs against "
            "its connection WTP",
        ),
        "instalment_months": Value(
            value=offer.instalment_months, unit="months", tag=ftag("instalment_months")
        ),
        "instalment_wtp_multiplier": Value(
            value=round(m.instalment_multiplier(offer.instalment_months, p), 6),
            tag=params_in["instalment_wtp_multiplier"].tag,
            note=params_in["instalment_wtp_multiplier"].basis,
        ),
        # the household's side of the instalments: the fee and its wiring, the upfront share at
        # connection and the rest in equal months; all at connection without instalments
        "upfront_share": Value(
            value=round(offer.paid_upfront_share(p), 6),
            unit="share",
            tag=(
                ftag("instalment_months")
                if offer.instalment_months == 0
                else (
                    ftag("upfront_share")
                    if offer.upfront_share is not None
                    else params_in["upfront_share_with_instalments"].tag
                )
            ),
            note="all of the fee and wiring at connection without instalments"
            if offer.instalment_months == 0
            else params_in["upfront_share_with_instalments"].basis,
        ),
        "upfront_usd": Value(
            value=round(offer.upfront(p, price=offer.connection_fee_usd + hh_wiring), 2),
            unit="USD per connection",
            tag=price_tag,
            note="the fee and the wiring the household pays, its share at connection",
        ),
        "monthly_payment_usd": Value(
            value=round(offer.instalment(p, price=offer.connection_fee_usd + hh_wiring), 2),
            unit="USD a month",
            tag=price_tag,
            note=f"the rest of the fee and the wiring over {offer.instalment_months} months, "
            "before the payments never made (block9.instalment_default)"
            if offer.instalment_months
            else "no instalments",
        ),
        "level_prices_usd_month": [round(float(v), 4) for v in offer.level_prices()],
        "local": _local(offer, inp, offer_tag),
        "sensitivities": [dict(x) for x in inp.offer_sensitivities] if inp.offer_is_default else [],
    }
    critical = (
        {
            **crit.record(crit_rows, crit_series, pub_series, sourced_health=sourced_health),
            "not_designated_facilities": not_designated,
        }
        if crit_series is not None
        else {}
    )
    return DemandResult(
        site_id=inp.site_id,
        aoi_hash=inp.aoi_hash,
        offer=offer_out,
        bundles=bundles,
        parameters=params,
        critical=critical,
        ecooking=cook_rec,
        household_source={
            "id": inp.household_source.id,
            "version": inp.household_source.version,
            "tag": inp.household_source.tag.value,
        },
        connection_curve=_kenya_fit(p),
        load_shapes=load_shapes,
        household_growth=(
            {"by_year": [round(x, 6) for x in grown], **dict(inp.household_index_record or {})}
            if grown
            else None
        ),
        already_served=Value(
            value=n_served,
            unit="buildings",
            tag=served_tag,
            note="the buildings block 2 leaves out as already served: none while the whole "
            "community is treated as unelectrified; with that "
            "switch off, the buildings lit in HREA with an OSM-mapped line within the drop "
            "distance, with their homesteads. A grid-connected class",
        ),
        served_incremental=Value.not_yet(
            "incremental demand of served buildings needs the Enterprise Survey outage figures"
        ),
        gender_split=Value.not_yet(
            "needs the sex of the household head from the census (archetype library)"
        ),
        warnings=warnings,
        wealth=wealth_info,
        who_connects=who_connects,
        draws=per_draw,
        series=per_series,
        households=per_household,
        facility_loads=facility_loads,
        facility_shapes={r.profile: pub_shapes[r.profile] for r in facility_loads},
        code_version=(
            m.FACILITIES_HOUSEHOLD_EDIT_OUTPUT_VERSION
            if all_facilities and household_demand
            else (
                m.FACILITIES_OVERRIDE_OUTPUT_VERSION
                if override_on or every_from > 1
                else m.FACILITIES_LIFELINE_OUTPUT_VERSION
                if m.lifeline_below_first_level(inp.offer)
                else m.FACILITIES_EVERYONE_OUTPUT_VERSION
                if every_from
                else m.FACILITIES_OUTPUT_VERSION
            )
            if all_facilities
            else m.HOUSEHOLD_EDIT_OUTPUT_VERSION
            if household_demand
            else m.OVERRIDE_OUTPUT_VERSION
            if override_on or every_from > 1
            else m.LIFELINE_OUTPUT_VERSION
            if m.lifeline_below_first_level(inp.offer)
            else m.EVERYONE_OUTPUT_VERSION
            if every_from
            else m.OUTPUT_CODE_VERSION
        ),
    )
