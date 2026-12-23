"""Biomass in block 6: what block 5's biomass reading hands the supply, the D parameters the sizing
reads, and the generators it sizes.

- **Two fuels, two generators, two pools.** Crop residues feed a gasifier genset, cattle dung
  a biogas genset. Each pool's weighted year of output is at most its budget, the net
  electricity block 5's reading gives it; neither pool relaxes the other, and nothing spends
  one pool twice.
- **One conversion route, block 5's.** The budget is block 5's fuel times its conversion
  (`gasifier_kg_per_kwh`, `biogas_kwh_per_m3`), declared net of the plant's own use, so no
  auxiliary load is added and nothing is converted twice. Changing the conversion moves the
  budget, never a second factor on top.
- **An annual fuel budget, not a season,** unless the seasonal limit is on (block 5's
  `residue_seasonal`), when the full year reads the residue's stock. Dung never
  appears as gas in any chosen hour.
- **The plant is a per-kW package screen:** no reactor, gas cleaning, digester throughput or
  retention is modelled.
- **Firm credit only as a labelled conditional-availability case**: a generator counts for the power
  floor up to the constant power its year's fuel can keep up over `biomass_firm_hours`, and never
  above its available nameplate. Zero fuel gives zero credit whatever the nameplate. It is never
  shown as firm service. With the seasonal residue limit the gasifier earns none, since its cohorts
  leave days with no fuel and no dated floor case is checked.
- **The fuel is bought as it burns** (consumed-only). Committed procurement, the whole year's
  collection bought whether it burns or not, is a named D case reported beside the sizing, not sized
  again.
- The rows are not in the cost catalogue yet, so they are block 6 parameters here (D) and move no
  run key while the switch is off.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from gisele.core.params import Param, param

PLACEHOLDER = "a placeholder (D) until it is validated"

BIOMASS_PARAMS: dict[str, Param] = {
    "gasifier_genset_usd_kw": param(
        3000.0,
        "USD/kW",
        f"the gasifier genset package: the gasifier, its gas cleaning and cooling, the "
        f"engine-generator and its controls, per kW of nameplate: {PLACEHOLDER}; not in the "
        "cost catalogue yet, and no source read",
    ),
    "biogas_plant_usd_kw": param(
        4000.0,
        "USD/kW",
        f"the biogas plant package: the digester, its gas handling, the genset and its "
        f"controls, per kW of nameplate: {PLACEHOLDER}. A per-kW digester proxy is "
        "provisional, since a digester scales with its throughput and retention too",
    ),
    "biomass_collection_residue_usd_t": param(
        40.0,
        "USD/t dry",
        f"crop residue collection: collecting, loading and "
        f"delivering a dry tonne to the plant gate: {PLACEHOLDER}",
    ),
    "biomass_collection_dung_usd_t": param(
        5.0,
        "USD/t fresh",
        f"cattle dung collection: collecting and delivering a "
        f"fresh tonne to the plant gate: {PLACEHOLDER}",
    ),
    "gasifier_om_share": param(
        0.05,
        "share of installed capex a year",
        f"the gasifier genset's O&M, a share of its package's installed capex (its hardware "
        f"with its installation labour) a year, in blocks 6 and 8 alike: {PLACEHOLDER}; not "
        "fitted to the AMDA calibration, and the fuel's collection is apart from it",
    ),
    "biogas_om_share": param(
        0.03,
        "share of installed capex a year",
        f"the biogas plant's O&M, a share of its package's installed capex (its hardware "
        f"with its installation labour) a year, in blocks 6 and 8 alike: {PLACEHOLDER}; not "
        "fitted to the AMDA calibration, and the dung's collection is apart from it",
    ),
    "gasifier_life_years": param(
        10.0,
        "years",
        f"the gasifier genset package's life, bought again at its end: {PLACEHOLDER}",
    ),
    "biogas_life_years": param(
        15.0,
        "years",
        f"the biogas plant package's life, bought again at its end: {PLACEHOLDER}",
    ),
    "biomass_availability": param(
        1.0,
        "share",
        f"the share of each hour a biomass genset can run at its nameplate: {PLACEHOLDER}; 1, "
        "no planned or forced outage is modelled",
    ),
    "biomass_max_kw": param(
        100.0,
        "kW",
        f"the most nameplate each biomass genset takes: {PLACEHOLDER}; a screening cap, not a "
        "plant design",
    ),
    "biomass_firm_hours": param(
        8760.0,
        "h/year",
        f"the power floor's conditional-availability case: a "
        f"biomass genset counts for at most the constant power its year's fuel can keep up over "
        f"this many hours, every hour of the year, and never above its available nameplate: "
        f"{PLACEHOLDER}",
    ),
    "biomass_units": param(
        True,
        None,
        "on: the gasifier and the biogas plant are each bought as none or one whole unit from a "
        "table of commercial unit sizes, each kept at its size and ranked on its full cost, the "
        "gasifier's fuel store included; off, each is sized as a continuous number of kW",
    ),
    "biomass_search_whole_units": param(
        False,
        None,
        "off: the pages choose the biomass unit sizes quickly on representative days, with the "
        "diesel generator's size treated as continuous and no fuel store, and the full "
        "comparison, on the full year with the diesel generator in whole units and each "
        "gasifier's fuel store, runs after the pages and says whether it agrees; on, the pages "
        "run that comparison themselves, which can take many minutes at a large site",
    ),
    "biomass_floor_credit": param(
        False,
        None,
        "on: a biomass genset counts toward the firm power floor for as much constant power as "
        "its year of fuel can keep up; off, the default in both sizing engines, it counts for "
        "none, so the floor alone never brings a biomass plant in",
    ),
    "biomass_procurement": param(
        "consumed",
        None,
        "how the fuel is bought: consumed, the fuel the dispatch burns (the default); "
        "committed, the whole year's collection bought whether it "
        "burns or not, a named D case reported beside the sizing and not sized again",
        choices=(
            ("consumed", "the fuel the dispatch burns is bought"),
            ("committed", "the year's whole collection is reported beside it"),
        ),
    ),
}
PARAM_KEYS = frozenset(BIOMASS_PARAMS)

# Whole units, kWe, one complete package per positive choice, D: the gasifier's built anchors are 20
# kWe at Kibindu and 32 kWe at Tamkuha and Tiribogo, with 10 kWe screening steps at the round sizes;
# biogas on a 10 kWe planning grid, Msoga's 16 kVA as scale context only
UNITS_KWE: dict[str, tuple[float, ...]] = {
    "residues": (20.0, 30.0, 32.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0),
    "dung": (10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0),
}
UNITS_BASIS = (
    "D: a table of commercial unit sizes; the gasifier's anchors 20 "
    "kWe (Kibindu) and 32 kWe (Tamkuha, Tiribogo) with 10 kWe screening steps; biogas on a 10 kWe "
    "planning grid, no qualifying built nameplate; at most block6.biomass_max_kw"
)

SCREEN = (
    "annual fuel-budget scenario, seasonal availability not modelled: each fuel's year of net "
    "electricity bounds its genset's year, not its hours (the seasonal residue limit is a "
    "separate option)"
)
FIRM = (
    "a biomass genset counts for the power floor only as a conditional-availability case "
    "(D): at most the constant power its year's fuel can keep up, "
    "never above its available nameplate, and never firm service"
)
MGPY = (
    "MicroGridsPy sizes each genset beside the preview as a generator of its own, at most its "
    "fuel's year of net electricity every year (the yearly fuel constraint); a run "
    "on the MicroGridsPy engine with the biomass reading on is sized by the preview"
)
CONVERSION = (
    "one conversion route, block 5's, declared net of the plant's own use: no auxiliary load is "
    "added and no fuel is converted twice"
)
PACKAGE = (
    "a per-kW package screen (D), not an engineered plant: the gasifier's "
    "reactor and gas cleaning, a digester's throughput and retention, minimum load and starts "
    "are not modelled"
)
CONSUMED = "consumed-only: the fuel the dispatch burns is bought (the default)"
SEASONAL = (
    "the seasonal residue limit (D): the gasifier genset burns only "
    "residue that has arrived at its crop's GGCMI maturity day and not yet expired, each "
    "cohort apart, in the zero-loss scenario; a static, gap-filled calendar, not this year's "
    "observed harvest, and never firm"
)
SEASONAL_DAYS = (
    "not evaluated: the sizing ran on representative days, which hold no stock, "
    "so the gasifier was sized on its cohorts' annual total"
)
# what the record's screen says with the seasonal residue limit on, in place of the screen's
# "seasonal availability not modelled"
SCREEN_SEASONAL = (
    "the seasonal residue limit: on the full year the gasifier genset "
    "burns each residue cohort only between its release at its crop's GGCMI maturity day and "
    "its expiry, each cohort at most its own net electricity; the biogas genset keeps its "
    "fuel's year of net electricity as its annual budget"
)
# the results the representative days give, which hold no stock, so the gasifier carries its
# cohorts' annual total there: labelled, not changed
SEASONAL_REPRESENTATIVE = (
    "on representative days, which hold no stock: the gasifier genset on its cohorts' annual "
    "total (the annual fuel-budget scenario), not the seasonal residue limit"
)
SEASONAL_REPRESENTATIVE_RESULTS = (
    "the lifetime fixed point (the battery and generator lives the costs use)",
    "the one-at-a-time sensitivities",
    "the renewable share frontier",
)
SEASONAL_NONE = (
    "not evaluated: no residue cohort has a checked GGCMI date at this site, so no residue is "
    "in the gasifier's seasonal fuel and no gasifier genset is sized (never a zero budget)"
)
SEASONAL_NONE_GENSET = (
    "the seasonal residue limit found no residue cohort with a checked GGCMI date at this "
    "site, so there is no seasonal fuel and no genset, never one on a zero budget"
)
SEASONAL_FAILED = "failed: the chronological replay of the residue cohorts"
DUNG_ANNUAL = (
    "the biogas genset keeps its annual fuel budget: fresh dung is not stored for months, and "
    "a gas holder, which a seasonal biogas case needs, is not modelled"
)
MGPY_SEASONAL = (
    "MicroGridsPy sizes the gasifier on its cohorts' annual total: its representative days "
    "hold no stock, so the seasonal residue limit is the preview's alone"
)
COMMITTED = (
    "committed: the year's whole collection bought whether it burns or not, a named D case "
    "beside the sizing, not sized again"
)

# each pool's genset and the block 6 parameters that price it
TECH: dict[str, dict[str, str]] = {
    "residues": {
        "genset": "gasifier genset",
        "fuel": "crop residues",
        "capex": "gasifier_genset_usd_kw",
        "om": "gasifier_om_share",
        "life": "gasifier_life_years",
        "collection": "biomass_collection_residue_usd_t",
        "row": "gasifier_genset",
        "basis": "dry",
        "size": "gasifier_kw",
        "series": "gasifier",
    },
    "dung": {
        "genset": "biogas genset",
        "fuel": "cattle dung",
        "capex": "biogas_plant_usd_kw",
        "om": "biogas_om_share",
        "life": "biogas_life_years",
        "collection": "biomass_collection_dung_usd_t",
        "row": "biogas_plant",
        "basis": "fresh",
        "size": "biogas_kw",
        "series": "biogas",
    },
}
POOLS = tuple(TECH)


@dataclass(frozen=True)
class FuelCohort:
    """One cohort of a fuel: its crop, its release and expiry dates (MM-DD), its net electricity and
    the design year's day it arrives and the days it can be burnt."""

    crop: str
    released: str
    expires: str
    kwh: float
    release: int
    usable: int


@dataclass(frozen=True)
class LeftOut:
    """A crop's residue the seasonal residue limit did not evaluate: its mass, its net electricity
    and why, as block 5's reading gives them."""

    crop: str
    residue_t: float
    kwh: float
    reason: str


@dataclass(frozen=True)
class BiomassFuel:
    """One fuel as block 6 reads it from block 5's reading: its pool, its year of net
    electricity, the fuel the reading counts, and the fuel's mass at the plant gate a net kWh
    on its own basis (dry residue, fresh dung), the one conversion route."""

    pool: str
    budget_kwh: float
    fuel_amount: float
    fuel_unit: str
    kg_per_kwh: float
    source: str = ""
    # the residues as cohorts, with the seasonal residue limit on, and whether the year opens with
    # the cohorts carried across 1 January ("steady") or none
    cohorts: tuple[FuelCohort, ...] = ()
    opening: str = "steady"
    # whether the seasonal residue limit is on for this fuel (block5.residue_seasonal), even
    # with no cohort dated, and block 5's residue it left out with each reason
    seasonal: bool = False
    left_out: tuple[LeftOut, ...] = ()
    season_reason: str = ""

    @property
    def tonnes_a_year(self) -> float:
        """The fuel the whole budget burns, tonnes a year on its own basis."""
        return self.budget_kwh * self.kg_per_kwh / 1000.0


@dataclass(frozen=True)
class BiomassInputs:
    """Block 5's biomass reading as block 6 sizes it: the fuels the reading found (a fuel
    without its dataset is absent, never a zero budget), its attributions and its note."""

    fuels: tuple[BiomassFuel, ...]
    attributions: tuple[Mapping[str, str], ...] = ()
    note: str = ""
    # a fuel the reading found but cannot hand on, by pool, with why: its conversion is not a usable
    # positive number, or the record is not on block 5's feedstock contract: not evaluated, never a
    # zero coefficient
    missing: tuple[tuple[str, str], ...] = ()

    def why_missing(self, pool: str) -> str | None:
        return next((why for p, why in self.missing if p == pool), None)


def fuel_usd_kwh(fuel: BiomassFuel, p: Mapping[str, Any]) -> float:
    """The fuel's collection cost a net kWh: its plant-gate price a tonne times the tonnes a
    kWh, once (no diesel litres, no second gas charge)."""
    return float(p[TECH[fuel.pool]["collection"]]) * fuel.kg_per_kwh / 1000.0


# the seasonal residue limit's gasifier and the power floor: its cohorts leave days with no usable
# residue, so a constant credit of the year's budget over the floor hours would count fuel the stock
# does not hold that day
SEASONAL_NO_CREDIT = (
    "no power floor credit with the seasonal residue limit: the cohorts leave days with no "
    "usable residue, and no dated, fuel-feasible floor case is checked, so the gasifier "
    "counts for none of the floor"
)


def firm_kw_max(fuel: BiomassFuel, p: Mapping[str, Any]) -> float:
    """The most power floor credit the fuel's year can keep up: its budget over the hours of the
    conditional-availability case (zero fuel, zero credit). A fuel on the seasonal residue limit
    earns none (`SEASONAL_NO_CREDIT`): only a dated, fuel-feasible floor case could give it any, and
    none is checked. With `biomass_floor_credit` off, the default, no biomass genset counts for the
    floor."""
    if not p.get("biomass_floor_credit", False):
        return 0.0
    if fuel.cohorts or fuel.seasonal:
        return 0.0
    hours = float(p["biomass_firm_hours"])
    return max(fuel.budget_kwh, 0.0) / hours if hours > 0 else 0.0


CHECK_NOT_NEEDED_NONE = (
    "not needed: the run searched no biomass units (the reading found no fuel, or the units "
    "are off)"
)
CHECK_NOT_NEEDED_WHOLE = "not needed: the pages searched with whole generator units themselves"


def _say_units(chosen: Mapping[str, float]) -> str:
    parts = []
    if float(chosen.get("residues", 0.0)) > 0:
        parts.append(f"a {float(chosen['residues']):g} kWe gasifier genset")
    if float(chosen.get("dung", 0.0)) > 0:
        parts.append(f"a {float(chosen['dung']):g} kWe biogas genset")
    return " and ".join(parts) if parts else "no biomass unit"


LIMITED_SEARCH = (
    "It is a limited search: with the diesel generator's units chosen again for each "
    "combination, the two rules it skips sizes on (a cost bound and convexity) are not proved, "
    "so a size it skipped could cost less."
)


def check_record(
    pages: Mapping[str, Any], check: Mapping[str, Any], seconds: float
) -> dict[str, Any]:
    """The units the pages' search chose (ranked with the generator continuous) beside those the
    same search chose after the pages with whole generator units (the replayed cost, each full-year
    candidate with its loose store), and what the pages' units cost above the check's, in USD over
    the project: on the full year where the check priced the pages' units there, else on the check's
    days ranking with no store."""

    def key(c: Mapping[str, Any]) -> tuple[tuple[str, float], ...]:
        return tuple(sorted((str(k), float(v)) for k, v in c.items() if float(v) > 0))

    p_chosen = dict(pages.get("chosen") or {})
    c_chosen = dict(check.get("chosen") or {})
    agrees = key(p_chosen) == key(c_chosen)

    def priced(rows: Any, field: str, units: Mapping[str, Any]) -> float | None:
        for r in rows or []:
            if key(r.get("kw") or {}) == key(units) and r.get(field) is not None:
                return float(r[field])
        return None

    def in_full(units: Mapping[str, Any]) -> float | None:
        # the full year's cost of these units priced in full: with a gasifier, its loose store
        # priced and complete, never its no-store cost in place of a missing store; with none, the
        # store is nothing
        for r in check.get("full_year") or []:
            if key(r.get("kw") or {}) != key(units):
                continue
            if float(units.get("residues", 0.0)) > 0:
                ok = r.get("loose_usd") is not None and bool((r.get("loose") or {}).get("complete"))
                return float(r["loose_usd"]) if ok else None
            v = r.get("loose_usd") if r.get("loose_usd") is not None else r.get("no_store_usd")
            return None if v is None else float(v)
        return None

    basis = "full year"
    pages_cost = in_full(p_chosen)
    best = in_full(c_chosen)
    if pages_cost is None or best is None:
        basis = "representative days"
        pages_cost = priced(check.get("days"), "no_store_usd", p_chosen)
        best = priced(check.get("days"), "no_store_usd", c_chosen)
    gap = None if pages_cost is None or best is None else round(pages_cost - best, 2)
    what = (
        "A check of the biomass units on the full year, with the diesel generator in whole "
        "units and each gasifier's fuel store, run after these pages,"
    )
    if agrees:
        note = f"{what} chose the same units: {_say_units(c_chosen)}."
    else:
        tail = f", USD {gap:,.0f} cheaper over the project" if gap is not None and gap > 0 else ""
        note = (
            f"{what} chose {_say_units(c_chosen)} where this page's quick search chose "
            f"{_say_units(p_chosen)}{tail}. Re-run with the whole-unit search on these pages "
            "to size the system on them."
        )
    # E3's clock: the pages leave the gasifier's store comparison to this check, so where they
    # built one on the days' ranking, the check says what the full year with its store reads
    p_gas = (pages.get("labels") or {}).get("residues") or {}
    c_gas = (check.get("labels") or {}).get("residues") or {}
    if p_gas.get("reason") == "after_pages" and c_gas.get("text"):
        note += f" On the full year with its fuel store, the gasifier genset {c_gas['text']}."
    if check.get("search") == "limited":
        note += f" {LIMITED_SEARCH}"
    return {
        "status": "computed",
        "agrees": agrees,
        "pages": {
            "chosen": p_chosen,
            "ranking": pages.get("ranking"),
            "solves": pages.get("solves"),
        },
        "check": {
            "chosen": c_chosen,
            "ranking": check.get("ranking"),
            "search": check.get("search"),
            "solves": check.get("solves"),
            "cost_usd": best,
            "labels": {
                str(pool): v.get("label")
                for pool, v in (check.get("labels") or {}).items()
                if isinstance(v, dict)
            },
        },
        "gap_basis": basis,
        "pages_cost_on_check_usd": pages_cost,
        "gap_usd": gap,
        "seconds": round(float(seconds), 3),
        "note": note,
    }
