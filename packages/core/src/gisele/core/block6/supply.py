"""Block 6, supply sizing: the preview engine.

What generation and storage serve the load at least net present cost under a reliability cap. Wind,
biomass and hydro are sized beside it where block 5 hands a reading in.

The load is block 4's hourly year (residential, public and productive) in the design year, by
default the year of the largest demand, so the system is sized for the demand it will carry; the
preview repeats that year over the project, as v0.7.2 does, and gives block 8 each year's fuel
scaled by that year's energy. The resource is block 5's typical solar year, kW per kWp. Costs are
the catalogue's rows (central, or low and high for the sensitivities), with the soft-cost markup,
each item's lifetime, replacements and salvage over the project, and the run's discount rate, the
one block 9 uses.

Battery and generator lifetimes depend on the dispatch (cycles, running hours), and the dispatch on
the costs those lifetimes imply, so the sizes are found by a short fixed point on representative
days, then the full 8,760 hours are solved with the converged lifetimes: once, or with whole
generator units on for the days' choice and again for the runner-up. The one-at-a-time sensitivities
and the frontier run on the representative days, and the result says so (a solve over 2 s goes to
representative days inside loops, the final sizing keeps the 8,760).

The power floor. Block 3 multiplies the households' hourly peak by its
coincidence factor for the peak it reports, but block 6 sizes on the hourly year, which never
carries it. So in each year the floor is the peak of what the supply serves with the households'
part lifted by that factor at the households connected that year, and the LP's firm power, the
battery inverter-charger and the generators new and kept, carries at least the design year's floor
(`power_floor`, on by default). PV gives nothing at the evening peak the floor stands for, so it
counts for none of it.
"""

from __future__ import annotations

import functools
import math
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from gisele.core import fuel_stock as fs
from gisele.core.block6 import ageing, lp, priority
from gisele.core.block6 import biomass_store as st
from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import ecooking as cooking_draw
from gisele.core.block6 import hydro_supply as hs
from gisele.core.block6 import tie as tl
from gisele.core.block6 import units as wu
from gisele.core.block6 import wind_supply as ws
from gisele.core.block6.continuity import ServiceContinuity, service_continuity
from gisele.core.block6.critical import at_busbar
from gisele.core.block6.critical import exposure as critical_exposure
from gisele.core.costs import Case, CostRow
from gisele.core.params import Param, param, resolve, values
from gisele.core.types import Tag, Value

CODE_VERSION = "block6/50"
# a run with a hydro scheme to size
HYDRO_OUTPUT_VERSION = "block6/41"
# a run that reads the biomass fuel's collectable year
GROUP3_OUTPUT_VERSION = "block6/40"
# the tie, which a run with a hydro scheme or a wind case to size prints when it has no biomass
# fuel to read
TIE_OUTPUT_VERSION = "block6/39"
# the reader's words, which every other run prints
WORDS_OUTPUT_VERSION = "block6/37"
# the version a run with a biomass fuel, or a biomass reading and wind, prints
BIOMASS_OUTPUT_VERSION = GROUP3_OUTPUT_VERSION
# wind's reading is on by default, so a run with a wind input but no class that passes the
# entry rule sizes no wind, prices no tie and keeps its bytes
WIND_OUTPUT_VERSION = WORDS_OUTPUT_VERSION
OFF_OUTPUT_VERSION = WORDS_OUTPUT_VERSION
Configuration = Literal["off_grid", "brownfield", "grid_connected"]
V072 = "gisele-local v0.7.2 (mgpy_bridge.py, a934759)"

FUEL_NO_LOAD_L_PER_KW_H = 0.0357
FUEL_SLOPE_L_PER_KWH = 0.2933
FUEL_CURVE_BASIS = (
    "affine fuel is 0.0357 l per rated kW per running hour plus 0.2933 l/kWh on the existing "
    "dispatch; flat keeps the legacy 0.329 l/kWh. The LP sizes at the flat rate with either "
    "curve"
)

GENSET_POWER_FACTOR = 0.8
GENSET_MIN_LOAD = 0.30
GENSET_SOURCE = (
    "Provisional placeholder Perkins equipment packages, USD2025 at 17.8887 ZAR/USD, net of South "
    "African VAT; Mozambique delivery, duty, VAT and installation excluded"
)


@dataclass(frozen=True)
class GensetUnit:
    name: str
    kva: float
    kw: float
    usd_per_unit: float
    source: str
    tag: Tag = Tag.DEFAULT


GENSET_UNITS = (
    GensetUnit("Perkins XL10P package", 9.0, 7.2, 2469.67, GENSET_SOURCE),
    GensetUnit("Perkins PKAPS-16.5 package", 15.0, 12.0, 3087.09, GENSET_SOURCE),
    GensetUnit("Perkins PKAPS-33 package", 30.0, 24.0, 3704.50, GENSET_SOURCE),
)


@dataclass(frozen=True)
class GensetCombination:
    counts: tuple[int, ...]
    kw: float
    usd: float

    @property
    def units_kw(self) -> tuple[float, ...]:
        return tuple(
            sorted(
                (
                    u.kw
                    for u, count in zip(GENSET_UNITS, self.counts, strict=True)
                    for _ in range(count)
                ),
                reverse=True,
            )
        )


def genset_frontier(need_kw: float, usd_per_kw: float | None = None) -> list[GensetCombination]:
    """Cheapest combination per capacity, then remove dominated capacities.

    Integer 2.4 kW ticks avoid splitting equal capacities through floating point noise.
    Dynamic programming only needs capacities through the need plus the largest unit.
    """
    empty = GensetCombination((0, 0, 0), 0.0, 0.0)
    if need_kw <= 0:
        return [empty]
    ticks = (3, 5, 10)
    top = int(np.ceil(need_kw / 2.4)) + max(ticks)
    best: dict[int, GensetCombination] = {0: empty}
    for k in range(1, top + 1):
        choices = []
        for i, tick in enumerate(ticks):
            prev = best.get(k - tick)
            if prev is None:
                continue
            counts = tuple(c + int(j == i) for j, c in enumerate(prev.counts))
            kw = round(k * 2.4, 9)
            usd = (
                round(sum(c * u.usd_per_unit for c, u in zip(counts, GENSET_UNITS, strict=True)), 2)
                if usd_per_kw is None
                else kw * usd_per_kw
            )
            choices.append(GensetCombination(counts, kw, usd))
        if choices:
            best[k] = min(choices, key=lambda c: (c.usd, sum(c.counts), c.counts))
    frontier: list[GensetCombination] = []
    cheapest = float("inf")
    for k in sorted(best, reverse=True):
        c = best[k]
        if c.usd < cheapest:
            frontier.append(c)
            cheapest = c.usd
    frontier.reverse()
    cap = next(i for i, c in enumerate(frontier) if c.kw >= need_kw - 1e-9)
    return frontier[: cap + 1]


PARAMS: dict[str, Param] = {
    "genset_units": param(
        True,
        None,
        "size the generator as none or whole units of commercial sizes; on by default everywhere, "
        "provisional",
    ),
    "genset_cap_tolerance_kwh": param(
        0.01,
        "kWh a year",
        "D: the numerical tolerance on the 2.00% cap for a whole-unit option's replay. HiGHS's "
        "primal feasibility tolerance of 1e-7 on each of 8,760 hourly rows sums to under 0.001 "
        "kWh; ten times that. An option past the cap by more is ineligible",
    ),
    "genset_close_call_share": param(
        0.01,
        "share of the winner's replayed NPC",
        "D: a winner whose margin over the runner-up is below this share is labelled sensitive to "
        "the D equipment costs and fuel. October's close calls were 0.17% to 0.21%; a 1% band "
        "holds the price and fuel uncertainty",
    ),
    "genset_unit_price": param(
        "units",
        None,
        "Placeholder (D) prices, provisional installed cost estimates for commercial unit "
        "sizes, or the catalogue's USD 400/kW line",
        choices=(("units", "Unit equipment prices"), ("per_kw", "Catalogue per kW")),
    ),
    "genset_min_load": param(
        GENSET_MIN_LOAD,
        "share of a unit's rating",
        "Provisional minimum load, fixed-mask replay",
    ),
    "second_plant_step_year": param(
        10,
        "project year",
        "10 by default; 0: every kW and kWh bought "
        "in year 0. N from 1: the plant is the same, sized for its design year, and the part of "
        "its PV, battery and battery inverter that year N's load does not need is bought at the "
        "end of year N. The first step is the cheapest plant for year N inside the unserved "
        "cap, each size at most the plant's own, the generators as built. It acts with asset "
        "ageing on, whose yearly replay checks it; where any year to N leaves more than the cap "
        "unserved, the whole plant is bought in year 0 and the run says so. Reported only when "
        "on",
    ),
    "max_unserved_share": param(
        0.02, "share of energy", f"reliability cap on unserved energy, {V072} default, placeholder"
    ),
    "cost_of_lost_load_usd_kwh": param(
        1.0,
        "USD/kWh",
        "block 6: about USD 1 per kWh from published willingness-to-pay ceiling, placeholder",
    ),
    "genset_fuel_l_per_kwh": param(
        0.329,
        "l/kWh",
        f"30% efficiency at 10.14 kWh a litre ({V072}), about 3 kWh a litre, flat over the load "
        "(a linear programme has no part-load curve)",
    ),
    "genset_fuel_curve": param(
        "affine",
        None,
        FUEL_CURVE_BASIS,
        sources=("docs/methods/07-supply.md",),
        choices=(("flat", "Flat (legacy)"), ("affine", "Affine (part-load)")),
    ),
    "diesel_co2_kg_per_l": param(2.68, "kg CO2/l", f"diesel emission factor ({V072})"),
    "battery_eta_charge": param(
        0.95, None, "about 90% round trip for LFP with its inverter-charger, placeholder"
    ),
    "battery_eta_discharge": param(0.95, None, "as above"),
    "battery_c_rate": param(
        0.5,
        "kW per kWh",
        "the inverter-charger at most half the usable capacity per hour, placeholder",
    ),
    "battery_chemistry": param("lfp", None, "lfp (the catalogue's default chemistry) or leadacid"),
    "pv_dc_ac_ratio": param(1.2, None, "PV array kWp per kW of PV inverter, placeholder"),
    "genset_om_loading": param(
        0.7,
        "share",
        "the catalogue's generator O&M per running hour becomes a cost per kWh at 70% loading "
        "of a generator the size of the design year's peak (a linear programme cannot count "
        "running hours); the running hours are reported from the dispatch",
    ),
    "genset_max_life_years": param(
        15.0,
        "years",
        "a generator that rarely runs still ages; placeholder cap on its life in years",
    ),
    "design_year": param(
        "auto", None, "the year the system is sized for: 'auto' is the year of largest demand"
    ),
    "representative_days": param(
        24, "days", "days standing for the year in the lifetime fixed point and sensitivities"
    ),
    "lifetime_iterations": param(3, None, "at most three passes of the lifetime fixed point"),
    "fuel_sensitivity": param(
        0.3, "share", "diesel price low and high at -30% and +30%, placeholder band"
    ),
    "serve_safety_margin": param(
        False,
        None,
        "Off until the 10% has a public source: on, block 6 and MicroGridsPy serve block 3's "
        "safety margin (block3.safety_margin, 10% by default, no public source) on top "
        "of the meters' load, on its own energy line; off, the default, they serve the meters' "
        "load and block 7's losses. Blocks 7, 8 and 9 read the load without it either way",
    ),
    "power_floor": param(
        True,
        None,
        "on, the default, the battery inverter-charger and the generators, new and kept, carry "
        "at least the design year's power floor, the peak of what the supply serves over the "
        "night hours, those of the day with zero PV output on every day of the site's typical "
        "year; off, no floor. MicroGridsPy's sizing is checked against it",
    ),
    "power_floor_coincidence": param(
        False,
        None,
        "On, the power floor lifts the households' part of the load by block 3's coincidence "
        "factor (a placeholder table); off, the default until the factor has a "
        "source, the factor is 1 at every site and the floor is the hourly peak of what the supply "
        "serves. Block 3's factor is reported beside it either way",
    ),
    # The critical load served first, a fixed-plant perfect-forecast replay of the design year (off
    # by default); the three stay out of the stored output while it is off
    "critical_priority": param(
        False,
        "on/off",
        "on, with block 3's critical screen on, block 6 replays the design year on the sizes it "
        "chose, hour by hour in order, serving the critical subset first (critical unserved "
        "minimised, then cost) and reporting its unserved energy, hours and episodes. A "
        "full-horizon perfect-forecast benchmark: the replay sees the whole year, so it is not "
        "a causal controller. The sizes and costs do not move; off",
        sources=("the priority and reliability method (31 Oct 2026)",),
    ),
    "critical_reserve_kwh": param(
        0.0,
        "kWh",
        "placeholder (D): battery energy held for the critical load in the replay, released in "
        "its shortage and charged back from the plant; 0, no reserve. No event duration or "
        "autonomy is sourced",
    ),
    "critical_unserved_weight": param(
        1000.0,
        "x",
        "placeholder (D): in the replay's second stage a critical kWh unserved costs the "
        "noncritical one times this, which keeps strict priority hour by hour (any value above "
        "1 does); the first stage already minimises the year's critical unserved, on a fixed "
        "plant (no capacity is bought with it)",
    ),
    "ecooking_draw_check": param(
        False,
        "on/off",
        "on, with block 3's electric cooking on, block 6 reports the cookers' coincident draw "
        "(participants x the device's input power x a coincidence share) against its battery "
        "inverter-charger kW and its firm power, flagged on the Supply page when it exceeds the "
        "inverter-charger. A report: it sizes nothing until a sourced coincidence exists (a load "
        "ensemble or a feeder method, both to come)",
        sources=("the electric cooking report (1 Nov 2026)",),
    ),
    "ecooking_coincidence": param(
        1.0,
        "share",
        "placeholder (D): the share of the participants' cookers drawing their rating at once "
        "in the check; 1, all at once, a bound and not an estimate. No sourced coincidence for "
        "cookers on a mini-grid exists yet",
    ),
}
# The wind sizing's D parameters, read only with wind handed in and left out of the output's
# parameters otherwise (the default's bytes)
PARAMS.update(ws.WIND_PARAMS)
# The biomass sizing's D parameters, read only with biomass handed in and left out of the output's
# parameters otherwise (the default's bytes)
PARAMS.update(bs.BIOMASS_PARAMS)
PARAMS.update(hs.PARAMS)

# the margin's energy line when none is served: block 6's switch is off
MARGIN_OFF = (
    "none served: block 6 serves block 3's safety margin only with its switch on "
    "(serve_safety_margin in Study options), off until the 10% has a public source"
)

# the power floor's parts
COINCIDENCE_BASIS = (
    "block 3's coincidence factor (a placeholder table): 1.6 at 20 connected "
    "households or fewer, 1.0 from 200, log-linear between"
)
FLOOR_ON = (
    "imposed: the battery inverter-charger and the generators, new and kept, carry at least "
    "the floor (power_floor in Study options, on by default)"
)
FLOOR_OFF = (
    "not imposed: block 6's switch power_floor is off in Study options, so the sizing carries no "
    "floor; the floor and the firm power are reported beside it"
)
UPLIFT_OFF = (
    "the coincidence uplift is off (power_floor_coincidence in Study options, off until block "
    "3's factor has a source), so the factor is 1 and the floor is the peak of what the supply "
    "serves over the night hours"
)
NO_COINCIDENCE = (
    "no coincidence factor handed in: the factor is 1, so the floor is the peak of what the "
    "supply serves over the night hours"
)

SOFT_COSTS = ("installation_labour", "design_engineering", "project_development", "contingency")
STABILITY_NOTE = (
    "The site has a health facility. Energy-only sizing is a pre-feasibility approximation for "
    "a system with critical loads; stability-aware sizing is in Caminiti et al., SETA 2025."
)


class SupplyConfig(BaseModel):
    configuration: Configuration = "off_grid"
    existing_genset_kw: float = Field(default=0.0, ge=0)
    existing_genset_remaining_years: float = Field(default=5.0, ge=0)
    frontier: list[float] = Field(default_factory=list)  # renewable shares, on request


class Sensitivity(BaseModel):
    parameter: str
    case: str
    value: float
    unit: str
    npc_usd: float
    lcoe_usd_kwh: float
    pv_kwp: float
    battery_kwh: float
    genset_kw: float
    diesel_share: float
    # with the seasonal residue limit on, what the representative days' gasifier carries: its
    # cohorts' annual total, never the limit
    fuel_case: str | None = Field(default=None, exclude_if=lambda v: v is None)
    # The wind and the biomass gensets the row holds, only on a run that sizes them
    wind_kw: float | None = Field(default=None, exclude_if=lambda v: v is None)
    biomass_kw: float | None = Field(default=None, exclude_if=lambda v: v is None)


class FrontierPoint(BaseModel):
    renewable_share_min: float
    feasible: bool
    npc_usd: float | None
    lcoe_usd_kwh: float | None
    pv_kwp: float | None
    battery_kwh: float | None
    genset_kw: float | None
    # as Sensitivity's: the representative days' gasifier on its cohorts' annual total
    fuel_case: str | None = Field(default=None, exclude_if=lambda v: v is None)
    # As Sensitivity's
    wind_kw: float | None = Field(default=None, exclude_if=lambda v: v is None)
    biomass_kw: float | None = Field(default=None, exclude_if=lambda v: v is None)


class SupplyResult(BaseModel):
    site_id: str
    status: str  # computed, not_in_m2, no_load
    configuration: Configuration
    message: str | None = None
    design_year: int | None = None
    resolution: str | None = None
    discount_rate: Value | None = None
    sizes: dict[str, Value] = Field(default_factory=dict)
    energy_kwh: dict[str, Value] = Field(default_factory=dict)
    network_losses: dict[str, Value] = Field(default_factory=dict)
    shares: dict[str, Value] = Field(default_factory=dict)
    fuel: dict[str, Any] = Field(default_factory=dict)
    battery: dict[str, Value] = Field(default_factory=dict)
    genset: dict[str, Value] = Field(default_factory=dict)
    genset_units: dict[str, Any] = Field(default_factory=lambda: {"on": Value(value=False)})
    npc: dict[str, Value] = Field(default_factory=dict)
    lcoe_usd_kwh: Value | None = None
    emissions: dict[str, Value] = Field(default_factory=dict)
    unit_costs: dict[str, Value] = Field(default_factory=dict)
    sensitivities: list[Sensitivity] = Field(default_factory=list)
    frontier: list[FrontierPoint] = Field(default_factory=list)
    solve: dict[str, Any] = Field(default_factory=dict)
    monthly_mix_kwh: dict[str, list[float]] = Field(default_factory=dict)
    first_week: dict[str, list[float]] = Field(default_factory=dict)
    service_continuity: ServiceContinuity = Field(default_factory=ServiceContinuity)
    notes: list[str] = Field(default_factory=list)
    parameters: dict[str, Value] = Field(default_factory=dict)
    # the power floor: the design year's floor with its parts, the firm power that carries it,
    # whether it was imposed, and each year's floor
    power_floor: dict[str, Any] = Field(default_factory=dict)
    # The critical load exposed in shortage hours, only while block 3's critical screen is on (left
    # out of the output otherwise: the default's bytes)
    critical: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    # Electric cooking's coincident draw against the plant, a report, only while ecooking_draw_check
    # is on and block 3's cooking is on (left out otherwise: the default's bytes)
    ecooking_draw: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    # The wind sizing, the default and optimistic cases, only with block 5's wind reading handed in
    # (left out otherwise: the default's bytes)
    wind: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    # The biomass sizing, each fuel's genset on its year's budget, only with block 5's biomass
    # reading handed in (left out otherwise: the default's bytes)
    biomass: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    # Block 5's hydro schemes sized beside the run, only with them handed in (left out otherwise:
    # the default's bytes)
    hydro: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    second_step: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    code_version: str = OFF_OUTPUT_VERSION
    # the 8,760 dispatch of the design year, for dispatch_8760.parquet
    dispatch: dict[str, Any] = Field(default_factory=dict, exclude=True)
    # wall-clock timings, written beside the output (timings.json), never in it, so the
    # output stays byte-identical on both profiles
    timings: dict[str, float] = Field(default_factory=dict, exclude=True)


@dataclass(frozen=True)
class WindHeld:
    """The machines the candidate search chose for a placement: a class and its count, 0 for none
    built, with the price it was bought at and the search's record."""

    turbine_class: str | None
    rated_kw: float
    units: int
    price_usd_kw: float
    npc_per_kw: float
    record: Mapping[str, Any]

    @property
    def kw(self) -> float:
        return self.units * self.rated_kw


@dataclass(frozen=True)
class BiomassHeld:
    """The whole units the biomass search chose: each pool's kWe, 0 for none built, with the
    search's record (the candidates, the store and the labels)."""

    kw_by_pool: Mapping[str, float]
    record: Mapping[str, Any]


@dataclass
class SupplyInputs:
    site_id: str
    load_by_year: dict[int, np.ndarray]  # kW, 8,760 per year (block 4's file)
    pv_per_kwp: np.ndarray  # kW per kWp, 8,760 (block 5's typical year)
    catalogue: Mapping[str, CostRow]
    diesel_usd_l: Value
    discount_rate: Value  # the run's lens rate (finance.discount_rate)
    project_years: int = 20
    config: SupplyConfig = field(default_factory=SupplyConfig)
    wind_flag: bool | None = None
    has_health_facility: bool = False
    assumptions: Mapping[str, Any] | None = None
    resource_note: str | None = None
    # "full": the final sizes on 8,760 hours; "representative": everything on the representative
    # days
    resolution: Literal["full", "representative"] = "full"
    # the affordability loop's passes: the sizes and the energy only, no sensitivities
    # and no frontier
    lite: bool = False
    # block 7's network losses, kW for each hour of each year, served on top of the load at the
    # meters; None: the meters' load alone
    losses_by_year: dict[int, np.ndarray] | None = None
    # what the losses rest on: no_load_kw, reference_peak_kw and a basis, for the output
    losses_info: Mapping[str, Any] | None = None
    # block 3's safety margin, a share of the meters' load served on top of it; None: none, as when
    # block 6's switch `serve_safety_margin` is off, the default (`runner.safety_margin`)
    safety_margin: Value | None = None
    # block 3's coincidence factor and the households' part of the load, for the power floor
    # (`runner.floor_inputs`); None: a factor of 1, the floor the hourly peak
    power_floor: FloorInputs | None = None
    asset_ageing: Mapping[str, Any] | None = None
    # Block 3's critical subset at the meters, kW for each hour of each year
    # (`runner.critical_inputs`); None while block 3's critical screen is off
    critical_by_year: dict[int, np.ndarray] | None = None
    # What block 6 reads of block 3's electric cooking (`runner.ecooking_inputs`): its status,
    # participants and device kW with their tags; None while block 3's cooking is off
    ecooking: Mapping[str, Any] | None = None
    # Block 5's wind reading as the supply reads it (`runner.wind_inputs`); None while
    # block5.wind_option is off
    wind: ws.WindInputs | None = None
    # The whole machines the candidate search chose (`wind_plan`), held in the run it sizes; None
    # before the search, so a run with wind handed in searches first
    wind_held: WindHeld | None = None
    # The whole biomass units the candidate search chose, held in the run that follows it; None
    # before the search, or with biomass off
    biomass_held: BiomassHeld | None = None
    # The low-price sensitivity's run, every class at the catalogue's legacy equipment centre
    # (`ws.LOW_PRICE_BASIS`); False in every other run
    wind_low_price: bool = False
    # Every count solved, no ground applied: the reference the check compares the pruned search
    # against (tests and evidence only); False otherwise
    wind_exhaustive: bool = False
    # E2: block 6's background check, `wind_check`: the every-count search alone, its record
    # returned with no sizing; False in every sizing
    wind_check_only: bool = False
    # block6/32: block 6's background check, `wind_check`: the run sized as the pages size it (no
    # sensitivities or frontier, which the side runs never read), then wind's optimistic case and
    # low-price sensitivity on it, and only their records returned; False in every sizing, which
    # records them as after the pages
    wind_sides_only: bool = False
    # E3: block 6's background check, `biomass_check`: the every-combination biomass search
    # with whole generator units alone, its record returned with no sizing; False otherwise
    biomass_check_only: bool = False
    # Block 5's biomass reading as the supply reads it (`runner.biomass_inputs`); None while
    # block5.biomass_option is off
    biomass: bs.BiomassInputs | None = None
    # One hydro scheme's column, held at `hydro_kw`, in the branch the hydro candidates' comparison
    # sizes; None in every other run, so its bytes are as before
    hydro_column: lp.WindColumn | None = None
    hydro_kw: float = 0.0
    # Block 5's schemes as the supply reads them (`runner.hydro_inputs`), sized beside the run; None
    # while block5.hydro_option is off
    hydro: hs.HydroInputs | None = None


def margin_share(margin: Value | None) -> float:
    """The safety margin as a share of the meters' load, 0 without one."""
    if margin is None or margin.value is None:
        return 0.0
    return max(float(margin.value), 0.0)


# ------------------------------------------------------------------ the power floor


@dataclass(frozen=True)
class FloorInputs:
    """What block 6's power floor reads of block 3, as the API hands it in: the households' part of
    the load at the meters, kW each hour of each year (block 3's P50 residential year, after the
    connection cost cap), the households connected each year (block 3's P50, after the cap) and
    block 3's coincidence factor at them."""

    residential_by_year: Mapping[int, np.ndarray]
    households_by_year: Mapping[int, float]
    coincidence_by_year: Mapping[int, float]
    source: str = "block 3"
    # block 3's own factor each year when the uplift is off and the floor applies 1 instead
    # (`with_uplift`), kept for the report; None when the factor applied is block 3's
    block3_coincidence_by_year: Mapping[int, float] | None = None


def with_uplift(given: FloorInputs | None, on: bool) -> FloorInputs | None:
    """The floor's inputs with block 3's coincidence uplift as the switch `power_floor_coincidence`
    says: on, as handed in; off, a factor of 1 every year, block 3's own factor kept beside it for
    the report."""
    if given is None or on or given.block3_coincidence_by_year is not None:
        return given
    return replace(
        given,
        coincidence_by_year=dict.fromkeys(given.coincidence_by_year, 1.0),
        block3_coincidence_by_year=dict(given.coincidence_by_year),
    )


@dataclass(frozen=True)
class Floor:
    """One year's power floor and its parts."""

    year: int
    floor_kw: float
    peak_kw: float  # the hourly peak of what the supply serves, over every hour
    hour: int  # the hour of the year the floor falls in
    coincidence: float
    households: float | None
    residential_kw: float  # the households' load at the meters in that hour, before the lift
    night: tuple[int, ...] = ()  # the hours of the day the floor is taken over; () every hour


# a PV hour at or below this, kW per kWp, is dark
DARK_KW_PER_KWP = 1e-9


def night_hours(pv_per_kwp: np.ndarray | Sequence[float] | None) -> tuple[int, ...]:
    """The power floor's window: the hours of the day with zero PV output on every day of the site's
    typical year, so the floor stands for the load PV cannot meet. Not a clock window, and not each
    dark hour: a typical year can hold whole days with no PV, which would put a mill's midday peak
    in the floor. Empty when no hour of the day is dark all year, or no year of whole days is given:
    the floor then takes every hour."""
    if pv_per_kwp is None:
        return ()
    pv = np.asarray(pv_per_kwp, dtype=np.float64)
    if len(pv) == 0 or len(pv) % 24:
        return ()
    dark = (pv.reshape(-1, 24) <= DARK_KW_PER_KWP).all(axis=0)
    return tuple(int(h) for h in np.flatnonzero(dark))


def window_text(night: Sequence[int]) -> str:
    """The night hours as read: "18:00 to 05:00" when they run in one block (past midnight
    or not), each hour named otherwise."""
    hs = sorted({int(h) for h in night})
    if not hs:
        return "every hour (no hour of the day is dark all year)"
    if len(hs) == 24:
        return "every hour (the typical year has no PV)"
    start = next(h for h in hs if (h - 1) % 24 not in hs)
    end = next(h for h in hs if (h + 1) % 24 not in hs)
    if (end - start) % 24 + 1 == len(hs):
        return f"{start:02d}:00 to {(end + 1) % 24:02d}:00"
    return ", ".join(f"{h:02d}:00" for h in hs)


def power_floors(
    serve: Mapping[int, np.ndarray],
    margin: float,
    given: FloorInputs | None,
    night: Sequence[int] = (),
) -> dict[int, Floor]:
    """Each year's power floor: the largest night hour (`night_hours`) of what the supply serves
    with the households' part lifted by block 3's coincidence factor c at the households connected
    that year, max over night t of serve_t + (c - 1) (1 + margin) residential_t. The households'
    load is part of the meters' load, so the safety margin, when served, lifts with it; block 7's
    losses stay as computed on the hourly load. Without a factor handed in, c is 1; without night
    hours, every hour counts."""
    out: dict[int, Floor] = {}
    for y, s in serve.items():
        load = np.asarray(s, dtype=np.float64)
        at_night = np.isin(np.arange(len(load)) % 24, list(night)) if night else None
        if at_night is not None and not at_night.any():
            at_night = None
        c = float(given.coincidence_by_year.get(y, 1.0)) if given is not None else 1.0
        res = given.residential_by_year.get(y) if given is not None else None
        part = (
            np.asarray(res, dtype=np.float64)
            if res is not None and len(res) == len(load)
            else np.zeros_like(load)
        )
        lifted = load + (c - 1.0) * (1.0 + margin) * part
        hour = (
            int(np.argmax(np.where(at_night, lifted, -np.inf)))
            if at_night is not None
            else int(np.argmax(lifted))
            if len(lifted)
            else 0
        )
        hh = given.households_by_year.get(y) if given is not None else None
        out[y] = Floor(
            year=y,
            floor_kw=float(lifted[hour]) if len(lifted) else 0.0,
            peak_kw=float(load.max()) if len(load) else 0.0,
            hour=hour,
            coincidence=c,
            households=None if hh is None else float(hh),
            residential_kw=float(part[hour]) if len(part) else 0.0,
            night=tuple(sorted(int(h) for h in night)) if at_night is not None else (),
        )
    return out


def floor_view(
    floor: Floor,
    floors: Mapping[int, Floor],
    firm_kw: float,
    imposed: Value,
    given: FloorInputs | None,
    binds: bool,
    conditional_kw: float | None = None,
    conditional_note: str = "",
) -> dict[str, Any]:
    """The power floor as block 6 reports it: the design year's floor and its parts, the firm power
    (the battery inverter-charger and the generators) against it, whether it was imposed and whether
    it binds (the least-cost sizing without it carries less), and each year's floor. With biomass
    gensets sized, their conditional credit is printed apart from the firm power, never inside
    it."""
    src = (given.source,) if given is not None else ()
    on = bool(imposed.value)
    out: dict[str, Any] = {
        "imposed": imposed.model_copy(update={"note": FLOOR_ON if on else FLOOR_OFF}),
        "binds": Value(
            value=bool(binds),
            tag=Tag.DEFAULT,
            note="the least-cost sizing without the floor carries less firm power than it"
            if binds
            else "the least-cost sizing without the floor already carries it",
        ),
        "floor_kw": Value(
            value=round(floor.floor_kw, 3),
            unit="kW",
            tag=Tag.DEFAULT,
            sources=src,
            note=f"year {floor.year}'s peak of what the supply serves over the night hours, "
            "the households' part lifted by block 3's coincidence factor when its switch is on",
        ),
        "night_hours": Value(
            value=window_text(floor.night),
            tag=Tag.DEFAULT,
            note="the hours of the day with zero PV output on every day of the site's typical "
            "year, which the floor is taken over",
        ),
        "hourly_peak_kw": _v(
            floor.peak_kw,
            "kW",
            "the hourly peak of what the supply serves over every hour, day or night: the "
            "meters' load, block 3's safety margin when served, and block 7's losses",
        ),
        "coincidence_factor": Value(
            value=round(floor.coincidence, 6),
            tag=Tag.DEFAULT,
            sources=src,
            note=NO_COINCIDENCE
            if given is None
            else UPLIFT_OFF
            if given.block3_coincidence_by_year is not None
            else COINCIDENCE_BASIS,
        ),
        "coincidence_uplift": Value(
            value=given is not None and given.block3_coincidence_by_year is None,
            tag=Tag.DEFAULT,
            note="power_floor_coincidence in Study options, off by default until block 3's factor "
            "has a source",
        ),
        "block3_coincidence_factor": Value(
            value=None
            if given is None
            else round(
                float(
                    (given.block3_coincidence_by_year or given.coincidence_by_year).get(
                        floor.year, 1.0
                    )
                ),
                6,
            ),
            tag=Tag.DEFAULT,
            sources=src,
            note=COINCIDENCE_BASIS + "; applied only with the coincidence uplift on",
        ),
        "households": Value(
            value=None if floor.households is None else round(floor.households, 1),
            unit="households",
            tag=Tag.DEFAULT,
            sources=src,
            note="block 3's P50 connected households in the year, after the connection cost cap",
        ),
        "residential_kw_at_floor": _v(
            floor.residential_kw, "kW", "the households' load at the meters in the floor's hour"
        ),
        "floor_hour": Value(
            value=floor.hour,
            unit="hour of the year",
            tag=Tag.DEFAULT,
            note=f"day {floor.hour // 24 + 1}, {floor.hour % 24:02d}:00",
        ),
        "firm_kw": _v(
            firm_kw,
            "kW",
            "the battery inverter-charger and the generators, new and kept; PV gives nothing at "
            "the evening peak",
        ),
        "shortfall_kw": _v(
            max(floor.floor_kw - firm_kw, 0.0), "kW", "the floor less the firm power"
        ),
        "by_year": {str(y): round(f.floor_kw, 3) for y, f in sorted(floors.items())},
    }
    if conditional_kw is not None:
        out["conditional_credit_kw"] = _v(
            conditional_kw,
            "kW",
            conditional_note or CONDITIONAL_CREDIT,
        )
        out["shortfall_kw"] = _v(
            max(floor.floor_kw - firm_kw - conditional_kw, 0.0),
            "kW",
            "the floor less the firm power and the biomass gensets' conditional credit",
        )
    return out


# below this a biomass genset is not built, so its fuel is neither burnt nor bought
BUILT_KW = 1e-6
CONDITIONAL_CREDIT = (
    "the biomass gensets' conditional-availability credit, a D case and not firm power: each "
    "pool's available nameplate, capped once by what its fuel's year keeps up over the "
    "biomass_firm_hours"
)


# ------------------------------------------------------------------ money


def annuity(r: float, n: int) -> float:
    """Present value of one a year for n years."""
    return float(n) if r == 0 else (1 - (1 + r) ** -n) / r


def replacement_factor(life: float, years: int, r: float, first: float = 0.0) -> float:
    """Present value per unit of capex of buying at `first` and every `life` years
    while the project runs, less the salvage of the last unit at the end (linear)."""
    if first >= years:
        return 0.0
    life = max(float(life), 1e-9)
    total = 0.0
    t = first
    last = first
    while t < years - 1e-9:
        total += (1 + r) ** -t
        last = t
        t += life
    remaining = last + life - years
    return total - (remaining / life) * (1 + r) ** -years


def replacement_parts(
    life: float, years: int, r: float, first: float = 0.0
) -> tuple[float, float, float]:
    """`replacement_factor` in its three parts, per unit of capex: the first purchase, the
    replacements and the salvage of the last unit (negative, a credit)."""
    if first >= years:
        return 0.0, 0.0, 0.0
    life = max(float(life), 1e-9)
    buys: list[float] = []
    t = first
    last = first
    while t < years - 1e-9:
        buys.append((1 + r) ** -t)
        last = t
        t += life
    remaining = last + life - years
    return buys[0], sum(buys[1:]), -(remaining / life) * (1 + r) ** -years


@dataclass(frozen=True)
class Lifetimes:
    battery_years: float
    genset_years: float


@dataclass
class Prices:
    """Unit capex (USD) and O&M from the catalogue, before lifetimes."""

    pv_array_kwp: float  # modules, mounting, DC balance of system, per kWp
    pv_inverter_kw: float
    battery_kwh: float  # usable, with BMS and enclosure
    battery_inverter_kw: float
    genset_kw: float
    markup: float
    om_pv: float  # share of the PV hardware's price a year (array and inverter)
    om_battery: float  # share of the battery hardware's price a year (cells and inverter)
    om_genset_hour: float  # USD per running hour
    life_pv: float
    life_inverter: float
    battery_calendar: float
    battery_cycles: float
    genset_hours: float
    sources: dict[str, Value] = field(default_factory=dict)


def prices(
    cat: Mapping[str, CostRow],
    p: Mapping[str, Any],
    pv_case: Case = "central",
    battery_case: Case = "central",
) -> Prices:
    chem = "battery_leadacid" if p["battery_chemistry"] == "leadacid" else "battery_lfp"
    life_bat = cat["life_" + chem]

    def v(rid: str, case: Case = "central") -> float:
        return cat[rid].value(case)

    markup = 1.0 + sum(v(k) for k in SOFT_COSTS) / 100.0
    pv_array = 1000.0 * (
        v("pv_module", pv_case) + v("pv_mounting", pv_case) + v("pv_dc_bos", pv_case)
    )
    bat = v(chem, battery_case) * (1 + v("battery_bms_enclosure", battery_case) / 100.0)
    sources = {
        "pv_array_usd_kwp": Value(
            value=round(pv_array, 6),
            unit="USD/kWp",
            tag=_worst(cat, ("pv_module", "pv_mounting", "pv_dc_bos")),
            sources=("cost-catalogue",),
            note=f"modules, mounting and DC balance of system ({pv_case})",
        ),
        "pv_inverter_usd_kw": cat["inverter_pv"].as_value(pv_case),
        "battery_usd_kwh_usable": Value(
            value=round(bat, 6),
            unit="USD/kWh usable",
            tag=_worst(cat, (chem, "battery_bms_enclosure")),
            sources=("cost-catalogue",),
            note=f"{cat[chem].item} with BMS and enclosure ({battery_case})",
        ),
        "battery_inverter_usd_kw": cat["battery_inverter"].as_value(battery_case),
        "genset_usd_kw": cat["genset"].as_value(),
        "soft_cost_markup": Value(
            value=round(markup, 6),
            tag=_worst(cat, SOFT_COSTS),
            sources=("cost-catalogue",),
            note="1 + installation labour, design, project development and contingency",
        ),
        "om_pv_share": cat["om_pv"].as_value(
            scale=0.01, unit="share of the hardware's price a year"
        ),
        "om_battery_share": cat["om_battery"].as_value(
            scale=0.01, unit="share of the hardware's price a year"
        ),
        "om_genset_usd_hour": cat["om_genset"].as_value(),
        "life_pv_years": cat["life_pv"].as_value(),
        "life_inverter_years": cat["life_inverter"].as_value(),
        "life_battery_years": life_bat.as_value(unit="years"),
        "life_battery_cycles": Value(
            value=life_bat.cycles_value() or 0.0,
            unit="cycles",
            tag=life_bat.tag,
            sources=("cost-catalogue",),
            note="equivalent full cycles, whichever comes first",
        ),
        "life_genset_hours": cat["life_genset"].as_value(),
    }
    return Prices(
        pv_array_kwp=pv_array,
        pv_inverter_kw=v("inverter_pv", pv_case),
        battery_kwh=bat,
        battery_inverter_kw=v("battery_inverter", battery_case),
        genset_kw=v("genset"),
        markup=markup,
        om_pv=v("om_pv") / 100.0,
        om_battery=v("om_battery") / 100.0,
        om_genset_hour=v("om_genset"),
        life_pv=v("life_pv"),
        life_inverter=v("life_inverter"),
        battery_calendar=life_bat.value(),
        battery_cycles=life_bat.cycles_value() or float("inf"),
        genset_hours=v("life_genset"),
        sources=sources,
    )


def _worst(cat: Mapping[str, CostRow], ids: tuple[str, ...]) -> Tag:
    tags = {cat[i].tag for i in ids}
    for t in (Tag.USER, Tag.DEFAULT, Tag.PROXY):
        if t in tags:
            return t
    return Tag.MEASURED


@dataclass(frozen=True)
class Money:
    rate: float
    years: int
    diesel_usd_l: float
    peak_kw: float


def unit_npc(
    pr: Prices, life: Lifetimes, money: Money, p: Mapping[str, Any], existing_remaining: float
) -> lp.UnitNPC:
    r, n = money.rate, money.years
    af = annuity(r, n)
    m = pr.markup
    # PV's and the battery's O&M shares fall on their maintainable hardware, block 8's base: the
    # catalogue's prices before installation, design, development and contingency, the battery's
    # inverter-charger with its cells
    pv_hardware = pr.pv_array_kwp + pr.pv_inverter_kw / float(p["pv_dc_ac_ratio"])
    pv = (
        m
        * (
            pr.pv_array_kwp * replacement_factor(pr.life_pv, n, r)
            + pr.pv_inverter_kw
            / float(p["pv_dc_ac_ratio"])
            * replacement_factor(pr.life_inverter, n, r)
        )
        + pv_hardware * pr.om_pv * af
    )
    bat = m * pr.battery_kwh * replacement_factor(life.battery_years, n, r)
    bat += pr.battery_kwh * pr.om_battery * af
    binv = m * pr.battery_inverter_kw * replacement_factor(pr.life_inverter, n, r)
    binv += pr.battery_inverter_kw * pr.om_battery * af
    gen = m * pr.genset_kw * replacement_factor(life.genset_years, n, r)
    kept = m * pr.genset_kw * replacement_factor(life.genset_years, n, r, first=existing_remaining)
    om_kwh = pr.om_genset_hour / max(float(p["genset_om_loading"]) * money.peak_kw, 1e-9)
    energy = af * (float(p["genset_fuel_l_per_kwh"]) * money.diesel_usd_l + om_kwh)
    return lp.UnitNPC(
        pv_kwp=pv,
        battery_kwh=bat,
        battery_inverter_kw=binv,
        genset_kw=gen,
        genset_kept_kw=kept,
        energy_genset_kwh=energy,
        unserved_kwh=af * float(p["cost_of_lost_load_usd_kwh"]),
    )


# ------------------------------------------------------------------ solving


@dataclass
class Sizing:
    """One sizing: the solution with the prices, lifetimes and money it used."""

    sol: lp.Solution
    unit: lp.UnitNPC
    life: Lifetimes
    weights: np.ndarray  # per hour, days each hour stands for
    load: np.ndarray
    cf: np.ndarray
    combination: GensetCombination | None = None
    options: list[GensetCombination] = field(default_factory=list)
    replay: MinLoadReplay | None = None
    # whole units: every frontier option's own sizing, in the frontier's order
    trials: tuple[Sizing, ...] = ()
    # The wind columns this sizing was solved with, on its own clock
    wind: tuple[lp.WindColumn, ...] = ()
    # The generators on a finite yearly fuel it was solved with
    capped: tuple[lp.CappedGenerator, ...] = ()
    # The hydro scheme's column, held at its kW, on this sizing's clock
    hydro: tuple[lp.WindColumn, ...] = ()


def _tech(p: Mapping[str, Any], config: SupplyConfig) -> lp.Technology:
    existing = config.existing_genset_kw if config.configuration == "brownfield" else 0.0
    return lp.Technology(
        eta_charge=float(p["battery_eta_charge"]),
        eta_discharge=float(p["battery_eta_discharge"]),
        c_rate=float(p["battery_c_rate"]),
        genset_existing_kw=existing,
    )


def battery_life_years(pr: Prices, cycles_per_year: float) -> float:
    """The battery's life: its calendar life or its cycle life at the equivalent full cycles it does
    a year, whichever comes first. One rule for both engines: the preview's lifetime fixed point and
    MicroGridsPy's re-cost call it."""
    life = pr.battery_calendar
    if cycles_per_year > 0 and np.isfinite(pr.battery_cycles):
        life = min(life, pr.battery_cycles / cycles_per_year)
    return max(life, 0.5)


def genset_life_years(pr: Prices, p: Mapping[str, Any], running_hours_a_year: float) -> float:
    """The generator's life: its life in running hours over the hours it runs a year, at
    most the cap in years (a generator that rarely runs still ages). Both engines."""
    cap = float(p["genset_max_life_years"])
    life = cap if running_hours_a_year <= 0 else min(cap, pr.genset_hours / running_hours_a_year)
    return max(life, 0.5)


def running_hours(genset: np.ndarray, genset_kw: float, weights: np.ndarray | None = None) -> float:
    """The hours the generator runs: those it carries more than a thousandth of its size
    (of 1 kW at least), each counted for the days it stands for. Both engines."""
    on = np.asarray(genset, dtype=np.float64) > 1e-3 * max(float(genset_kw), 1.0)
    return float(on.sum()) if weights is None else float((weights * on).sum())


def affine_litres(genset: np.ndarray, genset_kw: float, weights: np.ndarray | None = None) -> float:
    """The affine curve's no-load and output terms, counted with the dispatch's annual weights."""
    kwh = float(genset.sum()) if weights is None else float((weights * genset).sum())
    return (
        FUEL_NO_LOAD_L_PER_KW_H * genset_kw * running_hours(genset, genset_kw, weights)
        + FUEL_SLOPE_L_PER_KWH * kwh
    )


@dataclass(frozen=True)
class MinLoadFuel:
    litres: float
    kwh: float
    running_hours: float
    hours_below_min: float
    by_hour: np.ndarray


def _running_ratings(units_kw: Sequence[float]) -> np.ndarray:
    """All distinct installed subsets, so the least rating carrying an hour can run."""
    ratings = {0.0}
    for kw in units_kw:
        ratings |= {round(p + kw, 9) for p in ratings}
    return np.array(sorted(ratings))


def min_load_litres(
    genset: np.ndarray,
    units_kw: Sequence[float],
    weights: np.ndarray | None = None,
    min_load: float = GENSET_MIN_LOAD,
) -> MinLoadFuel:
    """The earlier energy-preserving shortcut, reported beside the causal replay."""
    g = np.asarray(genset, dtype=np.float64)
    w = np.ones(len(g)) if weights is None else np.asarray(weights, dtype=np.float64)
    ratings = _running_ratings(units_kw)
    on = g > 1e-3 * max(sum(units_kw), 1.0)
    rating = ratings[np.minimum(np.searchsorted(ratings, g - 1e-9), len(ratings) - 1)]
    below = on & (g < min_load * rating)
    by_hour = np.where(on, FUEL_NO_LOAD_L_PER_KW_H * rating + FUEL_SLOPE_L_PER_KWH * g, 0.0)
    if min_load > 0:
        by_hour[below] = g[below] * (FUEL_NO_LOAD_L_PER_KW_H / min_load + FUEL_SLOPE_L_PER_KWH)
    return MinLoadFuel(
        float((w * by_hour).sum()),
        float((w * g).sum()),
        float((w * on).sum()),
        float((w * below).sum()),
        by_hour,
    )


MIN_LOAD_REPLAY_LABEL = "Minimum load approximated by a fixed-mask replay"
MULTI_UNIT_LABEL = "multi-unit bank: no matched installed bill"
MULTI_UNIT_BASIS = (
    "no matched installed bill for a parallel bank's delivery, taxes, installation, "
    "synchronisation, protection and commissioning; procurement validation open"
)
CLOSE_CALL_LABEL = "sensitive to D equipment costs and fuel"
CAP_BASIS = (
    "the final replay at full precision against the cap on unserved energy, with a stated "
    "numerical tolerance; an option past it never ranks"
)
PROVENANCE = (
    "South African dealer packages (gensetsa.co.za, read 21 Oct and 6 Nov 2026), net of South "
    "African VAT, D in every country; delivery, duty, VAT, installation and integration are block "
    "8's, each charged once"
)


@dataclass(frozen=True)
class MinLoadReplay:
    litres: float
    kwh: float
    running_hours: float
    hours_lifted: float
    spilled_kwh: float
    unserved_kwh: float
    by_hour: np.ndarray
    genset_kw: np.ndarray
    soc_kwh: np.ndarray
    unserved_kw: np.ndarray


def min_load_replay(
    load: np.ndarray,
    pv_available: np.ndarray,
    genset: np.ndarray,
    units_kw: Sequence[float],
    battery_kwh: float,
    battery_inverter_kw: float,
    soc_start: Sequence[float],
    eta_charge: float = 0.95,
    eta_discharge: float = 0.95,
    weights: np.ndarray | None = None,
    hours_per_block: int | None = None,
    min_load: float = GENSET_MIN_LOAD,
) -> MinLoadReplay:
    """Causal dispatch with the LP's running mask held fixed."""
    load, pv, g = (np.asarray(x, dtype=np.float64) for x in (load, pv_available, genset))
    n = len(load)
    block = n if hours_per_block is None else hours_per_block
    if block <= 0 or n % block or len(soc_start) != n // block:
        raise ValueError("soc_start must give one state of charge per complete block")
    if len(pv) != n or len(g) != n:
        raise ValueError("load, pv_available and genset must have the same length")
    w = np.ones(n) if weights is None else np.asarray(weights, dtype=np.float64)
    installed = sum(units_kw)
    ratings = _running_ratings(units_kw)
    on = g > 1e-3 * max(installed, 1.0)
    output, soc, unserved, spill, fuel, lifted = (np.zeros(n) for _ in range(6))
    s = 0.0
    for t in range(n):
        if t % block == 0:
            s = float(np.clip(soc_start[t // block], 0.0, battery_kwh))
        deficit = max(float(load[t] - pv[t]), 0.0)
        bmax = min(battery_inverter_kw, s * eta_discharge)
        need = max(deficit - bmax, 0.0)
        if on[t]:
            rating = float(
                ratings[
                    min(
                        int(np.searchsorted(ratings, max(float(g[t]), need) - 1e-9)),
                        len(ratings) - 1,
                    )
                ]
            )
            output[t] = min(max(need, min_load * rating), installed)
            lifted[t] = float(output[t] > need + 1e-9)
            fuel[t] = FUEL_NO_LOAD_L_PER_KW_H * rating + FUEL_SLOPE_L_PER_KWH * output[t]
        discharge = min(max(deficit - output[t], 0.0), bmax)
        s = max(s - discharge / eta_discharge, 0.0)
        unserved[t] = max(deficit - output[t] - discharge, 0.0)
        surplus = max(output[t] - deficit, 0.0) + max(float(pv[t] - load[t]), 0.0)
        charge = min(surplus, battery_inverter_kw, max(battery_kwh - s, 0.0) / eta_charge)
        s = min(s + eta_charge * charge, battery_kwh)
        spill[t] = surplus - charge
        soc[t] = s
    return MinLoadReplay(
        float((w * fuel).sum()),
        float((w * output).sum()),
        float((w * on).sum()),
        float((w * lifted).sum()),
        float((w * spill).sum()),
        float((w * unserved).sum()),
        fuel,
        output,
        soc,
        unserved,
    )


def _fuel_litres(c: Sizing, p: Mapping[str, Any]) -> float:
    if c.replay is not None:
        return c.replay.litres
    if p["genset_fuel_curve"] == "affine":
        return affine_litres(c.sol.genset, c.sol.genset_kw, c.weights)
    return float((c.weights * c.sol.genset).sum()) * float(p["genset_fuel_l_per_kwh"])


def _lifetimes(c: Sizing, pr: Prices, p: Mapping[str, Any]) -> Lifetimes:
    """Battery life from equivalent full cycles, generator life from running hours."""
    sol, w = c.sol, c.weights
    cycles = float((w * sol.discharge).sum()) / sol.battery_kwh if sol.battery_kwh > 1e-6 else 0.0
    return Lifetimes(
        battery_years=battery_life_years(pr, cycles),
        genset_years=genset_life_years(pr, p, running_hours(sol.genset, sol.genset_kw, w)),
    )


RANK_BY_REPLAY = (
    "the replayed cost: the LP's NPC with its flat fuel line replaced by the minimum-load replay's "
    "litres, and the replay's extra unserved energy charged at the lost-load price"
)
RANK_BY_LP = "the LP's NPC: no minimum-load replay runs (a flat fuel curve or a kept generator)"
# the unserved energy's two dispatches, each labelled where it is shown: the sizing's own, where the
# generator may run at any load, and the minimum-load replay the whole-unit cap is checked on, which
# can leave energy unserved the first serves
UNSERVED_SIZING = (
    "the sizing's own dispatch on its representative days, the generator free to run at any load"
)
UNSERVED_REPLAY = (
    "the minimum-load replay of the same days, the generator held to its minimum load when it "
    "runs: the dispatch the reliability cap is checked on"
)


def _flat_litres(x: Sizing, p: Mapping[str, Any]) -> float:
    """The litres the LP's objective prices: its generator energy at the flat rate."""
    return float((x.weights * x.sol.genset).sum()) * float(p["genset_fuel_l_per_kwh"])


def _lp_unserved_kwh(x: Sizing) -> float:
    return float((x.weights * x.sol.unserved).sum())


def cap_kwh(x: Sizing, p: Mapping[str, Any]) -> float:
    """The unserved energy the reliability cap allows this sizing, kWh a year."""
    return float(p["max_unserved_share"]) * float((x.weights * x.load).sum())


def within_cap(x: Sizing, p: Mapping[str, Any]) -> bool:
    """A whole-unit option is eligible only where its replay keeps the cap within the stated
    tolerance: a true exceedance never ranks, even cheapest."""
    if x.replay is None:
        return True
    return x.replay.unserved_kwh <= cap_kwh(x, p) + float(p["genset_cap_tolerance_kwh"])


def replayed_npc(x: Sizing, money: Money, p: Mapping[str, Any]) -> float:
    """The cost whole units are ranked on: the LP's objective, its fuel at the flat rate swapped for
    the replay's litres at the same diesel price, and the replay's extra unserved energy at the
    lost-load price (extra only: energy the replay serves beyond the LP's earns no credit). Without
    a replay, the LP's."""
    if x.replay is None:
        return float(x.sol.objective)
    fuel = annuity(money.rate, money.years) * money.diesel_usd_l
    return float(
        x.sol.objective
        + fuel * (x.replay.litres - _flat_litres(x, p))
        + x.unit.unserved_kwh * max(x.replay.unserved_kwh - _lp_unserved_kwh(x), 0.0)
    )


def _kw(x: Sizing) -> float:
    return x.combination.kw if x.combination is not None else 0.0


def full_year_keep(
    days_choice: Sizing, runner_up: Sizing, money: Money, p: Mapping[str, Any]
) -> tuple[Sizing, Sizing]:
    """The days' choice and its runner-up on the full year: the one kept and the other. Only an
    optimal solve ranks; either one past the cap never ranks, and where both are, the one with the
    least replayed shortfall; where neither solved, the days' choice stands, unranked."""
    both = [x for x in (days_choice, runner_up) if x.sol.status == "Optimal"]
    if not both:
        return days_choice, runner_up
    pool = [x for x in both if within_cap(x, p)]
    if pool:
        pool.sort(key=lambda x: (round(replayed_npc(x, money, p), 6), _kw(x)))
    else:
        pool = sorted(both, key=lambda x: (x.replay.unserved_kwh if x.replay else 0.0, _kw(x)))
    kept = pool[0]
    return kept, (runner_up if kept is days_choice else days_choice)


def _ranked(trials: Sequence[Sizing], money: Money, p: Mapping[str, Any]) -> list[Sizing]:
    """The optimal trials within the cap, cheapest replayed cost first; ties go to fewer
    kW. Where none is within the cap, the one with the least replayed shortfall alone."""
    ok = [t for t in trials if t.sol.status == "Optimal" and t.combination is not None]
    eligible = [t for t in ok if within_cap(t, p)]
    if not eligible and ok:
        least = min(ok, key=lambda t: (t.replay.unserved_kwh if t.replay else 0.0, _kw(t)))
        return [least]
    return sorted(eligible, key=lambda t: (round(replayed_npc(t, money, p), 6), _kw(t)))


def _solve(
    load: np.ndarray,
    cf: np.ndarray,
    weights_day: np.ndarray | None,
    pr: Prices,
    life: Lifetimes,
    money: Money,
    p: Mapping[str, Any],
    config: SupplyConfig,
    min_renewable: float | None = None,
    floor_kw: float | None = None,
    combination: GensetCombination | None = None,
    wind: tuple[lp.WindColumn, ...] = (),
    capped: tuple[lp.CappedGenerator, ...] = (),
    hydro: tuple[lp.WindColumn, ...] = (),
    hydro_kw: tuple[float, ...] = (),
) -> Sizing:
    """One sizing; with a power floor, its row only where the floor binds (`lp.solve`). `wind`: one
    column per turbine class, on this sizing's clock. `capped`: the biomass gensets, each on its
    pool's year of fuel."""
    unit = unit_npc(pr, life, money, p, config.existing_genset_remaining_years)
    options: list[GensetCombination] = []
    rule: dict[str, Any] = {}
    if p.get("genset_units", False) and combination is None:
        options = genset_frontier(
            max(float(load.max()), floor_kw or 0.0),
            pr.genset_kw if p["genset_unit_price"] == "per_kw" else None,
        )
        trials = tuple(
            _solve(
                load,
                cf,
                weights_day,
                pr,
                life,
                money,
                p,
                config,
                min_renewable=min_renewable,
                floor_kw=floor_kw,
                combination=c,
                wind=wind,
                capped=capped,
                hydro=hydro,
                hydro_kw=hydro_kw,
            )
            for c in options
        )
        ranked = _ranked(trials, money, p)
        best = ranked[0] if ranked else trials[0]
        return replace(best, options=options, trials=trials)
    if p.get("genset_units", False):
        per_usd = unit.genset_kw / pr.genset_kw
        assert combination is not None
        rule["genset_fixed_kw"] = combination.kw
        unit = replace(
            unit,
            genset_kw=(combination.usd * per_usd / combination.kw if combination.kw > 0 else 0.0),
        )
    sol = lp.solve(
        load,
        cf,
        unit,
        _tech(p, config),
        float(p["max_unserved_share"]),
        day_weights=weights_day,
        max_genset_share=None if min_renewable is None else 1.0 - min_renewable,
        firm_min_kw=floor_kw,
        **rule,
        battery_soh=float(p.get("ageing_design_soh", 1.0)),
        wind=wind,
        wind_max_kw=float(p["wind_max_kw"]) if wind else None,
        capped=capped,
        hydro=hydro,
        hydro_kw=hydro_kw,
    )
    w = np.ones(len(load)) if weights_day is None else np.repeat(weights_day, 24)
    replay = None
    if (
        combination is not None
        and p["genset_fuel_curve"] == "affine"
        and sol.genset_kept_kw <= 1e-9
        and sol.status == "Optimal"
    ):
        # Replay at full precision: the three-decimal sizes the output prints shrank the replayed
        # plant by up to 0.0005 kWh and kW, enough to read 2.0001% to 2.0004% unserved in October
        replay = min_load_replay(
            load,
            must_take_kw(cf, sol, wind, hydro),
            sol.genset,
            combination.units_kw,
            float(sol.battery_kwh) * float(p.get("ageing_design_soh", 1.0)),
            float(sol.battery_inverter_kw),
            (float(sol.soc[-1]),) if weights_day is None else tuple(sol.soc[23::24]),
            float(p["battery_eta_charge"]),
            float(p["battery_eta_discharge"]),
            w,
            None if weights_day is None else 24,
            float(p["genset_min_load"]),
        )
    return Sizing(
        sol=sol,
        unit=unit,
        life=life,
        weights=w,
        load=load,
        cf=cf,
        combination=combination,
        options=options,
        replay=replay,
        wind=wind,
        capped=capped,
        hydro=hydro,
    )


def must_take_kw(
    cf: np.ndarray,
    sol: lp.Solution,
    wind: Sequence[lp.WindColumn] = (),
    hydro: Sequence[lp.WindColumn] = (),
) -> np.ndarray:
    """What a replay holds fixed each hour: PV and wind (`renewable_kw`), plus the biomass gensets'
    dispatch as the LP chose it and the hydro scheme's output; with neither, exactly
    `renewable_kw`."""
    out = renewable_kw(cf, sol, wind)
    if hydro:
        out = out + hydro_kw_hourly(sol, hydro)
    if not sol.capped:
        return out
    held: np.ndarray = out + capped_kw_hourly(sol)
    return held


def capped_kw_hourly(sol: lp.Solution) -> np.ndarray:
    """The biomass gensets' output each hour, together."""
    total = np.zeros(len(sol.capped[0])) if sol.capped else np.zeros(0)
    for out in sol.capped:
        total = total + np.asarray(out, dtype=np.float64)
    return total


def renewable_kw(
    cf: np.ndarray, sol: lp.Solution, wind: Sequence[lp.WindColumn] = ()
) -> np.ndarray:
    """PV's output each hour, plus each wind class's; with no wind, PV's alone, computed as
    before."""
    out: np.ndarray = cf * sol.pv_kwp
    if not wind:
        return out
    both: np.ndarray = out + wind_kw_hourly(sol, wind)
    return both


def hydro_kw_hourly(sol: lp.Solution, hydro: Sequence[lp.WindColumn]) -> np.ndarray:
    """The hydro scheme's available output each hour at its held kW."""
    out = np.zeros(len(hydro[0].profile)) if hydro else np.zeros(0)
    for col, kw in zip(hydro, sol.hydro_kw, strict=True):
        out = out + np.asarray(col.profile, dtype=np.float64) * kw
    return out


def wind_kw_hourly(sol: lp.Solution, wind: Sequence[lp.WindColumn]) -> np.ndarray:
    """The wind classes' output each hour, at the sizes the solution chose."""
    total = np.zeros(len(wind[0].profile)) if wind else np.zeros(0)
    for col, kw in zip(wind, sol.wind_kw, strict=True):
        total = total + np.asarray(col.profile, dtype=np.float64) * kw
    return total


def _npc_parts(c: Sizing, pr: Prices, money: Money, p: Mapping[str, Any]) -> dict[str, float]:
    """The NPC by line (USD), the system cost without the lost-load penalty."""
    s, u, w = c.sol, c.unit, c.weights
    af = annuity(money.rate, money.years)
    gen_kwh = float((w * s.genset).sum())
    flat_fuel = af * gen_kwh * float(p["genset_fuel_l_per_kwh"]) * money.diesel_usd_l
    fuel = (
        af * _fuel_litres(c, p) * money.diesel_usd_l
        if p["genset_fuel_curve"] == "affine"
        else flat_fuel
    )
    parts = {
        "pv": u.pv_kwp * s.pv_kwp,
        **(
            {"wind": sum(col.npc_per_kw * kw for col, kw in zip(c.wind, s.wind_kw, strict=True))}
            if c.wind
            else {}
        ),
        **(
            {"hydro": sum(col.npc_per_kw * kw for col, kw in zip(c.hydro, s.hydro_kw, strict=True))}
            if c.hydro
            else {}
        ),
        "battery": u.battery_kwh * s.battery_kwh,
        "battery_inverter": u.battery_inverter_kw * s.battery_inverter_kw,
        "genset_new": u.genset_kw * s.genset_new_kw,
        "genset_existing": u.genset_kept_kw * s.genset_kept_kw,
        **(
            {
                "biomass": sum(
                    g.npc_per_kw * kw for g, kw in zip(c.capped, s.capped_kw, strict=True)
                ),
                "biomass_fuel": sum(
                    g.npc_per_kwh * float((w * out).sum())
                    for g, out in zip(c.capped, s.capped, strict=True)
                ),
            }
            if c.capped
            else {}
        ),
        "fuel": fuel,
        # The LP's energy coefficient includes flat fuel; remove that same term for O&M.
        "genset_running_om": u.energy_genset_kwh * gen_kwh - flat_fuel,
    }
    parts["total"] = sum(parts.values())
    parts["lost_load_penalty"] = u.unserved_kwh * float((w * s.unserved).sum())
    return parts


def _summary(c: Sizing, pr: Prices, money: Money, p: Mapping[str, Any]) -> dict[str, float]:
    s, w = c.sol, c.weights
    load = float((w * c.load).sum())
    unserved = float((w * s.unserved).sum())
    served = load - unserved
    gen = float((w * s.genset).sum())
    parts = _npc_parts(c, pr, money, p)
    af = annuity(money.rate, money.years)
    return {
        "npc": parts["total"],
        "lcoe": parts["total"] / max(af * served, 1e-9),
        "diesel_share": gen / max(served, 1e-9),
        "served": served,
    }


def representative(
    load: np.ndarray, cf: np.ndarray, k: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    idx, weights = lp.representative_days(load, cf, k)
    return (
        load.reshape(-1, 24)[idx].ravel(),
        cf.reshape(-1, 24)[idx].ravel(),
        weights,
    )


def _days(
    load: np.ndarray, cf: np.ndarray, wind: tuple[lp.WindColumn, ...], k: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray, tuple[lp.WindColumn, ...]]:
    """The representative days, with the wind classes' shapes among the features when there are any;
    with none, `representative` as before."""
    if not wind:
        rl, rc, rw = representative(load, cf, k)
        return rl, rc, rw, ()
    idx, weights = lp.representative_days(load, cf, k, wind=[c.profile for c in wind])

    def pick(x: np.ndarray) -> np.ndarray:
        out: np.ndarray = np.asarray(x, dtype=np.float64).reshape(-1, 24)[idx].ravel()
        return out

    return (
        pick(load),
        pick(cf),
        weights,
        tuple(replace(c, profile=pick(c.profile)) for c in wind),
    )


# ------------------------------------------------------------------ wind


def installed_share(cat: Mapping[str, CostRow]) -> float:
    """One plus the installation labour share: a package's installed capex over its hardware,
    as block 8 reckons a replacement (`installed(row) * (1 + labour)`)."""
    return 1.0 + cat["installation_labour"].value("central") / 100.0


def wind_npc_per_kw(
    cat: Mapping[str, CostRow], p: Mapping[str, Any], pr: Prices, money: Money
) -> float:
    """A kW of the turbine package over the project: the catalogue's wind_small capex with
    block 6's soft-cost markup, bought again at its life with the last unit's salvage, and
    its O&M a share of its installed capex a year (both D, `ws.WIND_PARAMS`).

    The O&M share's base is the package's installed capex, its hardware with its installation
    labour, the same base block 8 costs `om_wind` on."""
    r, n = money.rate, money.years
    hardware = cat["wind_small"].value("central")
    capex = pr.markup * hardware
    om = hardware * installed_share(cat) * float(p["wind_om_share"])
    return capex * replacement_factor(float(p["wind_life_years"]), n, r) + om * annuity(r, n)


def tie_capex(tie: Mapping[str, Any], markup: float, installed: float | None = None) -> float:
    """The tie line's capex as block 6 prices it: the soft-cost markup on its hardware, none on a
    row the catalogue prices as an installed total, and the markup without its installation share
    (`installed`, `installed_markup`) on a small end unit priced as an installed package."""
    package = float(tie.get("installed_package_usd") or 0.0)
    return (
        markup * float(tie["hardware_usd"])
        + (markup if installed is None else installed) * package
        + float(tie["installed_total_usd"])
    )


def installed_markup(cat: Mapping[str, CostRow], pr: Prices) -> float:
    """Block 6's soft-cost markup without its installation share: the adders on a price that already
    holds its installation."""
    return pr.markup - cat["installation_labour"].value("central") / 100.0


def class_price(
    cat: Mapping[str, CostRow],
    p: Mapping[str, Any],
    pr: Prices,
    money: Money,
    rated_kw: float,
    low: bool = False,
) -> tuple[float, float]:
    """A turbine class's price (USD a kW) and its NPC a kW over the project.

    The low-price sensitivity (`low`) keeps the catalogue's legacy equipment centre with the whole
    markup, as before step 3 (`wind_npc_per_kw`)."""
    if low:
        return float(cat["wind_small"].value("central")), wind_npc_per_kw(cat, p, pr, money)
    r, n = money.rate, money.years
    price = ws.class_price_usd_kw(rated_kw, p)
    capex = installed_markup(cat, pr) * price
    om = price * float(p["wind_om_share"])
    npc = capex * replacement_factor(float(p["wind_life_years"]), n, r) + om * annuity(r, n)
    return price, npc


def wind_columns(
    inp: SupplyInputs, p: Mapping[str, Any], pr: Prices, money: Money
) -> tuple[lp.WindColumn, ...]:
    """The run's wind column: the class the candidate search chose, held at its machines;
    none with the switch off, no class passing at the plot, or none built."""
    if inp.wind is None or inp.wind.default is None or inp.wind_held is None:
        return ()
    held = inp.wind_held
    if held.units == 0 or held.turbine_class is None:
        return ()
    cls = next(c for c in inp.wind.default.classes if c.name == held.turbine_class)
    return (
        lp.WindColumn(
            cls.name,
            np.asarray(cls.profile, dtype=np.float64),
            held.npc_per_kw,
            held_kw=held.kw,
        ),
    )


UNPRICED = float("nan")


def _priced_held(
    inp: SupplyInputs, p: Mapping[str, Any], pr: Prices, money: Money, held: WindHeld
) -> WindHeld | None:
    """Machines handed in by class and count alone (the loop's passes), priced as the
    search prices them; None, so the pass searches again, when the class is not among the
    run's own (it always is: the same block 5 reading)."""
    if held.units == 0 or held.turbine_class is None:
        return replace(held, turbine_class=None, rated_kw=0.0, price_usd_kw=0.0, npc_per_kw=0.0)
    if inp.wind is None or inp.wind.default is None:
        return None
    cls = next((c for c in inp.wind.default.classes if c.name == held.turbine_class), None)
    if cls is None:
        return None
    price, npc = class_price(inp.catalogue, p, pr, money, cls.rated_kw, inp.wind_low_price)
    return replace(held, rated_kw=cls.rated_kw, price_usd_kw=price, npc_per_kw=npc)


def _wind_key(cls: str | None, units: int) -> tuple[str | None, int]:
    return (cls if units else None, int(units))


def wind_runner_up(record: Mapping[str, Any]) -> tuple[str | None, int] | None:
    """The days' runner-up of a wind search's record: the cheapest solved candidate, zero
    included, that is not its choice, ties to fewer kW; None when nothing else was solved."""
    ch = record["chosen"]
    win = _wind_key(ch.get("turbine_class"), int(ch.get("units") or 0))
    pool: list[tuple[float, float, tuple[str | None, int]]] = []
    if record.get("zero_usd") is not None:
        pool.append((float(record["zero_usd"]), 0.0, (None, 0)))
    for c in record.get("classes") or []:
        for x in c.get("candidates") or []:
            if x.get("cost_usd") is not None:
                key = _wind_key(c["turbine_class"], int(x["units"]))
                pool.append((float(x["cost_usd"]), float(x["kw"]), key))
    pool.sort(key=lambda t: (round(t[0], 2), t[1]))
    return next((key for _, _, key in pool if key != win), None)


def full_year_kept(
    costs: Mapping[tuple[str | None, int], float],
    installed_kw: Mapping[tuple[str | None, int], float],
) -> tuple[str | None, int]:
    """The cheaper of the full year's two on the replayed cost, to the cent; a tie goes to fewer
    installed kW, as every other ranking in the search (1 x 50 kW beat 2 x 20 kW)."""
    return min(costs, key=lambda k: (round(costs[k], 2), installed_kw[k]))


def wind_full_year(
    inp: SupplyInputs, held: WindHeld
) -> tuple[dict[str, Any], WindHeld, SupplyResult | None]:
    """The record, the machines kept and the kept run's output (None when the check could not
    run)."""
    record = dict(held.record)
    second = wind_runner_up(record)
    if inp.resolution != "full" or second is None:
        why = (
            "the run is sized on representative days"
            if inp.resolution != "full"
            else "no other candidate was solved"
        )
        return {"status": "not_evaluated", "reason": why}, held, None
    win = _wind_key(held.turbine_class, held.units)
    other = WindHeld(
        turbine_class=second[0],
        rated_kw=0.0,
        units=second[1],
        price_usd_kw=UNPRICED,
        npc_per_kw=UNPRICED,
        record=record,
    )
    runs = {
        key: run_supply(replace(inp, wind_check_only=False, wind_sides_only=False, wind_held=h))
        for key, h in ((win, held), (second, other))
    }

    def cost(out: SupplyResult) -> float | None:
        if out.status != "computed":
            return None
        chk = (out.genset_units or {}).get("full_year_check")
        v = chk.get("chosen_replayed_npc_usd") if isinstance(chk, Mapping) else None
        return None if v is None else float(v)

    costs = {key: cost(out) for key, out in runs.items()}
    if any(v is None for v in costs.values()):
        return (
            {
                "status": "not_evaluated",
                "reason": "the full year gave no replayed cost for one of the two",
                "days_choice": {"turbine_class": win[0], "units": win[1]},
                "runner_up": {"turbine_class": second[0], "units": second[1]},
            },
            held,
            None,
        )
    rated = {
        str(c["turbine_class"]): float(c.get("rated_kw") or 0.0)
        for c in record.get("classes") or []
    }
    rated.setdefault(str(held.turbine_class), float(held.rated_kw))
    installed = {k: k[1] * rated.get(str(k[0]), 0.0) if k[1] else 0.0 for k in costs}
    kept = full_year_kept({k: float(v or 0.0) for k, v in costs.items()}, installed)
    out_kept = runs[kept]
    rec = {
        "status": "computed",
        "basis": ws.FULL_YEAR_BASIS,
        "days_choice": {
            "turbine_class": win[0],
            "units": win[1],
            "replayed_npc_usd": round(costs[win] or 0.0, 2),
        },
        "runner_up": {
            "turbine_class": second[0],
            "units": second[1],
            "replayed_npc_usd": round(costs[second] or 0.0, 2),
        },
        "kept": {"turbine_class": kept[0], "units": kept[1]},
        "swapped": kept != win,
        "margin_usd": round(abs((costs[win] or 0.0) - (costs[second] or 0.0)), 2),
    }
    return rec, (held if kept == win else other), out_kept


def wind_unit_costs(inp: SupplyInputs, p: Mapping[str, Any]) -> dict[str, Value]:
    """The machines' price as the run bought them: the class price (installed) or the
    low-price sensitivity's equipment centre, with the O&M share, life and NPC a kW."""
    held = inp.wind_held
    assert held is not None
    if inp.wind_low_price:
        price = inp.catalogue["wind_small"].as_value()
    else:
        price = Value(
            value=round(held.price_usd_kw, 2),
            unit="USD2025 a kW, installed",
            tag=Tag.DEFAULT,
            sources=ws.PRICE_SOURCES,
            note=f"the {held.turbine_class} class's price: {ws.PRICE_BASIS}",
        )
    return {
        "wind_usd_kw": price,
        "wind_price_installed": Value(value=not inp.wind_low_price, unit=None, tag=Tag.DEFAULT),
        "wind_om_share": _v(float(p["wind_om_share"]), "share of installed capex a year", digits=6),
        "wind_life_years": _v(float(p["wind_life_years"]), "years"),
        "npc_per_wind_kw": _v(held.npc_per_kw, "USD per kW", digits=4),
    }


def _case_record(case: ws.WindCase, held: WindHeld, sizing: Sizing | None) -> dict[str, Any]:
    """One case's classes, the chosen one at its machines and the others at none, with what
    the chosen machines could make."""
    rows = []
    for cls in case.classes:
        chosen = held.units > 0 and cls.name == held.turbine_class
        kw = held.kw if chosen else 0.0
        made = None
        if chosen and sizing is not None and sizing.wind:
            made = round(float((sizing.weights * sizing.wind[0].profile).sum()) * kw, 3)
        rows.append(
            {
                "turbine_class": cls.name,
                "rated_kw": cls.rated_kw,
                "hub_m": cls.hub_m,
                "hub_mean_ms": round(cls.hub_mean_ms, 3),
                "capacity_factor": round(cls.capacity_factor, 6),
                "units": held.units if chosen else 0,
                "kw": round(kw, 3),
                "turbines_equivalent": held.units if chosen else 0,
                **({"available_kwh": made} if made is not None else {}),
            }
        )
    return {
        "placement": case.placement,
        "label": case.label,
        "distance_m": round(case.distance_m, 1),
        "status": "built" if held.units > 0 else "none_built",
        "turbine_class": held.turbine_class if held.units > 0 else None,
        "units": held.units,
        "classes": rows,
        "kw": round(held.kw, 3),
        "search": dict(held.record),
    }


def wind_record(
    inp: SupplyInputs,
    p: Mapping[str, Any],
    pr: Prices,
    money: Money,
    result: SupplyResult,
    full: Sizing,
    served: float,
) -> dict[str, Any]:
    """The wind sizing's record: the default case as the run sized it, and the optimistic
    case's two complete branches beside it, in a ledger of its own."""
    wi = inp.wind
    assert wi is not None
    rec: dict[str, Any] = {
        "atlas": wi.atlas,
        "screen": ws.SCREEN,
        "firm": ws.FIRM,
        "curtailment": ws.CURTAILMENT,
        "mgpy": ws.MGPY,
        "note": wi.note,
    }
    held = inp.wind_held
    if wi.default is not None and held is not None:
        d = _case_record(wi.default, held, full)
        if held.units > 0:
            d.update(
                {
                    "price_usd_kw": round(held.price_usd_kw, 2),
                    "available_kwh": result.energy_kwh["wind_available"].value,
                    "used_kwh": result.energy_kwh["wind_used"].value,
                    "curtailed_kwh": result.energy_kwh["wind_curtailed"].value,
                }
            )
        else:
            d["note"] = ws.NONE_BUILT_PLOT
        rec["default"] = d
    elif (why := wi.why_missing("plot")) is not None:
        # missing is not zero: null, with its reason
        rec["default"] = {"placement": "plot", "kw": None, "status": "not_evaluated", "note": why}
    else:
        rec["default"] = {
            "placement": "plot",
            "kw": 0.0,
            "status": "no_pass",
            "note": "no turbine class passes the entry rule at the plot: the default case adds "
            "no wind",
        }
    if (wi.optimistic is None or not wi.optimistic.classes) and (
        why := wi.why_missing("windiest")
    ) is not None:
        rec["optimistic"] = {"label": ws.OPTIMISTIC, "status": "not_evaluated", "note": why}
    elif wi.optimistic is None or not wi.optimistic.classes:
        rec["optimistic"] = {
            "label": ws.OPTIMISTIC,
            "status": "none",
            "note": "no windiest cell apart from the plot's passes the entry rule: one case, the "
            "default",
        }
    elif inp.lite:
        rec["optimistic"] = {
            "label": ws.OPTIMISTIC,
            "status": "not_computed",
            "note": "the affordability loop's passes size the default case only; the final "
            "sizing writes the optimistic case",
        }
    elif not inp.wind_sides_only:
        # block6/32: computed after the pages, by the wind check; the pages' numbers never read it
        rec["optimistic"] = {
            "label": ws.OPTIMISTIC,
            "status": ws.AFTER_PAGES,
            "note": ws.OPTIMISTIC_AFTER_PAGES,
        }
    else:
        # the optimistic case never fails the run: a bad tie row or a branch that cannot be sized
        # leaves it not evaluated, the default intact
        try:
            rec["optimistic"] = _optimistic(inp, p, pr, money, result, served)
        except Exception as e:  # any failure of the side case is recorded, never raised
            rec["optimistic"] = {
                "label": ws.OPTIMISTIC,
                "status": "not_evaluated",
                "note": f"the optimistic case could not be sized ({type(e).__name__}: {e}); "
                "the default case stands",
            }
    low_applies = wi.default is not None and not inp.lite and not inp.wind_low_price
    if low_applies and not inp.wind_sides_only:
        # block6/32: computed after the pages, by the wind check, as the optimistic case
        rec["low_price"] = {
            "label": ws.LOW_PRICE,
            "status": ws.AFTER_PAGES,
            "note": ws.LOW_PRICE_AFTER_PAGES,
        }
    elif low_applies:
        # the low-price sensitivity on the plot's case only, beside the run and never its sizing; a
        # failure is recorded, never raised
        try:
            rec["low_price"] = _low_price(inp, result)
        except Exception as e:  # any failure of the side case is recorded, never raised
            rec["low_price"] = {
                "label": ws.LOW_PRICE,
                "status": "not_evaluated",
                "note": f"the low-price sensitivity could not be sized ({type(e).__name__}: {e})",
            }
    return rec


# --------------------------------------------------------------- biomass


def biomass_generators(
    inp: SupplyInputs, p: Mapping[str, Any], pr: Prices, money: Money
) -> tuple[lp.CappedGenerator, ...]:
    """One genset per fuel the biomass reading found, on its pool's year of net electricity: its
    package bought again at its life with the last unit's salvage, its O&M a share of its installed
    capex a year (both D), the fuel's collection a kWh over the project, and its floor credit at
    most what its fuel's year keeps up. None with the switch off."""
    if inp.biomass is None:
        return ()
    r, n = money.rate, money.years
    af = annuity(r, n)
    out = []
    for fuel in inp.biomass.fuels:
        if seasonal_fuel(fuel) and not fuel.cohorts:
            # the seasonal residue limit on with no cohort dated: not evaluated, so no genset (never
            # a zero budget)
            continue
        t = bs.TECH[fuel.pool]
        hardware = float(p[t["capex"]])
        capex = pr.markup * hardware
        installed = hardware * installed_share(inp.catalogue)
        # the seasonal residue limit: each cohort's days, carried across 1 January in the steady
        # year; the LP holds them only on a chronological year
        cohorts = tuple(
            lp.Cohort(
                kwh=max(float(c.kwh), 0.0),
                days=tuple(fs.cohort_days(c.release, c.usable, fuel.opening)),
            )
            for c in fuel.cohorts
        )
        out.append(
            lp.CappedGenerator(
                name=t["genset"],
                pool=fuel.pool,
                budget_kwh=max(float(fuel.budget_kwh), 0.0),
                cohorts=cohorts,
                npc_per_kw=capex * replacement_factor(float(p[t["life"]]), n, r)
                + installed * float(p[t["om"]]) * af,
                npc_per_kwh=bs.fuel_usd_kwh(fuel, p) * af,
                availability=float(p["biomass_availability"]),
                max_kw=float(p["biomass_max_kw"]),
                firm_kw_max=bs.firm_kw_max(fuel, p),
                held_kw=(
                    float(inp.biomass_held.kw_by_pool.get(fuel.pool, 0.0))
                    if inp.biomass_held is not None
                    else None
                ),
            )
        )
    return tuple(out)


def seasonal_fuel(fuel: bs.BiomassFuel) -> bool:
    """Whether the seasonal residue limit is on for this fuel: block 5 read its season, with or
    without a cohort dated."""
    return fuel.seasonal or bool(fuel.cohorts)


def biomass_credit_kw(c: Sizing) -> list[float]:
    """Each biomass genset's power floor credit at its size: its pool's available nameplate
    and what the pool's year keeps up, the lower, once a pool (the LP's credit column is free
    until the floor's row exists, so it is read from the sizes)."""
    return lp.pool_credit(c.sol.capped_kw, c.capped)


def _by_pool(c: Sizing) -> dict[str, tuple[lp.CappedGenerator, float, np.ndarray]]:
    return {
        g.pool: (g, kw, np.asarray(out, dtype=np.float64))
        for g, kw, out in zip(c.capped, c.sol.capped_kw, c.sol.capped, strict=True)
    }


def biomass_sizes(c: Sizing) -> dict[str, Value]:
    """Each genset's kW, zero for a fuel the reading did not find."""
    pools = _by_pool(c)
    return {
        bs.TECH[pool]["size"]: _v(pools[pool][1] if pool in pools else 0.0, "kW")
        for pool in bs.POOLS
    }


def biomass_energy(c: Sizing) -> dict[str, Value]:
    w = c.weights
    out = {
        f"biomass_{bs.TECH[g.pool]['series']}": _v(float((w * o).sum()), "kWh/year")
        for g, o in zip(c.capped, c.sol.capped, strict=True)
    }
    out["biomass"] = _v(
        float(sum(float((w * o).sum()) for o in c.sol.capped)),
        "kWh/year",
        "the biomass gensets' net electricity, every kWh burnt from its fuel's year",
    )
    return out


def biomass_unit_costs(
    inp: SupplyInputs, p: Mapping[str, Any], cap: Sequence[lp.CappedGenerator]
) -> dict[str, Value]:
    out: dict[str, Value] = {}
    assert inp.biomass is not None
    # each genset by its pool: a seasonal fuel with no cohort dated has none
    for g in cap:
        t = bs.TECH[g.pool]
        out[f"{t['row']}_usd_kw"] = _v(float(p[t["capex"]]), "USD/kW")
        out[f"npc_per_{t['size']}"] = _v(g.npc_per_kw, "USD per kW", digits=4)
        out[f"npc_per_{t['series']}_kwh_a_year"] = _v(g.npc_per_kwh, "USD per kWh a year", digits=6)
    return out


FUEL_BY_YEAR_BASIS = (
    "the design year's consumed fuel scaled by each year's load, as the diesel's litres are, "
    "each genset at most its whole year of collectable fuel"
)


def consumed_by_year(record: Mapping[str, Any], ratio: Mapping[int, float]) -> dict[str, float]:
    """Each year's consumed fuel, USD: every built genset's design-year collection scaled by the
    year's load over the design year's, at most its whole year of collectable fuel as the fuel
    record has it (`collectable_usd_year`), never the display tonnes rounded to 0.001 t. A row
    written before this change has no `collectable_usd_year` and keeps the cap it had then
    (`collectable_usd`)."""
    rows = [g for g in record.get("gensets") or [] if g.get("status") == "computed"]
    out: dict[str, float] = {}
    for y, r in sorted(ratio.items()):
        total = 0.0
        for g in rows:
            whole = collectable_usd(g)
            total += min(float(g.get("consumed_usd_year", 0.0)) * r, whole)
        out[str(y)] = round(total, 2)
    return out


def collectable_usd(g: Mapping[str, Any]) -> float:
    """A genset row's whole year of collectable fuel, USD."""
    if g.get("collectable_usd_year") is not None:
        return float(g["collectable_usd_year"])
    return float(g.get("collection_usd_t", 0.0)) * float(
        g.get("fuel_burnt_t", 0.0) + g.get("fuel_left_t", 0.0)
    )


def biomass_record(
    inp: SupplyInputs, p: Mapping[str, Any], money: Money, full: Sizing
) -> dict[str, Any]:
    """The biomass sizing's record: each fuel's genset at the size the run chose, its year
    of fuel against its budget, its floor credit, and what the fuel costs on the two
    procurement cases, the consumed one the run's and the committed one beside it."""
    bi = inp.biomass
    assert bi is not None
    w = full.weights
    pools = _by_pool(full)
    credits = dict(zip((g.pool for g in full.capped), biomass_credit_kw(full), strict=True))
    committed = p["biomass_procurement"] == "committed"
    gensets: list[dict[str, Any]] = []
    fuels = {f.pool: f for f in bi.fuels}
    season = biomass_season(full, fuels.get("residues"))
    for pool in bs.POOLS:
        t = bs.TECH[pool]
        fuel = fuels.get(pool)
        if fuel is not None and pool not in pools and seasonal_fuel(fuel):
            # the seasonal residue limit on with no cohort dated: not evaluated with its reason,
            # never computed on a zero budget
            gensets.append(
                {
                    "pool": pool,
                    "genset": t["genset"],
                    "fuel": t["fuel"],
                    "status": "not_evaluated",
                    "note": bs.SEASONAL_NONE_GENSET
                    + (f": {fuel.season_reason}" if fuel.season_reason else ""),
                }
            )
            continue
        if fuel is None:
            why = bi.why_missing(pool)
            gensets.append(
                {
                    "pool": pool,
                    "genset": t["genset"],
                    "fuel": t["fuel"],
                    "status": "not_evaluated",
                    "note": f"not evaluated: {why}; no genset (never a zero coefficient)"
                    if why
                    else "block 5's reading found no "
                    + ("MapSPAM 2020 cells" if pool == "residues" else "GLW4 cells")
                    + " for the site: no budget, so no genset (never a zero budget)",
                }
            )
            continue
        _, kw, out = pools[pool]
        used = float((w * out).sum())
        price_t = float(p[t["collection"]])
        burnt_t = used * fuel.kg_per_kwh / 1000.0
        gensets.append(
            {
                "pool": pool,
                "genset": t["genset"],
                "fuel": t["fuel"],
                "status": "computed",
                "kw": round(float(kw), 3),
                "budget_kwh": round(fuel.budget_kwh, 1),
                "used_kwh": round(used, 1),
                "budget_used_share": round(used / fuel.budget_kwh, 6)
                if fuel.budget_kwh > 0
                else 0.0,
                "fuel_amount": round(fuel.fuel_amount, 3),
                "fuel_unit": fuel.fuel_unit,
                "kg_per_kwh": round(fuel.kg_per_kwh, 6),
                "mass_basis": t["basis"],
                "fuel_burnt_t": round(burnt_t, 3),
                "fuel_left_t": round(max(fuel.tonnes_a_year - burnt_t, 0.0), 3),
                **(
                    _season_fuel(season, fuel, burnt_t)
                    if pool == "residues" and season is not None
                    else {}
                ),
                "running_hours": round(float((w * (out > 1e-6)).sum())),
                "firm_credit_kw": round(credits.get(pool, 0.0), 3),
                "firm_credit_bound_kw": round(bs.firm_kw_max(fuel, p), 3),
                **({"firm_credit_note": bs.SEASONAL_NO_CREDIT} if fuel.cohorts else {}),
                "collection_usd_t": price_t,
                "consumed_usd_year": round(burnt_t * price_t, 2),
                # a genset sized at zero collects nothing, committed or not
                "committed_usd_year": round(fuel.tonnes_a_year * price_t, 2)
                if float(kw) > BUILT_KW
                else 0.0,
                # the cap on any year's consumed fuel: what was burnt and what is left, from the
                # fuel's own tonnes, never the display tonnes
                "collectable_usd_year": round(
                    collectable_t(fuel, burnt_t, season if pool == "residues" else None) * price_t,
                    2,
                ),
                "source": fuel.source,
            }
        )
    consumed = sum(float(r.get("consumed_usd_year", 0.0)) for r in gensets)
    whole = sum(float(r.get("committed_usd_year", 0.0)) for r in gensets)
    return {
        **({"season": season} if season is not None else {}),
        # with the limit on, what is modelled, never "seasonal availability not modelled"
        "screen": bs.SCREEN if season is None else bs.SCREEN_SEASONAL,
        "firm": bs.FIRM,
        "conversion": bs.CONVERSION,
        "package": bs.PACKAGE,
        "mgpy": bs.MGPY if season is None else f"{bs.MGPY}. {bs.MGPY_SEASONAL}",
        "note": bi.note,
        "attributions": [dict(a) for a in bi.attributions],
        "gensets": gensets,
        "kw": round(float(sum(full.sol.capped_kw)), 3),
        "procurement": {
            "case": "committed" if committed else "consumed",
            "sized_on": bs.CONSUMED,
            "consumed_usd_year": round(consumed, 2),
            "committed_usd_year": round(whole, 2),
            "committed_extra_npc_usd": round(
                (whole - consumed) * annuity(money.rate, money.years), 2
            ),
            "note": bs.COMMITTED if committed else bs.CONSUMED,
        },
    }


def expired_t(season: Mapping[str, Any] | None, fuel: bs.BiomassFuel) -> float:
    """The residue that expired in the year, t, with the seasonal limit computed; else 0."""
    if season is None or season.get("status") != "computed":
        return 0.0
    return sum(float(c["expired_kwh"]) for c in season["cohorts"]) * fuel.kg_per_kwh / 1000


def collectable_t(fuel: bs.BiomassFuel, burnt_t: float, season: Mapping[str, Any] | None) -> float:
    """A genset's whole year of collectable fuel, t: what it burnt and what is left, the year's
    fuel less what expired, at full precision (the cap `consumed_by_year` applies)."""
    return burnt_t + max(fuel.tonnes_a_year - burnt_t - expired_t(season, fuel), 0.0)


def _season_fuel(season: Mapping[str, Any], fuel: bs.BiomassFuel, burnt_t: float) -> dict[str, Any]:
    """The gasifier row's fuel with the seasonal residue limit computed: the residue that expired is
    not left. What is left is the year's residue neither burnt nor expired, what the store carries
    out less what it carried in, zero in the steady year."""
    if season.get("status") != "computed":
        return {}
    expired = expired_t(season, fuel)
    return {
        "fuel_left_t": round(max(fuel.tonnes_a_year - burnt_t - expired, 0.0), 3),
        "fuel_expired_t": round(expired, 3),
        "fuel_left_note": "the year's residue neither burnt nor expired: what the store "
        "carries out at 31 December less what it carried in at 1 January",
    }


def biomass_season(full: Sizing, fuel: bs.BiomassFuel | None) -> dict[str, Any] | None:
    """The seasonal residue limit's record, or None with it off: each cohort's release and expiry,
    what the gasifier burnt of it and what expired, the gasifier's burn by month, and the
    chronological replay of every cohort's stock from the full year's daily withdrawals (no stock
    below zero, and the gasifier's output each day its cohorts' withdrawals, else the replay fails
    with its reason). With no cohort dated, or on representative days, it is not evaluated with its
    reason. Every kWh is at full precision."""
    if fuel is None or not seasonal_fuel(fuel):
        return None
    base: dict[str, Any] = {
        "case": bs.SEASONAL,
        "opening": fuel.opening,
        "loss": "the zero-loss scenario (D): no storage loss rate is researched",
        "dung": bs.DUNG_ANNUAL,
        "kwh_year": float(sum(c.kwh for c in fuel.cohorts)),
        **(
            {
                "not_evaluated": [
                    {"crop": r.crop, "residue_t": r.residue_t, "kwh": r.kwh, "reason": r.reason}
                    for r in fuel.left_out
                ]
            }
            if fuel.left_out
            else {}
        ),
    }
    dates = [
        {"crop": c.crop, "released": c.released, "expires": c.expires, "kwh": c.kwh}
        for c in fuel.cohorts
    ]
    if not fuel.cohorts:
        return {
            **base,
            "status": "not_evaluated",
            "reason": fuel.season_reason or "no residue cohort has a checked GGCMI date",
            "note": bs.SEASONAL_NONE,
            "cohorts": [],
        }
    use = full.sol.cohort_use
    if len(use) != len(fuel.cohorts):
        return {**base, "status": "not_evaluated", "note": bs.SEASONAL_DAYS, "cohorts": dates}
    pools = _by_pool(full)
    out = pools["residues"][2] if "residues" in pools else np.zeros(fs.DAYS * 24)
    w = np.asarray(full.weights, dtype=np.float64)
    generated = (w * out).reshape(-1, 24).sum(axis=1) if len(out) % 24 == 0 else out
    try:
        rows = fs.ledger(
            [(c.kwh, c.release, c.usable) for c in fuel.cohorts],
            use,
            fuel.opening,
            generated=generated,
        )
    except fs.ReplayError as e:
        return {
            **base,
            "status": "failed",
            "reason": str(e),
            "note": f"{bs.SEASONAL_FAILED} failed its check: {e}",
            "cohorts": dates,
        }
    daily = np.sum(np.vstack(use), axis=0)
    months = np.cumsum([0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
    return {
        **base,
        "status": "computed",
        "cohorts": [
            {
                "crop": c.crop,
                "released": c.released,
                "expires": c.expires,
                "kwh": c.kwh,
                "burnt_kwh": r["given"],
                "expired_kwh": r["expired"],
                "carried_in_kwh": r["opening"],
                "carried_out_kwh": r["closing"],
            }
            for c, r in zip(fuel.cohorts, rows, strict=True)
        ],
        "burnt_by_month_kwh": [float(daily[months[m] : months[m + 1]].sum()) for m in range(12)],
        "replay": {
            "outside_kwh": float(sum(r["outside"] for r in rows)),
            "tolerance_kwh": fs.REPLAY_TOLERANCE_KWH,
            "tolerance_basis": fs.REPLAY_TOLERANCE_BASIS,
            "note": "each cohort's stock replayed day by day from the full year's withdrawals: "
            "none drawn before its release or after its expiry, none below zero, and the "
            "gasifier's output each day equal to its cohorts' withdrawals",
        },
        # the results the representative days give, labelled (point 5): they carry the
        # cohorts' annual total, not this limit (run_supply names the ones the run made)
        "representative_days": {
            "results": list(bs.SEASONAL_REPRESENTATIVE_RESULTS),
            "note": bs.SEASONAL_REPRESENTATIVE,
        },
    }


def _complete(r: SupplyResult) -> float:
    """A branch's whole net present cost: the system and the lost-load valuation, as the LP
    minimises them."""
    return float(r.npc["total"].value) + float(r.npc["lost_load_penalty"].value)  # type: ignore[arg-type]


TIE_NPC_BASIS = (
    "the hardware (cable, poles, transformers) with block 6's soft-cost "
    "markup and a line row priced as a sourced installed total without it, as block 8 "
    "prices it; the cable's life and the network's O&M share (the "
    "catalogue's life_cable and om_network rows)"
)


def priced_rated_tie(
    distance_m: float,
    power_kw: float,
    inp: SupplyInputs,
    p: Mapping[str, Any],
    pr: Prices,
    money: Money,
) -> tuple[dict[str, Any], float]:
    """The tie rated from the power it sends: its capex (`tie_capex`) bought again at the cable's
    life with the network's O&M a year; its record and its NPC. Wind's tie and hydro's tie to the
    power house are priced so."""
    r, n = money.rate, money.years
    af = annuity(r, n)
    cat = inp.catalogue
    tie = tl.rated_tie(distance_m, power_kw, cat, ws.tie_rules(p), basis=ws.TIE_BASIS)
    if tie["kind"] == "none":
        return {**tie, "npc_usd": 0.0}, 0.0
    life = cat["life_cable"].value("central") if "life_cable" in cat else 30.0
    om = cat["om_network"].value("central") / 100.0 if "om_network" in cat else 0.02
    capex = tie_capex(tie, pr.markup, installed_markup(cat, pr))
    tie_npc = capex * (replacement_factor(life, n, r) + om * af)
    return {
        **tie,
        "block6_capex_usd": round(capex, 2),
        "npc_usd": round(tie_npc, 2),
        "npc_basis": TIE_NPC_BASIS,
    }, tie_npc


# a side case's search seconds, carried out of its record into timings.json (never the output)
SEARCH_SECONDS = "_search_s"


def search_seconds(rec: dict[str, Any]) -> dict[str, float]:
    """Pop each side case's search seconds out of the wind record, for timings.json, so the
    output keeps its bytes from one machine to the next."""
    out: dict[str, float] = {}
    for key, name in (
        ("optimistic", "wind_search_windiest_s"),
        ("low_price", "wind_search_low_price_s"),
    ):
        side = rec.get(key)
        if isinstance(side, dict) and SEARCH_SECONDS in side:
            out[name] = round(float(side.pop(SEARCH_SECONDS)), 3)
    return out


def _side_run(inp: SupplyInputs, case: ws.WindCase, low: bool = False) -> SupplyResult:
    """A side case's run (the optimistic case, the low-price sensitivity): `case` searched
    and sized on the run's inputs, the sizes and the energy only, no sensitivities."""
    wi = inp.wind
    assert wi is not None
    return run_supply(
        replace(
            inp,
            wind=ws.WindInputs(default=case, optimistic=None, atlas=wi.atlas),
            wind_held=None,
            wind_low_price=low,
            critical_by_year=None,
            ecooking=None,
            lite=True,
            wind_sides_only=False,
        )
    )


def _optimistic(
    inp: SupplyInputs,
    p: Mapping[str, Any],
    pr: Prices,
    money: Money,
    result: SupplyResult,
    served: float,
) -> dict[str, Any]:
    """The search's choice is the case's; each branch's NPC is its own run on the run's inputs (the
    sizes and the energy, no sensitivities), so the default case is never touched. None built buys
    no tie, and the record says what one machine of the smallest passing class would need."""
    wi = inp.wind
    assert wi is not None
    assert wi.optimistic is not None
    case = wi.optimistic
    af = annuity(money.rate, money.years)
    on = _side_run(inp, case)
    if on.status != "computed":
        return {
            "label": ws.OPTIMISTIC,
            "status": "not_evaluated",
            "note": f"the windiest cell's run did not solve: {on.status}",
        }
    chosen_rec = on.wind.get("default", {})
    units = int(chosen_rec.get("units") or 0)
    wind_kw = float(chosen_rec.get("kw") or 0.0)
    buys = units > 0
    tie, tie_npc = priced_rated_tie(case.distance_m, wind_kw, inp, p, pr, money)
    if not buys:
        off, off_from = on, "the windiest cell's zero case, none built"
    elif wi.default is None or not wi.default.classes:
        off, off_from = result, "the run's own sizing (no wind passes at the plot)"
    else:
        off = run_supply(
            replace(
                inp,
                wind=None,
                wind_held=None,
                critical_by_year=None,
                ecooking=None,
                lite=True,
                wind_sides_only=False,
            )
        )
        off_from = "sized again with no wind"
    if off.status != "computed":
        return {
            "label": ws.OPTIMISTIC,
            "status": "not_evaluated",
            "note": f"the no-wind branch did not solve: {off.status}",
        }
    on_npc = _complete(on) + tie_npc
    off_npc = _complete(off)
    chosen = on if buys else off
    on_served = float(on.energy_kwh["served"].value)  # type: ignore[arg-type]
    total = float(chosen.npc["total"].value) + (tie_npc if buys else 0.0)  # type: ignore[arg-type]
    chosen_served = on_served if buys else float(off.energy_kwh["served"].value)  # type: ignore[arg-type]
    sizes = {
        k: float(chosen.sizes[k].value)  # type: ignore[arg-type]
        for k in ("pv_kwp", "battery_kwh_usable", "battery_inverter_kw", "genset_kw")
    }
    sizes["wind_kw"] = wind_kw if buys else 0.0
    out: dict[str, Any] = {
        "label": ws.OPTIMISTIC,
        "status": "computed",
        "placement": case.placement,
        "distance_m": round(case.distance_m, 1),
        "tie_line": tie,
        "branches": [
            {"branch": "no wind", "npc_usd": round(off_npc, 2), "from": off_from},
            {
                "branch": "wind at the windiest cell with its tie line",
                "status": "built" if buys else "none_built",
                "npc_usd": round(on_npc, 2) if buys else None,
                "plant_npc_usd": round(_complete(on), 2) if buys else None,
                "tie_npc_usd": round(tie_npc, 2) if buys else None,
                "turbine_class": chosen_rec.get("turbine_class"),
                "units": units,
                "wind_kw": round(wind_kw, 3),
            },
        ],
        "chosen": "wind" if buys else "no wind",
        "chosen_basis": ws.CHOSEN_BASIS,
        "turbine_class": chosen_rec.get("turbine_class"),
        "units": units,
        "classes": chosen_rec.get("classes", []),
        "search": chosen_rec.get("search", {}),
        "sizes": {k: round(v, 3) for k, v in sizes.items()},
        "npc_usd": round(total, 2),
        "lcoe_usd_kwh": round(total / max(af * chosen_served, 1e-9), 6),
        "energy_kwh": (
            {
                k: on.energy_kwh[k].value
                for k in ("wind_available", "wind_used", "wind_curtailed", "pv_used", "genset")
            }
            if buys
            else {}
        ),
        "note": "a case beside the run's sizing, never its sizing: blocks 8 and 9, the headline "
        "and the default columns read the default case",
        # The tie's scope, beside the case it prices
        "tie_scope": ws.TIE_SCOPE,
        SEARCH_SECONDS: float(on.timings.get("wind_search_s", 0.0)),
    }
    if not buys:
        smallest = min(case.classes, key=lambda c: (c.rated_kw, c.name))
        one, _ = priced_rated_tie(case.distance_m, smallest.rated_kw, inp, p, pr, money)
        out["none_built"] = {
            "smallest_class": smallest.name,
            "one_machine_tie": one,
            "text": ws.none_built_text(float(one["block6_capex_usd"])),
        }
    return out


def _low_price(inp: SupplyInputs, result: SupplyResult) -> dict[str, Any]:
    """The low-price sensitivity: the plot's case searched again with every class at the catalogue's
    legacy equipment centre, by the same whole-machine rule, beside the run and never its sizing."""
    wi = inp.wind
    assert wi is not None
    assert wi.default is not None
    low = _side_run(inp, wi.default, low=True)
    if low.status != "computed":
        return {
            "label": ws.LOW_PRICE,
            "status": "not_evaluated",
            "note": f"the low-price run did not solve: {low.status}",
        }
    d = low.wind.get("default", {})
    return {
        "label": ws.LOW_PRICE,
        "status": "computed",
        "basis": ws.LOW_PRICE_BASIS,
        "price_usd_kw": float(inp.catalogue["wind_small"].value("central")),
        "built": int(d.get("units") or 0) > 0,
        "turbine_class": d.get("turbine_class"),
        "units": int(d.get("units") or 0),
        "wind_kw": float(d.get("kw") or 0.0),
        "npc_usd": round(_complete(low), 2),
        "run_npc_usd": round(_complete(result), 2),
        "search": d.get("search", {}),
        "note": "beside the run, never its sizing: blocks 8 and 9, the headline and the default "
        "columns read the class prices",
        SEARCH_SECONDS: float(low.timings.get("wind_search_s", 0.0)),
    }


# ------------------------------------------------------ wind's machines


def _fixed_point(
    rl: np.ndarray,
    rc: np.ndarray,
    rw: np.ndarray,
    pr: Prices,
    money: Money,
    p: Mapping[str, Any],
    config: SupplyConfig,
    fk: float | None,
    wind: tuple[lp.WindColumn, ...],
    cap: tuple[lp.CappedGenerator, ...],
    hydro: tuple[lp.WindColumn, ...],
    hkw: tuple[float, ...],
) -> tuple[Sizing, Lifetimes, list[dict[str, float]]]:
    """The lifetime fixed point on representative days: the last sizing, the lifetimes it
    implies, and each pass's lifetimes."""
    life = Lifetimes(
        battery_years=pr.battery_calendar, genset_years=float(p["genset_max_life_years"])
    )
    passes: list[dict[str, float]] = []
    c: Sizing | None = None
    for _ in range(max(int(p["lifetime_iterations"]), 1)):
        c = _solve(
            rl,
            rc,
            rw,
            pr,
            life,
            money,
            p,
            config,
            floor_kw=fk,
            wind=wind,
            capped=cap,
            hydro=hydro,
            hydro_kw=hkw,
        )
        new = _lifetimes(c, pr, p)
        passes.append(
            {
                "battery_years": round(life.battery_years, 3),
                "genset_years": round(life.genset_years, 3),
            }
        )
        done = (
            abs(new.battery_years - life.battery_years) < 0.25
            and abs(new.genset_years - life.genset_years) < 0.25
        )
        life = new
        if done:
            break
    assert c is not None
    return c, life, passes


def wind_plan(
    inp: SupplyInputs,
    p: Mapping[str, Any],
    pr: Prices,
    money: Money,
    config: SupplyConfig,
    load: np.ndarray,
    cf: np.ndarray,
    fk: float | None,
    cap: tuple[lp.CappedGenerator, ...],
    hydro_full: tuple[lp.WindColumn, ...],
    hkw: tuple[float, ...],
    every_count: bool = False,
) -> tuple[WindHeld, float]:
    """The whole-machine search for the case handed in as `wind.default`: one class at a time at its
    own price, zero shared, each count the cap admits held at that count, on the representative days
    and at the zero case's lifetimes, so every candidate is the same LP with the wind held. Ranked
    on the LP's own objective plus the tie at the windiest cell; with whole generators on the
    ranking reads the replayed cost, so neither ground holds and every count is solved. The chosen
    machines, and the seconds the search took (for timings.json).

    With `every_count`, the search the correction asked for: whole units as the run has them, ranked
    on the replayed cost, every count solved. It runs after the pages, as block 6's background check
    (`wind_check`)."""
    t0 = time.perf_counter()
    # the pages' search solves its candidates with the generator continuous
    ps = p if every_count else {**p, "genset_units": False}
    wi = inp.wind
    assert wi is not None
    assert wi.default is not None
    case = wi.default
    low = inp.wind_low_price
    priced = [(c, *class_price(inp.catalogue, p, pr, money, c.rated_kw, low)) for c in case.classes]
    cols = tuple(
        lp.WindColumn(c.name, np.asarray(c.profile, dtype=np.float64), npc) for c, _, npc in priced
    )
    k = int(p["representative_days"])
    rl, rc, rw, rcols = _days(load, cf, cols + hydro_full, k)
    rwind, rhydro = rcols[: len(cols)], rcols[len(cols) :]
    _, life, _ = _fixed_point(rl, rc, rw, pr, money, ps, config, fk, (), cap, rhydro, hkw)
    solves = 0

    def solve(wind: tuple[lp.WindColumn, ...]) -> Sizing:
        nonlocal solves
        solves += 1
        return _solve(
            rl,
            rc,
            rw,
            pr,
            life,
            money,
            ps,
            config,
            floor_kw=fk,
            wind=wind,
            capped=cap,
            hydro=rhydro,
            hydro_kw=hkw,
        )

    def rank(x: Sizing) -> float:
        return replayed_npc(x, money, ps) if x.sol.status == "Optimal" else math.inf

    windiest = case.placement == "windiest"

    def step(kw: float) -> float:
        if not windiest:
            return 0.0
        return priced_rated_tie(case.distance_m, kw, inp, p, pr, money)[1]

    zero = solve(())
    zero_usd = rank(zero)
    lp_ranking = not bool(ps["genset_units"])  # both grounds hold on the LP's own objective
    cap_kw = float(p["wind_max_kw"])
    best, best_kw = zero_usd, 0.0
    found: list[tuple[ws.WindClass, float, float, wu.Search]] = []
    relaxed = [
        (c, price, npc, col, solve((col,)))
        for (c, price, npc), col in zip(priced, rwind, strict=True)
    ]
    for c, price, npc, col, r in sorted(relaxed, key=lambda t: (rank(t[4]), t[0].rated_kw)):
        sizes = [c.rated_kw * n for n in range(1, int(cap_kw / c.rated_kw + 1e-9) + 1)]

        def fixed(kw: float, col: lp.WindColumn = col) -> float:
            return rank(solve((replace(col, held_kw=kw),)))

        ok = r.sol.status == "Optimal"
        grounds = lp_ranking and ok and not inp.wind_exhaustive
        search = wu.search(
            sizes,
            fixed,
            step,
            zero_usd=zero_usd,
            bound_usd=rank(r) if grounds else None,
            relaxed_kw=float(r.sol.wind_kw[0]) if ok else 0.0,
            convex=grounds,
            best_usd=best,
            best_kw=best_kw,
        )
        # the best so far, ties to fewer kW
        cand = search.best
        if cand.cost_usd is not None and wu.rank_key(cand) < (round(best, wu.CENT), best_kw):
            best, best_kw = float(cand.cost_usd), float(cand.kw)
        found.append((c, price, npc, search))
    pool = [(None, 0.0, 0.0, wu.Candidate(0, 0.0, 0.0, zero_usd, "zero"))] + [
        (c, price, npc, cand) for c, price, npc, srch in found for cand in srch.candidates[1:]
    ]
    win = min(
        (t for t in pool if t[3].cost_usd is not None),
        key=lambda t: wu.rank_key(t[3]),
    )
    w_cls, w_price, w_npc, w_cand = win
    record: dict[str, Any] = {
        "placement": case.placement,
        "basis": ws.SEARCH,
        "resolution": "representative days",
        "ranking": ws.RANK_LP if lp_ranking else ws.RANK_REPLAY,
        "lifetimes": {
            "battery_years": round(life.battery_years, 3),
            "genset_years": round(life.genset_years, 3),
            "basis": "the zero case's lifetime fixed point, for every candidate",
        },
        "zero_usd": None if not math.isfinite(zero_usd) else round(zero_usd, 2),
        "classes": [
            {
                "turbine_class": c.name,
                "rated_kw": c.rated_kw,
                "price_usd_kw": round(price, 2),
                "npc_per_kw": round(npc, 4),
                "relaxed_kw": round(srch.relaxed_kw, 3),
                "bound_usd": None if srch.bound_usd is None else round(srch.bound_usd, 2),
                "admissible": len(srch.candidates) - 1,
                "solved": srch.solves,
                "candidates": [x.record() for x in srch.candidates[1:]],
            }
            for c, price, npc, srch in found
        ],
        "grounds": dict(wu.GROUNDS),
        "solves": solves,
        "chosen": {
            "turbine_class": None if w_cls is None else w_cls.name,
            "units": w_cand.units,
            "kw": round(w_cand.kw, 3),
            "cost_usd": None if w_cand.cost_usd is None else round(w_cand.cost_usd, 2),
            "status": "built" if w_cand.units > 0 else "none_built",
        },
    }
    held = WindHeld(
        turbine_class=None if w_cls is None else w_cls.name,
        rated_kw=0.0 if w_cls is None else w_cls.rated_kw,
        units=w_cand.units,
        price_usd_kw=w_price,
        npc_per_kw=w_npc,
        record=record,
    )
    return held, time.perf_counter() - t0


BIOMASS_SEARCH = (
    "each route the reading found is bought as none or one whole unit from a table of "
    "commercial unit sizes. On the pages each combination is held on the representative days "
    "at the zero case's lifetimes with the generator continuous and ranked on the LP's own "
    "objective with "
    "no store, so the shared count search's two grounds, a bound and convexity, skip the sizes "
    "that cannot win (`ranking`, `grounds`), and the smallest unit of each route is always "
    "solved. The pages keep the days' cheapest units, size the run on the full year holding "
    "them and price the chosen gasifier's store from the run's own dispatch. The check after "
    "the pages, or `biomass_search_whole_units` on, runs the same "
    "search with whole generator units, where its two grounds are not proved, so it is a limited "
    "search (`search`), ranks on the replayed cost and, on the full year, "
    "solves again the best combination with no gasifier, the best with one, the best two "
    "overall and the smallest gasifier feasible on the days, each with the store its own "
    "dispatch fills; the lowest complete cost with the loose store wins, ties to fewer kW"
)


def has_biomass_fuel(inp: SupplyInputs) -> bool:
    """A biomass fuel the reading found, which the run can build on."""
    return inp.biomass is not None and any(float(f.budget_kwh) > 0 for f in inp.biomass.fuels)


def printed_version(inp: SupplyInputs) -> str:
    """A run whose full year's chosen solve failed prints the same (`_run_supply`): the rule can
    move it, and every run has printed at least block6/37 since. It is block6/41 with a hydro scheme
    to size, whose bill is the provisional curve's, before all of them."""
    if inp.hydro is not None and inp.hydro.schemes:
        return HYDRO_OUTPUT_VERSION
    if has_biomass_fuel(inp) or (inp.biomass is not None and inp.wind is not None):
        return BIOMASS_OUTPUT_VERSION
    if inp.wind is not None and (inp.wind.default is not None or inp.wind.optimistic is not None):
        return TIE_OUTPUT_VERSION
    if inp.wind is not None:
        return WIND_OUTPUT_VERSION
    return OFF_OUTPUT_VERSION


def store_npc(s: st.Store, pr: Prices, money: Money) -> float:
    """A store's net present cost: the shed bought once at block 6's soft-cost markup (D: its
    life at least the project's, no O&M), and the baling of every dry tonne burnt a year."""
    return s.usd["shed"] * pr.markup + s.baling_usd_year * annuity(money.rate, money.years)


def store_bought(s: st.Store, pr: Prices, money: Money) -> dict[str, Any]:
    """The store the run buys, as block 8 bills it: the loose shed's gross m2 at its rate a m2
    (before installation labour and tax, which block 8 adds), bought once, no O&M (D)."""
    shed = st.FORMS["shed"]
    return {
        "form": shed.name,
        "stored": s.stored,
        "area_m2": int(s.area_m2["shed"]),
        "usd_m2": shed.usd_m2,
        "usd": round(s.usd["shed"], 2),
        "npc_usd": round(store_npc(s, pr, money), 2),
        "markup": round(pr.markup, 6),
        "basis": "the loose store the chosen gasifier's own full-year dispatch fills, in an "
        "open-sided roofed shed (2 m stack, 60% of the floor), bought once with no O&M (D), "
        "provisional",
    }


def biomass_store(
    x: Sizing, inp: SupplyInputs, kw: float
) -> tuple[st.Store | None, st.Store | None, str | None]:
    """The loose and baled stores a full-year candidate buys for its gasifier at `kw`, from its own
    cohort draws, or the reason they are not evaluated: no gasifier buys none; no dated cohort (the
    seasonal residue limit off) leaves no ledger to read; a missing density or dry mass leaves it
    not evaluated, never a default."""
    if kw <= 0:
        zero = st.store(0.0, (), np.zeros((0, fs.DAYS)), 1.0, 0.0)
        return zero, st.store(0.0, (), np.zeros((0, fs.DAYS)), 1.0, 0.0, "baled"), None
    fuel = next(
        (f for f in (inp.biomass.fuels if inp.biomass else ()) if f.pool == "residues"), None
    )
    if fuel is None or not fuel.cohorts:
        return None, None, st.NO_LEDGER
    use = x.sol.cohort_use
    if len(use) != len(fuel.cohorts):
        return None, None, st.DAYS_NOT_EVALUATED
    cohorts = [(c.kwh, c.release, c.usable) for c in fuel.cohorts]
    crops = [c.crop for c in fuel.cohorts]
    burnt = float(sum(float(np.asarray(u).sum()) for u in use))
    try:
        stock = st.plant_bound_kwh(cohorts, use, fuel.opening)
        loose = st.store(kw, crops, stock, fuel.kg_per_kwh, burnt, "loose")
        baled = st.store(kw, crops, stock, fuel.kg_per_kwh, burnt, "baled")
    except st.StoreError as e:
        return None, None, str(e)
    return loose, baled, None


BIOMASS_RANK_LP = (
    "the LP's own objective with the generator continuous, no store, on the days; with the "
    "loose store on the full year: both grounds hold on the days"
)
BIOMASS_RANK_REPLAY = (
    "the replayed cost with whole generator units, no store, on the days; with the loose store "
    "on the full year; the sizes searched on the shared count search's two grounds, which are "
    "not proved here (`search`)"
)
BIOMASS_SEARCH_SCOPE = {
    "limited": (
        "a limited search: with whole generator units the diesel bank is chosen again for each "
        "combination, so neither of the two grounds the search skips sizes on is proved, and a "
        "size they skipped could cost less. The smallest unit of each route feasible on the "
        "days is always solved and always reaches the full year"
    ),
    "on_both_grounds": (
        "every size the search skipped is skipped on a ground that holds on the LP's own "
        "objective with the generator continuous"
    ),
}


def _at(
    cost_of: Callable[[Mapping[str, float]], float], outer: str, g: float, inner: str, kw: float
) -> float:
    return cost_of({outer: g, inner: kw})


def _biomass_every(
    pools: Sequence[str],
    sizes: Mapping[str, Sequence[float]],
    cost_of: Callable[[Mapping[str, float]], float],
) -> list[tuple[dict[str, float], float | None, str]]:
    """Every combination of the routes' sizes solved, the brute force the pruned search is tested
    against."""
    combos: list[dict[str, float]] = [{}]
    for pool in pools:
        combos = [{**c, pool: kw} for c in combos for kw in sizes[pool]]
    return [(c, cost_of(c), "zero" if not any(c.values()) else "solved") for c in combos]


def fully_priced(e: Mapping[str, Any]) -> float | None:
    """A full-year candidate's complete cost: with a gasifier, its loose store priced and complete;
    with none, its no-store cost; None where it cannot be priced in full."""
    if float(e["combo"].get("residues", 0.0)) > 0:
        if e.get("loose_usd") is None or not e.get("complete"):
            return None
        return float(e["loose_usd"])
    return float(e["no_store_usd"])


def smallest_feasible(
    pool: str,
    sizes: Sequence[float],
    zero_combo: Mapping[str, float],
    tried: list[tuple[dict[str, float], float | None, str]],
    cost_of: Callable[[Mapping[str, float]], float],
) -> None:
    """The route's smallest unit feasible on the days, the others at zero, always solved, so each
    label rests on a solved case and the full year's candidates always hold it (20 kWe never
    reached the full year). Up the table from the smallest unit, each size the grounds skipped is
    solved, until one is feasible."""
    for kw in sizes:
        if kw <= 0:
            continue
        combo = {**zero_combo, pool: kw}
        known = next((u for c, u, _ in tried if c == combo), None)
        if known is None:
            known = cost_of(combo)
            tried[:] = [t for t in tried if t[0] != combo]
            tried.append((combo, known, "solved"))
        if math.isfinite(known):
            return


def _biomass_pruned(
    pools: Sequence[str],
    sizes: Mapping[str, Sequence[float]],
    cap: tuple[lp.CappedGenerator, ...],
    relaxed: Sizing,
    cost_of: Callable[[Mapping[str, float]], float],
    days: Callable[[tuple[lp.CappedGenerator, ...]], Sizing],
    rank: Callable[[Sizing], float],
) -> list[tuple[dict[str, float], float | None, str]]:
    """E3: the pages' biomass search on the shared count search's two grounds (`block6/
    units.py`), the generator continuous so the ranking is the LP's own objective. One route
    alone is one search. With two, the gasifier's sizes (zero included) are the outer loop:
    each size is skipped on the bound of its own relaxation, the biogas plant free (the least
    any combination with that gasifier can cost), and otherwise the biogas plant's sizes are
    searched within it on both grounds. Each candidate with its cost, None where a ground
    skipped it, and the ground."""
    zero = dict.fromkeys(pools, 0.0)
    zero_usd = cost_of(zero)
    out: list[tuple[dict[str, float], float | None, str]] = [(dict(zero), zero_usd, "zero")]
    ok = relaxed.sol.status == "Optimal"
    if len(pools) == 1:
        (pool,) = pools
        found = wu.search(
            list(sizes[pool][1:]),
            lambda kw: cost_of({pool: kw}),
            lambda kw: 0.0,
            zero_usd=zero_usd,
            bound_usd=rank(relaxed) if ok else None,
            relaxed_kw=float(relaxed.sol.capped_kw[0]) if ok else 0.0,
            convex=ok,
            units=[1] * len(sizes[pool][1:]),
        )
        out += [({pool: c.kw}, c.cost_usd, c.ground) for c in found.candidates[1:]]
        return out
    outer = "residues" if "residues" in pools else pools[0]
    inner = next(q for q in pools if q != outer)
    i_inner = [g.pool for g in cap].index(inner)
    # the best so far and its combination's total kW, ties to fewer kW
    best, best_kw = zero_usd, 0.0

    def better(cost: float, kw: float) -> bool:
        return (round(cost, wu.CENT), kw) < (round(best, wu.CENT), best_kw)

    for g in sizes[outer]:
        relax_g = days(tuple(replace(c, held_kw=g) if c.pool == outer else c for c in cap))
        ok_g = relax_g.sol.status == "Optimal"
        lb = rank(relax_g) if ok_g else math.inf
        rest = [{outer: g, inner: kw} for kw in sizes[inner]]
        lb_c, best_c = round(lb, wu.CENT), round(best, wu.CENT)
        if g > 0 and (lb_c > best_c or (lb_c == best_c and g >= best_kw)):
            out += [(c, None, "bound") for c in rest]
            continue
        base = zero_usd if g == 0 else cost_of({outer: g, inner: 0.0})
        if g > 0:
            out.append(({outer: g, inner: 0.0}, base, "solved"))
        if better(base, float(g)):
            best, best_kw = base, float(g)
        found = wu.search(
            list(sizes[inner][1:]),
            functools.partial(_at, cost_of, outer, g, inner),
            lambda kw: 0.0,
            zero_usd=base,
            bound_usd=lb if ok_g else None,
            relaxed_kw=float(relax_g.sol.capped_kw[i_inner]) if ok_g else 0.0,
            convex=ok_g,
            best_usd=best,
            best_kw=best_kw - float(g),  # the inner search's sizes leave out the gasifier's
            units=[1] * len(sizes[inner][1:]),
        )
        out += [({outer: g, inner: c.kw}, c.cost_usd, c.ground) for c in found.candidates[1:]]
        for c in found.candidates[1:]:
            if c.cost_usd is not None and better(c.cost_usd, float(g) + c.kw):
                best, best_kw = c.cost_usd, float(g) + c.kw
    return out


STORE_FROM_RUN = (
    "priced from the run's own full-year dispatch, holding the units the quick search chose; "
    "the full year's candidates with their stores are compared after the pages"
)


# at most this many full-year candidates solved at once: the run worker has four cores and
# the two lenses' block 6 run side by side
FULL_YEAR_THREADS = 3


def biomass_plan(
    inp: SupplyInputs,
    p: Mapping[str, Any],
    pr: Prices,
    money: Money,
    config: SupplyConfig,
    load: np.ndarray,
    cf: np.ndarray,
    fk: float | None,
    wind_full: tuple[lp.WindColumn, ...],
    hydro_full: tuple[lp.WindColumn, ...],
    hkw: tuple[float, ...],
    whole_units: bool = False,
    full_year_candidates: bool = True,
) -> tuple[BiomassHeld, float]:
    """The whole-unit search for the biomass routes the reading found: zero and each route's table
    sizes, every combination held on the representative days at the zero case's lifetimes and ranked
    on the replayed cost with no store (`BIOMASS_SEARCH`); on the full year the leading combinations
    again, each with its store from its own dispatch, loose (the default), baled (the sensitivity)
    and with none (the diagnostic); the gasifier's and biogas's labels; the chosen units and the
    seconds it took.

    The pages' search solves every candidate with the generator continuous, so the ranking is the
    LP's own objective and the shared count search's two grounds hold (`block6/units.py`), route by
    route: the gasifier's sizes outermost, each bounded by its own relaxation with the biogas plant
    free, and the biogas plant's sizes within it on both grounds; the smallest unit of each route is
    always solved, so every label rests on a solved case. The run is then sized holding the units
    chosen, with whole generator units as the run has them. With `whole_units`, the search the rule
    asks for (point 1): the same count search, the diesel's whole units searched inside each
    combination and the ranking the replayed cost. It runs after the pages, as block 6's background
    check (`biomass_check`): every combination with whole units took 704 s on residues alone
    (`_biomass_every`).

    E3's clock ("the count search moves to the background pass and the page shows the preview
    first"): without `full_year_candidates` the pages keep the days' cheapest units with no store,
    the run is sized on the full year holding them, and the chosen gasifier's store is priced from
    that run's own dispatch (`STORE_FROM_RUN`). The full year's candidates with their stores, which
    decide "fails on storage", run in the background check, which says so where it differs."""
    t0 = time.perf_counter()
    # the pages' search solves its candidates with the generator continuous
    ps = p if whole_units else {**p, "genset_units": False}
    cap = biomass_generators(replace(inp, biomass_held=None), p, pr, money)
    pools = [g.pool for g in cap]
    max_kw = float(p["biomass_max_kw"])
    sizes = {
        pool: [0.0] + [kw for kw in bs.UNITS_KWE.get(pool, ()) if kw <= max_kw + 1e-9]
        for pool in pools
    }
    k = int(p["representative_days"])
    rl, rc, rw, rcols = _days(load, cf, wind_full + hydro_full, k)
    rwind, rhydro = rcols[: len(wind_full)], rcols[len(wind_full) :]
    zero_cap = tuple(replace(g, held_kw=0.0) for g in cap)
    _, life, _ = _fixed_point(rl, rc, rw, pr, money, ps, config, fk, rwind, zero_cap, rhydro, hkw)
    solves = 0

    def held(combo: Mapping[str, float]) -> tuple[lp.CappedGenerator, ...]:
        return tuple(replace(g, held_kw=float(combo.get(g.pool, 0.0))) for g in cap)

    def days(capped: tuple[lp.CappedGenerator, ...]) -> Sizing:
        nonlocal solves
        solves += 1
        return _solve(
            rl,
            rc,
            rw,
            pr,
            life,
            money,
            ps,
            config,
            floor_kw=fk,
            wind=rwind,
            capped=capped,
            hydro=rhydro,
            hydro_kw=hkw,
        )

    def year(capped: tuple[lp.CappedGenerator, ...]) -> Sizing:
        nonlocal solves
        solves += 1
        return _year_solve(capped)

    def _year_solve(capped: tuple[lp.CappedGenerator, ...]) -> Sizing:
        return _solve(
            load,
            cf,
            None,
            pr,
            life,
            money,
            ps,
            config,
            floor_kw=fk,
            wind=wind_full,
            capped=capped,
            hydro=hydro_full,
            hydro_kw=hkw,
        )

    def rank(x: Sizing) -> float:
        return replayed_npc(x, money, ps) if x.sol.status == "Optimal" else math.inf

    relaxed = days(cap)
    relaxed_kw = (
        {g.pool: float(kw) for g, kw in zip(cap, relaxed.sol.capped_kw, strict=True)}
        if relaxed.sol.status == "Optimal"
        else dict.fromkeys(pools, 0.0)
    )
    zero_combo = dict.fromkeys(pools, 0.0)

    def cost_of(combo: Mapping[str, float]) -> float:
        return rank(days(held({**zero_combo, **combo})))

    # every candidate as (units by pool, its cost on the days or None where a ground skipped
    # it, the ground)
    tried = _biomass_pruned(pools, sizes, cap, relaxed, cost_of, days, rank)

    for pool in pools:
        smallest_feasible(pool, sizes[pool], zero_combo, tried, cost_of)
    trials = [(c, u) for c, u, _ in tried if u is not None]

    def key(t: tuple[Mapping[str, float], float]) -> tuple[float, float]:
        return (round(t[1], 2), sum(t[0].values()))

    ordered = sorted(trials, key=key)
    full_year = inp.resolution == "full" and full_year_candidates
    # the pages on the full year, the store comparison left to the background check
    after_pages = inp.resolution == "full" and not full_year_candidates
    picks: list[dict[str, float]] = []
    if full_year:
        gas0 = [t for t in ordered if t[0].get("residues", 0.0) <= 0]
        gas1 = [t for t in ordered if t[0].get("residues", 0.0) > 0]
        # the smallest gasifier feasible on the days always joins the four (point 2)
        feasible = [t for t in gas1 if math.isfinite(t[1])]
        smallest = (
            [min(feasible, key=lambda t: (t[0].get("residues", 0.0), round(t[1], 2)))]
            if feasible
            else []
        )
        for t in (*ordered[:2], *gas0[:1], *gas1[:1], *smallest):
            if t[0] not in picks:
                picks.append(dict(t[0]))
    evaluated: list[dict[str, Any]] = []
    # the full year's candidates are independent LPs, each on one HiGHS thread: solved side by side,
    # the same answers in the same order
    solves += len(picks)
    with ThreadPoolExecutor(max_workers=max(1, min(len(picks), FULL_YEAR_THREADS))) as threads:
        years = list(threads.map(lambda c: _year_solve(held(c)), picks))
    for combo, x in zip(picks, years, strict=True):
        no_store = rank(x)
        loose, baled, why = biomass_store(x, inp, combo.get("residues", 0.0))
        evaluated.append(
            {
                "combo": combo,
                "store": loose,
                "no_store_usd": no_store,
                "loose_usd": None if loose is None else no_store + store_npc(loose, pr, money),
                "baled_usd": None if baled is None else no_store + store_npc(baled, pr, money),
                "loose": None if loose is None else loose.record(),
                "baled": None if baled is None else baled.record(),
                "store_reason": why,
                "complete": loose is not None and loose.complete,
                "baled_complete": baled is not None and baled.complete,
            }
        )
    complete = [e for e in evaluated if e["loose_usd"] is not None and e["complete"]]
    bought: st.Store | None = None
    if complete:
        best = min(complete, key=lambda e: (round(e["loose_usd"], 2), sum(e["combo"].values())))
        chosen = dict(best["combo"])
        bought = best["store"] if chosen.get("residues", 0.0) > 0 else None
    elif full_year and evaluated:
        # no candidate with a gasifier can be priced complete: the best one with none is the
        # design, which buys no store
        none_gas = [e for e in evaluated if e["combo"].get("residues", 0.0) <= 0]
        chosen = dict(min(none_gas or evaluated, key=lambda e: e["no_store_usd"])["combo"])
        if none_gas:
            chosen["residues"] = 0.0
    else:
        days_best = [t for t in ordered if math.isfinite(t[1])] or ordered
        res_fuel = next(
            (f for f in (inp.biomass.fuels if inp.biomass else ()) if f.pool == "residues"), None
        )
        if after_pages and res_fuel is not None and not res_fuel.cohorts:
            # no harvest dates, no ledger to size a store: as on the full year, the run builds
            # no gasifier (the reason `no_ledger` says so)
            days_best = [t for t in days_best if t[0].get("residues", 0.0) <= 0] or days_best
        chosen = dict(days_best[0][0]) if days_best else {}

    def best_of(rows: list[dict[str, Any]], field: str) -> float | None:
        vals = [float(r[field]) for r in rows if r.get(field) is not None]
        return min(vals) if vals else None

    def best_complete(rows: list[dict[str, Any]], field: str, flag: str) -> float | None:
        return best_of([r for r in rows if r.get(flag)], field)

    def least_priced(rows: list[dict[str, Any]]) -> float | None:
        vals = [v for v in (fully_priced(r) for r in rows) if v is not None]
        return min(vals) if vals else None

    labels: dict[str, Any] = {}
    fuels = {f.pool: f for f in (inp.biomass.fuels if inp.biomass else ())}
    for pool in bs.POOLS:
        fuel = fuels.get(pool)
        has_fuel = fuel is not None and float(fuel.budget_kwh) > 0 and pool in pools
        with_pool = [e for e in evaluated if e["combo"].get(pool, 0.0) > 0]
        without = [e for e in evaluated if e["combo"].get(pool, 0.0) <= 0]
        lp_zero = has_fuel and relaxed_kw.get(pool, 0.0) <= 1e-6
        l_none: float | None
        l_baled: float | None
        l_loose: float | None
        zero_usd: float | None
        if full_year and with_pool and without:
            # a combination is priced only in full: with a gasifier, its loose store priced and
            # complete, never its no-store cost in place of a missing store
            zero_usd = least_priced(without)
            l_none = best_of(with_pool, "no_store_usd")
            l_baled = (
                best_complete(with_pool, "baled_usd", "baled_complete")
                if pool == "residues"
                else l_none
            )
            l_loose = (
                best_complete(with_pool, "loose_usd", "complete") if pool == "residues" else l_none
            )
            if pool != "residues":
                # the biogas plant keeps no store of its own, but a combination carrying a gasifier
                # pays the gasifier's loose store on both sides alike
                l_none = l_baled = l_loose = least_priced(with_pool)
        else:
            day_with = [t for t in ordered if t[0].get(pool, 0.0) > 0]
            day_without = [t for t in ordered if t[0].get(pool, 0.0) <= 0]
            zero_usd = day_without[0][1] if day_without else math.inf
            l_none = day_with[0][1] if day_with else None
            # biogas keeps its annual fuel and buys no seasonal store: its cost is its no-store
            # cost (labels 1 and 2 only); the gasifier's store needs the full year
            l_baled = l_loose = l_none if pool != "residues" else None
        if zero_usd is None and has_fuel:
            name, reason = "not_evaluated", None  # no fully priced case without the route
        else:
            name, reason = st.label(
                math.inf if zero_usd is None else zero_usd,
                l_none,
                l_baled,
                l_loose,
                has_fuel,
                lp_zero and l_none is None,
            )
        if pool == "dung" and name not in st.BIOGAS_LABELS:
            name, reason = ("built" if chosen.get(pool, 0.0) > 0 else "fails_before_storage"), None
        if (
            name == "not_evaluated"
            and pool == "residues"
            and fuel is not None
            and not fuel.cohorts
            and not fuel.seasonal
        ):
            # the seasonal residue limit off: no ledger sizes the store, so the full year
            # builds no gasifier where the days can, and the page says why (point 5)
            reason = "no_ledger"
        elif name == "not_evaluated" and pool == "residues" and after_pages and reason is None:
            # the days say the gasifier wins with no store: its store is priced from the run's
            # own dispatch, and the comparison with stores runs after the pages
            reason = "after_pages"
        labels[pool] = {
            "label": name,
            "text": st.AFTER_PAGES_TEXT if reason == "after_pages" else st.LABELS[name],
            **({"reason": reason, "reason_text": st.REASONS[reason]} if reason else {}),
            "lp_zero": bool(lp_zero),
            "relaxed_kw": round(relaxed_kw.get(pool, 0.0), 3),
            "basis": "block 5's reading"
            if not has_fuel
            else "the full year"
            if (full_year and with_pool and without)
            else "the representative days",
            **(
                {"caveat": st.BALED_CAVEAT}
                if pool == "residues"
                and name in ("fails_on_storage", "fails_only_on_loose", "built")
                else {}
            ),
        }

    def money_or_none(v: float | None) -> float | None:
        return None if v is None or not math.isfinite(v) else round(v, 2)

    record: dict[str, Any] = {
        "basis": BIOMASS_SEARCH,
        "units_basis": bs.UNITS_BASIS,
        "store_basis": {
            "densities": st.DENSITY_BASIS,
            "record_streams": {
                "densities_kg_m3": dict(st.RECORD_DENSITY),
                "basis": st.RECORD_STREAMS_BASIS,
            },
            "week": {"days": st.WEEK_DAYS, "tag": "D", "basis": st.WEEK_BASIS},
            "forms": st.FORM_BASIS,
            "markup": round(pr.markup, 6),
            "markup_basis": st.MARKUP_BASIS,
            "baling": st.BALING_BASIS,
            "lp": st.LP_BEFORE_STORE,
        },
        "ranking": BIOMASS_RANK_REPLAY if bool(ps["genset_units"]) else BIOMASS_RANK_LP,
        "grounds": dict(wu.GROUNDS),
        "search": "limited" if bool(ps["genset_units"]) else "on_both_grounds",
        "search_basis": BIOMASS_SEARCH_SCOPE[
            "limited" if bool(ps["genset_units"]) else "on_both_grounds"
        ],
        "resolution": "the full year" if full_year else "the representative days",
        "lifetimes": {
            "battery_years": round(life.battery_years, 3),
            "genset_years": round(life.genset_years, 3),
            "basis": "the zero case's lifetime fixed point, for every candidate",
        },
        "sizes_kwe": {pool: sizes[pool][1:] for pool in pools},
        "relaxed_kw": {pool: round(v, 3) for pool, v in relaxed_kw.items()},
        "days": [
            {"kw": dict(c), "no_store_usd": money_or_none(u), "ground": g}
            for c, u, g in sorted(
                tried,
                key=lambda t: (
                    t[1] is None,
                    round(t[1], 2) if t[1] is not None and math.isfinite(t[1]) else math.inf,
                    sum(t[0].values()),
                ),
            )
        ],
        "full_year": [
            {
                "kw": dict(e["combo"]),
                "no_store_usd": money_or_none(e["no_store_usd"]),
                "loose_usd": money_or_none(e["loose_usd"]),
                "baled_usd": money_or_none(e["baled_usd"]),
                **({"loose": e["loose"]} if e["loose"] else {}),
                **({"baled": e["baled"]} if e["baled"] else {}),
                **({"store_reason": e["store_reason"]} if e["store_reason"] else {}),
            }
            for e in evaluated
        ],
        **({} if full_year or after_pages else {"store": st.DAYS_NOT_EVALUATED}),
        # on the pages, the chosen gasifier's store is priced from the run's own full-year
        # dispatch once the run is sized holding the units
        **(
            {"store_from_run": STORE_FROM_RUN}
            if after_pages and float(chosen.get("residues", 0.0)) > 0
            else {}
        ),
        **({"full_year_after_pages": True} if after_pages else {}),
        "labels": labels,
        "solves": solves,
        "chosen": {pool: float(chosen.get(pool, 0.0)) for pool in pools},
        # the store the chosen gasifier buys, the loose shed (the central case), which block 8
        # bills; none with no gasifier built
        **({"store_bought": store_bought(bought, pr, money)} if bought is not None else {}),
    }
    return BiomassHeld(kw_by_pool=record["chosen"], record=record), time.perf_counter() - t0


def hydro_markup(cat: Mapping[str, CostRow], pr: Prices) -> float:
    """Block 6's soft-cost markup without its installation share, for the hydro bill, whose rates
    and 12% labour already hold the installation."""
    return pr.markup - cat["installation_labour"].value("central") / 100.0


def _branch_energy(r: SupplyResult) -> dict[str, Any]:
    keys = ("hydro_available", "hydro_used", "hydro_spilled", "pv_used", "genset", "unserved")
    return {k: r.energy_kwh[k].value for k in keys if k in r.energy_kwh}


def _branch_sizes(r: SupplyResult) -> dict[str, Any]:
    keys = ("pv_kwp", "battery_kwh_usable", "battery_inverter_kw", "genset_kw", "hydro_kw")
    return {k: r.sizes[k].value for k in keys if k in r.sizes}


def _plant_kw(r: SupplyResult) -> float:
    """The branch's installed generating capacity, AC, as the flag reads it here: PV inverters,
    gensets, wind, biomass and hydro, the battery inverter left out (D)."""
    keys = ("pv_inverter_kw", "genset_kw", "wind_kw", "gasifier_kw", "biogas_kw", "hydro_kw")
    return float(sum(float(r.sizes[k].value or 0.0) for k in keys if k in r.sizes))


# where the tie starts and ends, written for a reader; its references are in the methods record
TIE_ENDPOINT = (
    "the powerhouse end is the scheme's local board, priced once in the bill, and the tie "
    "ends at the mini-grid power house's bus, where the network starts: the tie prices its "
    "cable, poles and transformers only, each charged once"
)


@dataclass(frozen=True)
class Refused:
    """Why a scheme isn't sized, and its state: not evaluated, or one of E7's tie states; a
    refusal at the gate keeps the dry-season rows it was decided on."""

    status: str
    reason: str
    dry: dict[str, Any] | None = None


@dataclass(frozen=True)
class Tied:
    """A scheme's tie to the power house, priced and passed: its record, its NPC, its
    electrics and the daily power that arrives at the bus at the centre share."""

    record: dict[str, Any]
    npc: float
    electrics: dict[str, Any]
    receive: tuple[float, ...]


def _kwh_year(daily_kw: Any) -> float:
    """A daily power series held over each day's 24 hours, as kWh a year (D)."""
    return float(np.sum(np.asarray(daily_kw, dtype=float))) * 24.0


def scheme_tie(
    inp: SupplyInputs,
    p: Mapping[str, Any],
    pr: Prices,
    money: Money,
    scheme: hs.SchemeIn,
    rating_kw: float,
    available: Sequence[float],
) -> Tied | Refused:
    """E7: the scheme's tie from its powerhouse's terminals to the mini-grid power house, rated on
    its maximum simultaneous export (its rating) under the shared rule, priced as wind's rated tie,
    and what arrives each day: `send = min(terminal, limit)`, `receive = max(0, send - losses)`. A
    missing length is "tie not evaluated"; a duty no tie carries is "tie limit failed", with no
    dispatch credit and no solve."""
    hi = inp.hydro
    bus = None if hi is None else hi.bus
    length = hs.tie_length(scheme, bus)
    if isinstance(length, str):
        return Refused("tie_not_evaluated", hs.TIE_NOT_EVALUATED.format(why=length))
    assert bus is not None
    try:
        tie, tie_npc = priced_rated_tie(length, rating_kw, inp, p, pr, money)
        e = tl.electrics(tie, ws.tie_rules(p))
    except ValueError as err:
        return Refused("tie_limit_failed", hs.TIE_LIMIT_FAILED.format(why=str(err)))
    d = tl.deliver(available, e)
    if d["status"] != tl.PASSED:
        why = (
            f"the scheme sends up to {d['required_kw']:,.1f} kW and the tie to the power house "
            f"carries {d['supported_kw']:,.1f} kW ({d['binding']} binds)"
        )
        return Refused("tie_limit_failed", hs.TIE_LIMIT_FAILED.format(why=why))
    sent, got = _kwh_year(d["send"]), _kwh_year(d["receive"])
    record: dict[str, Any] = {
        **tie,
        "basis": hs.TIE_BASIS,
        "endpoint": TIE_ENDPOINT,
        "state": tl.PASSED,
        # the two ends, so the line drawn is the line billed
        "powerhouse": None
        if scheme.powerhouse is None
        else {"lon": round(scheme.powerhouse[0], 6), "lat": round(scheme.powerhouse[1], 6)},
        "bus": {
            "lon": round(bus.lon, 6),
            "lat": round(bus.lat, 6),
            "source": bus.source,
            "note": hs.BUS_MOVED if bus.moved else hs.BUS_PROPOSED,
        },
        **(
            {}
            if bus.earlier is None or scheme.powerhouse is None
            else {"length_earlier_root_m": round(hs.straight_m(scheme.powerhouse, bus.earlier), 1)}
        ),
        "electrics": {k: v for k, v in e.items() if k != "loss_basis"},
        "delivery": {
            "duty_kw": d["duty_kw"],
            "send_limit_kw": d["send_limit_kw"],
            "binding": d["binding"],
            "rating_delivered_kw": round(
                float(np.asarray(tl.deliver([rating_kw], e)["receive"])[0]), 3
            ),
            "sent_kwh_year": round(sent, 1),
            "lost_kwh_year": round(sent - got, 1),
            "received_kwh_year": round(got, 1),
            "loss_basis": e["loss_basis"],
        },
    }
    return Tied(record, tie_npc, e, tuple(float(x) for x in d["receive"]))


def delivered_dry(
    scheme: hs.SchemeIn, e: Mapping[str, Any], gate_kw: float
) -> tuple[dict[str, Any], bool]:
    """E7: the gate's dry-season power at the terminals and at the power house after the tie, at the
    centre share and the looser one. The centre share governs a batch's admission; the looser one is
    a sensitivity. Whether the centre fails."""

    def one(kw: float | None) -> dict[str, Any]:
        if kw is None:
            return {"status": "not_evaluated", "note": hs.DRY_NOT_EVALUATED}
        got = float(np.asarray(tl.deliver([kw], e)["receive"])[0])
        return {
            "status": "computed",
            "terminals_kw": round(kw, 3),
            "delivered_kw": round(got, 3),
            "passes": bool(got >= gate_kw),
        }

    shares = list(scheme.gate_dry_kw) + [None] * (2 - len(scheme.gate_dry_kw))
    centre, looser = one(shares[0]), one(shares[1])
    fails = centre["status"] == "computed" and not centre["passes"]
    rec = {
        "gate_kw": gate_kw,
        "centre": {"share": scheme.share, **centre},
        # the looser share's pass admits nothing: a sensitivity beside the centre's
        "looser": {
            "share": scheme.share_looser,
            **looser,
            "role": "a sensitivity",
            "admits": False,
        },
        "basis": hs.DRY_BASIS,
    }
    if fails:
        kw = float(centre["delivered_kw"])
        rec["outcome"] = (
            hs.GATE_REPORTED.format(kw=kw, gate=gate_kw)
            if scheme.confirmed
            else hs.GATE_FAILED.format(kw=kw, gate=gate_kw)
        )
    return rec, fails


def scheme_costs(
    inp: SupplyInputs,
    p: Mapping[str, Any],
    pr: Prices,
    money: Money,
    scheme: hs.SchemeIn,
) -> tuple[hs.Quantities, hs.Bill, float, float, Tied, dict[str, Any]] | Refused:
    """One scheme's quantities, the bill with block 6's hydro markup and its NPC, and its tie to the
    power house with what arrives and the dry-season power after it; or why the scheme isn't
    sized (outside the cost model's range, inadmissible quantities, a refused bill, the tie not
    evaluated or failed, or an unconfirmed scheme failing the delivered dry-power gate). Every
    refusal comes before any solve."""
    if not scheme.in_cost_range:
        return Refused("not_evaluated", str(scheme.reason))
    q = hs.quantities(scheme, p)
    if isinstance(q, str):
        return Refused("not_evaluated", q)
    b = hs.bill(q, p)
    if not b.evaluated:
        return Refused("not_evaluated", str(b.reason))
    markup = hydro_markup(inp.catalogue, pr)
    bill_npc = hs.npc(b, money.rate, money.years, markup, replacement_factor, annuity)
    tied = scheme_tie(inp, p, pr, money, scheme, scheme.rating_kw, scheme.available_kw)
    if isinstance(tied, Refused):
        return tied
    gate = 5.0 if inp.hydro is None else inp.hydro.gate_dry_kw
    dry, fails = delivered_dry(scheme, tied.electrics, gate)
    if not scheme.confirmed:
        # an unconfirmed scheme is admitted only on a computed, passing dry-season power at the
        # centre share; with none it is not evaluated, apart from a failure. A confirmed scheme may
        # report its dry power not assessed, with no firm credit
        if dry["centre"]["status"] != "computed":
            return Refused(
                "gate_not_evaluated",
                hs.GATE_NOT_EVALUATED.format(share=scheme.share, gate=gate),
                dry=dry,
            )
        if fails:
            return Refused("gate_failed", str(dry["outcome"]), dry=dry)
    return q, b, markup, bill_npc, tied, dry


def hydro_candidate(
    inp: SupplyInputs,
    p: Mapping[str, Any],
    pr: Prices,
    money: Money,
    scheme: hs.SchemeIn,
    off_npc: float,
) -> dict[str, Any]:
    """One scheme held at its rating against no hydro, on complete cost: the plant re-sized around
    it on the run's inputs (the sizes and the energy, no sensitivities) plus its tie line, the bill
    in the plant's NPC as the column's cost. The half-bill case halves the bill and the dedicated
    tie, constants once the scheme is held, so it needs no re-solve. The looser share re-solves
    twice: the same design replayed at 0.33, and the looser share's own design with its own bill.
    The tie's straight length as new track is a separate access sensitivity."""
    head: dict[str, Any] = {
        "reach_id": scheme.reach_id,
        "confirmed": scheme.confirmed,
        "label": scheme.label if scheme.confirmed else f"{hs.UNCONFIRMED}: {scheme.label}",
        "rating_kw": round(scheme.rating_kw, 3),
        "rating_kw_beside": {k: round(v, 3) for k, v in scheme.rating_kw_beside.items()},
        "efficiency": scheme.efficiency,
        "gross_head_m": round(scheme.gross_head_m, 3),
        "head_source": scheme.head_source,
        "design_flow_m3s": round(scheme.design_flow_m3s, 6),
        "design_source": scheme.design_source,
        "natural_source": scheme.natural_source,
        "natural_label": scheme.natural_label,
        "abstraction_tested": scheme.abstraction_tested,
        "take_exceeds_allowance": scheme.take_exceeds_allowance,
        **({"abstraction_note": scheme.abstraction_note} if scheme.abstraction_note else {}),
        "share": scheme.share,
        "share_looser": scheme.share_looser,
        "shadow_outcome": scheme.shadow_outcome,
    }
    costs = scheme_costs(inp, p, pr, money, scheme)
    if isinstance(costs, Refused):
        return {
            **head,
            "status": costs.status,
            "reason": costs.reason,
            **({} if costs.dry is None else {"dry": costs.dry}),
        }
    q, b, markup, bill_npc, tied, dry = costs
    tie, tie_npc = tied.record, tied.npc
    r, n = money.rate, money.years
    af = annuity(r, n)

    def profile(available: Sequence[float], kw: float) -> np.ndarray | str:
        """The held column's hourly profile, or why block 5's daily availability can't be read: the
        case is then not evaluated, never tiled or clipped."""
        try:
            return hs.hourly_profile(available, kw)
        except ValueError as e:
            return f"block 5's daily available power can't be read: {e}"

    def held(prof: np.ndarray, kw: float, npc_usd: float) -> tuple[SupplyResult, float]:
        col = lp.WindColumn(f"hydro:{scheme.reach_id}", prof, npc_usd / kw)
        t0 = time.perf_counter()
        out = run_supply(
            replace(
                inp,
                hydro=None,
                hydro_column=col,
                hydro_kw=kw,
                critical_by_year=None,
                ecooking=None,
                lite=True,
            )
        )
        return out, time.perf_counter() - t0

    def scope(bb: hs.Bill) -> dict[str, Any]:
        """A comparison's completeness and conditional scope, on its own bill."""
        full = not bb.priced_subtotal
        return {
            "complete": full,
            "conditional": list(bb.conditional),
            **({} if full else {"diagnostic": hs.SUBTOTAL_DIAGNOSTIC}),
        }

    kw = scheme.rating_kw
    # the plant sizes on what arrives at the power house after the tie
    centre = profile(tied.receive, kw)
    if isinstance(centre, str):
        return {**head, "status": "not_evaluated", "reason": centre}
    on, on_s = held(centre, kw, bill_npc)
    if on.status != "computed":
        return {**head, "status": "not_evaluated", "reason": f"hydro did not solve: {on.status}"}
    on_raw = _complete(on) + tie_npc
    complete = not b.priced_subtotal
    beats = bool(on_raw < off_npc - 1e-6)
    # the half-bill halves every line of the bill and the dedicated tie, on the same layout
    half_npc = on_raw - 0.5 * (bill_npc + tie_npc)
    served = float(on.energy_kwh["served"].value)  # type: ignore[arg-type]
    total = float(on.npc["total"].value) + tie_npc  # type: ignore[arg-type]
    # the looser share's two cases are reported beside the centre, each with its own status: neither
    # one failing touches the centre
    replay_rec: dict[str, Any]
    # the same design's replay goes through the same tie
    sent_l = tl.deliver(scheme.available_kw_looser, tied.electrics)
    loose = (
        profile(tuple(float(x) for x in sent_l["receive"]), kw)
        if sent_l["status"] == tl.PASSED
        else hs.TIE_LIMIT_FAILED.format(
            why=f"the looser share sends up to {sent_l['required_kw']:,.1f} kW and the tie "
            f"carries {sent_l['supported_kw']:,.1f} kW"
        )
    )
    if isinstance(loose, str):
        replay_rec = {"status": "not_evaluated", "reason": loose}
    else:
        replay, replay_s = held(loose, kw, bill_npc)
        if replay.status != "computed":
            replay_rec = {"status": "not_evaluated", "reason": f"did not solve: {replay.status}"}
        else:
            replay_npc = _complete(replay) + tie_npc
            replay_beats = bool(replay_npc < off_npc - 1e-6)
            replay_rec = {
                "status": "computed",
                "npc_usd": round(replay_npc, 2),
                "beats_no_hydro": replay_beats,
                "eligible": complete and replay_beats,
                **scope(b),
                "sizes": _branch_sizes(replay),
                "energy_kwh": _branch_energy(replay),
                "solve_s": round(replay_s, 3),
            }
    looser: dict[str, Any] = {
        "share": scheme.share_looser,
        "replay": {**replay_rec, "note": "the same design and rating replayed at the looser share"},
        "shadow_outcome": scheme.shadow_outcome,
        "note": "reported beside: the gate, the choice and the verdict read the centre share",
    }
    own_kw, own_q = scheme.rating_kw_looser, scheme.design_flow_looser_m3s
    if scheme.design_source == "user":
        looser["own_design"] = {"status": "same_design", "note": hs.SAME_DESIGN_USER}
    elif own_kw is None or own_q is None or not scheme.available_kw_looser_design:
        looser["own_design"] = {"status": "not_evaluated", "reason": hs.NO_LOOSER_DESIGN}
    elif abs(own_kw - kw) <= 1e-9 or abs(own_q - scheme.design_flow_m3s) <= 1e-12:
        # an inferred design whose Q30 binds at both shares: the same take, never a user's
        looser["own_design"] = {"status": "same_design", "note": hs.SAME_DESIGN_Q30}
    else:
        q2 = hs.quantities(scheme, p, rating_kw=own_kw, flow=own_q)
        b2 = None if isinstance(q2, str) else hs.bill(q2, p)
        # a redesign at the looser share has its own tie, rated on its own rating
        t2 = scheme_tie(inp, p, pr, money, scheme, own_kw, scheme.available_kw_looser_design)
        prof2 = t2.reason if isinstance(t2, Refused) else profile(t2.receive, own_kw)
        if b2 is None or not b2.evaluated:
            why = q2 if isinstance(q2, str) else (b2.reason if b2 is not None else None)
            looser["own_design"] = {"status": "not_evaluated", "reason": why}
        elif isinstance(prof2, str) or isinstance(t2, Refused):
            looser["own_design"] = {"status": "not_evaluated", "reason": prof2}
        else:
            npc2 = hs.npc(b2, r, n, markup, replacement_factor, annuity)
            tie2, tie2_npc = t2.record, t2.npc
            own, own_s = held(prof2, own_kw, npc2)
            if own.status != "computed":
                looser["own_design"] = {"status": "not_evaluated", "reason": own.status}
            else:
                own_npc = _complete(own) + tie2_npc
                own_beats = bool(own_npc < off_npc - 1e-6)
                looser["own_design"] = {
                    "status": "computed",
                    "design_flow_m3s": round(own_q, 6),
                    "rating_kw": round(own_kw, 3),
                    "bill_npc_usd": round(npc2, 2),
                    "tie_npc_usd": round(tie2_npc, 2),
                    "npc_usd": round(own_npc, 2),
                    "beats_no_hydro": own_beats,
                    "eligible": (not b2.priced_subtotal) and own_beats,
                    **scope(b2),
                    **({} if not b2.priced_subtotal else {"comparison_note": _subtotal_note(b2)}),
                    "sizes": _branch_sizes(own),
                    "energy_kwh": _branch_energy(own),
                    "solve_s": round(own_s, 3),
                    "tie_kind": tie2.get("kind"),
                    "note": "the looser share's own design (its residual Q30) with its own "
                    "rating, bill and tie: the paired re-sizing sensitivity",
                }
    access: dict[str, Any]
    if q.access == "spur":
        access = {"status": "priced", "note": hs.ACCESS_LABELS["spur"]}
    else:
        outline_m = float(scheme.distance_m or 0.0)
        b3 = hs.bill(replace(q, access="spur", track_m=outline_m), p)
        if b3.evaluated and outline_m > 0:
            extra = hs.npc(b3, r, n, markup, replacement_factor, annuity) - bill_npc
            acc_beats = bool(on_raw + extra < off_npc - 1e-6)
            access = {
                "status": "computed",
                "central": hs.ACCESS_LABELS[q.access],
                "track_m": round(outline_m, 1),
                "track_npc_usd": round(extra, 2),
                "npc_usd": round(on_raw + extra, 2),
                "beats_no_hydro": acc_beats,
                "eligible": (not b3.priced_subtotal) and acc_beats,
                **scope(b3),
                "note": hs.ACCESS_SENSITIVITY,
            }
        else:
            access = {"status": "not_evaluated", "central": hs.ACCESS_LABELS[q.access]}
    return {
        **head,
        "status": "computed",
        "bill": hs.bill_record(b, markup, bill_npc),
        "tie_line": tie,
        "profile": hs.PROFILE_NOTE,
        "npc_usd": round(on_raw, 2),
        # the unrounded NPC the choice ranks on; hydro_record drops it on readback
        "_npc_raw": on_raw,
        "plant_npc_usd": round(_complete(on), 2),
        "tie_npc_usd": round(tie_npc, 2),
        "complete": complete,
        **({} if complete else {"comparison_note": _subtotal_note(b)}),
        "lcoe_usd_kwh": round(total / max(af * served, 1e-9), 6),
        "beats_no_hydro": beats,
        # Only a complete bill that beats no hydro can be chosen or totalled
        "eligible": complete and beats,
        **({} if complete else {"diagnostic": hs.SUBTOTAL_DIAGNOSTIC}),
        "dry": dry,
        "sizes": _branch_sizes(on),
        "energy_kwh": _branch_energy(on),
        "solve_s": round(on_s, 3),
        "half_bill": {
            "bill_factor": 0.5,
            "npc_usd": round(half_npc, 2),
            "beats_no_hydro": bool(half_npc < off_npc - 1e-6),
            "eligible": complete and bool(half_npc < off_npc - 1e-6),
            **scope(b),
            "note": "every line of the hydro bill and the dedicated tie halved, on the same layout "
            "(Naubise's 2.49x high fail); shared assets and fixed fees stay outside; the "
            "scheme is held, so the plant around it is the centre's",
        },
        "looser": looser,
        "access_sensitivity": access,
        "licensing": hs.licensing_flag(inp.hydro.iso3 if inp.hydro else None, _plant_kw(on)),
    }


def _subtotal_note(b: hs.Bill) -> str:
    return (
        "a priced subtotal: "
        + "; ".join(b.unpriced)
        + ". The comparison with no hydro leaves those works out, so it favours hydro"
    )


def eligible_hydro(c: Mapping[str, Any]) -> bool:
    """The one rule for a scheme the run may choose, total or hold: computed, on a complete bill,
    and cheaper than no hydro. A priced subtotal's comparison stays a labelled diagnostic beside
    it."""
    return (
        c.get("status") == "computed" and bool(c.get("complete")) and bool(c.get("beats_no_hydro"))
    )


def hold_reason(confirmed: bool, complete: bool, layout: str) -> str | None:
    """Why the run can't hold a scheme on its own facts, or None when it can: a confirmed scheme on
    a complete bill with a supplied layout. Its tie to the power house is evaluated and passed, or
    the scheme was never computed ("the powerhouse at the outline" became "tie evaluated and
    passed"). The same rule reads the final sizing's choice and every affordability pass that holds
    it."""
    if not confirmed:
        return hs.UNCONFIRMED_STAYS
    if not complete:
        return hs.SUBTOTAL_STAYS
    if layout != "supplied":
        return hs.LAYOUT_STAYS
    return None


def hydro_record(
    inp: SupplyInputs,
    p: Mapping[str, Any],
    pr: Prices,
    money: Money,
) -> dict[str, Any]:
    """Block 5's schemes against no hydro. No hydro is the run's plant sized on the run's inputs
    (the sizes and the energy), each scheme held at its rating against it on complete cost with its
    tie line, and the cheapest eligible one chosen: computed, on a complete bill, and cheaper than
    no hydro, ranked on the unrounded NPC. A batch's schemes are UNCONFIRMED. The run holds
    (`run_sizing`) the cheapest eligible scheme that `hold_reason` passes; the totals and the
    verdict read the run so held, or no hydro, and every other comparison stays beside it, labelled.
    The licensing flag reads the plant the run actually sizes, left None for `run_supply` to
    fill."""
    hi = inp.hydro
    assert hi is not None
    if inp.lite:
        return {
            "status": "not_computed",
            "note": "the affordability loop's passes size the run only; the final sizing writes "
            "the hydro schemes",
        }
    if not hi.schemes:
        return {
            "status": "no_scheme",
            "note": hi.note
            or "no scheme to size: a single site sizes only the reach the user confirmed, a "
            "batch only reaches that pass every test with its own switch on",
            "licensing": None,
        }
    off = run_supply(replace(inp, hydro=None, critical_by_year=None, ecooking=None, lite=True))
    if off.status != "computed":
        return {"status": "not_evaluated", "reason": f"no hydro did not solve: {off.status}"}
    off_npc = _complete(off)
    rows = [hydro_candidate(inp, p, pr, money, s, off_npc) for s in hi.schemes]
    raw = {id(c): float(c.pop("_npc_raw", c.get("npc_usd") or 0.0)) for c in rows}
    winners = [c for c in rows if eligible_hydro(c)]

    def best(cands: list[dict[str, Any]]) -> dict[str, Any] | None:
        return min(cands, key=lambda c: (raw[id(c)], c["reach_id"])) if cands else None

    def why(c: Mapping[str, Any]) -> str | None:
        return hold_reason(
            bool(c.get("confirmed")),
            bool(c.get("complete")),
            str((c.get("bill") or {}).get("layout") or ""),
        )

    chosen = best(winners)
    run = best([c for c in winners if why(c) is None])
    # the confirmed comparison the run doesn't hold, and why: the cheapest eligible one the
    # hold rule keeps beside, else a subtotal below no hydro (a diagnostic)
    beside = best([c for c in winners if c["confirmed"]]) or best(
        [
            c
            for c in rows
            if c.get("status") == "computed" and c["confirmed"] and c["beats_no_hydro"]
        ]
    )
    note = None if run is not None or beside is None else why(beside)
    unconfirmed = best([c for c in winners if not c["confirmed"]])
    held_npc = off_npc if run is None else raw[id(run)]
    subtotals = [
        c["reach_id"] for c in rows if c.get("status") == "computed" and not c.get("complete")
    ]
    return {
        "status": "computed",
        "basis": hs.BESIDE if run is None else hs.RUN,
        "no_hydro": {
            "npc_usd": round(off_npc, 2),
            "sizes": _branch_sizes(off),
            "from": "the run sized again with no hydro (the sizes and the energy)",
        },
        "candidates": rows,
        "chosen": None if chosen is None else chosen["reach_id"],
        "chosen_label": "no hydro" if chosen is None else chosen["label"],
        "run_sizing": None if run is None else run["reach_id"],
        **(
            {}
            if note is None or beside is None
            else {"run_sizing_note": note, "run_sizing_beside": beside["reach_id"]}
        ),
        **({} if run is None else {"cost_basis": hs.COST_BASIS}),
        **(
            {}
            if not subtotals
            else {"subtotals_beside": {"reach_ids": subtotals, "note": hs.SUBTOTAL_DIAGNOSTIC}}
        ),
        "totals": {
            # one rule: the verdict's total is the run as held, or no hydro
            "without_unconfirmed_npc_usd": round(held_npc, 2),
            "with_unconfirmed_npc_usd": round(
                held_npc if unconfirmed is None else min(held_npc, raw[id(unconfirmed)]), 2
            ),
            "basis": "the run as it is held, or no hydro, with unconfirmed schemes only where "
            "eligible: complete bills only, a priced subtotal never in a total",
            "note": "the verdict reads the total without unconfirmed hydro",
        },
        # the flag reads the plant the run actually sizes; each candidate keeps its own
        "licensing": None,
    }


def held_column(
    scheme: hs.SchemeIn, receive: Sequence[float], bill_npc: float, tie_npc: float
) -> tuple[lp.WindColumn, float]:
    """The run's scheme as the LP holds it: the power arriving at the power house each hour
    after the tie over its rating, its cost the bill's NPC and its tie line's per kW.
    Held, the cost is a constant of the objective, so the plant around it is the candidate's
    and its total the candidate's."""
    kw = scheme.rating_kw
    col = lp.WindColumn(
        f"hydro:{scheme.reach_id}",
        hs.hourly_profile(receive, kw),
        (bill_npc + tie_npc) / kw,
    )
    return col, kw


def run_scheme(
    scheme: hs.SchemeIn,
    b: hs.Bill,
    markup: float,
    bill_npc: float,
    tie: Mapping[str, Any],
    tie_npc: float,
    basis: str,
    dry: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """What block 8 prices and the Supply page shows of the scheme the run holds: the bill
    line by line, the tie line with what arrives, the dry-season power after it, and their
    NPCs, which the hydro column's cost sums."""
    return {
        "reach_id": scheme.reach_id,
        "label": scheme.label,
        "rating_kw": round(scheme.rating_kw, 3),
        "gross_head_m": round(scheme.gross_head_m, 3),
        "design_flow_m3s": round(scheme.design_flow_m3s, 6),
        "natural_label": scheme.natural_label,
        "abstraction_tested": scheme.abstraction_tested,
        "bill": hs.bill_record(b, markup, bill_npc),
        "tie_line": dict(tie),
        "bill_npc_usd": round(bill_npc, 2),
        "tie_npc_usd": round(tie_npc, 2),
        "column_npc_usd": round(bill_npc + tie_npc, 2),
        "basis": basis,
        **({} if dry is None else {"dry": dict(dry)}),
    }


def hydro_plan(
    inp: SupplyInputs, p: Mapping[str, Any], pr: Prices, money: Money
) -> tuple[dict[str, Any], tuple[lp.WindColumn, float, dict[str, Any]] | None]:
    """The run's final sizing chooses (`hydro_record`); the affordability loop's passes hold the
    run's choice (`HydroInputs.held`) without choosing again."""
    hi = inp.hydro
    assert hi is not None
    if inp.lite:
        if hi.held is None:
            return hydro_record(inp, p, pr, money), None
        scheme = next((s for s in hi.schemes if s.reach_id == hi.held), None)
        costs = None if scheme is None else scheme_costs(inp, p, pr, money, scheme)
        if scheme is None or costs is None or isinstance(costs, Refused):
            why = (
                costs.reason if isinstance(costs, Refused) else "no longer among block 5's schemes"
            )
            return {
                "status": "not_evaluated",
                "reason": f"the run's scheme {hi.held} can't be held: {why}",
            }, None
        _, b, markup, bill_npc, tied, dry = costs
        # the pass holds what the run chose only while the hold rule still passes it: the facts a
        # pass can check without a no-hydro solve, its tie to the power house among them
        stop = hold_reason(scheme.confirmed, not b.priced_subtotal, b.layout)
        if stop is None:
            try:
                col, kw = held_column(scheme, tied.receive, bill_npc, tied.npc)
            except ValueError as e:
                stop = f"block 5's daily available power can't be read: {e}"
        if stop is not None:
            return {
                "status": "not_evaluated",
                "reason": f"the run's scheme {hi.held} can't be held: {stop}",
            }, None
        run = run_scheme(scheme, b, markup, bill_npc, tied.record, tied.npc, hs.HELD, dry)
        return {"status": "held", "basis": hs.HELD, "run_sizing": scheme.reach_id}, (col, kw, run)
    record = hydro_record(inp, p, pr, money)
    reach = record.get("run_sizing")
    if reach is None:
        return record, None
    scheme = next(s for s in hi.schemes if s.reach_id == reach)
    costs = scheme_costs(inp, p, pr, money, scheme)
    assert not isinstance(costs, Refused)
    _, b, markup, bill_npc, tied, dry = costs
    col, kw = held_column(scheme, tied.receive, bill_npc, tied.npc)
    run = run_scheme(scheme, b, markup, bill_npc, tied.record, tied.npc, hs.RUN, dry)
    return record, (col, kw, run)


def _v(value: float, unit: str | None, note: str | None = None, digits: int = 3) -> Value:
    return Value(value=round(float(value), digits), unit=unit, tag=Tag.DEFAULT, note=note)


def _candidate(
    t: Sizing, chosen: GensetCombination, money: Money, p: Mapping[str, Any]
) -> dict[str, Any]:
    """One frontier option's sizing: the LP's NPC and the replayed cost it is ranked on."""
    c = t.combination
    assert c is not None
    ok = t.sol.status == "Optimal"
    capital = t.unit.genset_kw * c.kw
    return {
        "kw": c.kw,
        "units_kw": list(c.units_kw),
        "capital_npc_usd": round(capital, 2),
        "rest_npc_usd": round(float(t.sol.objective) - capital, 2) if ok else None,
        "npc_usd": round(float(t.sol.objective), 2) if ok else None,
        "replayed_npc_usd": round(replayed_npc(t, money, p), 2) if ok else None,
        "litres_flat": round(_flat_litres(t, p), 3) if ok else None,
        "litres_replay": None if t.replay is None else round(t.replay.litres, 3),
        "unserved_kwh_lp": round(_lp_unserved_kwh(t), 3) if ok else None,
        "unserved_kwh_replay": None if t.replay is None else round(t.replay.unserved_kwh, 3),
        "cap_kwh": round(cap_kwh(t, p), 3),
        "cap_residual_kwh": (
            None if t.replay is None else round(cap_kwh(t, p) - t.replay.unserved_kwh, 3)
        ),
        "within_cap": within_cap(t, p) if ok else None,
        "status": t.sol.status,
        "chosen": c.kw == chosen.kw and ok,
    }


def close_call(
    full: Sizing,
    selection: Sizing,
    money: Money,
    p: Mapping[str, Any],
    year_check: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """The winner and the runner-up on the replayed cost they were ranked on, and the margin: on the
    full year where its check ran, else on the days. Below `genset_close_call_share` the winner
    reads sensitive to D costs and fuel."""
    if (
        year_check is not None
        and year_check.get("runner_up_replayed_npc_usd") is not None
        and year_check.get("chosen_replayed_npc_usd") is not None
    ):
        if year_check.get("runner_up_within_cap") is False:
            # the full year's runner-up is past the cap: no eligible alternative to be close to
            return None
        win_kw, win = float(year_check["chosen_kw"]), float(year_check["chosen_replayed_npc_usd"])
        run_kw = float(year_check["runner_up_kw"])
        run = float(year_check["runner_up_replayed_npc_usd"])
        basis = "the full year"
    else:
        ranked = _ranked(selection.trials, money, p)
        if len(ranked) < 2:
            return None
        a, b = ranked[0], ranked[1]
        win_kw, win = _kw(a), replayed_npc(a, money, p)
        run_kw, run = _kw(b), replayed_npc(b, money, p)
        basis = "the representative days"
    margin = run - win
    share = margin / max(abs(win), 1e-9)
    sensitive = share < float(p["genset_close_call_share"])
    return {
        "winner_kw": round(win_kw, 3),
        "winner_replayed_npc_usd": round(win, 2),
        "runner_up_kw": round(run_kw, 3),
        "runner_up_replayed_npc_usd": round(run, 2),
        "margin_usd": round(margin, 2),
        "margin_share": round(share, 6),
        "threshold_share": float(p["genset_close_call_share"]),
        "sensitive": sensitive,
        **({"label": CLOSE_CALL_LABEL} if sensitive else {}),
        "basis": basis,
    }


def _genset_view(
    full: Sizing,
    selection: Sizing,
    params: Mapping[str, Param],
    pr: Prices,
    money: Money,
    p: Mapping[str, Any],
    year_check: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The chosen equipment and every frontier option's sizing on the replayed cost it was ranked
    on, beside the three fuel counts."""
    result: dict[str, Any] = {"on": params["genset_units"].as_value()}
    combo = full.combination
    if not params["genset_units"].value or combo is None:
        return result
    per_kw = params["genset_unit_price"].value == "per_kw"
    source = (
        (
            "the catalogue's USD per kW sensitivity in place of the provisional installed cost "
            "estimates"
        )
        if per_kw
        else GENSET_SOURCE
    )
    combinations = {c.kw: c for c in selection.options}
    result.update(
        {
            "price_basis": params["genset_unit_price"].as_value(),
            "kw": _v(combo.kw, "kW"),
            "equipment_usd": _v(combo.usd, "USD", source, digits=2),
            # the per-kW sensitivity's rate as applied, catalogue edits included
            **({"usd_per_kw": _v(pr.genset_kw, "USD/kW", source, digits=2)} if per_kw else {}),
            "smallest_unit_kw": _v(min(combo.units_kw, default=0.0), "kW"),
            "cap_kw": _v(max(combinations, default=combo.kw), "kW"),
            "rank_by": Value(
                value=RANK_BY_REPLAY if full.replay is not None else RANK_BY_LP,
                tag=Tag.DEFAULT,
                note="whole units ranked on their replay",
            ),
            "fuel_npc_usd_per_litre": _v(
                annuity(money.rate, money.years) * money.diesel_usd_l, "USD per l a year", digits=4
            ),
            "lost_load_npc_usd_per_kwh": _v(full.unit.unserved_kwh, "USD per kWh a year", digits=4),
            "combination": [
                {
                    "name": u.name,
                    "kva": u.kva,
                    "kw": u.kw,
                    "count": count,
                    "usd_per_unit": u.kw * pr.genset_kw if per_kw else u.usd_per_unit,
                }
                for u, count in zip(GENSET_UNITS, combo.counts, strict=True)
                if count
            ],
            "candidates": [_candidate(t, combo, money, p) for t in selection.trials],
        }
    )
    if year_check is not None:
        result["full_year_check"] = dict(year_check)
    result["provenance"] = Value(
        value=PROVENANCE,
        tag=Tag.DEFAULT,
        note="provisional installed cost estimates for commercial unit sizes",
    )
    if sum(combo.counts) > 1:
        result["bank"] = {
            "label": MULTI_UNIT_LABEL,
            "units": sum(combo.counts),
            "basis": MULTI_UNIT_BASIS,
        }
    if full.replay is not None:
        result["cap"] = {
            "unserved_kwh": round(full.replay.unserved_kwh, 3),
            "cap_kwh": round(cap_kwh(full, p), 3),
            "cap_share": float(p["max_unserved_share"]),
            "residual_kwh": round(cap_kwh(full, p) - full.replay.unserved_kwh, 3),
            "tolerance_kwh": float(p["genset_cap_tolerance_kwh"]),
            "within": within_cap(full, p),
            "basis": CAP_BASIS,
        }
    result["close_call"] = close_call(full, selection, money, p, year_check)
    replay = full.replay
    if replay is not None:
        s, w = full.sol, full.weights
        total = max(float((w * full.load).sum()), 1e-9)
        result["min_load"] = {
            "share": params["genset_min_load"].as_value(),
            "method": Value(
                value=MIN_LOAD_REPLAY_LABEL,
                tag=Tag.DEFAULT,
                note="the generator's minimum load, replayed hour by hour",
            ),
            "litres_per_year": _v(replay.litres, "l/year"),
            "litres_per_year_todays_recount": _v(affine_litres(s.genset, s.genset_kw, w), "l/year"),
            "litres_per_year_shortcut": _v(
                min_load_litres(
                    s.genset,
                    combo.units_kw,
                    w,
                    float(params["genset_min_load"].value),
                ).litres,
                "l/year",
            ),
            "running_hours_per_year": _v(replay.running_hours, "h/year"),
            "hours_lifted_per_year": _v(replay.hours_lifted, "h/year"),
            "spilled_kwh_per_year": _v(replay.spilled_kwh, "kWh/year"),
            "kwh_per_year": _v(replay.kwh, "kWh/year"),
            "unserved_share": _v(replay.unserved_kwh / total, "share", digits=6),
            "unserved_share_lp": _v(float((w * s.unserved).sum()) / total, "share", digits=6),
            "max_unserved_share": params["max_unserved_share"].as_value(),
        }
    return result


def _critical(
    inp: SupplyInputs,
    p: Mapping[str, Any],
    meters: np.ndarray,
    load: np.ndarray,
    cf: np.ndarray,
    s: lp.Solution,
    full: Sizing,
    pr: Prices,
    life: Lifetimes,
    money: Money,
    config: SupplyConfig,
    *,
    design_year: int,
    full_year: bool,
    params: Mapping[str, Param] | None = None,
) -> dict[str, Any]:
    """Block 6's critical record."""
    critical = (inp.critical_by_year or {}).get(design_year)
    period = f"design year {design_year} (8,760 hours)"
    rec = critical_exposure(meters, load, critical, s.unserved, period=period, full_year=full_year)
    if not bool(p["critical_priority"]) or rec.get("status") != "computed" or critical is None:
        return rec
    if full.wind and sum(s.wind_kw) > 1e-9:
        # The critical replay carries PV, battery and generators only
        rec["priority"] = {
            "status": "not_evaluated",
            "reason": "the critical replay carries no wind yet; a run with wind sized is not "
            "replayed",
        }
        return rec
    if full.capped and sum(s.capped_kw) > 1e-9:
        # Nor biomass, whose fuel the replay cannot yet hold to its year
        rec["priority"] = {
            "status": "not_evaluated",
            "reason": "the critical replay carries no biomass yet; a run with biomass sized "
            "is not replayed",
        }
        return rec
    c_bus = np.minimum(at_busbar(meters, load, np.asarray(critical, dtype=np.float64)), load)
    unit = unit_npc(pr, life, money, p, config.existing_genset_remaining_years)
    tech = _tech(p, config)
    reserve = float(p["critical_reserve_kwh"])
    weight = float(p["critical_unserved_weight"])
    rp = priority.replay(
        load,
        cf,
        c_bus,
        priority.Plant(
            pv_kwp=s.pv_kwp,
            battery_kwh=s.battery_kwh,
            inverter_kw=s.battery_inverter_kw,
            genset_kw=s.genset_kw,
            eta_charge=tech.eta_charge,
            eta_discharge=tech.eta_discharge,
            battery_soh=float(p.get("ageing_design_soh", 1.0)),
        ),
        genset_cost=unit.energy_genset_kwh,
        unserved_cost=unit.unserved_kwh,
        max_unserved_share=float(p["max_unserved_share"]),
        soc_start=float(s.soc[-1]) if len(s.soc) else 0.0,
        reserve_kwh=reserve,
        critical_weight=weight,
    )
    edited = (Tag.USER, Tag.MEASURED)

    def given(key: str) -> tuple[Tag, str]:
        prm = (params or {}).get(key)
        return (prm.tag, prm.basis) if prm is not None and prm.tag in edited else (Tag.DEFAULT, "")

    reserve_tag, reserve_basis = given("critical_reserve_kwh")
    weight_tag, weight_basis = given("critical_unserved_weight")
    rec["priority"] = priority.record(
        rp,
        c_bus,
        load,
        s.unserved,
        reserve_kwh=reserve,
        critical_weight=weight,
        period=period,
        reserve_tag=reserve_tag,
        weight_tag=weight_tag,
        reserve_basis=reserve_basis,
        weight_basis=weight_basis,
    )
    return rec


def _ecooking_draw(
    inp: SupplyInputs, p: Mapping[str, Any], s: lp.Solution, params: Mapping[str, Param]
) -> dict[str, Any]:
    """Block 6's `ecooking_draw` record: the cookers' coincident draw against the sized battery
    inverter-charger and the firm power. A report: the sizes do not move."""
    prm = params.get("ecooking_coincidence")
    edited = prm is not None and prm.tag in (Tag.USER, Tag.MEASURED)
    return cooking_draw.check(
        inp.ecooking or {},
        coincidence=float(p["ecooking_coincidence"]),
        coincidence_tag=prm.tag if edited and prm is not None else Tag.DEFAULT,
        coincidence_basis=prm.basis if edited and prm is not None else "",
        inverter_kw=s.battery_inverter_kw,
        firm_kw=s.battery_inverter_kw + s.genset_kw,
    )


def run_supply(inp: SupplyInputs) -> SupplyResult:
    """Block 6's sizing (`_run_supply`), its timed total (`total_s`, in timings.json) covering the
    whole call: the searches, the sizing on their choice and every record written after it, so no
    part of the step sits outside it. Each nested call writes its own; the outermost, the step's, is
    kept."""
    t0 = time.perf_counter()
    out = _run_supply(inp)
    if "total_s" not in out.timings:
        return out
    return out.model_copy(
        update={"timings": {**out.timings, "total_s": round(time.perf_counter() - t0, 3)}}
    )


def _run_supply(inp: SupplyInputs) -> SupplyResult:
    t_start = time.perf_counter()
    params_in = resolve(PARAMS, inp.assumptions, "block6")
    p = values(params_in)
    if p["genset_fuel_curve"] not in ("flat", "affine"):
        raise ValueError("genset_fuel_curve must be 'flat' or 'affine'")
    if p["genset_unit_price"] not in ("units", "per_kw"):
        raise ValueError("genset_unit_price must be 'units' or 'per_kw'")
    if inp.biomass is not None and p["biomass_procurement"] not in ("consumed", "committed"):
        raise ValueError("biomass_procurement must be 'consumed' or 'committed'")
    try:
        valid_min_load = 0 <= float(p["genset_min_load"]) < 1
    except (ValueError, TypeError):
        valid_min_load = False
    if not valid_min_load:
        raise ValueError("genset_min_load must be in [0, 1)")
    try:
        tolerance = float(p["genset_cap_tolerance_kwh"])
        close_share = float(p["genset_close_call_share"])
        valid_cap = math.isfinite(tolerance) and tolerance >= 0 and 0 <= close_share < 1
    except (ValueError, TypeError):
        valid_cap = False
    if not valid_cap:
        raise ValueError(
            "genset_cap_tolerance_kwh must be a finite kWh at or above 0 and "
            "genset_close_call_share in [0, 1)"
        )
    aged = ageing.enabled(inp.asset_ageing or inp.assumptions)
    basis = ageing.design_basis(inp.asset_ageing or inp.assumptions) if aged else ""
    if aged:
        p["asset_ageing_enabled"] = True
        p["ageing_design_soh"] = ageing.design_soh(basis)
    config = inp.config
    base = SupplyResult(
        site_id=inp.site_id,
        status="computed",
        configuration=config.configuration,
        code_version=printed_version(inp),
        discount_rate=inp.discount_rate,
        genset_units={"on": params_in["genset_units"].as_value()},
        parameters={
            **{
                k: v.as_value()
                for k, v in params_in.items()
                if (bool(p["critical_priority"]) or k not in priority.PARAM_KEYS)
                and (bool(p["ecooking_draw_check"]) or k not in cooking_draw.PARAM_KEYS)
                and (
                    inp.wind is not None
                    or k not in ws.PARAM_KEYS
                    or (inp.hydro is not None and k in hs.TIE_KEYS)
                )
                and (inp.biomass is not None or k not in bs.PARAM_KEYS)
                and (inp.hydro is not None or k not in hs.PARAM_KEYS)
                and (k not in hs.CURVE_KEYS or (inp.hydro is not None and bool(inp.hydro.schemes)))
                and (k != "second_plant_step_year" or bool(v.value))
            },
            **ageing.parameters(inp.asset_ageing or inp.assumptions),
            **({"safety_margin": inp.safety_margin} if inp.safety_margin is not None else {}),
        },
    )
    if config.configuration == "grid_connected":
        return base.model_copy(
            update={
                "status": "not_in_m2",
                "message": "grid-connected sizing (import, export, outage hours) is not computed",
            }
        )
    years = sorted(inp.load_by_year)
    meters = {y: np.asarray(inp.load_by_year[y], dtype=np.float64) for y in years}
    if not years or max(float(m.sum()) for m in meters.values()) <= 0:
        return base.model_copy(update={"status": "no_load", "message": "no load to serve"})
    # the supply serves the meters and the network's losses between them and the busbar
    given = inp.losses_by_year or {}
    losses = {
        y: np.asarray(given[y], dtype=np.float64) if y in given else np.zeros_like(meters[y])
        for y in years
    }
    # and block 3's safety margin on the meters' load
    margin = margin_share(inp.safety_margin)
    serve = {y: meters[y] * (1.0 + margin) + losses[y] for y in years}
    annual = {y: float(serve[y].sum()) for y in years}
    dy_param = p["design_year"]
    top = max(annual.values())
    # the earliest year within 0.1% of the largest demand (later years are the same
    # demand to float noise once growth and the ramps have ended)
    auto_year = min(y for y in years if annual[y] >= top * (1 - 1e-3))
    # year 20 with ageing on its year-20 basis, else a named design year, else the largest
    # demand's; block 7 reports its losses on the same year (`ageing.plant_year`, 13 Dec 2026)
    fixed = ageing.plant_year(years, inp.asset_ageing or inp.assumptions, dy_param)
    design_year = auto_year if fixed is None else fixed
    load = serve[design_year]
    # the power floor on what the supply serves, every year; the design year's is the one the sizing
    # carries, on the representative days too, when the switch is on
    floor_in = with_uplift(inp.power_floor, bool(p["power_floor_coincidence"]))
    floors = power_floors(serve, margin, floor_in, night_hours(inp.pv_per_kwp))
    floor = floors[design_year]
    fk = floor.floor_kw if bool(p["power_floor"]) else None
    cf = np.asarray(inp.pv_per_kwp, dtype=np.float64)
    if aged:
        cf = cf * ageing.design_pv_factor(basis, design_year)
    money = Money(
        rate=float(inp.discount_rate.value),  # type: ignore[arg-type]
        years=int(inp.project_years),
        diesel_usd_l=float(inp.diesel_usd_l.value),  # type: ignore[arg-type]
        peak_kw=float(load.max()),
    )
    pr = prices(inp.catalogue, p)
    # E2: the affordability loop's passes hold block 6's machines by class and count, priced
    # here as the search priced them (`runner.wind_held`)
    if inp.wind_held is not None and math.isnan(inp.wind_held.price_usd_kw):
        inp = replace(inp, wind_held=_priced_held(inp, p, pr, money, inp.wind_held))
    hydro_rec: dict[str, Any] | None = None
    if inp.hydro is not None and inp.hydro_column is None:
        h_held: tuple[lp.WindColumn, float, dict[str, Any]] | None
        try:
            hydro_rec, h_held = hydro_plan(inp, p, pr, money)
        except Exception as e:  # any failure of the hydro case is recorded, never raised
            h_why = f"{type(e).__name__}: {e}"
            hydro_rec, h_held = {"status": "not_evaluated", "reason": h_why}, None
        if h_held is not None:
            h_col, h_kw, h_run = h_held
            h_out = run_supply(replace(inp, hydro_column=h_col, hydro_kw=h_kw))
            if h_out.status == "computed":
                h_record = {**hydro_rec, "run": h_run}
                if "licensing" in h_record and h_record["licensing"] is None:
                    h_record["licensing"] = hs.licensing_flag(inp.hydro.iso3, _plant_kw(h_out))
                return h_out.model_copy(update={"hydro": h_record})
            hydro_rec = {
                **hydro_rec,
                "basis": hs.BESIDE,
                "run_sizing": None,
                "run_sizing_note": f"the run holding the scheme did not solve: {h_out.status}",
                "run_sizing_beside": hydro_rec.get("run_sizing"),
            }
            hydro_rec.pop("cost_basis", None)
            t = hydro_rec.get("totals")
            none = (hydro_rec.get("no_hydro") or {}).get("npc_usd")
            if isinstance(t, dict) and none is not None:
                # the totals follow the run actually sized, no hydro
                was, w = t["without_unconfirmed_npc_usd"], t["with_unconfirmed_npc_usd"]
                hydro_rec["totals"] = {
                    **t,
                    "without_unconfirmed_npc_usd": none,
                    "with_unconfirmed_npc_usd": none if w == was else min(w, none),
                }
    notes: list[str] = []
    if p["genset_fuel_curve"] == "affine" and not p["genset_units"]:
        notes.append(
            "Fuel recounted on the affine curve on a dispatch the LP sized at the flat rate; "
            "no minimum-load or unit-commitment constraint is imposed. " + FUEL_CURVE_BASIS
        )

    # The default case's wind classes, one column each on the full year
    wind_full = wind_columns(inp, p, pr, money)
    # One genset per fuel the biomass reading found, each on its year
    cap = biomass_generators(inp, p, pr, money)
    # with the seasonal residue limit's cohorts, every result solved on representative days carries
    # the cohorts' annual total, never the limit: labelled, not changed; None without cohorts, so
    # the output keeps its bytes
    days_fuel = bs.SEASONAL_REPRESENTATIVE if any(g.cohorts for g in cap) else None
    # A hydro scheme's column held at its rating, on the full year, in a branch the candidates'
    # comparison sizes (`hydro_candidates`); none otherwise
    hydro_full: tuple[lp.WindColumn, ...] = () if inp.hydro_column is None else (inp.hydro_column,)
    hkw: tuple[float, ...] = () if inp.hydro_column is None else (float(inp.hydro_kw),)
    # With wind handed in and no machines held yet, the candidate search first, then the run sized
    # holding the machines it chose (none built: no wind column, so the sizing is the switch-off's)
    if inp.wind is not None and inp.wind.default is not None and inp.wind_held is None:
        # the pages' search ranks on the LP's own objective; the every-count search runs in
        # the background check, or in the pages with `wind_search_every_count` on
        every = inp.wind_check_only or bool(p["wind_search_every_count"])
        held, search_s = wind_plan(
            inp, p, pr, money, config, load, cf, fk, cap, hydro_full, hkw, every_count=every
        )
        if every:
            # the every-count search's days choice and runner-up on the full year, the cheaper kept;
            # the check records it and sizes nothing, the switch on sizes the run on the machines
            # kept
            t1 = time.perf_counter()
            year, kept_held, kept_out = wind_full_year(inp, held)
            year_s = time.perf_counter() - t1
            if inp.wind_sides_only and not inp.lite:
                # the wind check's side cases on the machines the pages kept (block6/32)
                return run_supply(replace(inp, wind_held=kept_held))
            if inp.wind_check_only:
                return base.model_copy(
                    update={
                        "wind": {"default": {"search": {**held.record, "full_year": year}}},
                        "timings": {
                            "wind_check_s": round(search_s, 3),
                            "wind_full_year_s": round(year_s, 3),
                        },
                    }
                )
            if kept_out is not None:
                d = dict((kept_out.wind or {}).get("default") or {})
                d["search"] = {**dict(d.get("search") or held.record), "full_year": year}
                return kept_out.model_copy(
                    update={
                        "wind": {**(kept_out.wind or {}), "default": d},
                        "timings": {
                            **kept_out.timings,
                            "wind_search_s": round(search_s, 3),
                            "wind_full_year_s": round(year_s, 3),
                        },
                    }
                )
            held = replace(held, record={**held.record, "full_year": year})
        out = run_supply(replace(inp, wind_held=held))
        return out.model_copy(
            update={"timings": {**out.timings, "wind_search_s": round(search_s, 3)}}
        )
    # With biomass handed in and no units held yet, the whole-unit search (after wind's, with its
    # machines held), then the run sized holding the units it chose
    if cap and bool(p.get("biomass_units", False)) and inp.biomass_held is None:
        # the pages' search ranks with the generator continuous; the search with whole units
        # runs in the background check, or in the pages with the switch on
        b_whole = inp.biomass_check_only or bool(p["biomass_search_whole_units"])
        b_held, b_search_s = biomass_plan(
            inp,
            p,
            pr,
            money,
            config,
            load,
            cf,
            fk,
            wind_full,
            hydro_full,
            hkw,
            whole_units=b_whole,
            # the pages keep the days' choice; the full year's candidates with their stores
            # run in the background check, or in the pages with the switch on (E3's clock)
            full_year_candidates=b_whole,
        )
        if inp.biomass_check_only:
            return base.model_copy(
                update={
                    "biomass": {"units": dict(b_held.record)},
                    "timings": {"biomass_check_s": round(b_search_s, 3)},
                }
            )
        out = run_supply(replace(inp, biomass_held=b_held))
        b_rec = dict(out.biomass or {})
        b_units = dict(b_held.record)
        priced = b_rec.pop("store_from_run", None)
        if isinstance(priced, dict):
            b_units.update(priced)
        return out.model_copy(
            update={
                "biomass": {**b_rec, "units": b_units},
                "timings": {**out.timings, "biomass_search_s": round(b_search_s, 3)},
            }
        )
    # the lifetime fixed point on representative days
    k = int(p["representative_days"])
    rl, rc, rw, rcols = _days(load, cf, wind_full + hydro_full, k)
    rwind, rhydro = rcols[: len(wind_full)], rcols[len(wind_full) :]
    life = Lifetimes(
        battery_years=pr.battery_calendar, genset_years=float(p["genset_max_life_years"])
    )
    passes = []
    t_fp = time.perf_counter()
    for _ in range(max(int(p["lifetime_iterations"]), 1)):
        c = _solve(
            rl,
            rc,
            rw,
            pr,
            life,
            money,
            p,
            config,
            floor_kw=fk,
            wind=rwind,
            capped=cap,
            hydro=rhydro,
            hydro_kw=hkw,
        )
        new = _lifetimes(c, pr, p)
        passes.append(
            {
                "battery_years": round(life.battery_years, 3),
                "genset_years": round(life.genset_years, 3),
            }
        )
        done = (
            abs(new.battery_years - life.battery_years) < 0.25
            and abs(new.genset_years - life.genset_years) < 0.25
        )
        life = new
        if done:
            break
    fixed_point_s = time.perf_counter() - t_fp
    selection = c

    # the final sizing with the converged lifetimes: the full year, or the days
    full_year = inp.resolution == "full"
    year_check: dict[str, Any] | None = None
    if full_year:
        full = _solve(
            load,
            cf,
            None,
            pr,
            life,
            money,
            p,
            config,
            floor_kw=fk,
            combination=selection.combination,
            wind=wind_full,
            capped=cap,
            hydro=hydro_full,
            hydro_kw=hkw,
        )
        ranked = _ranked(selection.trials, money, p)
        if full.combination is not None and len(ranked) > 1:
            runner_up = next(t for t in ranked if _kw(t) != _kw(full))
            runner_life = _lifetimes(runner_up, pr, p)
            other = _solve(
                load,
                cf,
                None,
                pr,
                runner_life,
                money,
                p,
                config,
                floor_kw=fk,
                combination=runner_up.combination,
                wind=wind_full,
                capped=cap,
                hydro=hydro_full,
                hydro_kw=hkw,
            )
            days_kw = _kw(full)
            both = [x for x in (full, other) if x.sol.status == "Optimal"]
            kept, second = full_year_keep(full, other, money, p)
            full = kept
            year_check = {
                "days_choice_kw": days_kw,
                "chosen_kw": _kw(full),
                "runner_up_kw": _kw(second),
                # a failed solve never ranks: where neither solved, the days' choice stands unranked
                # and says so
                **({"chosen_status": full.sol.status} if full.sol.status != "Optimal" else {}),
                "chosen_replayed_npc_usd": (
                    round(replayed_npc(full, money, p), 2) if full.sol.status == "Optimal" else None
                ),
                "runner_up_replayed_npc_usd": (
                    round(replayed_npc(second, money, p), 2)
                    if second.sol.status == "Optimal"
                    else None
                ),
                "runner_up_status": second.sol.status,
                "lifetimes": {
                    str(round(_kw(x), 3)): {
                        "battery_years": round(x.life.battery_years, 3),
                        "genset_years": round(x.life.genset_years, 3),
                    }
                    for x in both
                },
                "runner_up_within_cap": (
                    within_cap(second, p) if second.sol.status == "Optimal" else None
                ),
                "swapped": _kw(full) != days_kw,
                **({"days_choice_fuel_case": days_fuel} if days_fuel else {}),
            }
            # the kept plant's own lifetimes print and cost from here on (the same as the
            # fixed point's unless the full year kept the runner-up)
            life = full.life
    else:
        full = _solve(
            rl,
            rc,
            rw,
            pr,
            life,
            money,
            p,
            config,
            floor_kw=fk,
            wind=rwind,
            capped=cap,
            hydro=rhydro,
            hydro_kw=hkw,
        )
    s = full.sol
    if not full_year:
        selection = full
    if s.status != "Optimal":
        return base.model_copy(
            update={"status": "infeasible", "message": f"the solver returned {s.status}"}
        )
    final_life = _lifetimes(full, pr, p)
    genset_units = _genset_view(full, selection, params_in, pr, money, p, year_check)
    if full.combination is not None:
        description = (
            ", ".join(f"{row['count']} x {row['name']}" for row in genset_units["combination"])
            or "none"
        )
        notes.append(
            f"whole-unit generator: {description}; selected by "
            + ("the replayed cost" if full.replay is not None else "the LP's NPC")
        )
        if full.replay is not None:
            notes.append(MIN_LOAD_REPLAY_LABEL)
    if (
        abs(final_life.battery_years - life.battery_years) >= 0.5
        or abs(final_life.genset_years - life.genset_years) >= 0.5
    ):
        notes.append(
            "the full-year dispatch implies a battery life of "
            f"{final_life.battery_years:.1f} and a generator life of "
            f"{final_life.genset_years:.1f} years against the {life.battery_years:.1f} and "
            f"{life.genset_years:.1f} the costs used"
        )

    af = annuity(money.rate, money.years)
    parts = _npc_parts(full, pr, money, p)
    w, fl = full.weights, full.load
    pv_avail = full.cf * s.pv_kwp
    supply = pv_avail + s.discharge - s.charge + s.genset + s.unserved
    wind_avail = wind_used = wind_curt = None
    if full.wind:
        # Wind's output joins the balance, and the hour's surplus is split between the two in
        # proportion to each one's output (ws.CURTAILMENT)
        wind_avail = wind_kw_hourly(s, full.wind)
        supply = supply + wind_avail
    hydro_avail = hydro_used = hydro_spill = None
    if full.hydro:
        # The hydro scheme's output joins the balance; what the load can't take is spilled
        hydro_avail = hydro_kw_hourly(s, full.hydro)
        supply = supply + hydro_avail
    bio = None
    if full.capped:
        # The biomass gensets' output joins the balance. Their fuel has a price, so an optimum burns
        # none to spill: the surplus split stays PV's and wind's
        bio = capped_kw_hourly(s)
        supply = supply + bio
    curtailed = np.maximum(supply - fl, 0.0)
    if hydro_avail is not None:
        # the hour's surplus split in proportion to each one's output, as wind's
        # (ws.CURTAILMENT): hydro's part is spilled, the rest PV's and wind's as before
        every = pv_avail + hydro_avail + (wind_avail if wind_avail is not None else 0.0)
        hydro_part = np.divide(hydro_avail, every, out=np.zeros_like(every), where=every > 1e-12)
        hydro_spill = curtailed * hydro_part
        curtailed = curtailed - hydro_spill
        hydro_used = np.maximum(hydro_avail - hydro_spill, 0.0)
    if wind_avail is not None:
        renewable = pv_avail + wind_avail
        pv_share = np.divide(
            pv_avail, renewable, out=np.zeros_like(renewable), where=renewable > 1e-12
        )
        wind_curt = curtailed * (1.0 - pv_share)
        curtailed = curtailed * pv_share
        wind_used = np.maximum(wind_avail - wind_curt, 0.0)
    pv_used = np.maximum(pv_avail - curtailed, 0.0)
    total_load = float((w * fl).sum())
    unserved = float((w * s.unserved).sum())
    served = total_load - unserved
    gen_kwh = float((w * s.genset).sum())
    fuel_l = _fuel_litres(full, p)
    running_h = round(running_hours(s.genset, s.genset_kw, w))
    discharged = float((w * s.discharge).sum())
    cycles = discharged / s.battery_kwh if s.battery_kwh > 1e-6 else 0.0
    co2 = float(p["diesel_co2_kg_per_l"])
    baseline_l = served * float(p["genset_fuel_l_per_kwh"])

    fuel_by_year = {
        str(y): round(fuel_l * annual[y] / max(annual[design_year], 1e-9), 3) for y in years
    }
    ageing_ledger: dict[str, Any] = {}
    second_step: dict[str, Any] = {}
    step_year = int(p["second_plant_step_year"] or 0)
    if step_year and (not aged or not years[0] <= step_year < design_year):
        second_step = {
            "year": step_year,
            "applied": False,
            "note": "the whole plant is bought in year 0: "
            + (
                "the step needs asset ageing on, whose yearly replay checks it"
                if not aged
                else f"the plant is sized for year {design_year}, not after year {step_year}"
            ),
        }
        step_year = 0
    if aged:
        first = None
        if step_year:
            first = _first_step(
                inp, p, full, serve[step_year], step_year, floors, wind_full, cap, hydro_full
            )
            if first is None:
                # the release's defaults turned this path on everywhere (12 Dec 2026): a plant that
                # cannot serve the step's year inside the cap at the battery's replacement health
                # is bought whole in year 0, as the step's own rule does for any year over the cap
                second_step = {
                    "year": step_year,
                    "applied": False,
                    "note": "the whole plant is bought in year 0: even the whole plant cannot "
                    f"serve year {step_year} inside the unserved cap at the battery's health at "
                    "replacement",
                }
            else:
                ageing_ledger, fuel_by_year = _ageing_dispatch(
                    inp, serve, full, pr, p, wind_full, cap, hydro_full, (step_year, first)
                )
                over = {
                    y: x
                    for y, x in ageing_ledger["unserved"]["share_by_year"].items()
                    if x > float(p["max_unserved_share"]) + 1e-6
                }
                second_step = _second_step(s, first, step_year, float(p["pv_dc_ac_ratio"]), over)
                if not second_step["applied"]:
                    first = None
        if first is None:
            ageing_ledger, fuel_by_year = _ageing_dispatch(
                inp, serve, full, pr, p, wind_full, cap, hydro_full
            )
        notes.append(ageing.line(inp.asset_ageing or inp.assumptions))
    sizes = {
        "pv_kwp": _v(s.pv_kwp, "kWp"),
        "pv_inverter_kw": _v(s.pv_kwp / float(p["pv_dc_ac_ratio"]), "kW"),
        "battery_kwh_usable": _v(s.battery_kwh, "kWh"),
        "battery_inverter_kw": _v(s.battery_inverter_kw, "kW"),
        "genset_kw": _v(s.genset_kw, "kW"),
        "genset_new_kw": _v(s.genset_new_kw, "kW"),
        "genset_existing_kept_kw": _v(s.genset_kept_kw, "kW"),
        **({"wind_kw": _v(float(sum(s.wind_kw)), "kW")} if inp.wind is not None else {}),
        **(biomass_sizes(full) if inp.biomass is not None else {}),
        **({"hydro_kw": _v(float(sum(s.hydro_kw)), "kW")} if inp.hydro_column is not None else {}),
    }
    # the load split into the meters', the safety margin's and the network's losses in the
    # year's proportions (on the representative days their weighted total is the year's
    # estimate)
    meter_kwh = float(meters[design_year].sum())
    serve_kwh = meter_kwh * (1.0 + margin) + float(losses[design_year].sum())
    loss_part = float(losses[design_year].sum()) / max(serve_kwh, 1e-9)
    margin_part = meter_kwh * margin / max(serve_kwh, 1e-9)
    loss_kwh = total_load * loss_part
    margin_kwh = total_load * margin_part
    on_top = [
        *(["block 3's safety margin"] if margin > 0 else []),
        *(["the network's losses"] if given else []),
    ]
    energy = {
        "load": _v(
            total_load,
            "kWh/year",
            f"what the supply serves: the load at the meters plus {' and '.join(on_top)}"
            if on_top
            else "the load at the meters",
        ),
        "load_at_meters": _v(total_load - loss_kwh - margin_kwh, "kWh/year"),
        "safety_margin": _v(
            margin_kwh,
            "kWh/year",
            f"block 3's safety margin, {margin:.0%} of the load at the meters"
            if inp.safety_margin is not None
            else MARGIN_OFF,
        ),
        "network_losses": _v(loss_kwh, "kWh/year", "block 7's lines and transformers"),
        "served": _v(served, "kWh/year"),
        "unserved": _v(unserved, "kWh/year"),
        "pv_available": _v(float((w * pv_avail).sum()), "kWh/year"),
        "pv_used": _v(float((w * pv_used).sum()), "kWh/year"),
        "pv_curtailed": _v(float((w * curtailed).sum()), "kWh/year"),
        "battery_discharge": _v(discharged, "kWh/year"),
        "genset": _v(gen_kwh, "kWh/year"),
        **(
            {
                "wind_available": _v(float((w * wind_avail).sum()), "kWh/year"),
                "wind_used": _v(float((w * wind_used).sum()), "kWh/year"),
                "wind_curtailed": _v(float((w * wind_curt).sum()), "kWh/year", ws.CURTAILMENT),
            }
            if wind_avail is not None and wind_used is not None and wind_curt is not None
            else {}
        ),
        **(biomass_energy(full) if bio is not None else {}),
        **(
            {
                "hydro_available": _v(float((w * hydro_avail).sum()), "kWh/year"),
                "hydro_used": _v(float((w * hydro_used).sum()), "kWh/year"),
                "hydro_spilled": _v(float((w * hydro_spill).sum()), "kWh/year", hs.SPILL),
            }
            if hydro_avail is not None and hydro_used is not None and hydro_spill is not None
            else {}
        ),
    }
    shares = {
        "renewable": _v(1 - gen_kwh / max(served, 1e-9), "share", digits=6),
        "diesel": _v(gen_kwh / max(served, 1e-9), "share", digits=6),
        "unserved": _v(unserved / max(total_load, 1e-9), "share", UNSERVED_SIZING, digits=6),
        "pv_curtailed": _v(
            float(curtailed.sum()) / max(float(pv_avail.sum()), 1e-9), "share", digits=6
        ),
        "network_losses": _v(loss_part, "share", "of the energy the supply serves", digits=6),
    }
    if full.replay is not None:
        # on the load the cap is set on (`cap_kwh`), so the share reads against the cap's
        shares["unserved_replay"] = _v(
            full.replay.unserved_kwh / max(float((full.weights * full.load).sum()), 1e-9),
            "share",
            UNSERVED_REPLAY,
            digits=6,
        )
    info = dict(inp.losses_info or {})
    network_losses: dict[str, Value] = {}
    if given:
        network_losses = {
            "annual_kwh": _v(loss_kwh, "kWh/year", str(info.get("basis") or "block 7")),
            "share": shares["network_losses"],
            "no_load_kw": _v(float(info.get("no_load_kw") or 0.0), "kW", digits=4),
            "peak_load_loss_kw": _v(float(info.get("peak_load_loss_kw") or 0.0), "kW"),
            "reference_peak_kw": _v(
                float(info.get("reference_peak_kw") or 0.0),
                "kW",
                "the load at which block 7's peak losses apply",
            ),
        }
    npc = {k_: _v(v_, "USD", digits=2) for k_, v_ in parts.items()}
    lcoe = parts["total"] / max(af * served, 1e-9)
    firm_kw = s.battery_inverter_kw + s.genset_kw
    # The biomass gensets' conditional-availability credit, printed apart from the firm power; off,
    # there is none
    credit = sum(biomass_credit_kw(full)) if full.capped else None
    # the seasonal residue limit's gasifier earns none of it; without cohorts the note is
    # the annual mode's, byte for byte
    credit_note = (
        f"{CONDITIONAL_CREDIT}; the gasifier on the seasonal residue limit's cohorts: "
        f"{bs.SEASONAL_NO_CREDIT}"
        if any(g.cohorts for g in full.capped)
        else ""
    )
    power_floor = floor_view(
        floor,
        floors,
        firm_kw,
        params_in["power_floor"].as_value(),
        floor_in,
        s.floored
        if fk is not None
        else firm_kw + (credit or 0.0) < floor.floor_kw - lp.FLOOR_TOLERANCE_KW,
        conditional_kw=credit,
        conditional_note=credit_note,
    )

    # one-at-a-time sensitivities on the representative days, against the same base
    sens: list[Sensitivity] = []
    t_sens = time.perf_counter()
    # the wind check's side-cases run (block6/32) reads only the sizing, never these
    if not inp.lite and not inp.wind_sides_only:
        ref = _solve(
            rl,
            rc,
            rw,
            pr,
            life,
            money,
            p,
            config,
            floor_kw=fk,
            wind=rwind,
            capped=cap,
            hydro=rhydro,
            hydro_kw=hkw,
        )
        ref_sum = _summary(ref, pr, money, p)
        sens.append(_sens("base", "central", 0.0, "", ref, ref_sum))
        band = float(p["fuel_sensitivity"])
        for case_, f in (("low", 1 - band), ("high", 1 + band)):
            m2 = Money(money.rate, money.years, money.diesel_usd_l * f, money.peak_kw)
            cc = _solve(
                rl,
                rc,
                rw,
                pr,
                life,
                m2,
                p,
                config,
                floor_kw=fk,
                wind=rwind,
                capped=cap,
                hydro=rhydro,
                hydro_kw=hkw,
            )
            sens.append(
                _sens("diesel price", case_, m2.diesel_usd_l, "USD/l", cc, _summary(cc, pr, m2, p))
            )
        for label, kw in (("PV cost", "pv_case"), ("battery cost", "battery_case")):
            for case_ in ("low", "high"):
                pr2 = prices(inp.catalogue, p, **{kw: case_})  # type: ignore[arg-type]
                cc = _solve(
                    rl,
                    rc,
                    rw,
                    pr2,
                    life,
                    money,
                    p,
                    config,
                    floor_kw=fk,
                    wind=rwind,
                    capped=cap,
                    hydro=rhydro,
                    hydro_kw=hkw,
                )
                val = pr2.pv_array_kwp if kw == "pv_case" else pr2.battery_kwh
                unit = "USD/kWp array" if kw == "pv_case" else "USD/kWh usable"
                sens.append(_sens(label, case_, val, unit, cc, _summary(cc, pr2, money, p)))
    if days_fuel:
        sens = [x.model_copy(update={"fuel_case": days_fuel}) for x in sens]
    sens_s = time.perf_counter() - t_sens

    frontier: list[FrontierPoint] = []
    for share in () if inp.lite or inp.wind_sides_only else config.frontier:
        cc = _solve(
            rl,
            rc,
            rw,
            pr,
            life,
            money,
            p,
            config,
            min_renewable=float(share),
            floor_kw=fk,
            wind=rwind,
            capped=cap,
            hydro=rhydro,
            hydro_kw=hkw,
        )
        ok = cc.sol.status == "Optimal"
        sm = _summary(cc, pr, money, p) if ok else {}
        frontier.append(
            FrontierPoint(
                renewable_share_min=float(share),
                feasible=ok,
                npc_usd=round(sm["npc"], 2) if ok else None,
                lcoe_usd_kwh=round(sm["lcoe"], 6) if ok else None,
                pv_kwp=round(cc.sol.pv_kwp, 3) if ok else None,
                battery_kwh=round(cc.sol.battery_kwh, 3) if ok else None,
                genset_kw=round(cc.sol.genset_kw, 3) if ok else None,
                fuel_case=days_fuel,
                **(other_sources(cc) if ok else {}),
            )
        )

    if inp.has_health_facility:
        notes.append(STABILITY_NOTE)
    flag = {
        True: "block 5 flags the site's mean wind speed above the threshold",
        False: "block 5 finds the mean wind speed below the threshold",
        None: "block 5 has no wind speed for the site",
    }[inp.wind_flag]
    if inp.wind is None:
        notes.append(f"wind is not sized ({flag}); a wind option needs an hourly wind year")
    else:
        notes.append(
            "wind sized on block 5's reading: the default case at the "
            f"power-house plot; {ws.FIRM}; {ws.SCREEN}"
        )
    if inp.biomass is not None:
        residues = {f.pool: f for f in inp.biomass.fuels}.get("residues")
        if residues is None or not seasonal_fuel(residues):
            notes.append(
                "biomass sized on block 5's reading: a gasifier genset on "
                f"the crop residues and a biogas genset on the cattle dung; {bs.SCREEN}; "
                f"{bs.FIRM}"
            )
        else:
            # the seasonal residue limit on: what is modelled
            gasifier = (
                "a gasifier genset on the crop residues' cohorts"
                if residues.cohorts
                else "the gasifier genset not evaluated (no residue cohort has a checked GGCMI "
                "date)"
            )
            notes.append(
                f"biomass sized on block 5's reading: {gasifier} and a "
                f"biogas genset on the cattle dung; {bs.SCREEN_SEASONAL}; {bs.FIRM}"
            )
    if not aged:
        notes.append(
            f"sized for year {design_year}, the year of largest demand, repeated over the project "
            "(the preview's convention); block 8 gets each year's fuel scaled by that year's energy"
        )
    if inp.resource_note:
        notes.append(inp.resource_note)

    days = np.arange(365)
    month_of_day = np.minimum(
        np.searchsorted(
            np.cumsum([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]), days, side="right"
        ),
        11,
    )
    month_h = np.repeat(month_of_day, 24)

    def monthly(x: np.ndarray) -> list[float]:
        return [round(float(x[month_h == mth].sum()), 3) for mth in range(12)]

    if full_year:
        resolution = (
            f"8,760 hours for the sizes and dispatch; {len(rw)} representative days for the "
            "lifetime fixed point, the sensitivities and the frontier"
        ) + (f"; {days_fuel}" if days_fuel else "")
        mix = {
            "load": monthly(load),
            "network_losses": monthly(losses[design_year]),
            "pv_used": monthly(pv_used),
            "battery_discharge": monthly(s.discharge),
            "genset": monthly(s.genset),
            "unserved": monthly(s.unserved),
            **({"wind_used": monthly(wind_used)} if wind_used is not None else {}),
            **({"biomass": monthly(bio)} if bio is not None else {}),
            **({"hydro_used": monthly(hydro_used)} if hydro_used is not None else {}),
        }
        week = {
            "load": [round(float(x), 3) for x in load[:168]],
            "network_losses": [round(float(x), 3) for x in losses[design_year][:168]],
            "pv_used": [round(float(x), 3) for x in pv_used[:168]],
            "battery_net": [round(float(x), 3) for x in (s.discharge - s.charge)[:168]],
            "genset": [round(float(x), 3) for x in s.genset[:168]],
            "soc": [round(float(x), 3) for x in s.soc[:168]],
            **(
                {"wind_used": [round(float(x), 3) for x in wind_used[:168]]}
                if wind_used is not None
                else {}
            ),
            **({"biomass": [round(float(x), 3) for x in bio[:168]]} if bio is not None else {}),
            **(
                {"hydro_used": [round(float(x), 3) for x in hydro_used[:168]]}
                if hydro_used is not None
                else {}
            ),
        }
        dispatch = {
            "load_kw": load,
            "network_losses_kw": losses[design_year],
            "pv_available_kw": pv_avail,
            "pv_used_kw": pv_used,
            "pv_curtailed_kw": curtailed,
            "battery_charge_kw": s.charge,
            "battery_discharge_kw": s.discharge,
            "battery_soc_kwh": s.soc,
            "genset_kw": s.genset,
            "unserved_kw": s.unserved,
            **(
                {
                    "wind_available_kw": wind_avail,
                    "wind_used_kw": wind_used,
                    "wind_curtailed_kw": wind_curt,
                }
                if wind_avail is not None
                else {}
            ),
            **{
                f"{bs.TECH[g.pool]['series']}_kw": out
                for g, out in zip(full.capped, s.capped, strict=True)
            },
            **(
                {
                    "hydro_available_kw": hydro_avail,
                    "hydro_used_kw": hydro_used,
                    "hydro_spilled_kw": hydro_spill,
                }
                if hydro_avail is not None and hydro_used is not None and hydro_spill is not None
                else {}
            ),
        }
    else:
        resolution = f"{len(rw)} representative days for everything (the preview in loops)" + (
            f"; {days_fuel}" if days_fuel else ""
        )
        mix, week, dispatch = {}, {}, {}

    # a run whose full year's chosen solve failed keeps the version `printed_version` gives:
    # block6/37 at least, block6/39 only with a hydro scheme or a wind case to size, the runs the
    # tie reaches, and block6/40 with a biomass record that can move
    result = base.model_copy(
        update={
            "design_year": design_year,
            "service_continuity": service_continuity(
                load, s.unserved, period=f"design year {design_year} (8,760 hours)"
            )
            if full_year
            else ServiceContinuity(),
            "critical": _critical(
                inp,
                p,
                meters[design_year],
                load,
                cf,
                s,
                full,
                pr,
                final_life,
                money,
                config,
                design_year=design_year,
                full_year=full_year,
                params=params_in,
            )
            if inp.critical_by_year is not None
            else {},
            "ecooking_draw": _ecooking_draw(inp, p, s, params_in)
            if inp.ecooking is not None and bool(p["ecooking_draw_check"])
            else {},
            "resolution": resolution,
            "sizes": sizes,
            "energy_kwh": energy,
            "network_losses": network_losses,
            "shares": shares,
            "fuel": {
                "litres_per_year": _v(fuel_l, "l/year"),
                "cost_usd_per_year": _v(fuel_l * money.diesel_usd_l, "USD/year", digits=2),
                "diesel_usd_l": inp.diesel_usd_l,
                "litres_by_year": fuel_by_year,
                **({"asset_ageing": ageing_ledger} if aged else {}),
            },
            "second_step": second_step,
            "battery": {
                "equivalent_full_cycles_per_year": _v(cycles, "cycles/year"),
                # from the lifetime fixed point on representative days (labelled, point 5)
                "life_years_used": _v(life.battery_years, "years", days_fuel),
                "life_years_from_dispatch": _v(final_life.battery_years, "years"),
            },
            "genset": {
                "running_hours_per_year": _v(float(running_h), "h/year", digits=0),
                "life_years_used": _v(life.genset_years, "years", days_fuel),
                "life_years_from_dispatch": _v(final_life.genset_years, "years"),
                "om_usd_per_year_from_hours": _v(
                    running_h * pr.om_genset_hour, "USD/year", digits=2
                ),
            },
            "genset_units": genset_units,
            "npc": npc,
            "lcoe_usd_kwh": Value(
                value=round(lcoe, 6),
                unit="USD/kWh",
                tag=Tag.DEFAULT,
                note="generation cost: NPC over the discounted energy served",
            ),
            "emissions": {
                "diesel_t_co2_per_year": _v(fuel_l * co2 / 1000, "t CO2/year"),
                "diesel_only_baseline_t_co2_per_year": _v(baseline_l * co2 / 1000, "t CO2/year"),
                "avoided_t_co2_per_year": _v((baseline_l - fuel_l) * co2 / 1000, "t CO2/year"),
            },
            "unit_costs": {
                **pr.sources,
                "npc_per_pv_kwp": _v(full.unit.pv_kwp, "USD per kWp", digits=4),
                "npc_per_battery_kwh": _v(full.unit.battery_kwh, "USD per kWh", digits=4),
                "npc_per_battery_inverter_kw": _v(
                    full.unit.battery_inverter_kw, "USD per kW", digits=4
                ),
                "npc_per_genset_kw": _v(full.unit.genset_kw, "USD per kW", digits=4),
                "npc_per_genset_kwh_a_year": _v(
                    full.unit.energy_genset_kwh, "USD per kWh a year", digits=6
                ),
                "annuity_factor": _v(af, "years", digits=6),
                **(wind_unit_costs(inp, p) if wind_full else {}),
                **(biomass_unit_costs(inp, p, cap) if cap else {}),
            },
            "sensitivities": sens,
            "frontier": frontier,
            "solve": {
                "status": s.status,
                "rows": s.rows,
                "columns": s.cols,
                "fixed_point_passes": passes,
            },
            "timings": {
                "build_s": round(s.build_s, 3),
                "solve_s": round(s.solve_s, 3),
                "fixed_point_s": round(fixed_point_s, 3),
                "sensitivities_s": round(sens_s, 3),
                "total_s": round(time.perf_counter() - t_start, 3),
            },
            "monthly_mix_kwh": mix,
            "first_week": week,
            "notes": notes,
            "power_floor": power_floor,
            "dispatch": dispatch,
        }
    )
    if inp.wind is not None:
        t_w = time.perf_counter()
        w_rec = wind_record(inp, p, pr, money, result, full, served)
        side_s = search_seconds(w_rec)  # out of the record before it is stored
        if inp.wind_sides_only and not inp.lite:
            # the wind check (block6/32): the two side cases' records alone, with their clock
            sides = {k: w_rec[k] for k in ("optimistic", "low_price") if k in w_rec}
            return base.model_copy(
                update={
                    "wind": sides,
                    "timings": {**side_s, "wind_sides_s": round(time.perf_counter() - t_w, 3)},
                }
            )
        result = result.model_copy(update={"wind": w_rec, "timings": {**result.timings, **side_s}})
    if inp.biomass is not None:
        record = biomass_record(inp, p, money, full)
        # The consumed fuel follows each year's load, as the diesel's litres do, each genset at most
        # its whole year; only on a run with a biomass budget, wind or not
        if has_biomass_fuel(inp):
            ratio = {y: annual[y] / max(annual[design_year], 1e-9) for y in years}
            record["procurement"]["consumed_usd_by_year"] = consumed_by_year(record, ratio)
            record["procurement"]["by_year_basis"] = FUEL_BY_YEAR_BASIS
        held_b = inp.biomass_held
        if (
            held_b is not None
            and held_b.record.get("store_from_run")
            and not {"store_bought", "store"} & set(held_b.record)
        ):
            # E3's clock: the gasifier the pages chose on the days, its store priced from this
            # run's own full-year dispatch, as block 8 bills it; once, right after the search
            # (the loop's passes hold the units with the store already priced)
            kw_res = float(held_b.kw_by_pool.get("residues", 0.0))
            loose, _, why = biomass_store(full, inp, kw_res)
            if loose is not None and loose.complete:
                record["store_from_run"] = {"store_bought": store_bought(loose, pr, money)}
            else:
                why = why or (loose.flag if loose is not None else "") or "no store"
                record["store_from_run"] = {"store": f"not priced from the run's dispatch: {why}"}
        update: dict[str, Any] = {"biomass": record}
        season = record.get("season") or {}
        if "representative_days" in season:
            # the representative-day results this run made: the lives always, the
            # sensitivities and the frontier when it ran them (point 5)
            made = (True, bool(sens), bool(frontier))
            season["representative_days"]["results"] = [
                r for r, on in zip(bs.SEASONAL_REPRESENTATIVE_RESULTS, made, strict=True) if on
            ]
        if season.get("status") == "failed":
            # a replay that fails its check says so on the run, never as computed (point 2)
            update["notes"] = [
                *result.notes,
                f"the seasonal residue limit's replay failed: {season.get('reason')}",
            ]
        result = result.model_copy(update=update)
    if hydro_rec is not None:
        # The schemes beside the run, the licensing flag on the run's own plant where no scheme was
        # chosen
        assert inp.hydro is not None
        if "licensing" in hydro_rec and hydro_rec["licensing"] is None:
            hydro_rec = {
                **hydro_rec,
                "licensing": hs.licensing_flag(inp.hydro.iso3, _plant_kw(result)),
            }
        result = result.model_copy(update={"hydro": hydro_rec})
    return result


def _sens(
    parameter: str, case: str, value: float, unit: str, c: Sizing, sm: Mapping[str, float]
) -> Sensitivity:
    return Sensitivity(
        parameter=parameter,
        case=case,
        value=round(float(value), 6),
        unit=unit,
        npc_usd=round(sm["npc"], 2),
        lcoe_usd_kwh=round(sm["lcoe"], 6),
        pv_kwp=round(c.sol.pv_kwp, 3),
        battery_kwh=round(c.sol.battery_kwh, 3),
        genset_kw=round(c.sol.genset_kw, 3),
        diesel_share=round(sm["diesel_share"], 6),
        **other_sources(c),
    )


def other_sources(c: Sizing) -> dict[str, float]:
    """The wind and the biomass gensets a sensitivity or frontier row holds, kW, only where the run
    sizes them, so a run without keeps its bytes."""
    out: dict[str, float] = {}
    if c.sol.wind_kw:
        out["wind_kw"] = round(float(sum(c.sol.wind_kw)), 3)
    if c.sol.capped_kw:
        out["biomass_kw"] = round(float(sum(c.sol.capped_kw)), 3)
    return out


def _first_step(
    inp: SupplyInputs,
    p: Mapping[str, Any],
    design: Sizing,
    serve: np.ndarray,
    year: int,
    floors: Mapping[int, Any],
    wind_full: tuple[lp.WindColumn, ...],
    capped: tuple[lp.CappedGenerator, ...],
    hydro_full: tuple[lp.WindColumn, ...],
) -> lp.Solution | None:
    """An aged run's alone. None where even the whole plant cannot serve that year inside the cap so
    (its yearly replay reports such a year): the step is not taken."""
    s = design.sol
    cf = np.asarray(inp.pv_per_kwp, dtype=np.float64) * ageing.pv_factor(year - 1)
    load = np.asarray(serve, dtype=np.float64)
    weights, wcols, hcols = None, wind_full, hydro_full
    if inp.resolution != "full":
        load, cf, weights, both = _days(
            load, cf, wind_full + hydro_full, int(p["representative_days"])
        )
        wcols, hcols = both[: len(wind_full)], both[len(wind_full) :]
    sol = lp.solve(
        load,
        cf,
        design.unit,
        _tech(p, inp.config),
        float(p["max_unserved_share"]),
        day_weights=weights,
        firm_min_kw=floors[year].floor_kw if bool(p["power_floor"]) else None,
        genset_fixed_kw=s.genset_new_kw,
        battery_soh=ageing.REPLACE_SOH,
        wind=wcols,
        fixed_wind=s.wind_kw if wcols else None,
        capped=capped,
        fixed_capped=s.capped_kw if capped else None,
        hydro=hcols,
        hydro_kw=s.hydro_kw if hcols else (),
        # a hair above the plant's own sizes, so its own rounding never makes the step infeasible
        size_caps=(
            s.pv_kwp * (1.0 + 1e-9),
            s.battery_kwh * (1.0 + 1e-9),
            s.battery_inverter_kw * (1.0 + 1e-9),
        ),
    )
    if sol.status != "Optimal":
        return None
    return sol


def _second_step(
    s: lp.Solution, first: lp.Solution, year: int, dc_ac: float, over: Mapping[str, float]
) -> dict[str, Any]:
    """The record of a plant bought in two steps, and whether every year to the step stays
    inside the unserved cap (`over`: the years that do not)."""

    def sizes(x: lp.Solution) -> dict[str, float]:
        return {
            "pv_kwp": float(x.pv_kwp),
            "pv_inverter_kw": float(x.pv_kwp) / dc_ac,
            "battery_kwh_usable": float(x.battery_kwh),
            "battery_inverter_kw": float(x.battery_inverter_kw),
        }

    a, b = sizes(first), sizes(s)
    a = {k: min(v, b[k]) for k, v in a.items()}
    return {
        "year": year,
        "applied": not over,
        "first": {k: round(v, 3) for k, v in a.items()},
        "added": {k: round(b[k] - v, 3) for k, v in a.items()},
        "first_share": {k: round(v / b[k], 6) if b[k] > 1e-9 else 1.0 for k, v in a.items()},
        "note": f"the plant's first part serves years 1 to {year}; the rest is bought at the end "
        f"of year {year}"
        if not over
        else f"the whole plant is bought in year 0: its first part would leave more than the cap "
        f"unserved in years {', '.join(over)}",
    }


def _ageing_dispatch(
    inp: SupplyInputs,
    serve: Mapping[int, np.ndarray],
    design: Sizing,
    pr: Prices,
    p: Mapping[str, Any],
    wind_full: tuple[lp.WindColumn, ...] = (),
    capped: tuple[lp.CappedGenerator, ...] = (),
    hydro_full: tuple[lp.WindColumn, ...] = (),
    step: tuple[int, lp.Solution] | None = None,
) -> tuple[dict[str, Any], dict[str, float]]:
    """Replay each year at fixed new sizes and its end-year health. Wind is held at its sizes too,
    its output not faded (no wind ageing rule), and so are the biomass gensets, each year on
    its fuel's same yearly budget. `step`: a year and the part of the plant that runs to its end,
    the rest new after."""
    plant = design.sol
    last, part = step if step is not None else (0, plant)
    additions = {1: plant.battery_kwh}
    if step is not None:
        additions = {
            1: min(part.battery_kwh, plant.battery_kwh),
            last + 1: max(plant.battery_kwh - part.battery_kwh, 0.0),
        }
    years = sorted(serve)
    discharges: list[float] = []
    fuels: dict[str, float] = {}
    pv_rows = []
    shares: dict[str, float] = {}
    for year in years:
        # the sizes that run in this year: the plant's, or its first part to the step's end
        s = part if step is not None and year <= last else plant
        fixed = (s.pv_kwp, s.battery_kwh, s.battery_inverter_kw, s.genset_new_kw, s.genset_kept_kw)
        yield_ = ageing.pv_factor(year - 1)
        if step is not None and year > last and plant.pv_kwp > 1e-9:
            old = min(part.pv_kwp, plant.pv_kwp) / plant.pv_kwp
            yield_ = old * yield_ + (1.0 - old) * ageing.pv_factor(year - last - 1)
        cf = np.asarray(inp.pv_per_kwp) * yield_
        load = serve[year]
        weights = None
        wcols = wind_full
        hcols = hydro_full
        if inp.resolution != "full":
            load, cf, weights, both = _days(
                load, cf, wind_full + hydro_full, int(p["representative_days"])
            )
            wcols, hcols = both[: len(wind_full)], both[len(wind_full) :]
        w = np.ones(len(load)) if weights is None else np.repeat(weights, 24)
        # Within a year, cumulative EFC and usable capacity form a fixed point.
        guess = 0.0
        for _ in range(50):
            ledger = ageing.battery_cohorts(
                additions,
                [*discharges, guess],
                calendar=pr.battery_calendar,
                cycles=pr.battery_cycles,
            )
            usable = ledger["annual"][-1]["usable_kwh"]
            health = usable / s.battery_kwh if s.battery_kwh > 1e-9 else 1.0
            sol = lp.solve(
                load,
                cf,
                design.unit,
                _tech(p, inp.config),
                1.0,
                day_weights=weights,
                battery_soh=health,
                fixed=fixed,
                wind=wcols,
                fixed_wind=s.wind_kw if wcols else None,
                capped=capped,
                fixed_capped=s.capped_kw if capped else None,
                hydro=hcols,
                hydro_kw=s.hydro_kw if hcols else (),
            )
            if sol.status != "Optimal":
                raise RuntimeError(f"asset ageing replay failed in year {year}: {sol.status}")
            annual_sizing = Sizing(
                sol=sol,
                unit=design.unit,
                life=design.life,
                weights=w,
                load=load,
                cf=cf,
                wind=wcols,
                capped=capped,
                hydro=hcols,
            )
            discharged = float((w * sol.discharge).sum())
            unserved = float((w * sol.unserved).sum())
            if design.combination is not None and p["genset_fuel_curve"] == "affine":
                # PV and wind at the design's sizes, and this year's biomass dispatch
                held = must_take_kw(cf, s, wcols, hcols) if hcols else renewable_kw(cf, s, wcols)
                if sol.capped:
                    held = held + capped_kw_hourly(sol)
                replay = min_load_replay(
                    load,
                    held,
                    sol.genset,
                    design.combination.units_kw,
                    usable,
                    s.battery_inverter_kw,
                    (float(sol.soc[-1]),) if weights is None else tuple(sol.soc[23::24]),
                    float(p["battery_eta_charge"]),
                    float(p["battery_eta_discharge"]),
                    w,
                    None if weights is None else 24,
                    float(p["genset_min_load"]),
                )
                annual_sizing.replay = replay
                discharged = float(
                    (
                        w
                        * np.maximum(
                            load - held - replay.genset_kw - replay.unserved_kw,
                            0.0,
                        )
                    ).sum()
                )
                unserved = replay.unserved_kwh
            if abs(discharged - guess) <= 1e-5:
                break
            guess = discharged
        else:
            raise RuntimeError(f"asset ageing battery SOH did not converge in year {year}")
        discharges.append(discharged)
        fuels[str(year)] = round(_fuel_litres(annual_sizing, p), 3)
        shares[str(year)] = round(unserved / max(float((w * load).sum()), 1e-9), 6)
        pv_rows.append(
            {
                "year": year,
                "from_year": 1,
                "age": year - 1,
                "factor": yield_,
                "available_kwh": float((w * cf).sum()) * s.pv_kwp,
                "unserved_kwh": unserved,
            }
        )
    # no replacement at the end of the project's last year, where block 8 buys none
    ledger = ageing.battery_cohorts(
        additions,
        discharges,
        calendar=pr.battery_calendar,
        cycles=pr.battery_cycles,
        horizon=int(inp.project_years),
    )
    cap = float(p["max_unserved_share"])
    worst = max(shares, key=lambda y: shares[y])
    # The sizing's check, each year replayed at its own health
    unserved_out = {
        "share_by_year": shares,
        "worst_year": int(worst),
        "worst_share": shares[worst],
        "cap": cap,
        "within_cap": shares[worst] <= cap + 1e-6,
    }
    return {**ledger, "pv_cohorts": pv_rows, "unserved": unserved_out}, fuels
