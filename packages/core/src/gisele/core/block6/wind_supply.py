"""Wind in block 6: what block 5's wind reading hands the supply, the D parameters the sizing reads,
and the optimistic case's tie line.

- **Two cases, never substituted.** The default case puts the turbines on the power-house
  plot and drives the run's sizing, blocks 8 and 9, the headline and the default columns. The
  optimistic case puts them on the windiest atlas cell within reach, with the tie line that
  joins them to the plot, in a ledger of its own, labelled so wherever it shows.
- **One kW column per turbine class that passes the entry rule there,** each with its own
  hub's hourly output per kW: a fractional-class screen (continuous kW). The run then holds
  one class at whole machines (`supply`).
- **No firm credit.** Wind never counts toward the power floor.
- **The tie line is a fixed cost, so the optimistic case compares two complete branches:** no wind,
  and wind on the windiest cell with its tie line, each at its whole net present cost. A wind size
  of zero buys no tie line. Adding the tie after sizing would be post-costing, never a joint
  optimum.
- **The tie line's length is the straight-line distance,** an approximation (D) and not a routed
  design. Up to `wind_tie_lv_max_m` it is an LV aerial line, beyond it an MV line with a transformer
  at each end (a D cost screen, not a voltage-drop or protection check).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.block6 import tie as tl
from gisele.core.block7.pricing import cost_of, pole_unit, transformer_cost
from gisele.core.params import Param, param

PLACEHOLDER = "a placeholder (D) until it is validated"
PRICE_BASIS = (
    "the main D case: PNNL's small and distributed wind costs (September 2017, Table ES.1, "
    "p. iii), "
    "four installed components (turbine and tower, foundation, erection, and local electrical "
    "and control work) at BLS CPI-U 2016 to 2025; freight, access, remote ties and project "
    "adders are excluded and priced apart. A D screening transfer until comparable African "
    "evidence, so block 6 adds its soft costs without the installation share"
)
PRICE_SOURCES = (
    "https://www.pnnl.gov/main/publications/external/technical_reports/PNNL-26900.pdf",
    "https://www.bls.gov/regions/mid-atlantic/data/ConsumerPriceIndexAnnualandSemiAnnual_Table.htm",
)

WIND_PARAMS: dict[str, Param] = {
    "wind_om_share": param(
        0.02,
        "share of installed capex a year",
        f"wind O&M, a share of the turbine package's installed capex (its hardware with its "
        f"installation labour) a year, in blocks 6 and 8 alike: {PLACEHOLDER}; the "
        "catalogue's wind_small row has no O&M row of its own, and no new technology's "
        "O&M is fitted to the AMDA calibration",
    ),
    "wind_life_years": param(
        20.0,
        "years",
        f"the turbine package's life: {PLACEHOLDER}; the catalogue has no life row for it",
    ),
    "wind_max_kw": param(
        100.0,
        "kW",
        f"the most wind one placement takes, all classes together: {PLACEHOLDER}; the "
        "small-wind range is 5 to 100 kW. A screening cap, not a site survey",
    ),
    "wind_tie_lv_max_m": param(
        1000.0,
        "m",
        f"the optimistic case's tie line is LV up to this length and MV with a transformer at "
        f"each end beyond it: {PLACEHOLDER}; a cost screen, not a "
        "physical limit",
    ),
    "wind_tie_lv_row": param(
        "lv_abc_4x95",
        None,
        f"the LV tie line's catalogue row, the largest aerial bundled cable: {PLACEHOLDER}",
    ),
    "wind_tie_mv_row": param(
        "minigrid_mv_line_11kv",
        None,
        f"the MV tie line's catalogue row, the mini-grid 11 kV line: {PLACEHOLDER}",
    ),
    "wind_tie_pole_m": param(
        40.0,
        "m",
        f"one LV pole with its hardware every this many metres of the LV tie line: {PLACEHOLDER}",
    ),
    "wind_tie_power_factor": param(
        0.9,
        None,
        f"the end transformers rated at the placement's cap over this power factor: {PLACEHOLDER}",
    ),
    "wind_price_small_usd_kw": param(
        11704.97,
        "USD2025 a kW, installed",
        f"a residential machine through `wind_price_small_max_kw` rated, the 5 and 20 kW "
        f"classes: {PRICE_BASIS}",
        sources=PRICE_SOURCES,
    ),
    "wind_price_large_usd_kw": param(
        8001.39,
        "USD2025 a kW, installed",
        f"an individual commercial machine above `wind_price_small_max_kw` through 100 kW "
        f"rated, the 50 kW class: {PRICE_BASIS}",
        sources=PRICE_SOURCES,
    ),
    "wind_price_small_max_kw": param(
        20.0,
        "kW",
        "the largest rating priced as a residential machine; a larger class takes the "
        "commercial price: the price band follows the machine class",
    ),
    "wind_tie_loading": param(
        0.80,
        None,
        f"each MV end's transformer at most this share of its rating, block 7's loading "
        f"allowance: {PLACEHOLDER}",
    ),
    "wind_tie_lv_v": param(400.0, "V", f"the LV tie's three-phase line voltage: {PLACEHOLDER}"),
    "wind_tie_mv_kv": param(
        11.0, "kV", f"the MV tie's line voltage, the mini-grid 11 kV line's: {PLACEHOLDER}"
    ),
    "wind_search_every_count": param(
        False,
        None,
        "off, the default: the pages' search ranks the machine "
        "counts on the LP's own objective, the generator continuous, so a bound or convexity "
        "skips counts and a search takes about a second; the every-count search on the "
        "replayed cost with whole generator units runs after the pages, as block 6's "
        "background check, and the page says "
        "when it chose other machines. On, the pages run the every-count search themselves: "
        "minutes at a large site",
    ),
    "wind_tie_drop_max": param(
        0.05,
        "share of the line voltage",
        f"the tie's voltage-drop margin, line only, until the route's own headroom is known "
        f"{PLACEHOLDER}",
    ),
}
PARAM_KEYS = frozenset(WIND_PARAMS)

SCREEN = (
    "whole machines of one class at a time, each class at its own price: mixed classes "
    "wait, and the classes' kW is never continuous"
)
FIRM = "wind counts for none of the power floor"
# what the optimistic case's tie line leaves out: the line is costed, never its losses
TIE_SCOPE = (
    "the tie line is loss-free here: its losses are not priced and the power it delivers is "
    "not reduced, so the optimistic case can understate what the windiest cell costs"
)
MGPY = (
    "MicroGridsPy re-costs the default case's machines beside the preview: the class and count "
    "the candidate search chose, held at that kW at every step and priced at the class's price, "
    "so both engines size the same choice; the optimistic case and the "
    "low-price sensitivity are the preview's alone, and a run on the MicroGridsPy engine with "
    "wind on is sized by the preview, with no MicroGridsPy step"
)
CURTAILMENT = (
    "the hour's surplus is split between PV and wind in proportion to each one's output that "
    "hour (a D rule: the LP dumps surplus through one inequality, so it does not say which "
    "source spilled)"
)
OPTIMISTIC = "optimistic case"
TIE_BASIS = (
    "straight-line distance from the plot to the windiest cell, a D approximate case and not a "
    "routed design"
)


@dataclass(frozen=True)
class WindClass:
    """One turbine class at one placement, as block 5 read it: its hub, the mean there, the
    generic curve's capacity factor and its net output per kW each hour (8,760, the solar
    typical year's clock)."""

    name: str
    rated_kw: float
    hub_m: float
    hub_mean_ms: float
    capacity_factor: float
    profile: np.ndarray


@dataclass(frozen=True)
class WindCase:
    """One placement's classes that pass the entry rule there."""

    placement: str  # "plot" or "windiest"
    label: str
    distance_m: float
    classes: tuple[WindClass, ...]


@dataclass(frozen=True)
class WindInputs:
    """What block 5's reading hands block 6 with `block5.wind_option` on. `default` is None
    where no class passes at the plot (no default wind); `optimistic` is None where there
    is no windiest cell apart from the plot's, or no class passes there."""

    default: WindCase | None
    optimistic: WindCase | None
    atlas: str = ""
    note: str = ""
    # placement -> why it was not evaluated (no reading, no hub mean, no hours): missing weather is
    # never calm weather, so these read null, not 0 kW
    missing: tuple[tuple[str, str], ...] = ()

    def why_missing(self, placement: str) -> str | None:
        """Why a placement was not evaluated, or None where it was."""
        return dict(self.missing).get(placement)


def tie_line(
    distance_m: float, cap_kw: float, cat: Mapping[str, Any], p: Mapping[str, Any]
) -> dict[str, Any]:
    """Not called by a run, whose tie is `tie.rated_tie`.

    The optimistic case's tie line, capex at the catalogue's central costs (USD), with
    the rows it reads: LV aerial cable and poles up to `wind_tie_lv_max_m`, else the MV line
    row per km and a transformer at each end rated at the cap."""
    costs = {k: float(v.value("central")) for k, v in cat.items() if hasattr(v, "value")}
    length = max(float(distance_m), 0.0)
    if length <= float(p["wind_tie_lv_max_m"]):
        row = str(p["wind_tie_lv_row"])
        if row not in costs:
            raise KeyError(f"the tie line's row {row} is not in the cost catalogue")
        poles = math.ceil(length / max(float(p["wind_tie_pole_m"]), 1e-9))
        capex = length * cost_of(costs, row) + poles * pole_unit(costs)
        return {
            "kind": "LV",
            "length_m": round(length, 1),
            "basis": TIE_BASIS,
            "rows": [row, "pole_wood_9m", "pole_hardware"],
            "poles": poles,
            "transformers": 0,
            "capex_usd": round(capex, 2),
            "hardware_usd": round(capex, 2),
            "installed_total_usd": 0.0,
            "installed_total_rows": [],
        }
    row = str(p["wind_tie_mv_row"])
    if row not in costs:
        raise KeyError(f"the tie line's row {row} is not in the cost catalogue")
    kva = math.ceil(float(cap_kw) / max(float(p["wind_tie_power_factor"]), 1e-9))
    each = transformer_cost(kva, costs)
    line = length / 1000.0 * cost_of(costs, row)
    capex = line + 2 * each
    # block 8's rule for the same row: a sourced line row is an installed fixed-price total
    total = getattr(cat.get(row), "status", None) == "sourced"
    return {
        "kind": "MV",
        "length_m": round(length, 1),
        "basis": TIE_BASIS,
        "rows": [row, "transformer", "transformer_fixed"],
        "poles": 0,
        "transformers": 2,
        "transformer_kva": kva,
        "capex_usd": round(capex, 2),
        "hardware_usd": round(capex - line if total else capex, 2),
        "installed_total_usd": round(line, 2) if total else 0.0,
        "installed_total_rows": [row] if total else [],
    }


# ------------------------------------------------------------- step 3 (whole machines)

SEARCH = (
    "whole machines, one class at a time at its own price: "
    "zero, shared by every class, and each count the cap admits held at that count; the "
    "lowest complete cost wins, a tie going to fewer kW. A count is skipped only on a bound or "
    "on convexity. Every candidate is solved on the representative days at the "
    "zero case's lifetimes, so each is the same LP with the wind held; the full year then "
    "sizes the rest of the plant around the machines chosen"
)
RANK_LP = (
    "the LP's own objective (the system and the lost-load valuation, the fuel at the flat "
    "rate) plus the tie at the windiest cell: both grounds hold"
)
RANK_REPLAY = (
    "the replayed cost, with whole generators on: neither ground holds, so every count is solved"
)
CHOSEN_BASIS = (
    "the case's machines are the candidate search's choice, ranked as its record says; each "
    "branch's NPC is its own run on the full year, the fuel recounted on the affine curve"
)
LOW_PRICE = "low-price sensitivity"
LOW_PRICE_BASIS = (
    "every class at the catalogue's wind_small central, the legacy USD 3,500 a kW equipment "
    "centre with block 6's whole soft-cost markup, on the plot's case only and by the same "
    "whole-machine rule"
)
NONE_BUILT = "none built"
NONE_BUILT_PLOT = "No wind was built in this case."


def none_built_text(one_machine_tie_usd: float) -> str:
    """The sentence for an optimistic case that builds no wind: the tie's cost depends on the wind
    built, so it is said for one machine."""
    return (
        "No wind was built in this case, so it buys no tie line. One machine of the smallest "
        f"passing class would need a tie line costing USD {one_machine_tie_usd:,.0f}."
    )


def class_price_usd_kw(rated_kw: float, p: Mapping[str, Any]) -> float:
    """The price for a machine of this rating: residential through
    `wind_price_small_max_kw`, commercial above (the band follows the class)."""
    small = float(rated_kw) <= float(p["wind_price_small_max_kw"]) + 1e-9
    return float(p["wind_price_small_usd_kw"] if small else p["wind_price_large_usd_kw"])


def tie_rules(p: Mapping[str, Any]) -> tl.TieRules:
    """The rated tie's D rules from wind's settings."""
    return tl.TieRules(
        power_factor=float(p["wind_tie_power_factor"]),
        loading=float(p["wind_tie_loading"]),
        lv_max_m=float(p["wind_tie_lv_max_m"]),
        lv_v=float(p["wind_tie_lv_v"]),
        mv_kv=float(p["wind_tie_mv_kv"]),
        drop_max=float(p["wind_tie_drop_max"]),
        pole_m=float(p["wind_tie_pole_m"]),
        mv_row=str(p["wind_tie_mv_row"]),
    )


# -------------------------------------------------- E2: the pages' search and its check

FULL_YEAR_BASIS = (
    "the days' choice and its runner-up, each sized on the full year holding its machines with "
    "the generator in whole units, the cheaper on the full year's replayed cost kept, ties to "
    "fewer kW, as whole generators are checked"
)
CHECK_NOT_NEEDED_OFF = (
    "no full check is needed: whole generator units are off, so the page's search already "
    "ranks every machine count as the full check would"
)
CHECK_NOT_NEEDED_EVERY = "no full check is needed: this run searched every machine count itself"
CHECK_NOT_NEEDED_NONE = "no full check is needed: this run searched no wind machines"
# block6/32: the two side cases beside the run, sized by the background check after the pages; block
# 6's record says so until the check reports
AFTER_PAGES = "after_pages"
OPTIMISTIC_AFTER_PAGES = (
    "not evaluated yet. Wind on the windiest cell nearby, with its tie line, is sized after "
    "these pages, beside the run and never its sizing"
)
LOW_PRICE_AFTER_PAGES = (
    "not evaluated yet. Every class at the legacy equipment price is sized after these pages, "
    "beside the run and never its sizing"
)


def left_to_check(case: Any) -> bool:
    """Whether a side case's record in block 6 says the check sizes it (block6/32)."""
    return isinstance(case, Mapping) and case.get("status") == AFTER_PAGES


def sides_after_pages(rec: Mapping[str, Any] | None) -> bool:
    """Whether block 6's wind record left a side case to the check (block6/32)."""
    if not isinstance(rec, Mapping):
        return False
    return any(left_to_check(rec.get(k)) for k in ("optimistic", "low_price"))


def check_record(
    pages: Mapping[str, Any], check: Mapping[str, Any], seconds: float
) -> dict[str, Any]:
    """The machines the pages' search chose (ranked on the LP's own objective, the generator
    continuous) beside those the every-count search chose after the pages (the replayed cost with
    whole generator units, every count solved), its days choice and runner-up then compared on the
    full year with the cheaper kept, and what the pages' machines cost above the check's, in USD
    over the project: on the full year where the pages' machines are one of the two it solved there,
    else on the check's days ranking."""

    def key(c: Mapping[str, Any]) -> tuple[str | None, int]:
        units = int(c.get("units") or 0)
        return (c.get("turbine_class") if units else None, units)

    rated = {
        str(c["turbine_class"]): float(c.get("rated_kw") or 0.0) for c in check.get("classes") or []
    }
    p_chosen = pages.get("chosen") or {}
    c_chosen = check.get("chosen") or {}
    year = check.get("full_year") or {}
    on_year = year.get("status") == "computed"
    final = key(year["kept"]) if on_year else key(c_chosen)
    agrees = key(p_chosen) == final
    cls, units = key(p_chosen)
    pages_cost: float | None
    best: float | None
    basis = "representative days"
    pair = {key(year[s]): year[s] for s in ("days_choice", "runner_up")} if on_year else {}

    def days_cost(k: tuple[str | None, int]) -> float | None:
        """A choice's cost on the check's days ranking: zero's, or its solved candidate's."""
        c, n = k
        if n == 0:
            v = check.get("zero_usd")
            return None if v is None else float(v)
        row = next((r for r in check.get("classes") or [] if r["turbine_class"] == c), None)
        cand = next(
            (x for x in (row or {}).get("candidates") or [] if int(x.get("units") or 0) == n),
            None,
        )
        v = None if cand is None else cand.get("cost_usd")
        return None if v is None else float(v)

    if on_year and (cls, units) in pair:
        basis = "full year"
        pages_cost = pair[(cls, units)].get("replayed_npc_usd")
        best = pair[final].get("replayed_npc_usd")
    else:
        # both on the days ranking, against the machines the sentence names (credited to the full
        # year's)
        pages_cost = days_cost((cls, units))
        best = days_cost(final)
    gap = None if pages_cost is None or best is None else round(float(pages_cost) - float(best), 2)

    def say(k: tuple[str | None, int]) -> str:
        c, n = k
        if n == 0 or c is None:
            return "no wind machine"
        return f"{n} machine{'s' if n != 1 else ''} of {rated.get(c, 0.0):g} kW"

    what = (
        "A full check of every machine count, its two best then compared over a full year, run "
        "after these pages,"
        if on_year
        else "A full check of every machine count, run after these pages,"
    )
    if agrees:
        note = f"{what} chose the same machines: {say(final)}."
        if on_year:
            other = (
                key(year["runner_up"])
                if final == key(year["days_choice"])
                else key(year["days_choice"])
            )
            note += (
                f" Over the full year they cost USD {float(year['margin_usd']):,.0f} less than "
                f"the next best, {say(other)}."
            )
    else:
        tail = f", USD {gap:,.0f} cheaper over the project" if gap is not None and gap > 0 else ""
        note = (
            f"{what} chose {say(final)} where this page's quick search chose "
            f"{say((cls, units))}{tail}. Re-run with every machine count searched to size the "
            "system on them."
        )
    return {
        "status": "computed",
        "agrees": agrees,
        "pages": {
            "turbine_class": cls,
            "units": units,
            "ranking": pages.get("ranking"),
            "solves": pages.get("solves"),
        },
        "check": {
            "turbine_class": final[0],
            "units": final[1],
            "days_choice": {"turbine_class": key(c_chosen)[0], "units": key(c_chosen)[1]},
            "ranking": check.get("ranking"),
            "solves": check.get("solves"),
            "cost_usd": best,
        },
        "full_year": dict(year) if year else {"status": "not_evaluated"},
        "gap_basis": basis,
        "pages_cost_on_check_usd": pages_cost,
        "gap_usd": gap,
        "seconds": round(float(seconds), 3),
        "note": note,
    }
