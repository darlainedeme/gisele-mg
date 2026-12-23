"""Block 6's reported supply engine: MicroGridsPy on the run's inputs.

The preview LP (`gisele.core.block6.supply`) sizes the supply inside the affordability loop and the
Monte Carlo draws, fast. MicroGridsPy (`gisele.core.block6.mgpy`, the documented 2.1 ported
headless) sizes it once more at the tariff the verdict reports, year by year over the project with
capacity expansion, and its sizes are the ones the report costs and prints.

This module writes MicroGridsPy's inputs from the run and reads its results back:

- demand, the load block 6 serves at the verdict's tariff (the meters' P50 load by year,
  block 3's safety margin when block 6's switch is on and block 7's losses on top), one
  year per project year;
- the renewable series, block 5's typical PV year, kW per kWp; MicroGridsPy's own
  NASA POWER fetch stays off, so the run is deterministic and keyless;
- costs, lifetimes and O&M, block 8's catalogue rows priced as block 6 prices them;
- the discount rate, the lens's;
- a brownfield generator where block 6 has one; grid connection off; multi-objective off;
  unit commitment (MILP, with the generator's partial-load curve) off by default and on
  as the named sensitivity `mgpy.milp`.

Time. Every year on its 8,760 hours makes a linear programme of about 1.6 million variables for a
20-year project, whose solve grows faster than the years (on the reference site: one year 13 s, two
years 52 s). So the capacity expansion runs on a reduced year of representative days in every year,
and the final year is then solved on its full 8,760 hours with the sizes fixed, which gives the
dispatch, the fuel, the unserved energy and the curtailment the page shows. The representative days
are block 6's (k-means on the load and the sun, the hardest day kept), each repeated for its share
of the year; the operating costs, the lost-load cost and the battery's wear are counted for the days
each one stands for through their prices, since MicroGridsPy weighs every period alike.
`mgpy.resolution` = "full" solves every year's 8,760 hours instead.

Battery degradation. MicroGridsPy 2.1 counts battery wear as a replacement cost on every
kWh charged and discharged (the battery's price over twice its cycle life); it has no
capacity fade, which the default branch's 0.4 refactor adds. The wear cost is always on.

The power floor. Block 6's LP carries a floor on its firm power, the battery inverter-charger and
the generators; MicroGridsPy 2.1 prices no battery power and the bridge rates its inverter-charger
from the dispatch after the solve (`inverter_check`), so the floor has no variable to bind in its
linear programme without a change to upstream's constraints. Its sizing is checked against the floor
instead (`floor_check`): each expansion step's inverter-charger and generator against the largest
floor of the years it covers, pass or fail with the shortfall. The solve is as it was, except with a
hydro scheme held: the scheme gives no firm power, so the solve then holds each step's battery power
at its C-rate and the diesel generator at least at the floor (`_hydro_floor`) and the
inverter-charger is rated at least the floor less the generator (`hold_inverter`), as block 6's LP
holds them.

Convergence, not the clock. Every solve stops when it converges: the LP at its optimum, the MILP
within `mgpy.mip_gap`, on one HiGHS thread with a fixed seed. The inverter-charger's check
re-dispatches until its bisection closes to 1% of the rating, however long that takes.
`mgpy.safety_limit_s` is a safety stop, not a stopping rule: a step still solving then fails, naming
the limit, and keeps no answer. Before, the expansion and the check stopped at 780 s and fell back
to GLPK, and the check's re-dispatches stopped at 840 s from the start, so a busy machine could size
another inverter-charger, or another plant, from the same inputs.

`solve_payload` runs in a worker process of the process computing the run: the run
worker's container on the hosted profile (a remote worker, away from the
API container), the server locally; everything it takes and returns is plain data.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from gisele.core.block6 import ageing, mgpy_ageing
from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6.continuity import ServiceContinuity, service_continuity
from gisele.core.block6.lp import representative_days
from gisele.core.block6.mgpy.errors import SafetyLimit, SolveFailed
from gisele.core.block6.supply import (
    BUILT_KW,
    GENSET_UNITS,
    MARGIN_OFF,
    Prices,
    SupplyConfig,
    annuity,
    battery_life_years,
    collectable_t,
    consumed_by_year,
    genset_frontier,
    genset_life_years,
    installed_share,
    margin_share,
    prices,
    replacement_factor,
    replacement_parts,
    running_hours,
)
from gisele.core.block6.wind_supply import WindClass
from gisele.core.costs import CostRow
from gisele.core.params import Param, param, resolve, values
from gisele.core.types import Tag, Value

JOINT_OUTPUT_VERSION = "mgpy/38"
# the floor carried with a held scheme, or credited to a biomass genset
FLOOR_OUTPUT_VERSION = "mgpy/31"
CODE_VERSION = "mgpy/54"
# a run with a held hydro scheme prints this
HYDRO_OUTPUT_VERSION = "mgpy/35"
# the biomass fuel's collectable year, which a run with a biomass genset prints
BIOMASS_OUTPUT_VERSION = "mgpy/30"
# the reader's words, which every run without a biomass genset prints
WORDS_OUTPUT_VERSION = "mgpy/29"
SOURCES_OUTPUT_VERSION = WORDS_OUTPUT_VERSION
WIND_OUTPUT_VERSION = SOURCES_OUTPUT_VERSION
OFF_OUTPUT_VERSION = WORDS_OUTPUT_VERSION
UPSTREAM = "github.com/MicroGridsPy/MicroGridsPy"
UPSTREAM_VERSION = "2.1"
UPSTREAM_COMMIT = "1838a6c4b2937a2255223098d14621d2d5a951a6"
PIN = f"MicroGridsPy {UPSTREAM_VERSION} ({UPSTREAM}, commit {UPSTREAM_COMMIT[:7]})"
LHV_WH_L = 10140.0  # diesel, MicroGridsPy 2.1's example and v0.7.2's
FLOWS = ("demand", "pv", "genset", "discharge", "charge", "unserved", "curtailed")
# MicroGridsPy's renewable sources: PV is 1, and wind 2 when block 6 sized wind
PV_SOURCE, WIND_SOURCE = 1, 2
WIND_COLOR = "56B4E9"
BIOMASS_COLORS = {"residues": "8C6D31", "dung": "6B8E23"}
HYDRO_COLOR = "0072B2"
HYDRO_NOTE = (
    "the quick sizing holds the scheme at its rating, and MicroGridsPy carries it as one unit "
    "at every step, at no price in the solve, its hourly potential the reach's available power: "
    "the rest of the plant is sized around it. Its cost, the bill's and the tie line's NPC as "
    "the quick sizing holds it, is added to the costed total as a constant. The system's spill is "
    "split with the PV's (and the wind's) in proportion to each one's output that hour; what "
    "it used is its output less its share, what charges the battery included. It counts for "
    "none of the power floor"
)


def spill_shares(
    curtailed: np.ndarray, pv: np.ndarray, wind: np.ndarray | None, hydro: np.ndarray
) -> dict[str, np.ndarray]:
    """The system's spill each hour split among PV, wind and hydro in proportion to each one's
    output that hour (block 6's D rule), the system total kept: the shares add up to it in every
    hour with any output. Hydro's used is its output less its share, what charges the battery
    included."""
    w = np.zeros_like(pv) if wind is None else wind
    every = pv + w + hydro
    on = every > 1e-12

    def part(x: np.ndarray) -> np.ndarray:
        share: np.ndarray = np.divide(x, every, out=np.zeros_like(every), where=on)
        return np.asarray(curtailed * share, dtype=np.float64)

    out = {"pv_curtailed": part(pv), "hydro_spilled": part(hydro)}
    if wind is not None:
        out["wind_curtailed"] = part(w)
    out["hydro_used"] = np.maximum(hydro - out["hydro_spilled"], 0.0)
    return out


PARAMS: dict[str, Param] = {
    "step_duration_years": param(
        5,
        "years",
        "the capacity-expansion step (MicroGridsPy's multi-year capacity expansion): the "
        "system is sized at the start of each step for the years it covers, and may only "
        "grow, placeholder",
    ),
    "milp": param(
        False,
        None,
        "unit commitment with the generator's partial-load curve (MicroGridsPy's MILP "
        "formulation), a named sensitivity; off by default",
    ),
    "generator_min_output": param(
        0.3,
        "share",
        "the MILP's minimum generator loading, MicroGridsPy 2.1's example value, placeholder",
    ),
    "generator_pgen": param(
        0.01,
        "share",
        "the MILP's no-load cost as a share of the full-load cost, MicroGridsPy 2.1's "
        "example value, placeholder",
    ),
    "resolution": param(
        "representative",
        None,
        "'representative': the capacity expansion on representative days in every year, then "
        "the final year on its 8,760 hours with the sizes fixed; 'full': every year's 8,760 "
        "hours, which on the reference site's 20 years ran past 20 minutes and 15 GB of memory "
        "without finishing (past five minutes, the reduced year)",
    ),
    "representative_days": param(
        24,
        "days",
        "the representative days (block 6's k-means on the load and the sun, the hardest day kept)",
    ),
    "reduced_year_days": param(
        73,
        "days",
        "the reduced year the representative days make, each repeated for its share of "
        "the year (73 days: each day of it stands for five)",
    ),
    "safety_limit_s": param(
        7200.0,
        "s",
        "a safety stop, not a stopping rule: each solve stops when it converges, and a step still "
        "solving after this long fails, naming the limit, with no answer kept; two hours against "
        "the five minutes the smoke's site takes and the run worker's four hours, placeholder",
    ),
    "mip_gap": param(0.01, "share", "the MILP's relative gap, MicroGridsPy 2.1's GLPK value"),
    "inverter_unmet_share": param(
        0.001,
        "share of the final year's demand",
        "the unmet load the inverter-charger check's re-dispatch, capped at the rating, may add "
        "before the rating is raised: 0.1% of the final year's demand, placeholder. It was 0.01 "
        "kWh, so a few kWh a year bought tens of kW of inverter-charger",
    ),
    "sources": param(
        "joint",
        None,
        "'held': wind, biomass and hydro stay at what block 6's own search chose; 'joint': "
        "MicroGridsPy sizes them with the PV, the battery and the generator, then picks the "
        "cheapest of the neighbouring whole-unit choices (`mgpy_joint`)",
    ),
    "signed_salvage": param(
        True,
        None,
        "let the salvage value go below zero. MicroGridsPy 2.1 stands in for a short-lived "
        "generator's replacements with a negative salvage, but declares the sum non-negative, so "
        "a plant with one must buy enough PV, late, to bring the sum back to zero",
    ),
    "cap_final_year": param(
        True,
        None,
        "enforce the unserved-energy cap on the final year's 8,760 hours: where the expansion's "
        "sizes exceed it, the last step takes the least extra PV and battery that meet it",
    ),
    "final_year_growth_until_met": param(
        True,
        None,
        "where five additions of PV and battery leave the final year over the unserved-energy "
        "cap, keep adding, each addition twice the last one's multiple of what is missing, "
        "until the year is inside it; a plant that still is not after 15 additions fails and "
        "says how far it is. A plant short by less than the settling tolerance (1 Wh, 1 W) that "
        "the cap in force then refuses takes that too. On by default; off, both fail. "
        "Reported only where a plant needed either",
    ),
    "power_floor_enforced": param(
        True,
        None,
        "carry block 6's power floor in MicroGridsPy's solve on every run, as with a hydro "
        "scheme held: at each expansion step the battery's power at its C-rate and the "
        "generators at least the largest floor of its years, the inverter-charger rated after "
        "the solve; a plant that still falls short leaves the verdict on the quick sizing, said "
        "as a diagnostic. On by default; off, the floor is checked, not imposed",
    ),
    "steps_when_built": param(
        True,
        None,
        "cost each expansion step's PV and battery in the year it is built, not all at the start",
    ),
    "joint_prune": param(
        True,
        None,
        "the joint search skips a whole-unit choice whose lower bound already reaches the best "
        "plant found: the relaxed optimum, and the plane each solved choice's reduced costs give "
        "(the cost is convex in the held sizes); off, every choice is solved, as first built",
    ),
}
# Printed only where a run moves one, so every other run keeps its bytes
JOINT_SWITCHES = ("sources", "signed_salvage", "cap_final_year", "steps_when_built", "joint_prune")
# the final year's growth past five additions: printed by the result itself, only where a plant went
# past them, so every other plant keeps its bytes
UNTIL_MET = "final_year_growth_until_met"


def shown(params_in: Mapping[str, Param]) -> dict[str, Value]:
    """The parameters a result prints: The only where the run moves one; this step's
    power_floor_enforced only when on, so a run with it off keeps its bytes."""
    return {
        k: v.as_value()
        for k, v in params_in.items()
        if (k not in JOINT_SWITCHES or v.value != PARAMS[k].value)
        and (k != "power_floor_enforced" or v.value is True)
        and k != UNTIL_MET
    }


# the agreement test: MicroGridsPy against the preview LP; wind's 15% is the parity test's, the one
# threshold the table and the test both read
AGREEMENT = {"npc_usd": 0.10, "pv_kwp": 0.15, "battery_kwh": 0.20, "wind_kw": 0.15}
MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


class MgpyResult(BaseModel):
    site_id: str
    status: str  # computed, not_run, failed
    message: str | None = None
    engine: str = PIN
    tariff: dict[str, Any] = Field(default_factory=dict)
    resolution: str | None = None
    discount_rate: Value | None = None
    solve: dict[str, Any] = Field(default_factory=dict)
    sizes: dict[str, Value] = Field(default_factory=dict)
    sizes_by_step: list[dict[str, Any]] = Field(default_factory=list)
    npc_usd: Value | None = None
    lcoe_usd_kwh: Value | None = None
    npc_parts: dict[str, Value] = Field(default_factory=dict)
    investment_by_technology: list[dict[str, Any]] = Field(default_factory=list)
    om_by_technology: list[dict[str, Any]] = Field(default_factory=list)
    yearly: list[dict[str, Any]] = Field(default_factory=list)
    monthly_energy_kwh: list[dict[str, Any]] = Field(default_factory=list)
    typical_days: list[dict[str, Any]] = Field(default_factory=list)
    # the final year's first 168 hours, kW: what the supply page draws (the preview-first
    # design, where MicroGridsPy's sizing replaces the preview's on the page)
    first_week: dict[str, list[float]] = Field(default_factory=dict)
    service_continuity: ServiceContinuity = Field(default_factory=ServiceContinuity)
    final_year: dict[str, Any] = Field(default_factory=dict)
    battery: dict[str, Any] = Field(default_factory=dict)
    generator: dict[str, Any] = Field(default_factory=dict)
    emissions: dict[str, Value] = Field(default_factory=dict)
    agreement: dict[str, Any] = Field(default_factory=dict)
    # MicroGridsPy's sizes and dispatch costed as block 6 costs the preview's (`costed`):
    # the NPC the pages, the banner and the agreement test read
    costed: dict[str, Any] = Field(default_factory=dict)
    # the verdict's point costed again on MicroGridsPy's sizing, beside the preview's: the figures,
    # the banner, the outcome
    verdict: dict[str, Any] = Field(default_factory=dict)
    # its sizing against block 6's power floor (`floor_check`)
    power_floor: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, Any] = Field(default_factory=dict)
    tables: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    parameters: dict[str, Value] = Field(default_factory=dict)
    # The fractional-mix diagnostic, MicroGridsPy's continuous kW of the mix with its rounded
    # procurement allowance beside it (`wind_allowance`), or the record of a verdict's wind it could
    # not carry (`WindDropped`); left out with no wind (the bytes before)
    wind: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    biomass: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    hydro: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    # The joint search beside block 6's own choice; only on a run that asks for it
    joint: dict[str, Any] = Field(default_factory=dict, exclude_if=lambda v: not v)
    code_version: str = OFF_OUTPUT_VERSION


@dataclass(frozen=True)
class WindMix:
    """Block 6's default-case wind as one MicroGridsPy source: the kW-weighted mix of the sized
    classes' hourly output per kW of nameplate, at the kW-weighted unit cost, capped at block 6's
    wind_max_kw. MicroGridsPy sizes its kW, continuous: a fractional-mix diagnostic, with a rounded
    procurement allowance of the mix's largest class shown beside it (`wind_allowance`). One mix, so
    MicroGridsPy cannot change the classes' shares."""

    profile: np.ndarray  # kW per kW of nameplate, 8,760
    usd_kw: float  # the package's capex a kW, before block 6's soft-cost markup
    om_share: float  # a share of installed capex a year (block6.wind_om_share)
    life_years: float  # block6.wind_life_years
    max_kw: float  # block6.wind_max_kw
    largest_class: str
    largest_rated_kw: float
    # each sized class: its name, rated kW and the kW the preview sized
    classes: tuple[tuple[str, float, float], ...] = ()
    # The machines block 6's candidate search chose, held at this kW at every step (None:
    # MicroGridsPy sizes the mix, as before), and whether `usd_kw` is an installed price (its soft
    # costs without the installation share)
    held_kw: float | None = None
    units: int = 0
    price_installed: bool = False


@dataclass(frozen=True)
class WindDropped:
    """A verdict's wind MicroGridsPy could not carry: the gate reads the verdict pass's preview, the
    mix the offer's block 6, and the two can differ. With wind at the verdict and no class sized at
    the offer there is no mix, so the re-cost is on PV alone, a named note and a row in the
    agreement table say so."""

    verdict_wind_kw: float  # the verdict pass's preview (`verdict_supply.preview.wind_kw`)
    offer_wind_kw: float  # the run's block 6 at the offer (`sizes.wind_kw`)

    def note(self) -> str:
        return (
            f"the verdict's pass sized {self.verdict_wind_kw:g} kW of wind, but the offer's "
            f"block 6, whose classes the mix is weighted by, sized {self.offer_wind_kw:g} kW "
            "and no class to mix: MicroGridsPy re-costs the verdict's point on PV alone, one "
            "source, and its agreement table tests wind against the preview's"
        )


@dataclass(frozen=True)
class HydroHeld:
    """The hydro scheme block 6's run holds: its available power each hour at its rating, kW, on
    block 6's clock, and the NPC of its bill and tie line block 6's held column costs it at.
    MicroGridsPy holds it at one unit of its rating at every step, at no price in the solve, and the
    bridge adds the NPC to the costed total."""

    reach_id: int
    rating_kw: float
    available_kw: np.ndarray  # 8,760
    column_npc_usd: float
    record: Mapping[str, Any]  # block 6's `hydro` record of the run, for block 8 and the page


def hydro_readback(h: HydroHeld, fy: Mapping[str, Any]) -> dict[str, Any]:
    """The held scheme as the tab shows it: its reach, its rating at every step, the NPC added as a
    constant, and the final year's output, what served and what spilled."""
    return {
        "reach_id": int(h.reach_id),
        "rating_kw": round(float(h.rating_kw), 3),
        "column_npc_usd": round(float(h.column_npc_usd), 2),
        "available_kwh": fy.get("hydro_kwh"),
        "used_kwh": fy.get("hydro_used_kwh"),
        "spilled_kwh": fy.get("hydro_spilled_kwh"),
        "note": HYDRO_NOTE,
    }


def hydro_source(inp: MgpyInputs) -> int:
    """The held scheme's source: after PV, and after wind when wind is a source."""
    return WIND_SOURCE + len(wind_mixes(inp))


def wind_mixes(inp: MgpyInputs) -> tuple[WindMix, ...]:
    """The wind sources a solve carries, from `WIND_SOURCE` on: the run's one mix, or the joint
    search's classes."""
    return inp.wind_options or (() if inp.wind is None else (inp.wind,))


@dataclass
class MgpyInputs:
    site_id: str
    # kW each hour of each project year: the meters' load at the verdict's tariff
    load_by_year: dict[int, np.ndarray]
    pv_per_kwp: np.ndarray  # kW per kWp, 8,760 (block 5's typical year)
    catalogue: Mapping[str, CostRow]
    diesel_usd_l: Value
    discount_rate: Value  # the lens's (finance.discount_rate)
    block6: Mapping[str, Any]  # block 6's resolved parameters (the preview's)
    project_years: int = 20
    config: SupplyConfig = field(default_factory=SupplyConfig)
    # block 7's losses, kW each hour of each year, served on top of the meters' load
    losses_by_year: dict[int, np.ndarray] | None = None
    # the preview LP's full-year sizing at the same tariff (affordability's
    # verdict_supply.preview): the agreement test's other side and the generator life
    preview: Mapping[str, Any] | None = None
    # the tariff the verdict reports and why MicroGridsPy runs at it
    tariff: Mapping[str, Any] = field(default_factory=dict)
    start_year: int = 2026
    assumptions: Mapping[str, Any] | None = None
    # block 3's safety margin, a share of the meters' load served on top of it, as block 6 serves
    # it; None: none, as when block 6's switch `serve_safety_margin` is off, the default
    safety_margin: Value | None = None
    # block 6's power floor each year on the load MicroGridsPy serves: the preview's at the same
    # point, or block 6's rule on this load; None: not checked
    power_floor_by_year: Mapping[int, float] | None = None
    asset_ageing: Mapping[str, Any] | None = None
    wind: WindMix | None = None
    biomass: bs.BiomassInputs | None = None
    # The whole units block 6's biomass search chose, each pool's kWe (0 for none built), held at
    # every step so both engines size the same; None: MicroGridsPy sizes each genset up to block 6's
    # cap, as before
    biomass_held_kw: Mapping[str, float] | None = None
    # the verdict's pass sized wind, but the offer's block 6 sized no class to mix: MicroGridsPy
    # runs on PV alone, and says so
    wind_dropped: WindDropped | None = None
    hydro: HydroHeld | None = None
    wind_options: tuple[WindMix, ...] = ()
    days: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None
    # block 6's wind record with the joint search's machines in it, where they differ
    wind_record: Mapping[str, Any] | None = None


# ------------------------------------------------------------------ inputs


def biomass_types(inp: MgpyInputs) -> list[tuple[int, bs.BiomassFuel]]:
    """Each fuel block 5's reading found with a year of fuel, as a MicroGridsPy generator
    type after the diesel one (1): the gasifier genset on the crop residues, then the biogas
    genset on the cattle dung, in block 6's order. A fuel with no year of fuel adds no type:
    its genset could not run."""
    if inp.biomass is None:
        return []
    fuels = {f.pool: f for f in inp.biomass.fuels if float(f.budget_kwh) > 0}
    pools = [pool for pool in bs.POOLS if pool in fuels]
    return [(2 + i, fuels[pool]) for i, pool in enumerate(pools)]


def _integer_years(x: float) -> int:
    """A lifetime in whole years (MicroGridsPy's lifetimes are integers), at least one."""
    return max(1, round(float(x)))


def served_by_year(inp: MgpyInputs) -> dict[int, np.ndarray]:
    """The load the supply serves each hour of each project year, kW: the meters', block
    3's safety margin on them (when block 6's switch hands one in) and block 7's losses on
    top, as block 6 serves them."""
    years = sorted(inp.load_by_year)[: int(inp.project_years)]
    losses = inp.losses_by_year or {}
    margin = margin_share(inp.safety_margin)
    return {
        y: np.asarray(inp.load_by_year[y], dtype=np.float64) * (1.0 + margin)
        + np.asarray(losses.get(y, np.zeros(len(inp.load_by_year[y]))), dtype=np.float64)
        for y in years
    }


# the digits each emission line is kept to (`build_result`)
EMISSION_DIGITS = {"fuel_project_l": 1, "co2_project_t": 3, "co2_per_kwh_kg": 4}


def fuel_check_ratio(r: MgpyResult) -> float | None:
    """The final year's litres on its 8,760 hours (the check, with the expansion's sizes fixed) over
    the same year's litres on the reduced year: what each year's reduced-year litres are scaled by
    for blocks 8 and 9. None when there is nothing to scale by: no final year, or a reduced year
    that burns no fuel in it."""
    fy = r.final_year
    if not r.yearly or fy.get("fuel_l") is None:
        return None
    reduced = float(r.yearly[-1].get("fuel_l") or 0.0)
    if reduced <= 0:
        return None
    return float(fy["fuel_l"]) / reduced


def mix_classes(
    classes: Sequence[WindClass],
    sized_kw: Mapping[str, float],
    *,
    usd_kw: float,
    om_share: float,
    life_years: float,
    max_kw: float,
) -> WindMix | None:
    """Block 6's default-case wind as one MicroGridsPy source: the kW-weighted mean of the hourly
    output per kW of the classes the preview sized any kW of, each one's curve at its own hub (so a
    class past its cut-out in an hour adds nothing to the mix that hour while another still turns),
    and the largest of them by rated kW (ties by name)."""
    chosen = [c for c in classes if float(sized_kw.get(c.name, 0.0)) > 1e-6]
    total = sum(float(sized_kw[c.name]) for c in chosen)
    if total <= 1e-6:
        return None
    profile = np.zeros(len(chosen[0].profile), dtype=np.float64)
    for c in chosen:
        profile += float(sized_kw[c.name]) * np.asarray(c.profile, dtype=np.float64)
    largest = max(chosen, key=lambda c: (c.rated_kw, c.name))
    return WindMix(
        profile=profile / total,
        usd_kw=float(usd_kw),
        om_share=float(om_share),
        life_years=float(life_years),
        max_kw=float(max_kw),
        largest_class=largest.name,
        largest_rated_kw=float(largest.rated_kw),
        classes=tuple(
            (c.name, float(c.rated_kw), round(float(sized_kw[c.name]), 3)) for c in chosen
        ),
    )


def reduced_year(
    load: np.ndarray,
    pv: np.ndarray,
    k: int,
    days: int,
    wind: np.ndarray | None = None,
    hydro: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Block 6's representative days of a year, each repeated for its share of a reduced year of
    about `days` days: the day of the year each reduced day copies, the chosen days and their
    weights in days. With wind, the mix's shape is among the features, as block 6 clusters on it;
    with a held hydro scheme (its hydro half), the scheme's shape after it, as block 6 clusters on
    the held column, so the reduced year keeps the dry season."""
    shapes = tuple(np.asarray(x, dtype=np.float64) for x in (wind, hydro) if x is not None)
    idx, weights = representative_days(load, pv, k, seed=0, wind=shapes)
    repeats = np.maximum(1, np.round(weights * days / 365.0)).astype(int)
    return np.repeat(idx, repeats), idx, weights


def _take(series: np.ndarray, order: np.ndarray) -> np.ndarray:
    days = np.asarray(series[: 365 * 24], dtype=np.float64).reshape(365, 24)
    return np.asarray(days[order], dtype=np.float64).ravel()


def om_on_capex(share: float, catalogue: Mapping[str, Any], markup: float) -> float:
    """A share of installed capex a year, the base blocks 6 and 8 cost wind's and the biomass
    gensets' O&M on, as a share of the marked-up capex MicroGridsPy's O&M multiplies: the share
    times the installed capex (the hardware with its installation labour) over the marked-up capex.
    One accounting: a kW costs MicroGridsPy what it costs block 6."""
    return float(share) * installed_share(catalogue) / markup if markup > 0 else float(share)


def wind_price(inp: MgpyInputs, wm: WindMix, markup: float) -> tuple[float, float]:
    """Wind's capex a kW with block 6's soft costs and its O&M as a share of that capex, as block 6
    prices the machines (`supply.class_price`): The installed class price takes the markup without
    its installation share and its O&M falls on the installed price; the legacy equipment price
    takes the whole markup and its O&M on the installed capex (`om_on_capex`)."""
    if wm.price_installed:
        m = markup - float(inp.catalogue["installation_labour"].value("central")) / 100.0
        return m * float(wm.usd_kw), (float(wm.om_share) / m if m > 0 else float(wm.om_share))
    return markup * float(wm.usd_kw), om_on_capex(wm.om_share, inp.catalogue, markup)


def om_on_hardware(share: float, markup: float) -> float:
    """PV's and the battery's O&M share, which falls on their maintainable hardware (block 8's
    base), as a share of the marked-up capex MicroGridsPy's O&M multiplies: the share over the
    soft-cost markup. One accounting: a kW costs MicroGridsPy what it costs block 6."""
    return float(share) / markup if markup > 0 else float(share)


def mgpy_parameters(
    inp: MgpyInputs, p: Mapping[str, Any], pr: Prices, peak_kw: float
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """MicroGridsPy's Parameters.dat for the run (its units: W, Wh, USD per W and per Wh,
    O&M as a share of investment a year), the prices it rests on, and the notes on how
    each was mapped."""
    p6 = inp.block6
    m = pr.markup
    notes: list[str] = []
    dc_ac = float(p6["pv_dc_ac_ratio"])
    # PV per watt peak: modules, mounting, DC balance and the inverter at the DC/AC ratio
    pv_usd_w = m * (pr.pv_array_kwp + pr.pv_inverter_kw / dc_ac) / 1000.0
    c_rate = float(p6["battery_c_rate"])
    # the battery per usable watt-hour: the cells with their BMS and enclosure, as block 6 prices
    # them. The inverter-charger is sized from MicroGridsPy's dispatch and costed outside it, so
    # MicroGridsPy 2.1's electronics are nil and its wear, the price over twice the cycle life,
    # falls on the cells
    bat_usd_wh = m * pr.battery_kwh / 1000.0
    cycles = pr.battery_cycles if math.isfinite(pr.battery_cycles) else 1e6
    fuel_l_kwh = float(p6["genset_fuel_l_per_kwh"])
    efficiency = 1.0 / (fuel_l_kwh * LHV_WH_L / 1000.0)
    om_kwh = pr.om_genset_hour / max(float(p6["genset_om_loading"]) * peak_kw, 1e-9)
    diesel = float(inp.diesel_usd_l.value)  # type: ignore[arg-type]
    # the generator's running O&M per kWh, as block 6 counts it, rides on the fuel price:
    # MicroGridsPy's only variable generator cost is its fuel
    # (USD/kWh over litres per kWh: USD a litre, so a litre's cost per kWh is block 6's)
    fuel_price = diesel + om_kwh / fuel_l_kwh
    life_gen = float((inp.preview or {}).get("genset_life_years") or p6["genset_max_life_years"])
    brown = inp.config.configuration == "brownfield" and inp.config.existing_genset_kw > 0
    existing_w = inp.config.existing_genset_kw * 1000.0 if brown else 0.0
    gen_age = (
        max(
            0,
            _integer_years(life_gen) - _integer_years(inp.config.existing_genset_remaining_years),
        )
        if brown
        else 0
    )
    milp = bool(p["milp"])
    unit_kw = float((inp.preview or {}).get("genset_kw") or 0.0)
    smallest_kw = min(u.kw for u in GENSET_UNITS)
    if p6.get("genset_units", False):
        unit_kw = float((inp.preview or {}).get("genset_unit_kw") or smallest_kw)
    elif unit_kw <= 0.5:
        unit_kw = smallest_kw
    params: dict[str, Any] = {
        # project
        "Periods": 8760,
        "Years": int(inp.project_years),
        "Step_Duration": int(p["step_duration_years"]),
        "Min_Last_Step_Duration": 1,
        "Delta_Time": 1.0,
        "StartDate": f"01/01/{inp.start_year} 00:00:00",
        "Scenarios": 1,
        "Scenario_Weight": {1: 1.0},
        "Real_Discount_Rate": float(inp.discount_rate.value),  # type: ignore[arg-type]
        "Investment_Cost_Limit": 1e12,
        "Renewable_Penetration": 0.0,
        "Battery_Independence": 0,
        "Lost_Load_Fraction": float(p6["max_unserved_share"]),
        "Lost_Load_Specific_Cost": float(p6["cost_of_lost_load_usd_kwh"]) / 1000.0,
        # switches
        "Solver": 2,
        "Optimization_Goal": 1,
        "MILP_Formulation": int(milp),
        "Generator_Partial_Load": int(milp),
        "Multiobjective_Optimization": 0,
        "Greenfield_Investment": 0 if brown else 1,
        "Plot_Max_Cost": 0,
        "RE_Supply_Calculation": 0,
        "Demand_Profile_Generation": 0,
        "Grid_Connection": 0,
        "Grid_Availability_Simulation": 0,
        "Grid_Connection_Type": 0,
        "WACC_Calculation": 0,
        "Model_Components": 0,
        "Land_Use": 0,
        "Fuel_Specific_Cost_Calculation": 0,
        "Fuel_Specific_Cost_Import": 0,
        "Pareto_points": 2,
        "Pareto_solution": 1,
        "cost_of_equity": 0.0,
        "cost_of_debt": 0.0,
        "tax": 0.0,
        "equity_share": 0.0,
        "debt_share": 0.0,
        # PV
        "RES_Sources": 1,
        "RES_Names": {1: "Solar PV"},
        "RES_Nominal_Capacity": {1: 1000.0},
        "RES_Inverter_Efficiency": {1: 1.0},
        "RES_Specific_Investment_Cost": {1: pv_usd_w},
        "RES_Specific_OM_Cost": {1: om_on_hardware(pr.om_pv, m)},
        "RES_Lifetime": {1: _integer_years(pr.life_pv)},
        "RES_unit_CO2_emission": {1: 0.0},
        "RES_capacity": {1: 0.0},
        "RES_years": {1: 0},
        "RES_Specific_Area": {1: 0.0},
        "RES_existing_area": {1: 0.0},
        # battery
        "Battery_Specific_Investment_Cost": bat_usd_wh,
        "Battery_Specific_Electronic_Investment_Cost": 0.0,
        "Battery_Specific_OM_Cost": om_on_hardware(pr.om_battery, m),
        "Battery_Discharge_Battery_Efficiency": float(p6["battery_eta_discharge"]),
        "Battery_Charge_Battery_Efficiency": float(p6["battery_eta_charge"]),
        "Battery_Depth_of_Discharge": 1.0,
        "Maximum_Battery_Discharge_Time": 1.0 / c_rate,
        "Maximum_Battery_Charge_Time": 1.0 / c_rate,
        "Battery_Cycles": cycles,
        "Battery_Initial_SOC": 1.0,
        "Battery_capacity": 0.0,
        "BESS_unit_CO2_emission": 0.0,
        "Battery_Nominal_Capacity_milp": 1000.0,
        # generator
        "Generator_Types": 1,
        "Generator_Names": {1: "Diesel generator"},
        "Generator_Efficiency": {1: efficiency},
        "Generator_Specific_Investment_Cost": {1: m * pr.genset_kw / 1000.0},
        "Generator_Specific_OM_Cost": {1: 0.0},
        "Generator_Lifetime": {1: _integer_years(life_gen)},
        "Fuel_Names": {1: "Diesel"},
        "Fuel_LHV": {1: LHV_WH_L},
        "Fuel_Specific_Start_Cost": {1: fuel_price},
        "Fuel_Specific_Cost_Rate": {1: 0.0},
        "Generator_capacity": {1: existing_w},
        "GEN_years": {1: gen_age},
        "GEN_unit_CO2_emission": {1: 0.0},
        "FUEL_unit_CO2_emission": {1: float(p6["diesel_co2_kg_per_l"])},
        "Generator_Min_output": {1: float(p["generator_min_output"])},
        # The chosen unit with the switch on, otherwise the preview, else 7.2 kW
        "Generator_Nominal_Capacity_milp": {1: 1000.0 * unit_kw},
        "Generator_pgen": {1: float(p["generator_pgen"])},
        # grid, off
        "Year_Grid_Connection": 1,
        "Grid_Sold_El_Price": 0.0,
        "Grid_Purchased_El_Price": 0.0,
        "Grid_Lifetime": 0.0,
        "Grid_Distance": 0.0,
        "Grid_Connection_Cost": 0.0,
        "Grid_Maintenance_Cost": 0.0,
        "Maximum_Grid_Power": 0.0,
        "Grid_Average_Number_Outages": 0.0,
        "Grid_Average_Outage_Duration": 0.0,
        "National_Grid_Specific_CO2_emissions": 0.0,
        # the plot colours upstream's results tables carry
        "RES_Colors": {1: "FF8800"},
        "Battery_Color": "4CC9F0",
        "Generator_Colors": {1: "00509D"},
        "Lost_Load_Color": "F21B3F",
        "Curtailment_Color": "FFD500",
        "Energy_To_Grid_Color": "008000",
        "Energy_From_Grid_Color": "800080",
    }
    for w_i, wm in enumerate(wind_mixes(inp), start=WIND_SOURCE):
        # Wind as the second source, a unit of 1 kW of nameplate
        wind_usd_kw, wind_om = wind_price(inp, wm, m)
        wind_usd_w = wind_usd_kw / 1000.0
        for key, val in (
            ("RES_Names", f"Wind, {wm.largest_class}" if inp.wind_options else "Wind"),
            ("RES_Nominal_Capacity", 1000.0),
            ("RES_Inverter_Efficiency", 1.0),
            ("RES_Specific_Investment_Cost", wind_usd_w),
            ("RES_Specific_OM_Cost", wind_om),
            ("RES_Lifetime", _integer_years(wm.life_years)),
            ("RES_unit_CO2_emission", 0.0),
            ("RES_capacity", 0.0),
            ("RES_years", 0),
            ("RES_Specific_Area", 0.0),
            ("RES_existing_area", 0.0),
            ("RES_Colors", WIND_COLOR),
        ):
            params[key] = {**params[key], w_i: val}
        params["RES_Sources"] = w_i
    if inp.hydro is not None:
        hs_i = hydro_source(inp)
        for key, val in (
            ("RES_Names", "Hydro"),
            ("RES_Nominal_Capacity", float(inp.hydro.rating_kw) * 1000.0),
            ("RES_Inverter_Efficiency", 1.0),
            ("RES_Specific_Investment_Cost", 0.0),
            ("RES_Specific_OM_Cost", 0.0),
            ("RES_Lifetime", int(inp.project_years) + 1),
            ("RES_unit_CO2_emission", 0.0),
            ("RES_capacity", 0.0),
            ("RES_years", 0),
            ("RES_Specific_Area", 0.0),
            ("RES_existing_area", 0.0),
            ("RES_Colors", HYDRO_COLOR),
        ):
            params[key] = {**params[key], hs_i: val}
        params["RES_Sources"] = hs_i
    bio = biomass_types(inp)
    for g, fuel in bio:
        t = bs.TECH[fuel.pool]
        for key, val in (
            ("Generator_Names", f"{t['genset'].capitalize()} ({t['fuel']})"),
            ("Generator_Efficiency", 1.0),
            ("Generator_Specific_Investment_Cost", m * float(p6[t["capex"]]) / 1000.0),
            ("Generator_Specific_OM_Cost", om_on_capex(float(p6[t["om"]]), inp.catalogue, m)),
            ("Generator_Lifetime", _integer_years(float(p6[t["life"]]))),
            ("Fuel_Names", t["fuel"].capitalize()),
            ("Fuel_LHV", 1000.0),
            ("Fuel_Specific_Start_Cost", bs.fuel_usd_kwh(fuel, p6)),
            ("Fuel_Specific_Cost_Rate", 0.0),
            ("Generator_capacity", 0.0),
            ("GEN_years", 0),
            ("GEN_unit_CO2_emission", 0.0),
            ("FUEL_unit_CO2_emission", 0.0),
            ("Generator_Min_output", 0.0),
            ("Generator_Nominal_Capacity_milp", 1000.0),
            ("Generator_pgen", 0.0),
            ("Generator_Colors", BIOMASS_COLORS[fuel.pool]),
        ):
            params[key] = {**params[key], g: val}
    if bio:
        params["Generator_Types"] = 1 + len(bio)
    used: dict[str, Any] = {
        "pv_usd_kwp": round(pv_usd_w * 1000.0, 3),
        "pv_array_usd_kwp": round(m * pr.pv_array_kwp, 3),
        "pv_inverter_usd_kw": round(m * pr.pv_inverter_kw, 3),
        "battery_usd_kwh_usable": round(bat_usd_wh * 1000.0, 3),
        "battery_inverter_usd_kw": round(m * pr.battery_inverter_kw, 3),
        "genset_usd_kw": round(m * pr.genset_kw, 3),
        "fuel_usd_l": round(fuel_price, 4),
        "diesel_pump_usd_l": round(diesel, 4),
        # the pump price's share of the fuel price, which splits MicroGridsPy's fuel cost
        # into block 6's fuel and running O&M lines
        "diesel_share_of_fuel_price": round(diesel / fuel_price, 8) if fuel_price > 0 else 1.0,
        "genset_om_usd_kwh": round(om_kwh, 5),
        "genset_efficiency": round(efficiency, 5),
        "battery_cycles": cycles,
        "battery_calendar_years": pr.battery_calendar,
        "battery_wear_usd_per_kwh_cycled": round(bat_usd_wh / (cycles * 2.0) * 1000.0, 6),
        "life_pv_years": _integer_years(pr.life_pv),
        "life_inverter_years": pr.life_inverter,
        "life_genset_years": _integer_years(life_gen),
        "genset_life_hours": pr.genset_hours,
        "om_pv_share": pr.om_pv,
        "om_battery_share": pr.om_battery,
        # the shares fall on the hardware; MicroGridsPy multiplies the marked-up capex
        "om_pv_share_of_capex": round(om_on_hardware(pr.om_pv, m), 8),
        "om_battery_share_of_capex": round(om_on_hardware(pr.om_battery, m), 8),
        "soft_cost_markup": round(m, 6),
        "dc_ac_ratio": dc_ac,
        "c_rate": c_rate,
    }
    if inp.wind is not None:
        wm = inp.wind
        w_usd, w_om = wind_price(inp, wm, m)
        used.update(
            {
                "wind_usd_kw": round(w_usd, 3),
                "om_wind_share": float(wm.om_share),
                "om_wind_share_of_capex": round(w_om, 8),
                "life_wind_years": _integer_years(wm.life_years),
                "wind_max_kw": float(wm.max_kw),
                "wind_largest_class": wm.largest_class,
                "wind_largest_rated_kw": float(wm.largest_rated_kw),
                **(
                    {"wind_held_kw": float(wm.held_kw), "wind_held_units": int(wm.units)}
                    if wm.held_kw is not None
                    else {}
                ),
            }
        )
        mix = ", ".join(f"{name} {kw:g} kW" for name, _, kw in wm.classes) or "none"
        if wm.held_kw is not None:
            notes.append(
                f"wind is MicroGridsPy's second source, the machines block 6's candidate search "
                f"chose at the plot ({wm.units} x {wm.largest_class}, {wm.held_kw:g} kW), held "
                f"at that kW at every step and priced at USD {w_usd:,.0f} a kW with the soft "
                f"costs, O&M {wm.om_share:g} of the installed price a year and a "
                f"{_integer_years(wm.life_years)}-year life, so both engines size the same "
                "choice"
            )
        else:
            notes.append(
                "wind is MicroGridsPy's second source, the kW-weighted mix of the classes the "
                f"preview sized at the plot ({mix}), at USD {w_usd:,.0f} a kW with the soft "
                f"costs, O&M {wm.om_share:g} of installed capex a year and a "
                f"{_integer_years(wm.life_years)}-"
                f"year life, at most {wm.max_kw:g} kW (a D rule): one "
                "mix, so MicroGridsPy cannot change the classes' shares. Its continuous kW is a "
                "fractional-mix diagnostic, costed as it is; a rounded procurement allowance of "
                f"whole {wm.largest_class} turbines, bounded by the cap, is shown beside it and "
                "never counted"
            )
    for g, fuel in bio:
        t = bs.TECH[fuel.pool]
        name = t["series"]
        used.update(
            {
                f"{name}_usd_kw": round(m * float(p6[t["capex"]]), 3),
                f"om_{name}_share": float(p6[t["om"]]),
                f"om_{name}_share_of_capex": round(
                    om_on_capex(float(p6[t["om"]]), inp.catalogue, m), 8
                ),
                f"life_{name}_years": _integer_years(float(p6[t["life"]])),
                f"{name}_fuel_usd_kwh": round(bs.fuel_usd_kwh(fuel, p6), 6),
                f"{name}_budget_kwh": round(float(fuel.budget_kwh), 1),
                **(
                    {f"{name}_held_kw": float(inp.biomass_held_kw.get(fuel.pool, 0.0))}
                    if inp.biomass_held_kw is not None
                    else {}
                ),
            }
        )
        if inp.biomass_held_kw is not None:
            held_kw = float(inp.biomass_held_kw.get(fuel.pool, 0.0))
            notes.append(
                f"the {t['genset']} is held at the whole units block 6's search chose, "
                f"{held_kw:g} kWe at every step, so both engines size the same choice; its year "
                "of fuel still binds it"
            )
        notes.append(
            f"the {t['genset']} is MicroGridsPy's generator {g}, on the {t['fuel']}: at most "
            f"{float(fuel.budget_kwh):,.0f} kWh of net electricity a year, its fuel's year from "
            f"block 5's reading (the yearly fuel constraint, each period of a reduced year "
            f"counted for the days it stands for), at USD {m * float(p6[t['capex']]):,.0f} a kW "
            f"with the soft costs, O&M {float(p6[t['om']]):g} of installed capex a year, a "
            f"{_integer_years(float(p6[t['life']]))}-year life and at most "
            f"{float(p6['biomass_max_kw']):g} kW; its fuel USD {bs.fuel_usd_kwh(fuel, p6):.4f} a "
            "kWh, the collection only; no CO2 is counted for it"
        )
    if inp.wind_dropped is not None:
        notes.append(inp.wind_dropped.note())
    if inp.hydro is not None:
        used.update(
            {
                "hydro_reach": int(inp.hydro.reach_id),
                "hydro_rating_kw": round(float(inp.hydro.rating_kw), 3),
                "hydro_column_npc_usd": round(float(inp.hydro.column_npc_usd), 2),
            }
        )
        notes.append(
            f"the hydro scheme block 6's run holds (reach {inp.hydro.reach_id}) is "
            f"MicroGridsPy's source {hydro_source(inp)}, one unit of its "
            f"{inp.hydro.rating_kw:.1f} kW at every step, its potential block 5's available power "
            "each hour: at no price in the solve, its bill and tie line (USD "
            f"{inp.hydro.column_npc_usd:,.0f} of NPC, block 6's held column) a constant added to "
            "the costed total, so the rest of the plant is sized around it as block 6 sizes it"
        )
    notes.append(
        f"the generator's running O&M (USD {pr.om_genset_hour:g} an hour at "
        f"{float(p6['genset_om_loading']):.0%} loading of the peak, USD {om_kwh:.4f}/kWh) "
        f"rides on the fuel price, USD {fuel_price:.3f} a litre against the pump price of "
        f"USD {diesel:.3f}: MicroGridsPy's only variable generator cost is its fuel"
    )
    notes.append(
        f"PV is priced per watt peak with its inverter at the DC/AC ratio ({dc_ac:g}), "
        f"USD {pv_usd_w * 1000:.1f}/kWp with the soft costs, the price MicroGridsPy sizes "
        "on; MicroGridsPy 2.1 replaces nothing within the project, so the re-cost adds the "
        f"inverter's replacements at its {pr.life_inverter:g}-year life, as block 6 does"
    )
    notes.append(
        f"the battery is priced per usable kWh, the cells with their BMS and enclosure "
        f"(USD {bat_usd_wh * 1000:.1f}/kWh), depth of discharge 1 on the usable capacity, "
        f"charge and discharge at most C-rate {c_rate:g}; MicroGridsPy's wear, USD "
        f"{bat_usd_wh * 1000:.1f} over twice its {cycles:g} cycles, USD "
        f"{bat_usd_wh / (cycles * 2.0) * 1000:.4f} on every kWh charged or discharged, "
        "prices the cycling it sizes and dispatches on; the inverter-charger is sized from "
        "its dispatch and costed outside it"
    )
    if brown:
        notes.append(
            f"brownfield: the existing {inp.config.existing_genset_kw:g} kW generator is "
            f"kept at no capex, {gen_age} of its {_integer_years(life_gen)} years used"
        )
    if milp:
        notes.append(
            "the MILP departs from MicroGridsPy 2.1 in two places: a generator unit may be "
            "off in an hour (upstream keeps every installed unit running all year), and "
            "the battery keeps the LP's charge and discharge limits in place of upstream's "
            "single-flow binary, a product of two variables HiGHS cannot take; with free "
            "curtailment the optimum is the same, and the hours that charge and discharge "
            "at once are counted"
        )
    return params, used, notes


def payload(inp: MgpyInputs) -> tuple[dict[str, Any], dict[str, Param], dict[str, Any], list[str]]:
    """Everything the solve needs as plain data, the parameters used, the prices and the
    notes."""
    params_in = resolve(PARAMS, inp.assumptions, "mgpy")
    p = values(params_in)
    served = served_by_year(inp)
    years = sorted(served)
    pv = np.asarray(inp.pv_per_kwp, dtype=np.float64)
    peak = max(float(served[y].max()) for y in years)
    pr = prices(inp.catalogue, inp.block6)
    params, used, notes = mgpy_parameters(inp, p, pr, peak)
    params["Years"] = len(years)
    final = served[years[-1]]
    pl: dict[str, Any] = {
        "safety_limit_s": float(p["safety_limit_s"]),
        "mip_gap": float(p["mip_gap"]),
        "inverter_unmet_share": float(p["inverter_unmet_share"]),
        # the interior-point method: the large LP solves faster than on the simplex
        "highs_options": {"solver": "ipm", "run_crossover": "on"},
    }
    if (
        inp.block6.get("genset_units", False)
        and not p["milp"]
        and not (inp.config.configuration == "brownfield" and inp.config.existing_genset_kw > 0)
    ):
        pl["genset_frontier_kw"] = sorted(
            c.kw
            for c in genset_frontier(
                peak,
                pr.genset_kw if inp.block6.get("genset_unit_price") == "per_kw" else None,
            )
        )
    if ageing.enabled(inp.asset_ageing):
        pl["asset_ageing"] = {"calendar": pr.battery_calendar, "cycles": pr.battery_cycles}
        notes.append(ageing.line(inp.asset_ageing))
    if p["signed_salvage"]:
        pl["signed_salvage"] = True
        notes.append(
            "the salvage value may go below zero: MicroGridsPy 2.1 stands in for a "
            "short-lived generator's replacements with a negative salvage but declares the sum "
            "non-negative, which a plant with one could only meet by buying PV late"
        )
    if p["cap_final_year"] and not p["milp"]:
        pl["final_cap"] = float(inp.block6["max_unserved_share"])
        if p[UNTIL_MET]:
            pl["final_cap_until_met"] = True
    if inp.wind_options:
        pl["wind_sources"] = len(inp.wind_options)
        pl["wind_max_units"] = float(inp.wind_options[0].max_kw)
    wind = None if inp.wind is None else np.asarray(inp.wind.profile, dtype=np.float64)
    if inp.wind is not None and inp.wind.held_kw is not None:
        # Block 6's machines, its units (1 kW each) held at every step
        pl["wind_held_units"] = float(inp.wind.held_kw)
    elif inp.wind is not None:
        # Wind's cap, an upper bound on its units at every step
        pl["wind_max_units"] = float(inp.wind.max_kw)
    bio = biomass_types(inp)
    if bio:
        pl["biomass"] = {
            "caps_wh": {str(g): float(fuel.budget_kwh) * 1000.0 for g, fuel in bio},
            "max_w": float(inp.block6["biomass_max_kw"]) * 1000.0,
            "availability": float(inp.block6["biomass_availability"]),
            # Block 6's whole units, held at every step
            **(
                {
                    "held_w": {
                        str(g): float(inp.biomass_held_kw.get(fuel.pool, 0.0)) * 1000.0
                        for g, fuel in bio
                    }
                }
                if inp.biomass_held_kw is not None
                else {}
            ),
        }

    hydro = None if inp.hydro is None else np.asarray(inp.hydro.available_kw, dtype=np.float64)
    if inp.hydro is not None:
        pl["hydro_source"] = hydro_source(inp)
    if floor_held(inp):
        # Block 6's power floor each model year (1 for the first project year), which the solve's
        # plant carries (`_hydro_floor`)
        fl = inp.power_floor_by_year or {}
        pl["hydro_floor_kw"] = {str(i + 1): float(fl[y]) for i, y in enumerate(years) if y in fl}
        caps = floor_credit(inp)
        if caps and "biomass" in pl:
            # Each genset's credit cap, W, as block 6's LP has it
            pl["biomass"]["credit_w"] = {str(g): kw * 1000.0 for g, (_, kw) in caps.items()}

    def res(order: np.ndarray | None = None) -> dict[str, list[float]]:
        take = (lambda x: x) if order is None else (lambda x: _take(x, order))
        out = {"1,1": (take(pv) * 1000.0).tolist()}
        if wind is not None:
            out[f"1,{WIND_SOURCE}"] = (take(wind) * 1000.0).tolist()
        for i, wm in enumerate(inp.wind_options, start=WIND_SOURCE):
            one = np.asarray(wm.profile, dtype=np.float64)
            out[f"1,{i}"] = (take(one) * 1000.0).tolist()
        if hydro is not None:
            # the whole scheme's available Wh each hour: its one unit's potential
            out[f"1,{hydro_source(inp)}"] = (take(hydro) * 1000.0).tolist()
        return out

    if str(p["resolution"]) == "full":
        pl["params"] = params
        pl["demand"] = {f"1,{i + 1}": (served[y] * 1000.0).tolist() for i, y in enumerate(years)}
        pl["res"] = res()
        pl["scale"] = 1.0
        pl["days"] = None
        return pl, params_in, used, notes
    order, idx, weights = (
        inp.days
        if inp.days is not None
        else reduced_year(
            final, pv, int(p["representative_days"]), int(p["reduced_year_days"]), wind, hydro
        )
    )
    scale = 365.0 / len(order)
    reduced = dict(params)
    reduced["Periods"] = 24 * len(order)
    # each period of the reduced year stands for `scale` days: its operating costs, its
    # lost-load cost and the battery's wear are counted that many times through their
    # prices, since MicroGridsPy weighs every period alike; the investments are not
    reduced["Fuel_Specific_Start_Cost"] = {
        g: c * scale for g, c in params["Fuel_Specific_Start_Cost"].items()
    }
    reduced["Lost_Load_Specific_Cost"] = params["Lost_Load_Specific_Cost"] * scale
    reduced["Battery_Cycles"] = params["Battery_Cycles"] / scale
    pl["params"] = reduced
    pl["demand"] = {
        f"1,{i + 1}": (_take(served[y], order) * 1000.0).tolist() for i, y in enumerate(years)
    }
    pl["res"] = res(order)
    pl["scale"] = scale
    pl["days"] = {
        "picked": [int(x) for x in idx],
        "weights": [float(x) for x in weights],
        "reduced_year": [int(x) for x in order],
    }
    # the final year on its 8,760 hours with the sizes the expansion found
    check = dict(params)
    check.update({"Years": 1, "Step_Duration": 1, "Lost_Load_Fraction": 1.0})
    pl["check"] = {
        "params": check,
        "demand": {"1,1": (final * 1000.0).tolist()},
        "res": res(),
        # a dispatch with the sizes fixed: the simplex, which the interior point is slower on
        "highs_options": {},
    }
    notes.append(
        f"the capacity expansion runs on a reduced year of {len(order)} days in every "
        f"year, block 6's {len(idx)} representative days each repeated for its share, so "
        f"each period stands for {scale:.2f} days in the operating costs, the lost-load "
        "cost and the battery's wear; the final year is then solved on its 8,760 hours "
        "with those sizes, unserved energy free to exceed the cap so the check says by how "
        "much"
    )
    return pl, params_in, used, notes


# ------------------------------------------------------------------ the solve


def _pyomo_data(params: Mapping[str, Any]) -> dict[Any, Any]:
    data: dict[str, Any] = {}
    for k, v in params.items():
        data[k] = dict(v) if isinstance(v, Mapping) else {None: v}
    return {None: data}


def _biomass_constraints(
    instance: Any,
    params: Mapping[str, Any],
    bio: Mapping[str, Any],
    fix: Mapping[str, Any] | None,
    scale: float,
) -> None:
    """With an availability below 1, every hour's output is at most that share of the installed
    kW."""
    from pyomo.environ import Constraint, value

    milp = bool(int(params["MILP_Formulation"]))
    caps = {int(g): float(w) for g, w in bio["caps_wh"].items()}
    gs = sorted(caps)
    # the final year's check holds the expansion's sizes; otherwise block 6's whole units, when the
    # run carries them
    held = (fix or {}).get("biomass_w") or bio.get("held_w") or {}
    for g in gs:
        for u in instance.steps:
            if milp:
                var, unit = instance.Generator_Units[u, g], 1000.0
            else:
                var, unit = instance.Generator_Nominal_Capacity[u, g], 1.0
            if g in held or str(g) in held:
                w = float(held.get(g, held.get(str(g), 0.0)))
                if bio.get("bounds") and not milp:
                    # Held by its bounds, so the solve gives its reduced cost
                    var.setlb(w)
                    var.setub(w)
                else:
                    var.fix(round(w / unit) if milp else w)
            else:
                var.setub(float(bio["max_w"]) / unit)
    energy = instance.Generator_Energy_Total if milp else instance.Generator_Energy_Production

    def year_rule(m: Any, sc: int, y: int, g: int) -> Any:
        return sum(energy[sc, y, g, t] for t in m.periods) * scale <= caps[g]

    instance.Biomass_Fuel_Year = Constraint(instance.scenarios, instance.years, gs, rule=year_rule)
    a = float(bio.get("availability", 1.0))
    if a < 1.0 - 1e-12:
        size = instance.Generator_Units if milp else instance.Generator_Nominal_Capacity
        unit_w = {
            g: float(value(instance.Generator_Nominal_Capacity_milp[g])) if milp else 1.0
            for g in gs
        }

        def available_rule(m: Any, sc: int, y: int, u: int, g: int, t: int) -> Any:
            return energy[sc, y, g, t] <= a * size[u, g] * unit_w[g] * m.Delta_Time

        instance.Biomass_Availability = Constraint(
            instance.scenarios, instance.years_steps, gs, instance.periods, rule=available_rule
        )


def _hydro_floor(
    instance: Any,
    params: Mapping[str, Any],
    floors_kw: Mapping[str, float],
    bio: Mapping[str, Any] | None = None,
) -> None:
    """Block 6's power floor in MicroGridsPy's solve when a scheme is held: at each expansion step,
    the battery's power at its C-rate (its capacity over `Maximum_Battery_Discharge_Time`, the most
    the inverter-charger may carry) and the diesel generator together at least the largest floor of
    the step's years, as block 6's LP holds its inverter-charger and generators at the floor. The
    scheme counts for none of it. A biomass genset counts as block 6's LP counts it: with
    `biomass_floor_credit` on, a credit column at each step, at most the genset's available
    nameplate (its kW times block 6's availability) and at most what its fuel's year keeps up
    (`floor_credit`); with the switch off, the default, none. MicroGridsPy 2.1 has no
    inverter-charger variable, so the battery's C-rate power stands in for it here and the rating
    follows from the dispatch and the floor after the solve (`hold_inverter`)."""
    from pyomo.environ import Constraint, NonNegativeReals, Var, value

    milp = bool(int(params["MILP_Formulation"]))
    hours = float(params["Maximum_Battery_Discharge_Time"])
    need: dict[int, float] = {}
    for y, u in instance.years_steps:
        kw = floors_kw.get(str(int(y)))
        if kw is not None:
            need[int(u)] = max(need.get(int(u), 0.0), float(kw))
    bat_unit = float(value(instance.Battery_Nominal_Capacity_milp)) if milp else 1.0
    gen_unit = float(value(instance.Generator_Nominal_Capacity_milp[1])) if milp else 1.0
    credit_w = {int(g): float(w) for g, w in ((bio or {}).get("credit_w") or {}).items()}
    gs = sorted(credit_w)
    if gs:
        a = float((bio or {}).get("availability", 1.0))
        size = instance.Generator_Units if milp else instance.Generator_Nominal_Capacity
        unit_w = {
            g: float(value(instance.Generator_Nominal_Capacity_milp[g])) if milp else 1.0
            for g in gs
        }
        instance.Biomass_Floor_Credit = Var(
            instance.steps, gs, within=NonNegativeReals, bounds=lambda m, u, g: (0.0, credit_w[g])
        )

        def available_rule(m: Any, u: int, g: int) -> Any:
            return m.Biomass_Floor_Credit[u, g] <= a * size[u, g] * unit_w[g]

        instance.Biomass_Floor_Credit_Available = Constraint(
            instance.steps, gs, rule=available_rule
        )

    def rule(m: Any, u: int) -> Any:
        if int(u) not in need:
            return Constraint.Skip
        if milp:
            bat_w, gen_w = m.Battery_Units[u] * bat_unit, m.Generator_Units[u, 1] * gen_unit
        else:
            bat_w, gen_w = m.Battery_Nominal_Capacity[u], m.Generator_Nominal_Capacity[u, 1]
        credit = sum(m.Biomass_Floor_Credit[u, g] for g in gs) if gs else 0.0
        return bat_w / hours + gen_w + credit >= need[int(u)] * 1000.0

    instance.Hydro_Power_Floor = Constraint(instance.steps, rule=rule)


def _one(
    part: Mapping[str, Any],
    pl: Mapping[str, Any],
    fix: Mapping[str, float] | None,
    limit_s: float | None = None,
    genset_w_by_step: Mapping[int, float] | None = None,
    least: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """One solve. `fix` holds every size (the final year's check). `least` is the PV and the battery
    the last step has at least; with `fix`, the two it may grow from, at the least capital."""
    import logging

    from pyomo.environ import AbstractModel, Constraint, Objective, Reals, minimize, value

    from gisele.core.block6.mgpy.initialize import initializers
    from gisele.core.block6.mgpy.model_creation import Model_Creation
    from gisele.core.block6.mgpy.resolution import attach, fix_generator, solve

    # upstream reads ordered sets by position, which Pyomo warns about at every row
    logging.getLogger("pyomo.core").setLevel(logging.ERROR)
    t0 = time.perf_counter()
    params = dict(part["params"])
    inputs = {
        "params": params,
        "demand": {tuple(int(x) for x in k.split(",")): v for k, v in part["demand"].items()},
        "res": {tuple(int(x) for x in k.split(",")): v for k, v in part["res"].items()},
    }
    model = AbstractModel()
    Model_Creation(model, initializers(inputs))
    attach(model, params)
    t1 = time.perf_counter()
    instance = model.create_instance(data=_pyomo_data(params))
    if genset_w_by_step is not None:
        fix_generator(instance, genset_w_by_step)
    if pl.get("signed_salvage"):
        instance.Salvage_Value.domain = Reals
    if least is not None:
        last = max(int(u) for u in instance.steps)
        instance.RES_Units[last, 1].setlb(float(least["pv_units"]))
        instance.Battery_Nominal_Capacity[last].setlb(float(least["battery_wh"]))
    if fix and least is not None:
        instance.Generator_Nominal_Capacity[1, 1].fix(fix["genset_w"])
        instance.ObjectiveFuntion.deactivate()
        instance.Least_Growth = Objective(
            expr=instance.RES_Units[1, 1]
            * float(params["RES_Nominal_Capacity"][1])
            * float(params["RES_Specific_Investment_Cost"][1])
            + instance.Battery_Nominal_Capacity[1]
            * float(params["Battery_Specific_Investment_Cost"]),
            sense=minimize,
        )
    elif fix:
        # the final year's check: the sizes are the expansion's (the MILP's in whole units)
        if int(params["MILP_Formulation"]):
            instance.RES_Units_milp[1, 1].fix(round(fix["pv_units"]))
            instance.Battery_Units[1].fix(
                round(fix["battery_wh"] / float(params["Battery_Nominal_Capacity_milp"]))
            )
            instance.Generator_Units[1, 1].fix(
                round(fix["genset_w"] / float(params["Generator_Nominal_Capacity_milp"][1]))
            )
        else:
            instance.RES_Units[1, 1].fix(fix["pv_units"])
            instance.Battery_Nominal_Capacity[1].fix(fix["battery_wh"])
            instance.Generator_Nominal_Capacity[1, 1].fix(fix["genset_w"])
    if fix:
        if "wind_units" in fix:
            # Wind held at the expansion's units too
            units = (
                instance.RES_Units_milp if int(params["MILP_Formulation"]) else instance.RES_Units
            )
            for u in instance.steps:
                units[u, WIND_SOURCE].fix(
                    round(fix["wind_units"])
                    if int(params["MILP_Formulation"])
                    else fix["wind_units"]
                )
    elif pl.get("wind_held_units") is not None and int(params["RES_Sources"]) >= WIND_SOURCE:
        # Block 6's machines at every step, so both engines size one choice
        units = instance.RES_Units_milp if int(params["MILP_Formulation"]) else instance.RES_Units
        for u in instance.steps:
            if pl.get("bounds") and not int(params["MILP_Formulation"]):
                units[u, WIND_SOURCE].setlb(float(pl["wind_held_units"]))
                units[u, WIND_SOURCE].setub(float(pl["wind_held_units"]))
            else:
                units[u, WIND_SOURCE].fix(float(pl["wind_held_units"]))
    elif pl.get("wind_max_units") is not None and int(params["RES_Sources"]) >= WIND_SOURCE:
        # The wind classes together at most block 6's cap, every step
        units = instance.RES_Units_milp if int(params["MILP_Formulation"]) else instance.RES_Units
        n_wind = int(pl.get("wind_sources", 1))
        for u in instance.steps:
            for i in range(WIND_SOURCE, WIND_SOURCE + n_wind):
                units[u, i].setub(float(pl["wind_max_units"]))
        if n_wind > 1:
            # The joint search's classes together at most the one cap
            instance.Wind_Cap = Constraint(
                instance.steps,
                rule=lambda m, u: (
                    sum(m.RES_Units[u, i] for i in range(WIND_SOURCE, WIND_SOURCE + n_wind))
                    <= float(pl["wind_max_units"])
                ),
            )
    hydro_i = pl.get("hydro_source")
    if hydro_i is not None and int(params["RES_Sources"]) >= int(hydro_i):
        units = instance.RES_Units_milp if int(params["MILP_Formulation"]) else instance.RES_Units
        for u in instance.steps:
            units[u, int(hydro_i)].fix(1)
    bio = pl.get("biomass") or {}
    if bio and int(params["Generator_Types"]) > 1:
        _biomass_constraints(instance, params, bio, fix, float(part.get("scale", 1.0)))
    if pl.get("hydro_floor_kw") and not fix:
        # With a scheme held, the plant carries block 6's power floor; the final year's check holds
        # the expansion's sizes, which already carry it
        _hydro_floor(instance, params, pl["hydro_floor_kw"], bio)
    if part.get("asset_ageing"):
        mgpy_ageing.attach(instance, part["asset_ageing"])
    t2 = time.perf_counter()
    # The held sources' variables, whose reduced costs the joint search bounds by
    slopes = _held_vars(instance, params, pl) if pl.get("bounds") and not fix else {}
    report = solve(
        instance,
        milp=bool(params["MILP_Formulation"]),
        safety_limit_s=float(limit_s if limit_s is not None else _safety(pl)),
        mip_gap=float(pl.get("mip_gap", 0.01)),
        highs_options=part.get("highs_options", pl.get("highs_options")),
        reduced_costs_of=[v for vs in slopes.values() for v in vs] or None,
    )
    if slopes and "reduced_costs" in report:
        # each held source's slope, USD per kW of it held at every step
        rc = iter(report.pop("reduced_costs"))
        per_kw = {k: sum(next(rc) for _ in vs) for k, vs in slopes.items()}
        report["slopes_usd_kw"] = {
            k: s * (1000.0 if k.startswith("bio:") else 1.0) for k, s in per_kw.items()
        }
    t3 = time.perf_counter()
    raw = read_instance(instance)
    if pl.get("wind_sources") and not fix:
        top = max(int(u) for u in instance.steps)
        raw["wind_kw_by_source"] = [
            float(value(instance.RES_Units[top, WIND_SOURCE + i]))
            for i in range(int(pl["wind_sources"]))
        ]
    if hydro_i is not None and int(params["RES_Sources"]) >= int(hydro_i):
        periods, years = int(params["Periods"]), int(params["Years"])
        raw["series"]["hydro"] = [
            [
                float(value(instance.RES_Energy_Production[1, y, int(hydro_i), t]))
                for t in range(1, periods + 1)
            ]
            for y in range(1, years + 1)
        ]
    raw["report"] = {
        **report,
        "timings_s": {
            "model": round(t1 - t0, 3),
            "instance": round(t2 - t1, 3),
            "solve": round(t3 - t2, 3),
            "results": round(time.perf_counter() - t3, 3),
            "total": round(time.perf_counter() - t0, 3),
            # the solving process's peak memory so far (Linux counts it in KiB); none on Windows
            "peak_rss_mb": _peak_rss_mb(),
        },
        "periods_per_year": int(params["Periods"]),
        "years": int(params["Years"]),
    }
    return raw


def _held_vars(
    instance: Any, params: Mapping[str, Any], pl: Mapping[str, Any]
) -> dict[str, list[Any]]:
    """The variables of the sources a joint-search solve holds: each biomass genset's capacity at
    every step (W) and the held wind's units at every step (kW)."""
    out: dict[str, list[Any]] = {}
    held = (pl.get("biomass") or {}).get("held_w") or {}
    if held and int(params["Generator_Types"]) > 1:
        for g in held:
            out[f"bio:{g}"] = [
                instance.Generator_Nominal_Capacity[u, int(g)] for u in instance.steps
            ]
    if pl.get("wind_held_units") is not None and int(params["RES_Sources"]) >= WIND_SOURCE:
        out["wind"] = [instance.RES_Units[u, WIND_SOURCE] for u in instance.steps]
    return out


# the solver's tolerance on unmet load (kWh a year): the least the inverter-charger check's
# capped re-dispatch may add before the rating rises, under `mgpy.inverter_unmet_share`
UNMET_TOLERANCE_KWH = 0.01
# the bisection for the least rating that adds no unmet load closes to 1% of the rating, or 10 W on
# a small one: the stopping rule, whatever the time it takes
RATING_PRECISION_SHARE = 0.01
RATING_PRECISION_KW = 0.01
# a guard on the bisection's loop that the precision makes unreachable: from a C-rate cap
# of 10 GW to 10 W is 30 halvings
RATING_MAX_STEPS = 64


def _safety(pl: Mapping[str, Any]) -> float:
    return float(pl.get("safety_limit_s", PARAMS["safety_limit_s"].value))


def _budget(pl: Mapping[str, Any]) -> Callable[[], float]:
    """The seconds left in the step's safety limit, from now: each solve is held to what
    is left, and a step with none left fails. Never a stopping rule: a step either
    converges inside it, with the same answer on any machine, or fails with none."""
    limit = _safety(pl)
    t0 = time.perf_counter()

    def left() -> float:
        rest = limit - (time.perf_counter() - t0)
        if rest <= 0:
            raise SafetyLimit(
                f"MicroGridsPy had not finished at its safety limit of {limit:,.0f} s "
                "(mgpy.safety_limit_s): no answer is kept from a step stopped by the clock"
            )
        return rest

    return left


def _final_part(pl: Mapping[str, Any]) -> dict[str, Any]:
    """The final year on its 8,760 hours, to solve with the sizes fixed: the check's part,
    or on the full resolution the same built from the last year."""
    if pl.get("check"):
        return dict(pl["check"])
    params = dict(pl["params"])
    n = int(params["Years"])
    params.update({"Years": 1, "Step_Duration": 1, "Lost_Load_Fraction": 1.0})
    return {
        "params": params,
        "demand": {"1,1": pl["demand"][f"1,{n}"]},
        "res": pl["res"],
        "highs_options": {},
    }


def _year_figures(
    raw: Mapping[str, Any], params: Mapping[str, Any], genset_kw: float
) -> dict[str, float]:
    """A final year's dispatch in a few figures: its unmet load, curtailment, generator
    energy, running hours (block 6's rule) and litres, and the battery's peaks."""
    s = raw["series"]
    kw = {
        k: np.asarray(s[k][-1], dtype=np.float64) / 1000.0
        for k in ("unserved", "curtailed", "genset", "charge", "discharge")
    }
    gen_kwh = float(kw["genset"].sum())
    demand = s.get("demand")
    demand_kwh = float(np.asarray(demand[-1], dtype=np.float64).sum()) / 1000.0 if demand else 0.0
    return {
        "demand_kwh": round(demand_kwh, 3),
        "unserved_kwh": round(float(kw["unserved"].sum()), 3),
        "curtailed_kwh": round(float(kw["curtailed"].sum()), 3),
        "genset_kwh": round(gen_kwh, 3),
        "genset_running_hours": round(running_hours(kw["genset"], genset_kw), 1),
        "fuel_l": round(
            gen_kwh * 1000.0 / (LHV_WH_L * float(params["Generator_Efficiency"][1])), 3
        ),
        "charge_peak_kw": round(float(kw["charge"].max()), 4),
        "discharge_peak_kw": round(float(kw["discharge"].max()), 4),
    }


def inverter_check(
    pl: Mapping[str, Any],
    main: Mapping[str, Any],
    check: Mapping[str, Any] | None,
    fix: Mapping[str, float],
    left: Callable[[], float] | None = None,
) -> dict[str, Any]:
    """The battery inverter-charger's rating from MicroGridsPy's dispatch.

    MicroGridsPy prices no battery power, so how fast it charges is arbitrary and a rating from its
    charge would overstate the inverter-charger. The rating is its largest discharge over the run
    (every year of the capacity expansion and the final year), by the preview LP's rule on discharge
    alone: it carries every hour's discharge, at most the C-rate times the usable capacity. The
    final year is then re-dispatched on its 8,760 hours with charge and discharge capped at the
    rating. If the cap adds more unmet load to the uncapped dispatch's than
    `mgpy.inverter_unmet_share` of the final year's demand (it was none, to 0.01 kWh), the rating
    rises to the least that adds no more, found by bisection up to the C-rate cap (where the capped
    dispatch is the uncapped one), until the bracket closes to 1% of the rating (however long it
    takes, never cut short by the clock).

    `left` gives the seconds left in the step's safety limit, each re-dispatch's own
    limit; it raises when none is left, and the step fails rather than keep a rating
    from a check cut short."""
    part = _final_part(pl)
    params = part["params"]
    e_wh = float(fix["battery_wh"])
    genset_kw = float(fix["genset_w"]) / 1000.0
    base = check if check is not None else _one(part, pl, fix, left() if left else None)
    before = _year_figures(base, params, genset_kw)
    cap_kw = e_wh / 1000.0 / float(params["Maximum_Battery_Discharge_Time"])
    peaks = {}
    for flow, key in (("discharge", "discharge_peak_kw"), ("charge", "charge_peak_kw")):
        rows = [float(np.max(r)) / 1000.0 if len(r) else 0.0 for r in main["series"][flow]]
        top = max(rows) if rows else 0.0
        if before[key] >= top:
            peaks[flow] = (before[key], "final")
        else:
            peaks[flow] = (top, f"year {rows.index(top) + 1}")
    rating = min(peaks["discharge"][0], cap_kw)
    out: dict[str, Any] = {
        "discharge_peak_kw": round(peaks["discharge"][0], 4),
        "discharge_peak_in": peaks["discharge"][1],
        "charge_peak_kw": round(peaks["charge"][0], 4),
        "charge_peak_in": peaks["charge"][1],
        "cap_kw": round(cap_kw, 4),
        "uncapped": before,
        "tried": [],
    }
    if e_wh <= 1e-6 or rating <= 1e-9:
        return out | {"rating_kw": 0.0, "capped": before, "raised": False, "checked": True}

    def capped(r_kw: float) -> dict[str, float]:
        p = dict(params)
        hours = e_wh / (r_kw * 1000.0)
        p["Maximum_Battery_Charge_Time"] = hours
        p["Maximum_Battery_Discharge_Time"] = hours
        limit = left() if left is not None else None
        figures = _year_figures(_one({**part, "params": p}, pl, fix, limit), params, genset_kw)
        out["tried"].append({"rating_kw": round(r_kw, 4), "unserved_kwh": figures["unserved_kwh"]})
        return figures

    # the unmet load the cap may add: a share of the final year's demand, at least the
    # solver's tolerance (a stand-in solve with no demand series keeps the tolerance alone)
    share = float(pl.get("inverter_unmet_share", PARAMS["inverter_unmet_share"].value))
    tolerance = max(UNMET_TOLERANCE_KWH, share * float(before.get("demand_kwh") or 0.0))
    out["unmet_tolerance_kwh"] = round(tolerance, 3)

    # With the cap enforced on the final year, the rating keeps it inside too
    cap_share = pl.get("final_cap")
    ceiling = (
        math.inf
        if cap_share is None
        else max(float(cap_share) * float(before.get("demand_kwh") or 0.0), before["unserved_kwh"])
        + UNMET_TOLERANCE_KWH
    )

    def adds_unmet(f: Mapping[str, float]) -> bool:
        return f["unserved_kwh"] - before["unserved_kwh"] > tolerance or f["unserved_kwh"] > ceiling

    at = capped(rating)
    raised = False
    if adds_unmet(at):
        lo, hi, best = rating, cap_kw, before
        for _ in range(RATING_MAX_STEPS):
            if hi - lo <= max(RATING_PRECISION_SHARE * hi, RATING_PRECISION_KW):
                break
            mid = (lo + hi) / 2.0
            f = capped(mid)
            if adds_unmet(f):
                lo = mid
            else:
                hi, best = mid, f
        else:
            raise SolveFailed(f"the rating's bisection did not close in {RATING_MAX_STEPS} steps")
        rating, at, raised = hi, best, True
    return out | {
        "rating_kw": round(rating, 4),
        "capped": at,
        "raised": raised,
        "checked": True,
        "stopped": None,
    }


def _peak_rss_mb() -> float | None:
    """This process's peak resident memory in MB, from `resource` (Unix); None on Windows, which
    has no `resource` module."""
    try:
        import resource
    except ImportError:
        return None
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)


def _ageing_solve(
    pl: Mapping[str, Any],
    left: Callable[[], float],
    gensets: Mapping[int, float] | None = None,
    least: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Converge the discharge-driven battery SOH for each installed cohort."""
    settings = pl["asset_ageing"]
    more = {} if least is None else {"least": least}
    # A neighbouring solve's converged health, where to start from; the stopping rule is the same,
    # so the answer is
    previous: dict[str, Any] | None = settings.get("start")
    first = pl if previous is None else {**pl, "asset_ageing": {**settings, "health": previous}}
    main = _one(first, pl, None, left(), genset_w_by_step=gensets, **more)
    for _ in range(30):
        ledger = mgpy_ageing.ledger(
            main, float(pl.get("scale", 1.0)), settings["calendar"], settings["cycles"]
        )
        health = mgpy_ageing.health(ledger)
        if previous is not None and all(
            abs(health[y].get(c, 1.0) - previous.get(y, {}).get(c, 1.0)) < 1e-6
            for y in health
            for c in health[y]
        ):
            main["asset_ageing"] = ledger
            return main
        previous = health
        main = _one(
            {**pl, "asset_ageing": {**settings, "health": health}},
            pl,
            None,
            left(),
            genset_w_by_step=gensets,
            **more,
        )
    raise SolveFailed("asset ageing battery SOH did not converge in 30 passes")


def solve_payload(pl: Mapping[str, Any]) -> dict[str, Any]:
    """MicroGridsPy on a payload from `payload`, in this process: the capacity
    expansion, then the final year's check on its 8,760 hours with the sizes fixed, and
    the inverter-charger's rating checked on that year capped at it. What the remote
    function runs; everything it returns is plain data.

    `stage` runs one part, on what the parts before it returned (`solved`): "expand", the expansion
    with the generator continuous; "units", its whole units; "finish", the final year and the
    rating. The joint search takes a candidate only as far as it has to."""
    left = _budget(pl)
    stage = pl.get("stage")
    if stage in (None, "expand"):
        out: dict[str, Any] = {
            "main": _ageing_solve(pl, left)
            if pl.get("asset_ageing")
            else _one(pl, pl, None, left())
        }
    else:
        out = dict(pl["solved"])
    if stage in (None, "units"):
        _whole_generators(pl, left, out)
    if stage in (None, "finish"):
        _finish(pl, left, out)
    return out


def _whole_generators(
    pl: Mapping[str, Any], left: Callable[[], float], out: dict[str, Any]
) -> None:
    """The expansion with each step's generator at a commercial capacity, the cheaper of the
    ones either side of the continuous optimum."""
    main = out["main"]
    frontier = pl.get("genset_frontier_kw")
    if frontier is not None:
        continuous = {str(u): main["genset_w"][u] / 1000.0 for u in main["steps"]}
        candidates: list[dict[str, Any]] = []
        trials = []
        for rule in ("lower", "upper"):
            kw_by_step = {
                u: (
                    max((k for k in frontier if k <= main["genset_w"][u] / 1000.0), default=0.0)
                    if rule == "lower"
                    else min(
                        (k for k in frontier if k >= main["genset_w"][u] / 1000.0),
                        default=frontier[-1],
                    )
                )
                for u in main["steps"]
            }
            fixed_gensets = {u: 1000.0 * kw for u, kw in kw_by_step.items()}
            trial = (
                _ageing_solve(pl, left, fixed_gensets)
                if pl.get("asset_ageing")
                else _one(pl, pl, None, left(), genset_w_by_step=fixed_gensets)
            )
            trials.append(trial)
            candidates.append(
                {
                    "rule": rule,
                    "kw_by_step": {str(u): kw for u, kw in kw_by_step.items()},
                    "npc_usd": round(trial["npc"], 2),
                    "chosen": False,
                }
            )
        chosen = min(range(len(trials)), key=lambda i: trials[i]["npc"])
        candidates[chosen]["chosen"] = True
        out["main"] = trials[chosen]
        out["genset_units"] = {
            "on": True,
            "frontier_kw": list(frontier),
            "continuous_kw_by_step": continuous,
            "candidates": candidates,
        }


def _finish(pl: Mapping[str, Any], left: Callable[[], float], out: dict[str, Any]) -> None:
    """The final year on its 8,760 hours with the expansion's sizes, held inside the unserved cap
    where the run asks, and the inverter-charger's rating."""
    pl = _aged_check(pl, out["main"])
    fix = _sizes(out["main"])
    check = pl.get("check")
    if check:
        out["check"] = _one(check, pl, fix, left())
        if pl.get("final_cap") is not None:
            pl, fix = _hold_cap(pl, left, out, fix)
    out["inverter"] = inverter_check(pl, out["main"], out.get("check"), fix, left)


def _aged_check(pl: Mapping[str, Any], main: Mapping[str, Any]) -> Mapping[str, Any]:
    """The payload with the final year's check on the plant as aged, where ageing is on."""
    if not pl.get("asset_ageing"):
        return pl
    final = _final_part(pl)
    final["asset_ageing"] = mgpy_ageing.final_spec(main["asset_ageing"])
    return {**pl, "check": final}


# the unserved share's tolerance on the cap, `within_cap`'s; the PV (kWp) and the battery (Wh) a
# growth has to pass to be one; and how many times the expansion may be solved again for it
CAP_TOLERANCE = 1e-6
GROWTH_TOLERANCE = {"pv_units": 1e-3, "battery_wh": 1.0}
MAX_GROWTHS = 5
# past them, with `final_year_growth_until_met`: each further addition is twice the multiple of
# what is missing the one before it took (2, 4, 8 and on), so a plant whose ageing takes back
# most of each addition settles in a few rounds; the tenth doubling is a thousand times it
MAX_GROWTHS_UNTIL_MET = 15


def _unserved_share(raw: Mapping[str, Any]) -> float:
    s = raw["series"]
    demand = float(np.sum(s["demand"][-1]))
    return float(np.sum(s["unserved"][-1])) / demand if demand > 0 else 0.0


def _hold_cap(
    pl: Mapping[str, Any], left: Callable[[], float], out: dict[str, Any], fix: dict[str, Any]
) -> tuple[Mapping[str, Any], dict[str, Any]]:
    """The final year inside the unserved cap. Over it, the last step takes the least extra PV and
    battery that meet it on the 8,760 hours, the expansion is solved again with at least those, and
    the year is dispatched with the cap in force. The batteries' ageing is solved again too and can
    take most of an addition back: after `MAX_GROWTHS` of them the plant fails, or with
    `final_cap_until_met` grows on by doubled ones."""
    cap = float(pl["final_cap"])
    before = _unserved_share(out["check"])
    record: dict[str, Any] = {"cap": cap, "share_before": round(before, 6), "grown": None}
    out["final_cap"] = record
    if before <= cap + CAP_TOLERANCE:
        return pl, fix
    was = dict(fix)
    on, again = bool(pl.get("final_cap_until_met")), False
    # with the switch the round after the last addition reads whether it was enough
    for done in range(MAX_GROWTHS_UNTIL_MET + 1 if on else MAX_GROWTHS):
        part = dict(pl["check"])
        part["params"] = {**part["params"], "Lost_Load_Fraction": cap + CAP_TOLERANCE / 2.0}
        grown = _sizes(_one(part, pl, fix, left(), least=fix))
        least = {k: float(grown[k]) for k in ("pv_units", "battery_wh")}
        if all(least[k] <= fix[k] + GROWTH_TOLERANCE[k] for k in least):
            # the plant meets the cap as it stands: dispatched with it in force
            try:
                out["check"] = _one(part, pl, fix, left())
            except SafetyLimit:
                raise
            except SolveFailed:
                # short by less than the tolerance, which the cap in force does not forgive
                # (864482: 0.73 Wh): with the switch it takes that too and goes round again
                nothing = all(least[k] <= fix[k] for k in least)  # no amount to take: it cannot
                if not on or nothing or done == MAX_GROWTHS_UNTIL_MET:
                    raise
                again = True
            else:
                if again or done >= MAX_GROWTHS:
                    record["additions"] = done
                break
        if done == MAX_GROWTHS_UNTIL_MET:
            raise SolveFailed(
                f"the final year still needs {least['battery_wh'] - fix['battery_wh']:,.0f} Wh of "
                f"battery and {least['pv_units'] - fix['pv_units']:.3f} kWp of PV more to be "
                f"inside the {cap:.1%} unserved cap after {done} additions, which took the "
                f"plant from {was['battery_wh'] / 1000.0:,.1f} to "
                f"{fix['battery_wh'] / 1000.0:,.1f} kWh and from {was['pv_units']:,.2f} to "
                f"{fix['pv_units']:,.2f} kWp"
            )
        if done >= MAX_GROWTHS:
            times = 2.0 ** (done - MAX_GROWTHS + 1)
            least = {k: fix[k] + times * max(least[k] - fix[k], 0.0) for k in least}
        held = {u: float(w) for u, w in out["main"]["genset_w"].items()}
        out["main"] = (
            _ageing_solve(pl, left, held, least)
            if pl.get("asset_ageing")
            else _one(pl, pl, None, left(), genset_w_by_step=held, least=least)
        )
        pl = _aged_check(pl, out["main"])
        fix = _sizes(out["main"])
    else:
        raise SolveFailed(
            f"the final year stayed over the unserved cap after {MAX_GROWTHS} additions"
        )
    record["grown"] = {
        "pv_kwp": round(fix["pv_units"] - was["pv_units"], 3),
        "battery_kwh": round((fix["battery_wh"] - was["battery_wh"]) / 1000.0, 3),
    }
    record["share_after"] = round(_unserved_share(out["check"]), 6)
    return pl, fix


def _sizes(main: Mapping[str, Any]) -> dict[str, Any]:
    """The last step's sizes, as the final year's check holds them."""
    last = max(main["steps"])
    return {
        "pv_units": main["pv_units"][last],
        "battery_wh": main["battery_wh"][last],
        "genset_w": main["genset_w"][last],
        **({"wind_units": main["wind_units"][last]} if "wind_units" in main else {}),
        **(
            {"biomass_w": {g: w[last] for g, w in main["biomass_w"].items()}}
            if "biomass_w" in main
            else {}
        ),
    }


def _frame_rows(df: Any) -> list[dict[str, Any]]:
    """A MicroGridsPy results frame as rows: its index levels and each column."""
    import pandas as pd

    frame = df.copy()
    if isinstance(frame.columns, pd.MultiIndex):
        frame.columns = [
            " / ".join(str(x) for x in c if str(x).strip()) for c in frame.columns.to_list()
        ]
    frame = frame.reset_index()
    frame.columns = [
        str(c) if str(c).strip() else f"level_{i}" for i, c in enumerate(frame.columns)
    ]
    rows: list[dict[str, Any]] = []
    for rec in frame.to_dict(orient="records"):
        row: dict[str, Any] = {}
        for k, v in rec.items():
            if isinstance(v, float) and not math.isfinite(v):
                row[k] = None
            elif isinstance(v, bool | str) or v is None:
                row[k] = v
            elif isinstance(v, int | float | np.integer | np.floating):
                row[k] = round(float(v), 6)
            else:
                row[k] = str(v)
        rows.append(row)
    return rows


def read_instance(instance: Any) -> dict[str, Any]:
    """The solved instance's variables and MicroGridsPy's own results tables."""
    from pyomo.environ import value

    from gisele.core.block6.mgpy import results as res

    periods = int(value(instance.Periods))
    years = int(value(instance.Years))
    steps = [int(x) for x in instance.steps]

    def series(var: Any, idx: Any) -> list[list[float]]:
        return [
            [float(value(var[idx(y, t)]) or 0.0) for t in range(1, periods + 1)]
            for y in range(1, years + 1)
        ]

    milp = bool(value(instance.MILP_Formulation))
    gen_var = instance.Generator_Energy_Total if milp else instance.Generator_Energy_Production
    if milp:
        # the MILP sizes in whole units of MicroGridsPy's fixed unit capacities
        bat_unit = float(value(instance.Battery_Nominal_Capacity_milp))
        gen_unit = float(value(instance.Generator_Nominal_Capacity_milp[1]))
        pv_units = {u: float(value(instance.RES_Units_milp[u, 1])) for u in steps}
        battery_wh = {u: float(value(instance.Battery_Units[u])) * bat_unit for u in steps}
        genset_w = {u: float(value(instance.Generator_Units[u, 1])) * gen_unit for u in steps}
    else:
        pv_units = {u: float(value(instance.RES_Units[u, 1])) for u in steps}
        battery_wh = {u: float(value(instance.Battery_Nominal_Capacity[u])) for u in steps}
        genset_w = {u: float(value(instance.Generator_Nominal_Capacity[u, 1])) for u in steps}
    sources = int(value(instance.RES_Sources))
    res_units = instance.RES_Units_milp if milp else instance.RES_Units
    out: dict[str, Any] = {
        "steps": steps,
        "years_steps": [[int(a), int(b)] for a, b in instance.years_steps],
        "pv_units": pv_units,
        # Wind's units of 1 kW at each step, only with wind a source
        **(
            {"wind_units": {u: float(value(res_units[u, WIND_SOURCE])) for u in steps}}
            if sources >= WIND_SOURCE
            else {}
        ),
        "battery_wh": battery_wh,
        "genset_w": genset_w,
        "npc": float(value(instance.Net_Present_Cost)),
        "investment": float(value(instance.Investment_Cost)),
        "salvage": float(value(instance.Salvage_Value)),
        "om": float(value(instance.Operation_Maintenance_Cost_Act)),
        "battery_wear": float(value(instance.Battery_Replacement_Cost_Act[1])),
        "fuel": float(value(instance.Total_Fuel_Cost_Act[1, 1])),
        "lost_load": float(value(instance.Scenario_Lost_Load_Cost_Act[1])),
        "co2_kg": float(value(instance.CO2_emission)),
        "discount_rate": float(value(instance.Discount_Rate)),
        "series": {
            "demand": [
                [float(value(instance.Energy_Demand[1, y, t])) for t in range(1, periods + 1)]
                for y in range(1, years + 1)
            ],
            "pv": series(instance.RES_Energy_Production, lambda y, t: (1, y, 1, t)),
            "genset": series(gen_var, lambda y, t: (1, y, 1, t)),
            "discharge": series(instance.Battery_Outflow, lambda y, t: (1, y, t)),
            "charge": series(instance.Battery_Inflow, lambda y, t: (1, y, t)),
            "soc": series(instance.Battery_SOC, lambda y, t: (1, y, t)),
            "unserved": series(instance.Lost_Load, lambda y, t: (1, y, t)),
            "curtailed": series(instance.Energy_Curtailment, lambda y, t: (1, y, t)),
            "co2": series(instance.FUEL_emission, lambda y, t: (1, y, 1, t)),
            **(
                {
                    "wind": series(
                        instance.RES_Energy_Production, lambda y, t: (1, y, WIND_SOURCE, t)
                    )
                }
                if sources >= WIND_SOURCE
                else {}
            ),
        },
    }
    gtypes = int(value(instance.Generator_Types))
    if gtypes > 1:
        bio = list(range(2, gtypes + 1))
        if milp:
            out["biomass_w"] = {
                g: {
                    u: float(value(instance.Generator_Units[u, g]))
                    * float(value(instance.Generator_Nominal_Capacity_milp[g]))
                    for u in steps
                }
                for g in bio
            }
        else:
            out["biomass_w"] = {
                g: {u: float(value(instance.Generator_Nominal_Capacity[u, g])) for u in steps}
                for g in bio
            }
        out["biomass_fuel"] = {g: float(value(instance.Total_Fuel_Cost_Act[1, g])) for g in bio}
        each = {g: series(gen_var, lambda y, t, g=g: (1, y, g, t)) for g in bio}
        out["biomass_series"] = each
        out["series"]["biomass"] = [
            [sum(each[g][y][t] for g in bio) for t in range(periods)] for y in range(years)
        ]
    if milp and bool(value(instance.Generator_Partial_Load)):
        out["series"]["genset_partial"] = series(
            instance.Generator_Energy_Partial, lambda y, t: (1, y, 1, t)
        )
        out["series"]["genset_units_full"] = series(
            instance.Generator_Full, lambda y, t: (1, y, 1, t)
        )
    # MicroGridsPy's own tables, as its results module builds them
    tables: dict[str, Any] = {}
    try:
        ts = res.TimeSeries(instance)
        summary = res.ResultsSummary(instance, int(value(instance.Optimization_Goal)), ts)
        for name in (
            "Costs",
            "Size",
            "Yearly cash flows",
            "Yearly energy parameters",
            "Renewables Penetration",
        ):
            frame = summary.get(name)
            if frame is not None:
                tables[name] = _frame_rows(frame)
    except Exception as exc:  # the tables are beside the numbers, never a reason to lose them
        tables["error"] = f"{type(exc).__name__}: {exc}"[:500]
    out["tables"] = tables
    return out


# ------------------------------------------------------------------ the result


def _v(value: float, unit: str | None, note: str | None = None, digits: int = 3) -> Value:
    return Value(value=round(float(value), digits), unit=unit, tag=Tag.DEFAULT, note=note)


def _sum_kwh(xs: list[float], scale: float = 1.0) -> float:
    return float(np.sum(xs)) / 1000.0 * scale


def _months(hourly: np.ndarray) -> list[np.ndarray]:
    days = hourly[: 365 * 24].reshape(365, 24)
    out, start = [], 0
    for n in MONTH_DAYS:
        out.append(days[start : start + n])
        start += n
    return out


def _dispatch_file(series: Mapping[str, list[list[float]]], year_labels: list[int]) -> bytes:
    import io

    import pyarrow as pa
    import pyarrow.parquet as pq

    names = [n for n in (*FLOWS, "soc", "co2") if n in series]
    periods = len(series[names[0]][0])
    cols: dict[str, Any] = {
        "year": pa.array(np.repeat(np.asarray(year_labels, dtype=np.int16), periods)),
        "period": pa.array(np.tile(np.arange(periods, dtype=np.int16), len(year_labels))),
    }
    for n in names:
        unit = "kg" if n == "co2" else "kwh" if n == "soc" else "kw"
        cols[f"{n}_{unit}"] = pa.array(
            (
                np.asarray(series[n], dtype=np.float64).ravel() / (1.0 if n == "co2" else 1000.0)
            ).astype(np.float32)
        )
    sink = io.BytesIO()
    pq.write_table(pa.table(cols), sink, compression="zstd")
    return sink.getvalue()


def agreement(preview: Mapping[str, Any] | None, mgpy: Mapping[str, float]) -> dict[str, Any]:
    """The agreement test: MicroGridsPy against the preview LP at the same inputs, NPC within 10%,
    PV within 15%, battery within 20%. With wind, a wind row whenever either engine has wind, tested
    at the parity test's 15% against the preview's: one threshold for the table and the test. A
    preview with wind and a MicroGridsPy that carried none reads 0 kW for it."""
    rows: list[dict[str, Any]] = []
    pw = (preview or {}).get("wind_kw")
    preview_wind = pw is not None and float(pw) > 1e-6
    wind_row = "wind_kw" in mgpy or preview_wind
    sized = dict(mgpy)
    if wind_row and "wind_kw" not in sized:
        sized["wind_kw"] = 0.0  # the verdict's wind, not carried: MicroGridsPy has none
    for key, label in (
        ("npc_usd", "Net present cost, USD"),
        ("pv_kwp", "PV, kWp"),
        ("battery_kwh", "Battery, kWh usable"),
        ("genset_kw", "Generator, kW"),
        # Wind's kW, shown and not tested, as the generator's
        *((("wind_kw", "Wind, kW"),) if wind_row else ()),
        # and the biomass gensets' (its biomass half)
        *((("gasifier_kw", "Gasifier genset, kW"),) if "gasifier_kw" in mgpy else ()),
        *((("biogas_kw", "Biogas genset, kW"),) if "biogas_kw" in mgpy else ()),
    ):
        a = (preview or {}).get(key)
        b = sized.get(key)
        limit = AGREEMENT.get(key)
        if key == "wind_kw" and not preview_wind:
            limit = None  # no preview wind to test against: shown, not tested
        diff = None
        if a is not None and b is not None:
            diff = (float(b) - float(a)) / float(a) if abs(float(a)) > 1e-9 else None
        rows.append(
            {
                "quantity": label,
                "preview": None if a is None else round(float(a), 3),
                "mgpy": None if b is None else round(float(b), 3),
                "difference": None if diff is None else round(diff, 4),
                "threshold": limit,
                "within": None
                if limit is None or diff is None
                else bool(abs(diff) <= limit + 1e-12),
            }
        )
    tested = [r for r in rows if r["threshold"] is not None]
    within = (
        all(r["within"] for r in tested) if all(r["within"] is not None for r in tested) else None
    )
    return {
        "rows": rows,
        "within": within,
        "rule": (
            "NPC within 10%, PV within 15%, battery within 20% "
            + (
                f"and wind within {AGREEMENT['wind_kw']:.0%}, the parity test's (the design's "
                "section 5 for 10.11), "
                if wind_row
                else ""
            )
            + "of the preview LP at the same inputs, MicroGridsPy's NPC costed "
            "as block 6 costs the preview's; the generator is shown, not tested"
        ),
        "statement": (
            "MicroGridsPy and the preview LP agree within the thresholds."
            if within
            else "MicroGridsPy and the preview LP differ beyond a threshold: both are shown, "
            "and MicroGridsPy's sizes are the ones costed and reported."
            if within is False
            else "No preview at the same inputs to compare with."
        ),
        "why_they_differ": [
            "the preview sizes one design year (the year of largest demand) and repeats it "
            "over the project; MicroGridsPy sizes every year and may add capacity at each "
            "expansion step, so early years carry a smaller system",
            "both NPCs are costed on block 6's accounting, so what they differ by is the "
            "sizing and the dispatch; MicroGridsPy sizes and dispatches pricing the "
            "battery's wear on every kWh cycled and no inverter-charger, the preview "
            "pricing the battery's replacements at its life and the inverter-charger it "
            "needs, so the battery and its largest power can differ",
            "the preview sizes the full year on 8,760 hours; MicroGridsPy's expansion runs "
            "on representative days and its final year is checked on 8,760 hours",
        ],
    }


def _step_starts(main: Mapping[str, Any]) -> dict[int, int]:
    """Each expansion step's first year counted from the project's start (0 for the
    first step): when its additions are bought, as MicroGridsPy discounts them."""
    first: dict[int, int] = {}
    for y, u in main["years_steps"]:
        first[int(u)] = min(first.get(int(u), int(y)), int(y))
    return {u: y - 1 for u, y in first.items()}


def battery_peak(
    series: Mapping[str, list[list[float]]],
    years: list[int],
    check: Mapping[str, Any] | None,
) -> dict[str, tuple[float, str | None]]:
    """The largest charge and the largest discharge power over the run, kW, and where
    each falls: every year of the capacity expansion and the final year's 8,760 hours
    (MicroGridsPy's periods are hours, so a period's watt-hours are its watts)."""
    best: dict[str, tuple[float, str | None]] = {}
    for flow in ("charge", "discharge"):
        top: tuple[float, str | None] = (0.0, None)
        for i, row in enumerate(series.get(flow) or []):
            x = float(np.max(row)) / 1000.0 if len(row) else 0.0
            if x > top[0]:
                top = (x, f"the capacity expansion, year {years[i]}")
        rows = (check or {}).get("series", {}).get(flow) or []
        if rows and len(rows[-1]):
            x = float(np.max(rows[-1])) / 1000.0
            if x > top[0]:
                top = (x, "the final year's 8,760 hours")
        best[flow] = top
    return best


def _cap_check(inverter: Mapping[str, Any]) -> dict[str, Any]:
    """The final year capped at the rating against the uncapped: what the cap adds."""
    before, after = inverter.get("uncapped"), inverter.get("capped")
    if not before or not after:
        return {}
    extra = {
        f"extra_{k}": round(float(after[k]) - float(before[k]), 3)
        for k in ("unserved_kwh", "curtailed_kwh", "genset_kwh", "genset_running_hours", "fuel_l")
    }
    return {
        "uncapped": dict(before),
        "capped": dict(after),
        **extra,
        "tried": list(inverter.get("tried") or []),
        "tolerance_kwh": float(inverter.get("unmet_tolerance_kwh", UNMET_TOLERANCE_KWH)),
    }


def costed(
    inp: MgpyInputs,
    main: Mapping[str, Any],
    params: Mapping[str, Any],
    used: Mapping[str, Any],
    inverter: Mapping[str, Any],
    cycles_a_year: float,
    running_a_year: float,
    served_pv: float,
) -> dict[str, Any]:
    """MicroGridsPy's sizing costed as block 6 costs the preview's, so what separates the two
    engines' NPC is their sizing and dispatch, not their accounting.

    Kept from MicroGridsPy: its sizes at each expansion step, each addition bought in its
    step's first year, and its dispatch: the fuel year by year (with the running O&M block
    6 counts per kWh, which rides on its fuel price), the lost load, the battery's cycles,
    the generator's running hours and the battery inverter-charger's rating
    (`inverter_check`: its largest discharge, checked on the final year capped at it).

    Costed on block 6's rules (`supply.unit_npc`): each component bought and replaced at
    its life, the last unit's remaining life credited at the end (`replacement_factor`),
    fixed O&M a share of capex each year on what is installed. So the PV inverter is
    replaced at its own life (MicroGridsPy 2.1 bundles it with the PV at the PV's life);
    the battery at its calendar or cycle life, whichever first, on MicroGridsPy's own cycle
    count (MicroGridsPy prices wear on every kWh cycled instead, and replaces nothing); the
    inverter-charger at its rating, installed in year 0 and replaced at the inverter's life,
    its fixed O&M the battery's share of its hardware, as block 6 costs its own; the
    generator is replaced at its life from its running hours (MicroGridsPy 2.1 charges a
    negative salvage when its life is shorter than the project). MicroGridsPy's own
    investment, O&M and salvage are rebuilt from the same sizes as a check."""
    p6 = inp.block6
    pr = prices(inp.catalogue, p6)
    m = pr.markup
    rate = float(main["discount_rate"])
    ystep = {int(y): int(u) for y, u in main["years_steps"]}
    n = len(ystep)
    t0 = _step_starts(main)
    steps = sorted(int(u) for u in main["steps"])
    dc_ac = float(p6["pv_dc_ac_ratio"])
    size = {
        "pv": {u: float(main["pv_units"][u]) for u in steps},  # a unit is 1,000 W: kWp
        "bat": {u: float(main["battery_wh"][u]) / 1000.0 for u in steps},
        "gen": {u: float(main["genset_w"][u]) / 1000.0 for u in steps},
        # Wind's units are 1 kW of nameplate
        **(
            {"wind": {u: float(main["wind_units"][u]) for u in steps}}
            if "wind_units" in main and inp.wind is not None
            else {}
        ),
    }
    existing = float(params["Generator_capacity"][1]) / 1000.0
    kept = min(existing, size["gen"][steps[0]])

    def adds(key: str, base: float = 0.0) -> list[tuple[float, float]]:
        out, prev = [], base
        for u in steps:
            out.append((max(size[key][u] - prev, 0.0), float(t0[u])))
            prev = max(prev, size[key][u])
        return out

    def om(key: str, unit: float, share: float) -> float:
        return sum(size[key][ystep[y]] * unit * share / (1 + rate) ** y for y in range(1, n + 1))

    def bought(qs: list[tuple[float, float]], unit: float, life: float) -> tuple[float, ...]:
        cap = rep = sal = 0.0
        for q, first in qs:
            a, b, c = replacement_parts(life, n, rate, first)
            cap, rep, sal = cap + q * unit * a, rep + q * unit * b, sal + q * unit * c
        return cap, rep, sal

    life_bat = battery_life_years(pr, cycles_a_year)
    life_gen = genset_life_years(pr, p6, running_a_year)
    cap_kw = float(p6["battery_c_rate"]) * size["bat"][steps[-1]]
    inv_kw = min(float(inverter["rating_kw"]), cap_kw)
    array_u, inv_u = m * pr.pv_array_kwp, m * pr.pv_inverter_kw
    cells_u, binv_u, gen_u = m * pr.battery_kwh, m * pr.battery_inverter_kw, m * pr.genset_kw
    ex = (0.0, 0.0, 0.0)
    if kept > 0:
        a, b, c = replacement_parts(
            life_gen, n, rate, float(inp.config.existing_genset_remaining_years)
        )
        ex = (0.0, kept * gen_u * (a + b), kept * gen_u * c)
    fuel_all = float(main["fuel"])
    diesel = float(used.get("diesel_share_of_fuel_price", 1.0))

    def battery_bought() -> tuple[float, ...]:
        if not ageing.enabled(inp.asset_ageing):
            return bought(adds("bat"), cells_u, life_bat)
        ledger = main["asset_ageing"]
        capital = sum(q * cells_u / (1 + rate) ** first for q, first in adds("bat"))
        replacement = sum(
            r["kwh"] * cells_u / (1 + rate) ** r["year"] for r in ledger["replacements"]
        )
        salvage = (
            -sum(
                c["kwh"]
                * cells_u
                * (
                    1.0
                    if c["replace"]
                    else max((c["soh"] - ageing.REPLACE_SOH) / (1 - ageing.REPLACE_SOH), 0.0)
                )
                for c in ledger["annual"][-1]["cohorts"]
            )
            / (1 + rate) ** n
        )
        return capital, replacement, salvage

    columns = ("capital", "replacements", "salvage", "fixed_om", "running")
    # PV's and the battery's O&M on their hardware, block 6's base
    om_pv, om_bat = om_on_hardware(pr.om_pv, m), om_on_hardware(pr.om_battery, m)
    raw = {
        "pv_array": (*bought(adds("pv"), array_u, pr.life_pv), om("pv", array_u, om_pv), 0.0),
        "pv_inverter": (
            *bought([(q / dc_ac, f) for q, f in adds("pv")], inv_u, pr.life_inverter),
            om("pv", inv_u / dc_ac, om_pv),
            0.0,
        ),
        "battery_cells": (
            *battery_bought(),
            om("bat", cells_u, om_bat),
            0.0,
        ),
        "battery_inverter": (
            *bought([(inv_kw, 0.0)], binv_u, pr.life_inverter),
            sum(inv_kw * binv_u * om_bat / (1 + rate) ** y for y in range(1, n + 1)),
            0.0,
        ),
        "genset_new": (*bought(adds("gen", kept), gen_u, life_gen), 0.0, 0.0),
        "genset_existing": (*ex, 0.0, 0.0),
        "fuel": (0.0, 0.0, 0.0, 0.0, fuel_all * diesel),
        "genset_running_om": (0.0, 0.0, 0.0, 0.0, fuel_all * (1.0 - diesel)),
    }
    wm = inp.wind if "wind" in size else None
    if wm is not None:
        # Block 6's wind price, bought at its life with its O&M
        wind_u, wind_om_share = wind_price(inp, wm, m)
        raw["wind"] = (
            *bought(adds("wind"), wind_u, float(wm.life_years)),
            om("wind", wind_u, wind_om_share),
            0.0,
        )
    bio = biomass_types(inp) if "biomass_w" in main else []
    for g, fuel in bio:
        t = bs.TECH[fuel.pool]
        name = t["series"]
        size[name] = {u: float(main["biomass_w"][g][u]) / 1000.0 for u in steps}
        unit = m * float(p6[t["capex"]])
        raw[t["row"]] = (
            *bought(adds(name), unit, float(p6[t["life"]])),
            om(name, unit, om_on_capex(float(p6[t["om"]]), inp.catalogue, m)),
            0.0,
        )
    if bio:
        raw["biomass_fuel"] = (
            0.0,
            0.0,
            0.0,
            0.0,
            sum(float(main["biomass_fuel"][g]) for g, _ in bio),
        )
    lines = {
        k: {**{c: round(x, 2) for c, x in zip(columns, v, strict=True)}, "total": round(sum(v), 2)}
        for k, v in raw.items()
    }
    if inp.hydro is not None:
        lines["hydro"] = {"total": round(float(inp.hydro.column_npc_usd), 2)}
    parts = {
        "pv": sum(raw["pv_array"]) + sum(raw["pv_inverter"]),
        "battery": sum(raw["battery_cells"]),
        "battery_inverter": sum(raw["battery_inverter"]),
        "genset_new": sum(raw["genset_new"]),
        "genset_existing": sum(raw["genset_existing"]),
        "fuel": sum(raw["fuel"]),
        "genset_running_om": sum(raw["genset_running_om"]),
        **({"wind": sum(raw["wind"])} if "wind" in raw else {}),
        **(
            {
                "biomass": sum(sum(raw[bs.TECH[f.pool]["row"]]) for _, f in bio),
                "biomass_fuel": sum(raw["biomass_fuel"]),
            }
            if bio
            else {}
        ),
        **({"hydro": float(inp.hydro.column_npc_usd)} if inp.hydro is not None else {}),
    }
    total = sum(parts.values())
    parts["total"] = total
    parts["lost_load_penalty"] = float(main["lost_load"])

    # MicroGridsPy's own investment, O&M and salvage from the same sizes and its prices
    disc = {u: (1 + rate) ** -t0[u] for u in steps}
    end = (1 + rate) ** -n
    price = {
        "pv": float(params["RES_Specific_Investment_Cost"][1]) * 1000.0,
        "bat": float(params["Battery_Specific_Investment_Cost"]) * 1000.0,
        "gen": float(params["Generator_Specific_Investment_Cost"][1]) * 1000.0,
    }
    life_pv_m = float(params["RES_Lifetime"][1])
    life_gen_m = float(params["Generator_Lifetime"][1])
    invest = sum(
        q * price[key] * disc[u]
        for key, base in (("pv", 0.0), ("bat", 0.0), ("gen", existing))
        for u, (q, _) in zip(steps, adds(key, base), strict=True)
    )
    om_m = om("pv", price["pv"], float(params["RES_Specific_OM_Cost"][1])) + om(
        "bat", price["bat"], float(params["Battery_Specific_OM_Cost"])
    )
    salvage_m = sum(
        q * price["pv"] * (life_pv_m + first - n) / life_pv_m * end for q, first in adds("pv")
    ) + sum(
        q * price["gen"] * (life_gen_m + first - n) / life_gen_m * end
        for q, first in adds("gen", existing)
    )
    if wm is not None:
        # MicroGridsPy's own figures for wind, its second source, on its own prices
        price_w = float(params["RES_Specific_Investment_Cost"][WIND_SOURCE]) * 1000.0
        life_w = float(params["RES_Lifetime"][WIND_SOURCE])
        invest += sum(q * price_w * disc[u] for u, (q, _) in zip(steps, adds("wind"), strict=True))
        om_m += om("wind", price_w, float(params["RES_Specific_OM_Cost"][WIND_SOURCE]))
        salvage_m += sum(
            q * price_w * (life_w + first - n) / life_w * end for q, first in adds("wind")
        )
    for g, fuel in bio:
        # MicroGridsPy's own figures for each biomass genset, on its own prices
        name = bs.TECH[fuel.pool]["series"]
        price_g = float(params["Generator_Specific_Investment_Cost"][g]) * 1000.0
        life_g = float(params["Generator_Lifetime"][g])
        invest += sum(q * price_g * disc[u] for u, (q, _) in zip(steps, adds(name), strict=True))
        om_m += om(name, price_g, float(params["Generator_Specific_OM_Cost"][g]))
        salvage_m += sum(
            q * price_g * (life_g + first - n) / life_g * end for q, first in adds(name)
        )
    if existing > 0:
        salvage_m += (
            existing
            * price["gen"]
            * (life_gen_m - float(params["GEN_years"][1]) - n)
            / life_gen_m
            * end
        )
    checks = {
        "investment_usd": [round(invest, 2), round(float(main["investment"]), 2)],
        "operation_maintenance_usd": [round(om_m, 2), round(float(main["om"]), 2)],
        "salvage_usd": [round(salvage_m, 2), round(float(main["salvage"]), 2)],
    }
    return {
        "rule": "MicroGridsPy's sizes at each step and its dispatch, costed as block 6 costs "
        "the preview's: each component replaced at its life with the last unit's remaining "
        "life credited, fixed O&M a share of capex on what is installed, the PV inverter at "
        "its own life, the battery at its calendar or cycle life (whichever first, on "
        "MicroGridsPy's cycles), the inverter-charger sized from the dispatch, the generator "
        "at its life from its running hours",
        "npc_usd": round(total, 2),
        "lcoe_usd_kwh": round(total / served_pv, 6) if served_pv > 0 else None,
        "objective_npc_usd": round(float(main["npc"]) - float(main["lost_load"]), 2),
        "parts": {k: round(v, 2) for k, v in parts.items()},
        "lines": lines,
        "battery_inverter": {
            "kw": round(inv_kw, 4),
            "discharge_peak_kw": inverter.get("discharge_peak_kw"),
            "discharge_peak_in": inverter.get("discharge_peak_in"),
            "charge_peak_kw": inverter.get("charge_peak_kw"),
            "charge_peak_in": inverter.get("charge_peak_in"),
            "c_rate_cap_kw": round(cap_kw, 4),
            "raised": bool(inverter.get("raised")),
            "checked": inverter.get("checked"),
            "stopped": inverter.get("stopped"),
            "check": _cap_check(inverter),
            # Held at the floor with a scheme
            **({"floor_hold": dict(inverter["floor_hold"])} if "floor_hold" in inverter else {}),
            "rule": "the preview LP's rule on discharge alone: MicroGridsPy prices no battery "
            "power, so its charging rate is arbitrary; the largest discharge over the run, "
            "at most the C-rate times the usable capacity, checked on the final year's "
            "8,760 hours re-dispatched with charge and discharge capped at it, and raised "
            "to the least rating whose cap adds no more unmet load than "
            "mgpy.inverter_unmet_share of the final year's demand (0.1%) if the cap would "
            "add more; installed in year 0",
        },
        "lives": {
            "battery_years": round(life_bat, 6),
            "battery_cycles_a_year": round(cycles_a_year, 4),
            "battery_calendar_years": pr.battery_calendar,
            "battery_cycle_life": pr.battery_cycles if math.isfinite(pr.battery_cycles) else None,
            "genset_years": round(life_gen, 6),
            "genset_running_hours_a_year": round(running_a_year, 1),
            "inverter_years": pr.life_inverter,
            "pv_years": pr.life_pv,
            **({"wind_years": float(wm.life_years)} if wm is not None else {}),
            **{
                f"{bs.TECH[f.pool]['series']}_years": float(p6[bs.TECH[f.pool]["life"]])
                for _, f in bio
            },
            "basis": "the final year's 8,760 hours: its cycles and running hours",
        },
        "checks": checks,
    }


def _inverter_rating(
    raw: Mapping[str, Any],
    series: Mapping[str, list[list[float]]],
    years: list[int],
    check: Mapping[str, Any] | None,
    battery_kwh: float,
    c_rate: float,
) -> dict[str, Any]:
    """The solve's inverter-charger rating (`inverter_check`) with where its peaks fall in
    the run's calendar; a solve without one (from before the check) gets the largest
    discharge alone, unchecked."""
    inv = dict(raw.get("inverter") or {})
    if not inv:
        peak = battery_peak(series, years, check)
        cap = c_rate * battery_kwh
        return {
            "rating_kw": min(peak["discharge"][0], cap),
            "discharge_peak_kw": round(peak["discharge"][0], 4),
            "discharge_peak_in": peak["discharge"][1],
            "charge_peak_kw": round(peak["charge"][0], 4),
            "charge_peak_in": peak["charge"][1],
            "raised": False,
        }

    def where(w: Any) -> str | None:
        if w == "final":
            return "the final year's 8,760 hours"
        if isinstance(w, str) and w.startswith("year "):
            i = int(w.split()[1]) - 1
            return f"the capacity expansion, year {years[i] if 0 <= i < len(years) else i + 1}"
        return None

    inv["discharge_peak_in"] = where(inv.get("discharge_peak_in"))
    inv["charge_peak_in"] = where(inv.get("charge_peak_in"))
    return inv


def _printed_version(inp: MgpyInputs) -> str:
    """mgpy/35 with any held scheme, whose cost is the provisional curve's, before all of
    them (`mgpy_run` keeps it above the pass's and the grant's)."""
    if inp.hydro is not None:
        return HYDRO_OUTPUT_VERSION
    if floor_held(inp) or (bool(inp.power_floor_by_year) and step_credit(inp) is not None):
        return FLOOR_OUTPUT_VERSION
    if biomass_types(inp):
        return BIOMASS_OUTPUT_VERSION
    return WORDS_OUTPUT_VERSION


def floor_held(inp: MgpyInputs) -> bool:
    """Whether the plant carries block 6's power floor in the solve: a hydro scheme held, block 6's
    floor switch on and a floor handed in. The scheme gives no firm power, so without it
    MicroGridsPy sizes the battery and generator around the scheme's output and the plant falls
    short of the floor block 6 imposes; the re-cost was then a diagnostic only and carried the
    scheme in name only."""
    return (
        (inp.hydro is not None or floor_enforced(inp))
        and bool(inp.block6.get("power_floor", False))
        and bool(inp.power_floor_by_year)
    )


def floor_enforced(inp: MgpyInputs) -> bool:
    """Whether every run carries block 6's power floor in the solve (`power_floor_enforced`, the
    owner, 14 Dec 2026), not only a run with a hydro scheme held."""
    return resolve(PARAMS, inp.assumptions, "mgpy")["power_floor_enforced"].value is True


# what MicroGridsPy's wind is
FRACTIONAL_MIX = (
    "a fractional-mix diagnostic: one source, the kW-weighted mix of the classes the preview "
    "sized (a D rule), so MicroGridsPy cannot change the "
    "classes' shares; its continuous kW is the result, costed as it is, with the mix's "
    "profile and its own dispatch. It is not a plant one could buy"
)
HELD_RULE = (
    "block 6's candidate search chose these whole machines of one class; "
    "MicroGridsPy holds them at every step, so both engines size the same choice and no "
    "procurement allowance is needed"
)
ALLOWANCE_NOTE = (
    "the rounded procurement allowance is whole turbines of the mix's largest class, rounded "
    "up from the continuous kW and at most the cap allows; its extra kW is priced at block 6's "
    "net present cost a kW and its output is not counted. It is shown beside the result and "
    "never added to the run's net present cost or block 8's costs"
)


def wind_allowance(
    inp: MgpyInputs, kw: float, rate: float, years: int, npc_usd: float | None = None
) -> dict[str, Any]:
    """MicroGridsPy's wind as what it is: a fractional-mix diagnostic, its continuous kW the result,
    with a rounded procurement allowance beside it that is never counted. The allowance is whole
    turbines of the mix's largest class, rounded up, at most floor(cap / rated kW) of them: when the
    kW needs more than the cap allows, the allowance is infeasible, with its reason, and carries no
    equipment. Its extra kW is priced at block 6's net present cost a kW (the package with its
    markup, bought again at its life, and its O&M), its output not counted; `npc_usd`, the run's,
    gives its share."""
    wm = inp.wind
    assert wm is not None
    rated = float(wm.largest_rated_kw)
    cap = float(wm.max_kw)
    m = prices(inp.catalogue, inp.block6).markup
    capex, om_share = wind_price(inp, wm, m)
    npc_kw = capex * replacement_factor(float(wm.life_years), years, rate) + capex * om_share * (
        annuity(rate, years)
    )
    if wm.held_kw is not None:
        # Block 6's whole machines, held, so no allowance is needed
        return {
            "carried": True,
            "label": "the preview's machines, held",
            "rule": HELD_RULE,
            "classes": [
                {"turbine_class": name, "rated_kw": rk, "preview_kw": round(pk, 3)}
                for name, rk, pk in wm.classes
            ],
            "mgpy_kw": round(kw, 3),
            "held_kw": round(float(wm.held_kw), 3),
            "units": int(wm.units),
            "largest_class": wm.largest_class,
            "rated_kw": rated,
            "max_kw": cap,
            "npc_per_kw_usd": round(npc_kw, 4),
        }
    needed = math.ceil(kw / rated - 1e-9) if rated > 0 and kw > 1e-6 else 0
    most = math.floor(cap / rated + 1e-9) if rated > 0 else 0
    allowance: dict[str, Any] = {
        "turbines_needed": needed,
        "turbines_max": most,
        "npc_per_kw_usd": round(npc_kw, 4),
        "counted": False,
    }
    if needed == 0:
        allowance.update(
            status="none", turbines=0, kw=0.0, extra_kw=0.0, extra_npc_usd=0.0, reason=None
        )
    elif needed <= most:
        extra = max(needed * rated - kw, 0.0)
        allowance.update(
            status="feasible",
            turbines=needed,
            kw=round(needed * rated, 3),
            extra_kw=round(extra, 3),
            extra_npc_usd=round(extra * npc_kw, 2),
            reason=None,
        )
    else:
        allowance.update(
            status="infeasible",
            turbines=None,
            kw=None,
            extra_kw=None,
            extra_npc_usd=None,
            reason=f"{needed} turbines of the {wm.largest_class} class ({needed * rated:g} kW) "
            f"would pass the {cap:g} kW cap, and the {most} it allows ({most * rated:g} kW) "
            f"fall short of the {kw:g} kW sized",
        )
    extra_npc = allowance["extra_npc_usd"]
    allowance["share_of_npc"] = (
        round(float(extra_npc) / npc_usd, 4)
        if extra_npc is not None and npc_usd is not None and npc_usd > 0
        else None
    )
    return {
        "carried": True,
        "label": "a fractional-mix diagnostic with a rounded procurement allowance",
        "rule": FRACTIONAL_MIX,
        "classes": [
            {"turbine_class": name, "rated_kw": rk, "preview_kw": round(pk, 3)}
            for name, rk, pk in wm.classes
        ],
        "mgpy_kw": round(kw, 3),
        "largest_class": wm.largest_class,
        "rated_kw": rated,
        "max_kw": cap,
        "allowance": allowance,
        "note": ALLOWANCE_NOTE,
    }


def wind_dropped_record(d: WindDropped) -> dict[str, Any]:
    """A verdict's wind MicroGridsPy could not carry (`WindDropped`)."""
    return {
        "carried": False,
        "label": "the verdict's wind, not carried",
        "verdict_wind_kw": round(float(d.verdict_wind_kw), 3),
        "offer_wind_kw": round(float(d.offer_wind_kw), 3),
        "note": d.note(),
    }


def biomass_readback(
    inp: MgpyInputs,
    final: Mapping[str, Any],
    series: Mapping[int, Any],
    used: Mapping[str, Any],
    checked: bool,
) -> dict[str, Any]:
    """Each biomass genset as MicroGridsPy sized it: its kW, its fuel's year, what the final
    year burns of it (on its 8,760 hours when the check ran), and the fuel's collection."""
    gensets = []
    for g, fuel in biomass_types(inp):
        t = bs.TECH[fuel.pool]
        name = t["series"]
        ys = series.get(g)
        used_kwh = float(np.sum(ys[-1])) / 1000.0 if ys else 0.0
        budget = float(fuel.budget_kwh)
        burnt_t = used_kwh * float(fuel.kg_per_kwh) / 1000.0
        price_t = float(inp.block6[t["collection"]])
        gensets.append(
            {
                "pool": fuel.pool,
                "genset": t["genset"],
                "fuel": t["fuel"],
                "generator_type": g,
                "status": "computed",
                "kw": round(float(final[f"{name}_kw"]), 3),
                "budget_kwh": round(budget, 1),
                "used_kwh": round(used_kwh, 1),
                "budget_used_share": round(used_kwh / budget, 6) if budget > 0 else 0.0,
                "mass_basis": t["basis"],
                "fuel_burnt_t": round(burnt_t, 3),
                "fuel_left_t": round(max(fuel.tonnes_a_year - burnt_t, 0.0), 3),
                "collection_usd_t": price_t,
                "fuel_usd_kwh": float(used[f"{name}_fuel_usd_kwh"]),
                "consumed_usd_year": round(burnt_t * price_t, 2),
                # a genset sized at zero collects nothing, committed or not
                "committed_usd_year": round(fuel.tonnes_a_year * price_t, 2)
                if float(final[f"{name}_kw"]) > BUILT_KW
                else 0.0,
                # the cap on any year's consumed fuel, from the fuel's own tonnes (block 6's
                # `collectable_t`, no residue expiring here)
                "collectable_usd_year": round(collectable_t(fuel, burnt_t, None) * price_t, 2),
                "firm_credit_kw": 0.0,
                # Block 6's whole units, held at every step
                **(
                    {"held_kw": float(inp.biomass_held_kw.get(fuel.pool, 0.0))}
                    if inp.biomass_held_kw is not None
                    else {}
                ),
            }
        )
    return {
        "rule": "each genset its own generator type after the diesel one, at most its fuel's "
        "year of net electricity every year (the yearly fuel constraint) and "
        + (
            "held at the whole units block 6's search chose"
            if inp.biomass_held_kw is not None
            else "block 6's cap on its kW"
        )
        + ", priced as block 6 prices it",
        "max_kw": float(inp.block6["biomass_max_kw"]),
        "gensets": gensets,
        "basis": "the final year's 8,760 hours with the expansion's sizes"
        if checked
        else "the final year of the full solve",
        "firm": "MicroGridsPy's floor check counts no biomass genset: the conditional "
        "availability case is the preview's alone",
    }


def build_result(
    inp: MgpyInputs,
    raw: Mapping[str, Any],
    pl: Mapping[str, Any],
    params_in: Mapping[str, Param],
    used: Mapping[str, Any],
    notes: list[str],
) -> tuple[MgpyResult, dict[str, bytes]]:
    """MicroGridsPy's results as block 6's typed output, and the dispatch files."""
    main = raw["main"]
    check = raw.get("check")
    scale = float(pl.get("scale") or 1.0)
    served = served_by_year(inp)
    years = sorted(served)
    rate = float(main["discount_rate"])
    s = main["series"]
    ystep = {int(y): int(u) for y, u in main["years_steps"]}
    days = pl.get("days") or {}
    # sizes by expansion step, and the capex each step adds at the catalogue's prices
    rows: list[dict[str, Any]] = []
    prev = {
        "pv": 0.0,
        "bat": 0.0,
        "gen": inp.config.existing_genset_kw if inp.config.configuration == "brownfield" else 0.0,
        "wind": 0.0,
    }
    # Wind's kW at each step (a unit is 1 kW), only with wind a source
    has_wind = inp.wind is not None and "wind_units" in main
    # and each biomass genset's, only with a biomass fuel (its biomass half)
    bio = [(g, f, bs.TECH[f.pool]["series"]) for g, f in biomass_types(inp)]
    bio = bio if "biomass_w" in main else []
    for u in main["steps"]:
        covered = [years[y - 1] for y, uu in sorted(ystep.items()) if uu == u]
        pv_kwp = float(main["pv_units"][u])
        bat_kwh = float(main["battery_wh"][u]) / 1000.0
        gen_kw = float(main["genset_w"][u]) / 1000.0
        wind_kw = float(main["wind_units"][u]) if has_wind else 0.0
        added = (
            max(pv_kwp - prev["pv"], 0.0) * float(used["pv_usd_kwp"])
            + max(bat_kwh - prev["bat"], 0.0) * float(used["battery_usd_kwh_usable"])
            + max(gen_kw - prev["gen"], 0.0) * float(used["genset_usd_kw"])
        )
        if has_wind:
            added += max(wind_kw - prev["wind"], 0.0) * float(used["wind_usd_kw"])
        bio_kw = {name: float(main["biomass_w"][g][u]) / 1000.0 for g, _, name in bio}
        for name, kw in bio_kw.items():
            added += max(kw - prev.get(name, 0.0), 0.0) * float(used[f"{name}_usd_kw"])
        rows.append(
            {
                "step": u,
                "from_year": covered[0] if covered else None,
                "to_year": covered[-1] if covered else None,
                "pv_kwp": round(pv_kwp, 3),
                "battery_kwh": round(bat_kwh, 3),
                "genset_kw": round(gen_kw, 3),
                **({"wind_kw": round(wind_kw, 3)} if has_wind else {}),
                **{f"{name}_kw": round(kw, 3) for name, kw in bio_kw.items()},
                "capex_added_usd": round(added, 2),
            }
        )
        prev = {"pv": pv_kwp, "bat": bat_kwh, "gen": gen_kw, "wind": wind_kw, **bio_kw}
    final = rows[-1]
    sizes = {
        "pv_kwp": _v(final["pv_kwp"], "kWp", "the last expansion step's"),
        "battery_kwh_usable": _v(final["battery_kwh"], "kWh", "the last expansion step's"),
        "genset_kw": _v(final["genset_kw"], "kW", "the last expansion step's"),
        "pv_kwp_first": _v(rows[0]["pv_kwp"], "kWp", "the first step's"),
        "battery_kwh_first": _v(rows[0]["battery_kwh"], "kWh", "the first step's"),
        "genset_kw_first": _v(rows[0]["genset_kw"], "kW", "the first step's"),
        **(
            {
                "wind_kw": _v(final["wind_kw"], "kW", "the last expansion step's, continuous"),
                "wind_kw_first": _v(rows[0]["wind_kw"], "kW", "the first step's"),
            }
            if has_wind
            else {}
        ),
        **{
            k: v
            for _, f, name in bio
            for k, v in (
                (f"{name}_kw", _v(final[f"{name}_kw"], "kW", "the last expansion step's")),
                (f"{name}_kw_first", _v(rows[0][f"{name}_kw"], "kW", "the first step's")),
            )
        },
    }
    # year by year: the expansion's solve, its energies counted for the days they stand for
    yearly: list[dict[str, Any]] = []
    served_pv = 0.0
    l_per_wh = 1.0 / (LHV_WH_L * float(used["genset_efficiency"]))
    for i, y in enumerate(years):
        dem = _sum_kwh(s["demand"][i], scale)
        uns = _sum_kwh(s["unserved"][i], scale)
        gen = _sum_kwh(s["genset"][i], scale)
        dis = _sum_kwh(s["discharge"][i], scale)
        bat = float(main["battery_wh"][ystep[i + 1]]) / 1000.0
        yearly.append(
            {
                "year": y,
                "step": ystep[i + 1],
                "demand_kwh": round(dem, 1),
                "pv_kwh": round(_sum_kwh(s["pv"][i], scale), 1),
                **({"wind_kwh": round(_sum_kwh(s["wind"][i], scale), 1)} if has_wind else {}),
                **({"biomass_kwh": round(_sum_kwh(s["biomass"][i], scale), 1)} if bio else {}),
                "genset_kwh": round(gen, 1),
                "battery_discharge_kwh": round(dis, 1),
                "battery_charge_kwh": round(_sum_kwh(s["charge"][i], scale), 1),
                "unserved_kwh": round(uns, 1),
                "unserved_share": round(uns / dem, 5) if dem > 0 else None,
                "curtailed_kwh": round(_sum_kwh(s["curtailed"][i], scale), 1),
                "fuel_l": round(gen * 1000.0 * l_per_wh, 1),
                "co2_kg": round(float(np.sum(s["co2"][i])) * scale, 1),
                "battery_cycles": round(dis / bat, 1) if bat > 1e-6 else None,
            }
        )
        served_pv += (dem - uns) / (1 + rate) ** (i + 1)
    npc = float(main["npc"])
    parts = {
        "investment": _v(main["investment"], "USD", "discounted, each step at its year", 2),
        "operation_maintenance": _v(main["om"], "USD", "present value", 2),
        "battery_wear": _v(main["battery_wear"], "USD", "present value", 2),
        "fuel_and_running_om": _v(main["fuel"], "USD", "present value", 2),
        "lost_load": _v(main["lost_load"], "USD", "present value", 2),
        "salvage": _v(main["salvage"], "USD", "present value, credited", 2),
    }
    # investment and O&M by technology at the catalogue's prices
    inv: list[dict[str, Any]] = []
    om: list[dict[str, Any]] = []
    for tech, key, price, share in (
        ("PV", "pv_kwp", float(used["pv_usd_kwp"]), float(used["om_pv_share_of_capex"])),
        (
            "Battery",
            "battery_kwh",
            float(used["battery_usd_kwh_usable"]),
            float(used["om_battery_share_of_capex"]),
        ),
        ("Generator", "genset_kw", float(used["genset_usd_kw"]), 0.0),
        *(
            (
                (
                    "Wind",
                    "wind_kw",
                    float(used["wind_usd_kw"]),
                    float(used["om_wind_share_of_capex"]),
                ),
            )
            if has_wind
            else ()
        ),
        *(
            (
                bs.TECH[f.pool]["genset"].capitalize(),
                f"{name}_kw",
                float(used[f"{name}_usd_kw"]),
                float(used[f"om_{name}_share_of_capex"]),
            )
            for _, f, name in bio
        ),
    ):
        first = rows[0][key] * price
        total = final[key] * price
        inv.append(
            {
                "technology": tech,
                "first_step_usd": round(first, 2),
                "expansions_usd": round(total - first, 2),
                "total_usd": round(total, 2),
                "unit_price": price,
            }
        )
        om.append(
            {
                "technology": tech,
                "share_of_capex_a_year": share,
                "usd_a_year_last_step": round(total * share, 2),
            }
        )
    af = annuity(rate, len(years))
    fuel_l_total = sum(r["fuel_l"] for r in yearly)
    co2_total = sum(r["co2_kg"] for r in yearly)
    served_total = sum(r["demand_kwh"] - r["unserved_kwh"] for r in yearly)
    result = MgpyResult(
        code_version=_printed_version(inp),
        site_id=inp.site_id,
        status="computed",
        tariff=dict(inp.tariff),
        resolution=(
            "every year on its 8,760 hours"
            if not days
            else f"the capacity expansion on a reduced year of {len(days['reduced_year'])} "
            f"days in every year ({len(days['picked'])} representative days), the final "
            "year on its 8,760 hours with those sizes"
        ),
        discount_rate=inp.discount_rate,
        sizes=sizes,
        sizes_by_step=rows,
        npc_usd=_v(npc, "USD", "MicroGridsPy's net present cost, lost load included", 2),
        lcoe_usd_kwh=_v(
            npc / served_pv if served_pv > 0 else 0.0,
            "USD/kWh",
            "the NPC over the energy served, discounted",
            4,
        ),
        npc_parts=parts,
        investment_by_technology=inv,
        om_by_technology=om,
        yearly=yearly,
        emissions={
            "co2_project_t": _v(co2_total / 1000.0, "t CO2", "fuel burnt over the project"),
            "co2_per_kwh_kg": _v(
                co2_total / served_total if served_total > 0 else 0.0, "kg CO2/kWh", None, 4
            ),
            "fuel_project_l": _v(fuel_l_total, "l", "over the project", 1),
        },
        inputs={
            "project_years": len(years),
            "demand_kwh_first_year": round(float(served[years[0]].sum()), 1),
            "demand_kwh_last_year": round(float(served[years[-1]].sum()), 1),
            "peak_kw": round(max(float(served[y].max()) for y in years), 3),
            "pv_yield_kwh_per_kwp": round(float(np.sum(inp.pv_per_kwp)), 1),
            "annuity_factor": round(af, 6),
            "prices": dict(used),
            "days": pl.get("days"),
            "period_scale": round(scale, 6),
        },
        solve={
            "engine": PIN,
            "solver": main["report"].get("solver"),
            "highs_version": main["report"].get("highs_version"),
            "termination": main["report"].get("termination"),
            # how each solve stopped: on convergence, one thread, a fixed seed, the safety limit
            # failing the step with no answer
            "stop_rule": main["report"].get("stop_rule"),
            "highs_options": main["report"].get("highs_options"),
            "safety_limit_s": _safety(pl),
            "rating_precision": f"the inverter-charger's bisection to "
            f"{RATING_PRECISION_SHARE:.0%} of the rating or {RATING_PRECISION_KW * 1000:g} W",
            "expansion": {
                "periods_per_year": main["report"].get("periods_per_year"),
                "years": main["report"].get("years"),
            },
            "final_year": None
            if check is None
            else {
                "periods_per_year": check["report"].get("periods_per_year"),
                "termination": check["report"].get("termination"),
            },
            "tried": main["report"].get("tried"),
            # wall-clock and memory, which the step moves beside its output
            "timings_s": {
                "expansion": main["report"].get("timings_s", {}),
                "final_year": None if check is None else check["report"].get("timings_s", {}),
            },
        },
        tables={
            k: v for k, v in main.get("tables", {}).items() if k != "error" and isinstance(v, list)
        },
        notes=list(notes),
        parameters=shown(params_in),
    )
    if "error" in main.get("tables", {}):
        result.notes.append(
            f"MicroGridsPy's own tables could not be built: {main['tables']['error']}"
        )
    if pl.get("days") is not None:
        result.notes.append(
            "MicroGridsPy's own tables come from the capacity expansion on the reduced year: "
            "their costs are the year's, their energies the reduced year's"
        )
    files = {"dispatch_by_year.parquet": _dispatch_file(s, years)}
    # the final year on 8,760 hours: the dispatch, the months and the typical days
    fy = check if check is not None else None
    if fy is None and scale == 1.0:
        fy = {"series": {k: [v[-1]] for k, v in s.items()}, "report": main["report"]}
    if fy is not None:
        fs = {k: np.asarray(v[-1], dtype=np.float64) / 1000.0 for k, v in fy["series"].items()}
        files["dispatch_final_year.parquet"] = _dispatch_file(
            {k: [v[-1]] for k, v in fy["series"].items()}, [years[-1]]
        )
        flows: tuple[str, ...] = FLOWS
        if inp.hydro is not None and "hydro" in fs:
            fs.update(
                spill_shares(
                    fs["curtailed"],
                    fs["pv"],
                    fs["wind"] if has_wind and "wind" in fs else None,
                    fs["hydro"],
                )
            )
            flows = (*flows, "hydro")
            if has_wind and "wind" in fs:
                flows = (*flows, "wind")
        elif has_wind and "wind" in fs:
            # The hour's spill split between PV and wind in proportion to each one's output that
            # hour, block 6's D rule (wind_supply.CURTAILMENT)
            both = fs["pv"] + fs["wind"]
            pv_part = np.divide(fs["pv"], both, out=np.zeros_like(both), where=both > 1e-12)
            fs["pv_curtailed"] = fs["curtailed"] * pv_part
            fs["wind_curtailed"] = fs["curtailed"] * (1.0 - pv_part)
            flows = (*flows, "wind")
        if bio and "biomass" in fs:
            flows = (*flows, "biomass")
        cap = final["battery_kwh"]
        monthly = []
        typical = []
        month_parts = {k: _months(fs[k]) for k in (*flows, "soc")}
        for m in range(12):
            row: dict[str, Any] = {"month": m + 1}
            for k in flows:
                row[f"{k}_kwh"] = round(float(month_parts[k][m].sum()), 2)
            if "pv_curtailed" in fs:
                pv_spill = float(_months(fs["pv_curtailed"])[m].sum())
                row["pv_used_kwh"] = round(row["pv_kwh"] - pv_spill, 2)
                if "wind_curtailed" in fs and "hydro_spilled" in fs:
                    w_spill = float(_months(fs["wind_curtailed"])[m].sum())
                    row["wind_used_kwh"] = round(row["wind_kwh"] - w_spill, 2)
                elif "wind_curtailed" in fs:
                    row["wind_used_kwh"] = round(
                        row["wind_kwh"] - (row["curtailed_kwh"] - pv_spill), 2
                    )
            else:
                row["pv_used_kwh"] = round(row["pv_kwh"] - row["curtailed_kwh"], 2)
            if "hydro_used" in fs:
                row["hydro_used_kwh"] = round(float(_months(fs["hydro_used"])[m].sum()), 2)
            monthly.append(row)
            for h in range(24):
                t: dict[str, Any] = {"month": m + 1, "hour": h}
                for k in flows:
                    t[f"{k}_kw"] = round(float(month_parts[k][m][:, h].mean()), 4)
                t["soc_share"] = (
                    round(float(month_parts["soc"][m][:, h].mean()) / cap, 4)
                    if cap > 1e-9
                    else None
                )
                typical.append(t)
        result.monthly_energy_kwh = monthly
        result.typical_days = typical
        week = slice(0, 168)
        pv_spilled = fs.get("pv_curtailed", fs["curtailed"])
        result.first_week = {
            "load": [round(float(x), 3) for x in fs["demand"][week]],
            "pv_used": [round(float(x), 3) for x in (fs["pv"] - pv_spilled)[week]],
            "battery_net": [round(float(x), 3) for x in (fs["discharge"] - fs["charge"])[week]],
            "genset": [round(float(x), 3) for x in fs["genset"][week]],
            **(
                {"biomass": [round(float(x), 3) for x in fs["biomass"][week]]}
                if "biomass" in fs and bio
                else {}
            ),
            "soc": [round(float(x), 3) for x in fs["soc"][week]],
            **(
                {
                    "wind_used": [
                        round(float(x), 3) for x in (fs["wind"] - fs["wind_curtailed"])[week]
                    ]
                }
                if "wind_curtailed" in fs
                else {}
            ),
        }
        dem = float(fs["demand"].sum())
        result.service_continuity = service_continuity(
            fs["demand"], fs["unserved"], period=f"final year {years[-1]} (8,760 hours)"
        )
        uns = float(fs["unserved"].sum())
        gen = float(fs["genset"].sum())
        dis = float(fs["discharge"].sum())
        # block 6's rule for the running hours, which the generator's life rests on
        running = round(running_hours(fs["genset"], final["genset_kw"]))
        cap_share = float(inp.block6["max_unserved_share"])
        if "additions" in raw.get("final_cap", {}):  # only where the plant went past five
            result.parameters[UNTIL_MET] = params_in[UNTIL_MET].as_value()
        result.final_year = {
            **({"cap_held": dict(raw["final_cap"])} if "final_cap" in raw else {}),
            "year": years[-1],
            "demand_kwh": round(dem, 1),
            "served_kwh": round(dem - uns, 1),
            "unserved_kwh": round(uns, 1),
            "unserved_share": round(uns / dem, 5) if dem > 0 else None,
            "unserved_cap": cap_share,
            "within_cap": bool(dem <= 0 or uns / dem <= cap_share + 1e-6),
            "pv_kwh": round(float(fs["pv"].sum()), 1),
            "curtailed_kwh": round(float(fs["curtailed"].sum()), 1),
            **(
                {
                    "wind_kwh": round(float(fs["wind"].sum()), 1),
                    "pv_curtailed_kwh": round(float(fs["pv_curtailed"].sum()), 1),
                    "wind_curtailed_kwh": round(float(fs["wind_curtailed"].sum()), 1),
                }
                if "wind_curtailed" in fs
                else {"pv_curtailed_kwh": round(float(fs["pv_curtailed"].sum()), 1)}
                if "pv_curtailed" in fs
                else {}
            ),
            "genset_kwh": round(gen, 1),
            **(
                {"biomass_kwh": round(float(fs["biomass"].sum()), 1)}
                if "biomass" in fs and bio
                else {}
            ),
            **(
                {
                    "hydro_kwh": round(float(fs["hydro"].sum()), 1),
                    "hydro_used_kwh": round(float(fs["hydro_used"].sum()), 1),
                    "hydro_spilled_kwh": round(float(fs["hydro_spilled"].sum()), 1),
                }
                if "hydro_used" in fs
                else {}
            ),
            "fuel_l": round(gen * 1000.0 * l_per_wh, 1),
            "battery_discharge_kwh": round(dis, 1),
            "check": "the final year's 8,760 hours with the expansion's sizes fixed"
            if check is not None
            else "the final year of the full solve",
        }
        soc = fs["soc"]
        cycles_year = dis / cap if cap > 1e-6 else 0.0
        result.battery = {
            "capacity_kwh": cap,
            "soc_min_share": round(float(soc.min()) / cap, 4) if cap > 1e-6 else None,
            "soc_mean_share": round(float(soc.mean()) / cap, 4) if cap > 1e-6 else None,
            "throughput_kwh_final_year": round(dis + float(fs["charge"].sum()), 1),
            # the hours that charge and discharge at once (none at the optimum: see the
            # MILP's note), counted rather than assumed
            "hours_charging_and_discharging": int(
                np.sum((fs["discharge"] > 1e-3) & (fs["charge"] > 1e-3))
            ),
            "equivalent_cycles_final_year": round(cycles_year, 1),
            "cycle_life": used["battery_cycles"],
            "implied_life_years": round(float(used["battery_cycles"]) / cycles_year, 2)
            if cycles_year > 0
            else None,
            "wear_usd_per_kwh_cycled": used["battery_wear_usd_per_kwh_cycled"],
            "wear_npc_usd": round(float(main["battery_wear"]), 2),
            "degradation": "MicroGridsPy 2.1 prices the cycling at a replacement cost on "
            "every kWh charged and discharged, the battery's price over twice its cycle life, "
            "when it sizes and dispatches; no capacity fade. The re-cost replaces the battery "
            "at its calendar or cycle life, whichever first, as block 6 does",
        }
        partial: dict[str, Any]
        if "genset_partial" in fy["series"]:
            part = np.asarray(fy["series"]["genset_partial"][-1], dtype=np.float64) / 1000.0
            unit_kw = float(pl["params"]["Generator_Nominal_Capacity_milp"][1]) / 1000.0
            loading = part[part > 1e-9] / max(unit_kw, 1e-9)
            partial = {
                "status": "computed",
                "unit_kw": unit_kw,
                "hours_part_load": int((part > 1e-9).sum()),
                "mean_part_load_share": round(float(loading.mean()), 4) if loading.size else None,
                "min_output_share": float(pl["params"]["Generator_Min_output"][1]),
            }
        else:
            partial = {
                "status": "not computed",
                "reason": "the LP formulation has no part-load curve: the named sensitivity "
                "mgpy.milp (MicroGridsPy's MILP with unit commitment) computes it",
            }
        result.generator = {
            "capacity_kw": final["genset_kw"],
            "running_hours_final_year": running,
            "energy_kwh_final_year": round(gen, 1),
            "fuel_l_final_year": round(gen * 1000.0 * l_per_wh, 1),
            "loading_share": round(gen / (running * final["genset_kw"]), 4)
            if running and final["genset_kw"] > 0
            else None,
            "efficiency": used["genset_efficiency"],
            "partial_load": partial,
        }
        cycles_a_year, running_a_year = cycles_year, float(running)
    else:
        # no final year on its hours (not a payload `payload` builds): the expansion's last
        cap = final["battery_kwh"]
        last = yearly[-1]
        cycles_a_year = float(last["battery_discharge_kwh"]) / cap if cap > 1e-6 else 0.0
        gen_last = np.asarray(s["genset"][-1], dtype=np.float64) / 1000.0
        running_a_year = running_hours(gen_last, final["genset_kw"]) * scale
    inverter = _inverter_rating(
        raw, s, years, check, final["battery_kwh"], float(inp.block6["battery_c_rate"])
    )
    credit = step_credit(inp)
    if floor_held(inp):
        inverter = hold_inverter(
            inverter,
            inp.power_floor_by_year,
            rows,
            float(inp.block6["battery_c_rate"]),
            credit,
        )
    result.costed = costed(
        inp,
        main,
        pl["params"],
        used,
        inverter,
        cycles_a_year,
        running_a_year,
        served_pv,
    )
    result.power_floor = floor_check(
        inp.power_floor_by_year,
        rows,
        float(result.costed["battery_inverter"]["kw"]),
        float(inp.block6["battery_c_rate"]),
        bool(inp.block6.get("power_floor", False)),
        imposed=floor_held(inp),
        credit=credit,
    )
    result.agreement = agreement(
        inp.preview,
        {
            "npc_usd": float(result.costed["npc_usd"]),
            "pv_kwp": final["pv_kwp"],
            "battery_kwh": final["battery_kwh"],
            "genset_kw": final["genset_kw"],
            **({"wind_kw": final["wind_kw"]} if has_wind else {}),
            **{f"{name}_kw": final[f"{name}_kw"] for _, _, name in bio},
        },
    )
    if has_wind and inp.wind is not None:
        result.wind = wind_allowance(
            inp, float(final["wind_kw"]), rate, len(years), float(result.costed["npc_usd"])
        )
    elif inp.wind_dropped is not None:
        result.wind = wind_dropped_record(inp.wind_dropped)
    if bio:
        each = (check or main).get("biomass_series") or {}
        result.biomass = biomass_readback(
            inp, final, {g: each.get(g) for g, _, _ in bio}, used, check is not None
        )
    if inp.hydro is not None:
        result.hydro = hydro_readback(inp.hydro, result.final_year)
    if "genset_units" in raw:
        result.generator["units"] = raw["genset_units"]
    if ageing.enabled(inp.asset_ageing):
        result.parameters.update(ageing.parameters(inp.asset_ageing))
        result.battery["asset_ageing"] = main["asset_ageing"]
        result.battery["degradation"] = ageing.line(inp.asset_ageing)
    return result, files


# the firm power a step may fall short of the floor by and still meet it, kW: the
# inverter-charger's rating is known to 1% (RATING_PRECISION_SHARE) and the sizes to the
# solver's tolerance, so a hundredth of a kW is within what is known
FLOOR_CHECK_TOLERANCE_KW = 0.01


def _floor_needs(
    floors: Mapping[int, float], steps: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], list[int], float]]:
    """Each expansion step with the years of `floors` it covers and their largest floor."""
    out = []
    for st in steps:
        lo, hi = st.get("from_year"), st.get("to_year")
        years = [y for y in sorted(floors) if lo is not None and hi is not None and lo <= y <= hi]
        if years:
            out.append((st, years, max(float(floors[y]) for y in years)))
    return out


def floor_credit(inp: MgpyInputs) -> dict[int, tuple[str, float]]:
    """Each biomass genset type's power floor credit cap, kW, by its MicroGridsPy generator type
    with its step rows' size key: what its fuel's year keeps up over block 6's
    conditional-availability hours (`biomass_supply.firm_kw_max`, none on the seasonal residue
    limit). Empty with block 6's `biomass_floor_credit` off, the default, or where no fuel gives a
    credit."""
    if not inp.block6.get("biomass_floor_credit", False):
        return {}
    out: dict[int, tuple[str, float]] = {}
    for g, fuel in biomass_types(inp):
        cap = bs.firm_kw_max(fuel, inp.block6)
        if cap > 0:
            out[g] = (f"{bs.TECH[fuel.pool]['series']}_kw", float(cap))
    return out


def step_credit(inp: MgpyInputs) -> StepCredit | None:
    """The biomass gensets' credit as `hold_inverter` and `floor_check` read it off each
    expansion step's sizes; None where none is given (`floor_credit`)."""
    caps = floor_credit(inp)
    if not caps:
        return None
    return StepCredit(
        caps_kw=dict(caps.values()),
        availability=float(inp.block6["biomass_availability"]),
    )


@dataclass(frozen=True)
class StepCredit:
    """Block 6's biomass floor credit on MicroGridsPy's step sizes: each genset's available
    nameplate, its kW times the availability, at most its fuel's cap, one genset a fuel pool as
    block 6's `pool_credit` reads one generator."""

    caps_kw: Mapping[str, float]
    availability: float

    def kw(self, st: Mapping[str, Any]) -> float:
        return sum(
            min(self.availability * max(float(st.get(key) or 0.0), 0.0), cap)
            for key, cap in self.caps_kw.items()
        )


def hold_inverter(
    inverter: Mapping[str, Any],
    floors: Mapping[int, float] | None,
    steps: list[dict[str, Any]],
    c_rate: float,
    credit: StepCredit | None = None,
) -> dict[str, Any]:
    """The inverter-charger held at the power floor when a scheme is held, as block 6's LP holds it:
    its rating at least each step's largest floor less the step's diesel generator, at most the
    C-rate on the step's battery, which the solve sized to carry it (`_hydro_floor`). The dispatch's
    rating (`inverter_check`) stands when it is already higher. The final year's figures stay those
    of the dispatch capped at the dispatch's rating: a larger rating only lifts that cap."""
    out = dict(inverter)
    dispatch = float(inverter.get("rating_kw") or 0.0)
    need = 0.0
    for st, _, floor in _floor_needs(floors or {}, steps):
        room = float(c_rate) * float(st["battery_kwh"])
        firm = float(st["genset_kw"]) + (credit.kw(st) if credit is not None else 0.0)
        need = max(need, min(max(floor - firm, 0.0), room))
    held = need > dispatch
    out["rating_kw"] = max(dispatch, need)
    out["floor_hold"] = {
        "held": held,
        "dispatch_rating_kw": round(dispatch, 4),
        "floor_less_generator_kw": round(need, 4),
        "rule": "with a scheme held and block 6's power floor on, the inverter-charger is "
        "rated at least each expansion step's largest floor less its diesel generator, at "
        "most the C-rate on its battery, as block 6's sizing holds it; the scheme counts for "
        "none of the floor",
        **(
            {
                "biomass_credit": "less the biomass gensets' credit, each its available "
                "nameplate at most what its fuel's year keeps up, as block 6 counts it with "
                "biomass_floor_credit on"
            }
            if credit is not None
            else {}
        ),
    }
    return out


def floor_check(
    floors: Mapping[int, float] | None,
    steps: list[dict[str, Any]],
    rating_kw: float,
    c_rate: float,
    switch: bool,
    imposed: bool = False,
    credit: StepCredit | None = None,
) -> dict[str, Any]:
    """MicroGridsPy's sizing against block 6's power floor: each expansion step's firm power, the
    inverter-charger (its rating, at most the C-rate on the step's battery) and the generator, with
    block 6's `biomass_floor_credit` on the biomass gensets' credit as block 6 counts it, against
    the largest floor of the years the step covers. MicroGridsPy 2.1 has no inverter-charger
    variable to carry the floor, so it is checked, not imposed, unless a scheme is held (`imposed`:
    the solve carries it, `_hydro_floor`, and the rating holds it, `hold_inverter`): pass when every
    step meets its floor, fail with the largest shortfall otherwise."""
    if not floors:
        return {
            "status": "not checked",
            "switch": bool(switch),
            "imposed": False,
            "note": "no power floor handed in",
        }
    rows: list[dict[str, Any]] = []
    for st, years, need in _floor_needs(floors, steps):
        lo, hi = st.get("from_year"), st.get("to_year")
        inverter = min(float(rating_kw), float(c_rate) * float(st["battery_kwh"]))
        bio_kw = credit.kw(st) if credit is not None else 0.0
        firm = inverter + float(st["genset_kw"]) + bio_kw
        short = max(need - firm, 0.0)
        rows.append(
            {
                "step": st["step"],
                "from_year": lo,
                "to_year": hi,
                "floor_kw": round(need, 3),
                "floor_year": max(years, key=lambda y: float(floors[y])),
                "battery_inverter_kw": round(inverter, 3),
                "genset_kw": round(float(st["genset_kw"]), 3),
                **({"biomass_credit_kw": round(bio_kw, 3)} if credit is not None else {}),
                "firm_kw": round(firm, 3),
                "shortfall_kw": round(short, 3),
                "meets": short <= FLOOR_CHECK_TOLERANCE_KW,
            }
        )
    worst = max(rows, key=lambda r: (r["shortfall_kw"], -int(r["step"]))) if rows else None
    ok = all(r["meets"] for r in rows)
    return {
        "status": "pass" if ok else "fail",
        "switch": bool(switch),
        "imposed": bool(imposed),
        "shortfall_kw": 0.0 if worst is None or ok else worst["shortfall_kw"],
        "worst_step": None if worst is None or ok else worst["step"],
        "steps": rows,
        "note": (
            "imposed with the held scheme: the solve holds each step's battery power at its "
            "C-rate and the diesel generator at least at the largest floor of its years, and "
            "the inverter-charger is rated at least the floor less the generator, as block "
            "6's sizing holds them; the scheme counts for none of it"
            if imposed
            else "checked, not imposed: MicroGridsPy 2.1 prices no battery power and its "
            "inverter-charger is rated from its dispatch after the solve, so each step's "
            "inverter-charger and generator are set against the largest floor of its years"
        ),
    }


def not_run(inp_site: str, why: str, tariff: Mapping[str, Any] | None = None) -> MgpyResult:
    """The step's output when MicroGridsPy has nothing to size (the loop is infeasible)."""
    return MgpyResult(
        code_version="mgpy/18",
        site_id=inp_site,
        status="not_run",
        message=why,
        tariff=dict(tariff or {}),
    )


def npc_without_lost_load(r: MgpyResult) -> float | None:
    """MicroGridsPy's objective less its lost-load cost: its own accounting of the
    system's cost (the re-cost, `costed`, is block 6's)."""
    if r.npc_usd is None or r.npc_usd.value is None:
        return None
    lost = r.npc_parts.get("lost_load")
    lost_usd = float(lost.value or 0.0) if lost is not None else 0.0
    return float(r.npc_usd.value) - lost_usd


def energy_flows(fy: Mapping[str, Any], loss_kwh: float) -> dict[str, dict[str, Any]]:
    """The final year's flows as block 6 reports its design year's, which the report's energy
    balance draws: the PV the sun gives, what of it serves and what spills, the battery's discharge,
    the generator's energy and the network's losses. Without them a document on MicroGridsPy drew
    its balance as the unserved energy alone."""
    pv = float(fy.get("pv_kwh") or 0.0)
    spilled = float(fy.get("curtailed_kwh") or 0.0)
    wind = "wind_kwh" in fy
    if "pv_curtailed_kwh" in fy:
        # PV's share of the spill, split with wind and hydro hour by hour
        spilled = float(fy.get("pv_curtailed_kwh") or 0.0)
    flows = {
        "pv_available": (pv, "the final year"),
        "pv_used": (pv - spilled, "the final year: the PV less what spills"),
        "pv_curtailed": (spilled, "the final year"),
        "battery_discharge": (float(fy.get("battery_discharge_kwh") or 0.0), "the final year"),
        "genset": (float(fy.get("genset_kwh") or 0.0), "the final year"),
        "network_losses": (loss_kwh, "the final year, block 7's lines and transformers"),
    }
    if "biomass_kwh" in fy:
        flows["biomass"] = (float(fy.get("biomass_kwh") or 0.0), "the final year")
    if wind:
        w_all = float(fy.get("wind_kwh") or 0.0)
        w_spill = float(fy.get("wind_curtailed_kwh") or 0.0)
        flows.update(
            {
                "wind_available": (w_all, "the final year"),
                "wind_used": (w_all - w_spill, "the final year: the wind less what spills"),
                "wind_curtailed": (w_spill, "the final year, its share of the spill"),
            }
        )
    if "hydro_kwh" in fy:
        flows.update(
            {
                "hydro_available": (float(fy.get("hydro_kwh") or 0.0), "the final year"),
                "hydro_used": (
                    float(fy.get("hydro_used_kwh") or 0.0),
                    "the final year: the scheme's output less its share of the spill, what "
                    "charges the battery included",
                ),
                "hydro_spilled": (
                    float(fy.get("hydro_spilled_kwh") or 0.0),
                    "the final year, its share of the spill",
                ),
            }
        )
    return {k: _v(x, "kWh/year", note, 6).model_dump(mode="json") for k, (x, note) in flows.items()}


def steps_bought(r: MgpyResult, inp: MgpyInputs) -> dict[str, Any]:
    """Each expansion step's share of the last one's PV and battery, by the year it is bought (0 for
    the first step), with `mgpy.steps_when_built` on; the inverter-charger whole in year 0, as
    `costed` buys it."""
    if not resolve(PARAMS, inp.assumptions, "mgpy")["steps_when_built"].value:
        return {}
    start = min(inp.load_by_year)
    out: dict[str, dict[str, float]] = {}
    for size, key in (("pv_kwp", "pv_kwp"), ("battery_kwh_usable", "battery_kwh")):
        last = float(r.sizes_by_step[-1][key])
        shares: dict[str, float] = {}
        before = 0.0
        for row in r.sizes_by_step:
            now = max(float(row[key]), before)
            if row["from_year"] is not None and now - before > 1e-9 and last > 1e-9:
                shares[str(int(row["from_year"]) - start)] = round((now - before) / last, 9)
            before = now
        out[size] = shares or {"0": 1.0}
    out["pv_inverter_kw"] = dict(out["pv_kwp"])
    out["battery_inverter_kw"] = {"0": 1.0}
    return {
        "applied": True,
        "by_year": out,
        "note": "MicroGridsPy's PV and battery, each expansion step's part bought in its year",
    }


def as_block6(
    r: MgpyResult,
    inp: MgpyInputs,
    *,
    design_year: int | None = None,
    network_losses: Mapping[str, Any] | None = None,
    wind_record: Mapping[str, Any] | None = None,
    hydro_record: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """MicroGridsPy's sizing in block 6's output shape: the fields block 8 prices and block 9 and
    the affordability loop read.

    With wind: `wind_record`, block 6's own wind record of the run (its default and optimistic
    cases), stays under `wind` as block 6 writes it, so the Supply page reads the same shape once
    MicroGridsPy's re-cost is swapped in; MicroGridsPy's fractional-mix diagnostic goes beside it
    under `wind_mgpy`. Block 8 prices MicroGridsPy's continuous kW, the result; the rounded
    procurement allowance is never in the sizes.

    Block 8 installs the supply in year 0 and replaces it by its life, as it costs the
    preview's: here MicroGridsPy's sizes of the last expansion step, its fuel year by year,
    and its final year's running hours, cycles and unserved energy. The NPC, its lines, the
    lives and the inverter-charger are the re-cost's (`costed`), block 6's accounting on
    MicroGridsPy's sizing, which stages the additions at their years; block 8's lifetime
    cost does not."""

    def v(x: float, unit: str | None, note: str | None = None, digits: int = 6) -> dict[str, Any]:
        return _v(x, unit, note, digits).model_dump(mode="json")

    p6 = inp.block6
    by_step = steps_bought(r, inp)
    pv = float(r.sizes["pv_kwp"].value or 0.0)
    bat = float(r.sizes["battery_kwh_usable"].value or 0.0)
    gen = float(r.sizes["genset_kw"].value or 0.0)
    brown = inp.config.configuration == "brownfield" and inp.config.existing_genset_kw > 0
    kept = min(float(inp.config.existing_genset_kw), gen) if brown else 0.0
    fy = r.final_year
    demand = float(fy.get("demand_kwh") or 0.0)
    served = float(fy.get("served_kwh") or 0.0)
    genset_kwh = float(fy.get("genset_kwh") or 0.0)
    cc = r.costed
    lives = cc["lives"]
    losses = dict(network_losses or {})
    loss_share = (
        losses.get("share", {}).get("value") if isinstance(losses.get("share"), dict) else None
    )
    # the final year's meters, safety margin and losses, as block 6 reports its design year's
    last = max(inp.load_by_year) if inp.load_by_year else None
    meters_kwh = float(np.sum(inp.load_by_year[last])) if last is not None else 0.0
    margin = margin_share(inp.safety_margin)
    # each year's litres on the reduced year, scaled by the final year's check
    ratio = fuel_check_ratio(r)
    scale_l = 1.0 if ratio is None else ratio
    loss_series = (inp.losses_by_year or {}).get(last) if last is not None else None
    loss_hourly = (
        np.asarray(loss_series, dtype=np.float64)
        if loss_series is not None and len(loss_series) >= 8760
        else None
    )
    loss_kwh = float(loss_hourly.sum()) if loss_hourly is not None else 0.0
    months = r.monthly_energy_kwh
    # Whether MicroGridsPy carried wind as a source on this run
    carried = bool(r.wind) and bool(r.wind.get("carried", True))
    mix: dict[str, list[float]] = {}
    if len(months) == 12:
        mix = {
            "load": [round(float(m.get("demand_kwh") or 0.0), 2) for m in months],
            "pv_used": [round(float(m.get("pv_used_kwh") or 0.0), 2) for m in months],
            "battery_discharge": [round(float(m.get("discharge_kwh") or 0.0), 2) for m in months],
            "genset": [round(float(m.get("genset_kwh") or 0.0), 2) for m in months],
            "unserved": [round(float(m.get("unserved_kwh") or 0.0), 2) for m in months],
        }
        if carried:
            mix["wind_used"] = [round(float(m.get("wind_used_kwh") or 0.0), 2) for m in months]
        if r.biomass:
            mix["biomass"] = [round(float(m.get("biomass_kwh") or 0.0), 2) for m in months]
        if loss_hourly is not None:
            mix["network_losses"] = [round(float(x.sum()), 2) for x in _months(loss_hourly)]
    week = dict(r.first_week)
    if week and loss_hourly is not None:
        week["network_losses"] = [round(float(x), 3) for x in loss_hourly[:168]]
    npc = {
        k: v(float(x), "USD", "block 6's accounting on MicroGridsPy's sizing", 2)
        for k, x in cc["parts"].items()
        if k not in ("total", "lost_load_penalty")
    }
    return {
        "site_id": r.site_id,
        "status": "computed",
        "engine": r.engine,
        "configuration": inp.config.configuration,
        "design_year": min(ageing.DESIGN_YEAR, max(inp.load_by_year))
        if ageing.enabled(inp.asset_ageing) and ageing.design_basis(inp.asset_ageing) == "year_20"
        else design_year,
        "resolution": r.resolution,
        "service_continuity": r.service_continuity.model_dump(mode="json"),
        "discount_rate": r.discount_rate.model_dump(mode="json") if r.discount_rate else None,
        "sizes": {
            "pv_kwp": v(pv, "kWp", "MicroGridsPy's last expansion step"),
            "pv_inverter_kw": v(pv / float(p6["pv_dc_ac_ratio"]), "kW", "at the DC/AC ratio"),
            "battery_kwh_usable": v(bat, "kWh", "MicroGridsPy's last expansion step"),
            "battery_inverter_kw": v(
                float(cc["battery_inverter"]["kw"]),
                "kW",
                "MicroGridsPy's largest discharge, checked on its final year capped at it",
            ),
            "genset_kw": v(gen, "kW", "MicroGridsPy's last expansion step"),
            "genset_new_kw": v(max(gen - kept, 0.0), "kW"),
            "genset_existing_kept_kw": v(kept, "kW"),
            **{
                bs.TECH[g["pool"]]["size"]: v(
                    float(g["kw"]), "kW", "MicroGridsPy's last expansion step"
                )
                for g in (r.biomass or {}).get("gensets", [])
            },
            # Wind as block 8 prices it, MicroGridsPy's continuous kW of the fractional mix: never
            # the allowance
            **(
                {
                    "wind_kw": v(
                        float(r.wind["mgpy_kw"]),
                        "kW",
                        "MicroGridsPy's last expansion step: the fractional mix's continuous "
                        "kW, the result costed; its rounded procurement allowance is shown "
                        "beside it, never counted",
                    )
                }
                if carried
                else {}
            ),
            **(
                {
                    "hydro_kw": v(
                        float(inp.hydro.rating_kw),
                        "kW",
                        "the hydro scheme block 6's run holds, at its rating at every step",
                    )
                }
                if inp.hydro is not None
                else {}
            ),
        },
        # Block 6's wind O&M share and life, which block 8 reads
        **(
            {
                "unit_costs": {
                    "wind_om_share": v(float(inp.wind.om_share), "share of installed capex a year"),
                    "wind_life_years": v(float(inp.wind.life_years), "years"),
                }
            }
            if carried and inp.wind is not None
            else {}
        ),
        # The joint search's machines at their installed class price
        **(
            {
                "unit_costs": {
                    "wind_om_share": v(float(inp.wind.om_share), "share of installed capex a year"),
                    "wind_life_years": v(float(inp.wind.life_years), "years"),
                    "wind_usd_kw": v(float(inp.wind.usd_kw), "USD/kW"),
                    "wind_price_installed": {"value": inp.wind.price_installed},
                }
            }
            if carried and inp.wind is not None and inp.wind_record is not None
            else {}
        ),
        # block 6's wind record as block 6 wrote it, and MicroGridsPy's beside it
        **({"wind": dict(wind_record)} if wind_record else {}),
        **({"wind_mgpy": dict(r.wind)} if r.wind else {}),
        **(
            {"hydro": dict(hydro_record if hydro_record is not None else inp.hydro.record)}
            if inp.hydro is not None
            else {}
        ),
        # What each expansion step buys, in its year
        **({"second_step": by_step} if by_step else {}),
        **({"biomass": biomass_record_mgpy(r, inp)} if r.biomass else {}),
        "shares": {
            "unserved": v(float(fy.get("unserved_share") or 0.0), "share", "the final year"),
            "renewable": v(1.0 - genset_kwh / served if served > 0 else 0.0, "share"),
            "diesel": v(genset_kwh / served if served > 0 else 0.0, "share"),
            "network_losses": v(float(loss_share or 0.0), "share"),
        },
        "energy_kwh": {
            "load": v(demand, "kWh/year", "the final year"),
            "load_at_meters": v(meters_kwh, "kWh/year", "the final year"),
            "safety_margin": v(
                meters_kwh * margin,
                "kWh/year",
                f"the final year: block 3's safety margin, {margin:.0%} of the load at the meters"
                if inp.safety_margin is not None
                else MARGIN_OFF,
            ),
            "served": v(served, "kWh/year", "the final year"),
            "unserved": v(float(fy.get("unserved_kwh") or 0.0), "kWh/year", "the final year"),
            **energy_flows(fy, loss_kwh),
        },
        "fuel": {
            "litres_per_year": v(float(fy.get("fuel_l") or 0.0), "l/year", "the final year"),
            "diesel_usd_l": inp.diesel_usd_l.model_dump(mode="json"),
            "litres_by_year": {
                str(row["year"]): round(float(row["fuel_l"]) * scale_l, 1) for row in r.yearly
            },
            **(
                {"asset_ageing": r.battery["asset_ageing"]}
                if ageing.enabled(inp.asset_ageing)
                else {}
            ),
            "check_ratio": v(
                scale_l,
                "ratio",
                "each year's litres on the reduced year scaled by the final year's: its "
                "8,760 hours with the expansion's sizes fixed over its reduced year"
                if ratio is not None
                else "not scaled: no final year on its hours, or no fuel on its reduced year",
            ),
        },
        "battery": {
            "equivalent_full_cycles_per_year": v(
                float(lives["battery_cycles_a_year"]), "cycles/year", "the final year"
            ),
            "life_years_used": v(
                float(lives["battery_years"]), "years", "calendar or cycles, whichever first"
            ),
        },
        "genset": {
            "running_hours_per_year": v(
                float(lives["genset_running_hours_a_year"]), "h/year", "the final year", 0
            ),
            "life_years_used": v(float(lives["genset_years"]), "years"),
        },
        "npc": {
            **npc,
            "total": v(float(cc["npc_usd"]), "USD", "less the lost-load cost", 2),
            "lost_load_penalty": v(float(cc["parts"]["lost_load_penalty"]), "USD", None, 2),
        },
        "lcoe_usd_kwh": v(
            float(cc["lcoe_usd_kwh"] or 0.0),
            "USD/kWh",
            "the NPC over the energy served, discounted year by year",
        ),
        "network_losses": {
            **losses,
            "annual_kwh": v(loss_kwh, "kWh/year", "the final year, block 7's losses"),
        },
        "monthly_mix_kwh": mix,
        "first_week": week,
        # its sizing against block 6's power floor, checked, not imposed
        "power_floor_check": dict(r.power_floor),
        # the fuel burnt over the project, and its CO2, on the same scaled litres
        "emissions": {
            k: e.model_copy(
                update={"value": round(float(e.value or 0.0) * scale_l, EMISSION_DIGITS.get(k, 4))}
            ).model_dump(mode="json")
            for k, e in r.emissions.items()
        },
        "parameters": {
            **{
                k: v.model_dump(mode="json") for k, v in ageing.parameters(inp.asset_ageing).items()
            },
            "battery_chemistry": Value(
                value=str(p6["battery_chemistry"]), tag=Tag.DEFAULT
            ).model_dump(mode="json"),
            **(
                {
                    k: v(float(p6[k]), None)
                    for k in (
                        "gasifier_genset_usd_kw",
                        "gasifier_om_share",
                        "gasifier_life_years",
                        "biogas_plant_usd_kw",
                        "biogas_om_share",
                        "biogas_life_years",
                    )
                }
                if r.biomass
                else {}
            ),
            **(
                {"safety_margin": inp.safety_margin.model_dump(mode="json")}
                if inp.safety_margin is not None
                else {}
            ),
        },
        "notes": [
            *([ageing.line(inp.asset_ageing)] if ageing.enabled(inp.asset_ageing) else []),
            "MicroGridsPy's sizing in block 6's shape: block 8 buys each expansion step's PV "
            "and battery in its year, the generators and the inverter-charger in year 0, and "
            "replaces them by their life; the NPC is costed as block 6 costs the preview's"
            if by_step
            else "MicroGridsPy's sizing in block 6's shape: block 8 installs its last expansion "
            "step's sizes in year 0 and replaces them by their life, as it costs the "
            "preview's; the NPC stages the additions at their years, costed as block 6 "
            "costs the preview's",
            f"MicroGridsPy's own objective, its wear model and salvage, counts USD "
            f"{float(cc['objective_npc_usd']):,.0f} without the lost load",
        ],
    }


def biomass_record_mgpy(r: MgpyResult, inp: MgpyInputs) -> dict[str, Any]:
    """MicroGridsPy's biomass gensets in block 6's record shape, so blocks 8 and 9 and the
    Supply page read them as they read the preview's: each genset's kW and fuel, and the fuel
    on the two procurement cases, the run's case named."""
    rb = r.biomass
    committed = inp.block6.get("biomass_procurement") == "committed"
    gensets = [dict(g) for g in rb.get("gensets", [])]
    consumed = sum(float(g.get("consumed_usd_year", 0.0)) for g in gensets)
    whole = sum(float(g.get("committed_usd_year", 0.0)) for g in gensets)
    # the consumed fuel year by year, by block 6's rule: MicroGridsPy's burn is its final year's, so
    # each year is that burn scaled by the year's load over the final year's, each genset at most
    # its whole year
    years = sorted(inp.load_by_year)
    loads = {y: float(np.asarray(inp.load_by_year[y], dtype=np.float64).sum()) for y in years}
    final = loads[years[-1]] if years else 0.0
    ratio = {y: loads[y] / max(final, 1e-9) for y in years}
    return {
        "mgpy": "MicroGridsPy sized these gensets, each on its fuel's year a year",
        "gensets": gensets,
        "kw": round(sum(float(g.get("kw", 0.0)) for g in gensets), 3),
        "procurement": {
            "case": "committed" if committed else "consumed",
            "consumed_usd_year": round(consumed, 2),
            "committed_usd_year": round(whole, 2),
            **(
                {
                    "consumed_usd_by_year": consumed_by_year({"gensets": gensets}, ratio),
                    "by_year_basis": MGPY_FUEL_BY_YEAR_BASIS,
                }
                if years
                else {}
            ),
        },
    }


MGPY_FUEL_BY_YEAR_BASIS = (
    "MicroGridsPy's final year's consumed fuel scaled by each year's load over the final "
    "year's, as block 6 scales its design year's and the diesel's litres are scaled, each "
    "genset at most its whole year of collectable fuel"
)


def run_mgpy(inp: MgpyInputs, solver: Any = None) -> tuple[MgpyResult, dict[str, bytes]]:
    """MicroGridsPy on the run's inputs: the payload, the solve (in this process, or by `solver`,
    a remote or a local worker), the typed result. With no load in any year there
    is nothing to size: no solve, and the answer block 6's preview gives, "no load to serve"."""
    loads = [float(np.asarray(v, dtype=np.float64).sum()) for v in inp.load_by_year.values()]
    if not loads or max(loads) <= 0:
        return not_run(inp.site_id, "no load to serve", inp.tariff), {}
    pl, params_in, used, notes = payload(inp)
    t0 = time.perf_counter()
    try:
        raw = solver(pl) if solver is not None else solve_payload(pl)
    except Exception as exc:
        return (
            MgpyResult(
                site_id=inp.site_id,
                status="failed",
                code_version=_printed_version(inp),
                message=f"MicroGridsPy could not solve: {type(exc).__name__}: {exc}"[:1000],
                tariff=dict(inp.tariff),
                notes=notes,
                parameters=shown(params_in),
            ),
            {},
        )
    result, files = build_result(inp, raw, pl, params_in, used, notes)
    result.solve["timings_s"]["wall_s"] = round(time.perf_counter() - t0, 3)
    return result, files
