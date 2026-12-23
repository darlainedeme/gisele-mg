"""The affordability loop in the orchestrator. Cost-reflective mode, the default, iterates blocks 3
to 9 on the run's own design to the tariff at which price and uptake meet, or reports that they
never do; fixed-offer mode reports the run's gap at the offer and stops there.

The run's blocks 3 to 9 are the first pass, at the offer (the country's tariff unless the user sets
one), so every page fills as fast as it would without the loop. Each further pass runs in memory on
a copy of the run's state with only the tariff moved: block 3 decides again who connects (without
its curves, which do not move), block 4 its productive users, the connection cost cap applies again,
block 7's design is pruned to the new connected set (never re-routed, never re-sized), block 6 sizes
on its representative days with no sensitivities for the pass's load and the network's losses
(scaled to the run's peak), block 8 costs it and block 9 solves the tariff on it (its lite path: the
tariffs and the gap). At the fixed point block 6 sizes on the full year and blocks 8 and 9 cost it
again: those sizes, costs and tariff are the ones reported. Where the full year's need at the fixed
point lies outside the loop's tolerance of its tariff, one more pass is sized on the full year, the
detailed pass, and it becomes the point reported and the verdict's, with the search's point beside
it (`lp.detailed_tariff`). The affordable tariff (block 9's consumption rule; block 3's curve at
block 9's target share where it cannot be read) gets a pass of its own, whose gap is what it takes
to bring the tariff down to it, with the demand that tariff brings; it needs nothing from the loop,
so its full-year pass runs beside the loop's passes. When price and uptake never meet, the result
says so: the loop searches the whole range, from the lowest tariff it runs a pass at to its ceiling,
for the tariff that needs the smallest subsidy per connection, sizes it on the full year like a
fixed point, and reports that tariff, the subsidy and the gap per kWh there, the curve it read and
whether one tariff stands out.
"""

from __future__ import annotations

import io
import json
import os
import re
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from gisele.core import canonical
from gisele.core.block9 import loop as lp
from gisele.core.block9.model import affordable_words
from gisele.core.params import resolve, values
from gisele.core.types import Value

# the step's version history is beside it in gisele.core.block9.loop
CODE_VERSION = lp.AFFORDABILITY_VERSION
# what each fixed point is, where the detailed pass ran (affordability/22)
DETAILED_BASIS = "the detailed pass on the full year"
SEARCH_BASIS = "the search on representative days"
# the words each figure per connection is shown with: the grant is the headline; the tariff gap
# beside it is never called a grant, a subsidy or a funding need
GRANT_LABEL = "the grant per connection"
SHORTFALL_LABEL = "the present value of the tariff shortfall on billed sales"
LABELS = {
    "grant_per_connection_usd": GRANT_LABEL,
    "subsidy_pv_per_connection_usd": SHORTFALL_LABEL,
}
# what the grant, the shortfall and the tariff read where block 7 finds no design: never a figure
# that leaves the network out
NO_NETWORK = "not computed: no feasible network for this outline"
# a point stored before the grant headline (affordability/23) holds only the tariff shortfall:
# readers show it under its label, no grant figure, and this line
BEFORE_GRANT = (
    "This study was computed before the grant headline, so it shows only the present value "
    "of the tariff shortfall on billed sales. A new run gives the grant per connection."
)


def per_connection(point: Any) -> dict[str, Any]:
    """The figures per connection a reader shows at a stored point, the one helper every reader on
    the API side goes through: `grant`, the headline (None where not reachable), `shortfall`, the
    present value of the tariff shortfall on billed sales beside it, and `before_grant` for a point
    stored before affordability/23, which carries the shortfall alone: its readers show that under
    its label, no grant, and `BEFORE_GRANT`."""
    p = point if isinstance(point, dict) else {}

    def f(x: Any) -> float | None:
        return float(x) if isinstance(x, int | float) and not isinstance(x, bool) else None

    return {
        "grant": f(p.get("grant_per_connection_usd")),
        "shortfall": f(p.get("subsidy_pv_per_connection_usd")),
        "before_grant": bool(p) and "grant_per_connection_usd" not in p,
    }


class AffordabilityResult(BaseModel):
    site_id: str
    mode: str  # cost_reflective, fixed_offer
    # one of three outcomes in cost-reflective mode: fixed_point, never_meet (the reason: no_tariff,
    # households_priced_out, above_ceiling, below_floor, not_converged) or infeasible (the step that
    # could not compute and why); fixed_offer in fixed-offer mode
    status: str
    reason: str | None = None
    message: str | None = None
    # the infeasible outcome: the step that could not compute, its title and why
    infeasible: dict[str, Any] | None = None
    rule: str = ""
    at_offer: dict[str, Any] = Field(default_factory=dict)
    fixed_point: dict[str, Any] | None = None
    at_affordable: dict[str, Any] | None = None
    passes: list[dict[str, Any]] = Field(default_factory=list)
    bracket: list[float] | None = None
    ceiling_usd_kwh: float | None = None  # the highest tariff a pass is run at
    ceiling_basis: str | None = None
    # the result in a sentence, when price and uptake never meet: its words, with no cost figure;
    # `statement` names the sentence and the loop's facts it reads, and the pages and the report
    # take its cost figures from the verdict's point on the sizing they show, the preview's or
    # MicroGridsPy's
    verdict: str | None = None
    statement: dict[str, Any] | None = None
    least_gap: dict[str, Any] | None = None  # the least gap per kWh
    # where price and uptake never meet, the tariff that needs the smallest subsidy per connection,
    # the curve and whether one tariff stands out
    least_subsidy: dict[str, Any] | None = None
    # the tariff MicroGridsPy sizes the supply at and why: where price and uptake meet, the least
    # gap, or the offer; its load is supply_load.parquet
    verdict_supply: dict[str, Any] | None = None
    parameters: dict[str, Value] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    # what each figure per connection is: the grant, the headline, and the tariff shortfall beside
    # it, by their keys in the points and rows
    labels: dict[str, str] = Field(default_factory=lambda: dict(LABELS))
    # what a run prints: the step's version where its change reaches the run (a hydro
    # scheme block 6 sized), the version before it elsewhere, whose bytes it keeps (since
    # 23 every run's points move, so that is 23)
    code_version: str = lp.OUTPUT_VERSION


def _num(o: Any, *path: str) -> float | None:
    for k in path:
        o = o.get(k) if isinstance(o, dict) else None
    if isinstance(o, dict):
        o = o.get("value")
    return float(o) if isinstance(o, int | float) and not isinstance(o, bool) else None


def _r(x: float | None, digits: int = 4) -> float | None:
    return None if x is None else round(float(x), digits)


SUPPLY_LOAD = "supply_load.parquet"
# the design where price and uptake meet, as `financial_basis` stores the affordable one
# (affordability/27): the Bankability route's cost-covering column reads it
COST_COVERING_FILE = "cost_covering_finance.json"
# what the headline's search hands the whole range's step (`affordability_range`)
RANGE_SEARCH = "range_search.json"
OFFER_AGAIN = "the least-subsidy search: the offer again, on representative days"
# the least-subsidy search's grid runs this many passes at once (the run worker's CPUs)
GRID_WORKERS = max(1, min(4, os.cpu_count() or 1))


def supply_load(state: Any, reference_kw: float | None) -> bytes:
    """The load block 6 serves on `state`, each hour of each year: the meters' load after the cost
    cap and block 7's losses on top (MicroGridsPy sizes on it at the verdict's tariff).
    `reference_kw` is the peak the losses scale to, the run's in a pass, None on the run's own
    state, as block 6 had them."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from gisele.api.runner import network_losses, served_load

    years, total = served_load(state)
    losses, _ = network_losses(state, years, total, reference_kw)
    order = sorted({int(y) for y in years.tolist()})
    loss = (
        np.concatenate([np.asarray(losses[y], dtype=np.float64) for y in order])
        if losses
        else np.zeros(len(total))
    )
    hours = np.concatenate([np.arange(int((years == y).sum()), dtype=np.int16) for y in order])
    table = pa.table(
        {
            "year": pa.array(years.astype(np.int16)),
            "hour": pa.array(hours),
            "meters_kw": pa.array(np.asarray(total, dtype=np.float64)),
            "losses_kw": pa.array(loss),
        }
    )
    sink = io.BytesIO()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue()


def _supply(kind: str, tariff: float, rule: str, on: str = "pass") -> dict[str, Any]:
    """The tariff MicroGridsPy sizes at and why; `on` the state its load is: the run's
    own (at the offer) or a pass's."""
    return {"kind": kind, "tariff_usd_kwh": round(float(tariff), 5), "rule": rule, "on": on}


def supply_preview(state: Any) -> dict[str, Any]:
    """Block 6's full-year sizing on `state`, what MicroGridsPy is compared with at the same inputs:
    the sizes, the NPC without the lost-load penalty, the LCOE and the generator life the costs
    used, and block 6's power floor each year, which MicroGridsPy's sizing is checked against."""
    from gisele.api.runner import output_json

    b6 = output_json(state, "block6")
    sizes = b6.get("sizes") or {}
    floors = (b6.get("power_floor") or {}).get("by_year")
    unit_kw = _num(b6, "genset_units", "smallest_unit_kw") or 0.0
    return {
        **({"genset_unit_kw": unit_kw} if unit_kw > 0 else {}),
        "power_floor_by_year": floors if isinstance(floors, dict) and floors else None,
        "pv_kwp": _r(_num(sizes, "pv_kwp"), 3),
        "battery_kwh": _r(_num(sizes, "battery_kwh_usable"), 3),
        "genset_kw": _r(_num(sizes, "genset_kw"), 3),
        # The default case's wind, only with the wind switch on
        **({"wind_kw": _r(_num(sizes, "wind_kw"), 3)} if "wind_kw" in sizes else {}),
        # The biomass gensets, only with the biomass switch on
        **(
            {k: _r(_num(sizes, k), 3) for k in ("gasifier_kw", "biogas_kw")}
            if "gasifier_kw" in sizes
            else {}
        ),
        "npc_usd": _r(_num(b6, "npc", "total"), 2),
        "lost_load_penalty_usd": _r(_num(b6, "npc", "lost_load_penalty"), 2),
        "lcoe_usd_kwh": _r(_num(b6, "lcoe_usd_kwh"), 5),
        "genset_life_years": _r(_num(b6, "genset", "life_years_used"), 3),
        "battery_life_years": _r(_num(b6, "battery", "life_years_used"), 3),
        "resolution": b6.get("resolution"),
    }


VERDICT_MGPY = "verdict_mgpy.json"


def verdict_mgpy(state: Any) -> dict[str, bytes]:
    """On the MicroGridsPy engine the verdict's supply is MicroGridsPy's already: its
    result, kept beside the loop's output so MicroGridsPy's step reads it and solves
    nothing again. Nothing on block 6's LP."""
    from gisele.api.mgpy_run import RESULT_FILE

    files = getattr(state.results.get("block6"), "files", None) or {}
    data = files.get(RESULT_FILE)
    return {VERDICT_MGPY: data} if data else {}


def _json(model: BaseModel) -> dict[str, Any]:
    parsed: dict[str, Any] = json.loads(canonical.canonical_json(model))
    return parsed


# the monthly payment per connected household: the normative lines are the Off-Grid Solar Market
# Trends Report 2026's, p. 34 (ESMAP, GOGLA and Dalberg, October 2026, CC BY 3.0), a reference (tag
# R), never a gate
PAYMENT_LINES = (0.05, 0.10)
PAYMENT_LINES_LABEL = "normative thresholds, Off-Grid Solar Market Trends Report 2026, p.34"
PAYMENT_BASIS = (
    "each connected household's monthly kWh at the service level it buys, pooled over the "
    "draws, through the tariff's bill: the energy charge plus the fixed charge; before the "
    "year's growth; the connection fee, the wiring and their instalments on their own line, "
    "never in the monthly figure"
)
PAYMENT_PAIRING = (
    "not available: no household-level pairing of payment and consumption (PROTOCOL 1.12)"
)


def household_payment(
    bundle: dict[str, Any], b3: dict[str, Any], b9: dict[str, Any], tariff: float
) -> dict[str, Any] | None:
    """The monthly payment per connected household at `tariff`: the quantiles of the connected
    households' monthly kWh through the bill, the upfront payment beside it, and its share of the
    site's consumption at matched quantiles. None for a run whose block 3 kept no household kWh."""
    kwh = (bundle.get("household_kwh_month") or {}).get("quantiles")
    if not kwh:
        return None
    fixed = float((b9.get("offer") or {}).get("fixed_charge_usd_month") or 0.0)
    pay = {q: round(float(x) * float(tariff) + fixed, 4) for q, x in kwh.items()}
    offer = b3.get("offer") or {}
    cons = ((b3.get("wealth") or {}).get("consumption")) or {}
    usd = cons.get("household_month_usd") or []
    qs = [f"p{round(float(q) * 100)}" for q in cons.get("quantiles") or []]
    share = (
        {q: round(pay[q] / c, 5) for q, c in zip(qs, usd, strict=False) if q in pay and c}
        if usd
        else None
    )
    wealth = b3.get("wealth") or {}
    return {
        "usd_month": pay,
        "tariff_usd_kwh": round(float(tariff), 5),
        "fixed_charge_usd_month": fixed,
        "kwh_month": dict(kwh),
        "household_draws": (bundle.get("household_kwh_month") or {}).get("household_draws"),
        "basis": PAYMENT_BASIS,
        "tag": "default",
        "upfront": {
            "connection_fee_usd": _num(offer, "connection_fee_usd"),
            "wiring_household_usd": _num(offer, "wiring_household_usd"),
            "upfront_usd": _num(offer, "upfront_usd"),
            "instalment_usd_month": _num(offer, "monthly_payment_usd"),
            "instalment_months": _num(offer, "instalment_months"),
            "basis": "paid at connection, or in instalments over the months shown; on its "
            "own line, never spread into the monthly payment",
        },
        "share_of_consumption": {
            "available": share is not None,
            "shares": share,
            "consumption_usd_month": dict(zip(qs, usd, strict=False)) if usd else None,
            "rule": "the payment at a quantile over the site's household consumption at the "
            "same quantile (block 3's wealth mapping, consumption not income): matched "
            "quantiles, not the same household",
            "lines": list(PAYMENT_LINES),
            "lines_label": PAYMENT_LINES_LABEL,
            "lines_tag": "reference",
            "share_of_households_above": None,
            "share_of_households_above_note": PAYMENT_PAIRING,
            "coverage": {
                "buildings": wealth.get("buildings"),
                "fallback_buildings": wealth.get("fallback_buildings"),
            },
        }
        if share is not None
        else {
            "available": False,
            "note": "not available: the run holds no household consumption",
        },
    }


def with_grant(b9: dict[str, Any], grant: dict[str, Any] | None) -> dict[str, Any]:
    """Block 9's output with the grant per connection beside its gap, as a lite pass's carries it:
    the run's own stored block 9 output does not, so the loop gives it the grant at the offer
    (`offer_grant`). Unchanged where there is none."""
    if grant is None:
        return b9
    return {**b9, "gap": {**(b9.get("gap") or {}), "grant": grant}}


def point(state: Any, b9: dict[str, Any], tariff: float) -> dict[str, Any]:
    """What a pass found at its tariff: who connects (after the cap, as B1 reads it), the supply,
    the network, the costs and the tariffs, and the grant per connection where block 9's gap carries
    it (a lite pass's, or the run's own `with_grant`)."""
    from gisele.api.runner import bundle_of, kept_share, output_json, run_discount_rate

    b3 = output_json(state, "block3")
    bundle = bundle_of(b3, state.params)
    kept = kept_share(state)
    k_hh = float(kept.get("households", 1.0))
    band = (bundle.get("connected_households") or {}).get("band") or {}
    households = {q: round(float(band.get(q) or 0.0) * k_hh, 1) for q in ("p10", "p50", "p90")}
    in_polygon = _num(bundle, "households_residential") or 0.0
    b6 = output_json(state, "block6")
    sizes = b6.get("sizes") or {}
    b7 = output_json(state, "block7")
    cset = b7.get("connected_set") or {}
    b8 = output_json(state, "block8")
    h = b8.get("headlines") or {}
    cost_reflective = (b9.get("tariffs") or {}).get("cost_reflective") or {}
    gap = b9.get("gap") or {}
    g = gap.get("grant")
    # the lifetime cost: block 8's capital, operating and replacement streams, present
    # value at the lens's rate (the numerator of its levelised cost of service)
    streams = b8.get("streams") or {}
    rate = float(run_discount_rate(state).value or 0.0)
    flows = [
        float(a) + float(b) + float(c)
        for a, b, c in zip(
            streams.get("capex") or [],
            streams.get("opex") or [],
            streams.get("replacement") or [],
            strict=False,
        )
    ]
    lifetime = sum(x / (1.0 + rate) ** y for y, x in enumerate(flows)) if flows else None
    public = float(bundle.get("public_facilities") or 0) * float(kept.get("public_facilities", 1.0))
    return {
        "tariff_usd_kwh": round(float(tariff), 5),
        "cost_reflective_usd_kwh": _r(cost_reflective.get("tariff_usd_kwh"), 5),
        # a solve that ran out of passes keeps its last tariff, flagged
        "cost_reflective_converged": cost_reflective.get("converged"),
        "cost_reflective_residual_usd_kwh": cost_reflective.get("residual_usd_kwh"),
        "households": households,
        "households_before_cap_p50": _r(_num(band, "p50"), 1),
        "households_in_polygon": _r(in_polygon, 1),
        "take_up_p50": _r(households["p50"] / in_polygon, 4) if in_polygon else None,
        "connection_share_p50": _r(_num(bundle, "connection_share"), 4),
        "public_facilities": _r(public, 1),
        "productive_users": cset.get("productive_users"),
        "connections_year5": gap.get("connections_year5"),
        # a placed irrigation case's pumps, apart from the connections
        **(
            {"irrigation_points": gap["irrigation_points_year5"]}
            if gap.get("irrigation_points_year5") is not None
            else {}
        ),
        "household_payment": household_payment(bundle, b3, b9, tariff),
        "supply": {
            "pv_kwp": _r(_num(sizes, "pv_kwp"), 2),
            "battery_kwh": _r(_num(sizes, "battery_kwh_usable"), 2),
            "genset_kw": _r(_num(sizes, "genset_kw"), 2),
            "renewable_share": _r(_num(b6, "shares", "renewable"), 4),
            "diesel_share": _r(_num(b6, "shares", "diesel"), 4),
            "network_losses_share": _r(_num(b6, "shares", "network_losses"), 5),
            "unserved_share": _r(_num(b6, "shares", "unserved"), 5),
            # the supply's NPC without the lost-load penalty, and its generation cost
            "npc_usd": _r(_num(b6, "npc", "total"), 2),
            "lcoe_usd_kwh": _r(_num(b6, "lcoe_usd_kwh"), 5),
            "engine": "MicroGridsPy" if b6.get("engine") else "preview",
            "resolution": b6.get("resolution"),
            "status": b6.get("status"),
        },
        "network": {
            "status": b7.get("status"),
            "lv_cable_m": _r(_num(b7, "lengths", "cable_total_m"), 1),
            "lv_route_m": _r(_num(b7, "lengths", "route_m"), 1),
            "mv_route_m": _r(_num(b7, "lengths", "mv_route_m"), 1),
            "meters": cset.get("meters_p50"),
            # the prune's rule once, in the output's notes, not at every point
            "pruned": {k: v for k, v in (b7.get("pruned") or {}).items() if k != "rule"} or None,
        },
        "costs": {
            "capex_usd": _r(_num(h, "capex_total"), 2),
            "cost_per_connection_usd": _r(_num(h, "cost_per_connection"), 2),
            "opex_per_connection_month_usd": _r(_num(h, "opex_per_customer_month"), 3),
            "levelised_cost_usd_kwh": _r(_num(h, "levelised_cost_of_service"), 4),
        },
        "lifetime_cost_usd": _r(lifetime, 2),
        # the headline: the grant per connection, block 9's capital gap in present value with the
        # operating subsidy's where the running costs are not covered, over the connections in year
        # 5; None where not reachable (its parts: `gap.grant`)
        "grant_per_connection_usd": _r((g or {}).get("per_connection_usd"), 2),
        # The same support over the final year's connections, where the population grows
        **(
            {
                "grant_per_final_connection_usd": _r(g.get("per_connection_final_usd"), 2),
                "connections_final_year": g.get("connections_final"),
            }
            if g and "connections_final" in g
            else {}
        ),
        # beside it, never called a grant: the present value of the tariff shortfall on billed
        # sales, per connection (kept as stored outputs hold it)
        "subsidy_pv_per_connection_usd": _r(
            (gap.get("subsidy") or {}).get("pv_per_connection_usd"), 2
        ),
        "gap": {
            "status": gap.get("status"),
            "message": gap.get("message"),
            "operating": gap.get("operating"),
            "capital": gap.get("capital"),
            "subsidy": gap.get("subsidy"),
            "grant": g,
        },
    }


def point_with_grant(state: Any, b9: dict[str, Any], tariff: float) -> dict[str, Any]:
    """`point` on block 9's full output at `state`'s own offer, `tariff`, with the grant per
    connection its stored output does not carry: block 9's split there, from its inputs
    (`offer_grant`). MicroGridsPy's re-cost costs its point this way."""
    from gisele.api.runner import block9_inputs
    from gisele.core.block9.model import offer_grant

    grant = offer_grant(block9_inputs(state, lite=True)) if b9.get("status") == "computed" else None
    return point(state, with_grant(b9, grant), tariff)


class _Design:
    """Block 7's serial design and route, read once per loop."""

    def __init__(self, state: Any) -> None:
        from gisele.api.runner import output_json
        from gisele.core.block7.bom import serial_from_bytes
        from gisele.core.block7.graph import route_from_bytes

        self.out = output_json(state, "block7")
        data = state.results["block7"].files.get("design.npz")
        self.serial = (
            serial_from_bytes(data) if data and self.out.get("status") == "computed" else None
        )
        self.route = (
            route_from_bytes(state.results["block7_route"].files["route.npz"])
            if self.serial is not None
            else None
        )

    def pruned(self, ps: Any) -> tuple[Any, np.ndarray | None]:
        """Block 7's output pruned to the pass's connected set, and the set."""
        from gisele.api.network_run import customers, excluded_mask
        from gisele.api.runner import BlockOutput, _Raw
        from gisele.core.block7.network import pruned_output

        if self.serial is None or self.route is None:
            return ps.results["block7"], None
        cu, info = customers(ps, self.route.building_ids)
        excluded, _ = excluded_mask(ps, self.route)
        mask = np.asarray(cu.p50, dtype=bool)
        if excluded is not None:
            mask = mask & ~np.asarray(excluded, dtype=bool)
        out = pruned_output(self.out, self.serial, mask, info["sets"])
        return BlockOutput(output=_Raw(out)), mask


class PassFailed(RuntimeError):
    """A step of a pass could not compute: the loop reports the run infeasible there."""

    def __init__(self, step: str, tariff: float, error: BaseException) -> None:
        super().__init__(f"{step} at USD {tariff:.3f}/kWh: {type(error).__name__}: {error}")
        self.step = step
        self.tariff = tariff
        self.error = error


def run_pass(
    state: Any,
    design: _Design,
    tariff: float,
    final: bool = False,
    supply: Callable[..., Any] | None = None,
) -> tuple[Any, dict[str, Any], np.ndarray | None, float]:
    """Blocks 3 to 9 at `tariff` on a copy of the run's state: the pass's state, block
    9's lite output, the connected set and the seconds taken. A step that raises is
    named (`PassFailed`), so the loop reports it and never throws to the page. `supply`
    sizes the pass's supply in block 6's shape: the run's engine by default (block 6's LP,
    or MicroGridsPy), MicroGridsPy's sizing at the verdict when it is costed again."""
    from gisele.api.income_feedback import fixed_budgets
    from gisele.api.network_run import block7_connect
    from gisele.api.runner import (
        _block3,
        _block4,
        _block8,
        block9_inputs,
        default_offer,
        output_json,
        size_supply,
    )
    from gisele.core.block9.model import run_business

    t0 = time.perf_counter()
    step = "block6"
    try:
        # the pass's network is the run's pruned: its losses scale to the run's peak
        reference = _num(output_json(state, "block6"), "network_losses", "reference_peak_kw")
        offer, _ = default_offer(state)
        params = state.params.model_copy(
            update={
                "offer": offer.model_copy(update={"tariff_usd_per_kwh": round(float(tariff), 6)})
            }
        )
        ps = replace(
            state, params=params, results=dict(state.results), keys=dict(state.keys), futures={}
        )
        # with income feedback on, block 3 reruns at the tariff with the budgets its second pass
        # fixed, so take-up still follows the tariff
        step = "block3"
        ps.results["block3"] = _block3(ps, curves=False, income_monthly=fixed_budgets(ps))
        step = "block4"
        ps.results["block4"] = _block4(ps)
        if "block7_connect" in state.results:
            step = "block7_connect"
            ps.results["block7_connect"] = block7_connect(ps)
        step = "block7"
        ps.results["block7"], mask = design.pruned(ps)
        step = "block6"
        ps.results["block6"] = (supply or size_supply)(
            ps, "full" if final else "representative", lite=True, loss_reference_kw=reference
        )
        step = "block8"
        ps.results["block8"] = _block8(ps)
        step = "block9"
        b9 = _json(run_business(block9_inputs(ps, lite=True)))
    except Exception as exc:
        raise PassFailed(step, tariff, exc) from exc
    return ps, b9, mask, time.perf_counter() - t0


def priced_out_tariff(curve: dict[str, Any], share: float) -> float | None:
    """The lowest tariff on block 3's curve at which the P50 household take-up is under
    `share`."""
    xs = curve.get("x") or []
    bands = curve.get("share") or []
    for x, b in zip(xs, bands, strict=False):
        if float((b or {}).get("p50") or 0.0) < share:
            return float(x)
    return None


def _pass_row(k: int, x: lp.Pass) -> dict[str, Any]:
    pt = x.info.get("point") or {}
    gap = pt.get("gap") or {}
    return {
        "pass": k,
        "rule": x.info.get("rule"),
        "tariff_usd_kwh": round(x.tariff, 5),
        "cost_reflective_usd_kwh": _r(x.cost_reflective, 5),
        "gap_usd_kwh": _r(x.gap, 5),
        "grant_per_connection_usd": _r(x.subsidy, 2),
        "subsidy_pv_per_connection_usd": _r(x.shortfall, 2),
        "households_p50": (pt.get("households") or {}).get("p50"),
        "connection_share_p50": pt.get("connection_share_p50"),
        "lv_cable_m": (pt.get("network") or {}).get("lv_cable_m"),
        "pv_kwp": (pt.get("supply") or {}).get("pv_kwp"),
        "battery_kwh": (pt.get("supply") or {}).get("battery_kwh"),
        "capex_usd": (pt.get("costs") or {}).get("capex_usd"),
        "cost_per_connection_usd": (pt.get("costs") or {}).get("cost_per_connection_usd"),
        "capital_gap_per_connection_usd": (gap.get("capital") or {}).get("per_connection_usd"),
    }


def least_subsidy_where(
    end: str | None, priced_out: bool, at_offer: bool, bounded: bool = False
) -> str:
    """Where the subsidy is smallest: at the offer, inside the range, at the lowest tariff the loop
    runs, at the affordable tariff (the top of a bounded range), where households are priced out, or
    at the top of block 3's curve."""
    if at_offer:
        return "offer"
    if end == "floor":
        return "floor"
    if end == "ceiling":
        if bounded:
            return "affordable"
        return "priced_out" if priced_out else "ceiling"
    return "interior"


def _brief(x: lp.Pass) -> dict[str, Any]:
    return {
        "tariff_usd_kwh": round(x.tariff, 5),
        "grant_per_connection_usd": _r(x.subsidy, 2),
        "subsidy_pv_per_connection_usd": _r(x.shortfall, 2),
        "gap_usd_kwh": _r(x.gap, 5),
    }


def affordable_basis(
    rule: dict[str, Any] | None, bound: float | None, affordable: float | None, hi: float
) -> str:
    """The headline's bound in one sentence: the highest tariff at which the standard
    package costs no more than 5% of the site's median household's consumption."""
    rule = rule or {}
    if rule.get("basis") == "consumption":
        share = float(rule.get("share_of_consumption") or 0.05)
        package = float(rule.get("package_kwh_year") or 365.0)
        usd = rule.get("consumption_usd_month")
        what = (
            f"the affordable tariff, the highest at which {package:g} kWh a year costs no more "
            f"than {share:.0%} of the site's median household's consumption"
            + (f" (USD {float(usd):,.2f} a month)" if usd is not None else "")
        )
        tail = ""
    else:
        keep = rule.get("share_of_offer")
        what = (
            f"the affordable tariff, {affordable_words(float(keep))} (block 3's take-up, P50)"
            if keep is not None
            else "the affordable tariff"
        )
        tail = ": a placeholder"
    if bound is not None:
        return f"at or below USD {bound:.3f}/kWh, {what}{tail}"
    if affordable is None:
        return (
            "no bound: block 3's curve gives no affordable tariff, so the headline is the whole "
            "range's smallest"
        )
    return (
        f"no bound: {what}, USD {float(affordable):.3f}/kWh, is outside the range searched (up "
        f"to USD {hi:.3f}/kWh), so the headline is the whole range's smallest"
    )


def least_subsidy_headline(where: str) -> str:
    """The never-meet result's words, with no figure (the stored `verdict`)."""
    if where == "priced_out":
        return "No tariff covers cost before households are priced out."
    if where == "ceiling":
        return "No tariff up to the top of block 3's curve covers cost."
    return f"{lp.NO_TARIFF_COVERS[0].upper()}{lp.NO_TARIFF_COVERS[1:]}."


def _usd0(x: float) -> str:
    """Whole dollars as the pages write them: a thousands separator from 10,000."""
    return f"{x:,.0f}" if abs(x) >= 10000 else f"{x:.0f}"


def least_subsidy_verdict(
    statement: dict[str, Any],
    point: dict[str, Any] | None,
    unbounded: dict[str, Any] | None = None,
) -> str:
    """The never-meet result in words: why no tariff covers the cost, the tariff that needs the
    smallest subsidy (at or below the affordable tariff when the statement has that bound), that
    subsidy per connection and the gap per kWh beside it, from `point`, and whether one tariff
    stands out; with a bound, the whole range's smallest as a second sentence, its figure from
    `unbounded` when the caller shows the sizing it was read on."""
    if statement.get("bound_usd_kwh") is not None:
        return _bounded_verdict(statement, point, unbounded)
    t = float(statement.get("tariff_usd_kwh") or 0.0)
    where = str(statement.get("where"))
    noun, need, there, near = _need_there(point, t)
    head = least_subsidy_headline(where)
    if where == "offer":
        body = f"The {noun} is smallest at the offer, USD {t:.3f}/kWh: {need}, where {there}."
    elif where == "floor":
        body = (
            f"The {noun} is smallest at USD {t:.3f}/kWh, the lowest tariff the loop runs, and "
            f"still falls there: {need}, where {there}."
        )
    elif where == "priced_out":
        head = f"No tariff covers cost before households are priced out at USD {t:.3f}/kWh."
        body = f"The {noun} is smallest there and still falls: {need}, where {there}."
    elif where == "ceiling":
        head = f"No tariff up to USD {t:.3f}/kWh, the top of block 3's curve, covers cost."
        body = f"The {noun} is smallest there and still falls: {need}, where {there}."
    else:
        body = f"The {noun} is smallest at USD {t:.3f}/kWh: {need}, where {there}."
    tie = float(statement.get("tie_share") or 0.1)
    second = statement.get("second_usd_kwh")
    if statement.get("flat"):
        body += (
            f" It is within {tie:.0%} of that at every tariff searched, so no single tariff "
            "stands out: read the curve."
        )
    elif isinstance(second, int | float):
        body += (
            f" A second tariff, USD {float(second):.3f}/kWh, {near} {tie:.0%} of it, so no "
            "single tariff stands out: read the curve."
        )
    return f"{head} {body}"


def _need_there(point: dict[str, Any] | None, t: float) -> tuple[str, str, str, str]:
    """What a never-meet sentence quotes at its tariff: the noun it is smallest on, the figure, the
    cost there, and how a second tariff comes near. The grant per connection is the figure, the
    present value of the tariff shortfall on billed sales beside it; a point stored before the grant
    headline gives the shortfall alone, under its label."""
    pc = per_connection(point)
    cr_raw = (point or {}).get("cost_reflective_usd_kwh")
    cr = float(cr_raw) if isinstance(cr_raw, int | float) else None
    g, s = pc["grant"], pc["shortfall"]
    if pc["before_grant"]:
        noun = SHORTFALL_LABEL.removeprefix("the ")
        need = (
            f"USD {_usd0(s)} per connection over the project's life"
            if s is not None
            else "a figure the loop could not size"
        )
        near = "comes within"
    else:
        noun = "grant"
        need = (
            f"USD {_usd0(g)} per connection in present value over the project's life"
            if g is not None
            else "a grant the loop could not size"
        )
        if s is not None:
            need += f" ({SHORTFALL_LABEL}: USD {_usd0(s)} per connection)"
        near = "needs a grant within"
    there = (
        f"the system needs USD {cr:.3f}/kWh, USD {cr - t:.3f}/kWh above the tariff"
        if cr is not None
        else "no tariff recovers the cost of the demand it finds"
    )
    return noun, need, there, near


def _share_words(statement: dict[str, Any], point: dict[str, Any] | None) -> str:
    raw = statement.get("connection_share_p50")
    if not isinstance(raw, int | float):
        raw = (point or {}).get("connection_share_p50")
    if not isinstance(raw, int | float):
        return ""
    return f", with {100.0 * float(raw):.1f}% of households connecting"


def _bounded_verdict(
    statement: dict[str, Any], point: dict[str, Any] | None, unbounded: dict[str, Any] | None
) -> str:
    """`least_subsidy_verdict` with the affordable tariff as the headline's bound. The first
    sentence is the headline's alone: the tariff, the subsidy per connection and the share
    connecting there. The whole range's smallest, from its own step after the verdict, is only the
    last sentence, and the page says while it is computing."""
    t = float(statement.get("tariff_usd_kwh") or 0.0)
    b = float(statement.get("bound_usd_kwh") or 0.0)
    where = str(statement.get("where"))
    ub = statement.get("unbounded") or None
    noun, need, _, near = _need_there(point, t)
    share = _share_words(statement, point)
    if where == "affordable":
        head = (
            f"At or below the affordable tariff, the {noun} is smallest at the affordable "
            f"tariff itself, USD {t:.3f}/kWh, and still falls there: {need}{share}."
        )
    elif where == "offer":
        head = (
            f"At or below the affordable tariff, USD {b:.3f}/kWh, the {noun} is smallest at the "
            f"offer, USD {t:.3f}/kWh: {need}{share}."
        )
    elif where == "floor":
        head = (
            f"At or below the affordable tariff, USD {b:.3f}/kWh, the {noun} is smallest at "
            f"USD {t:.3f}/kWh, the lowest tariff the loop runs, and still falls there: "
            f"{need}{share}."
        )
    else:
        head = (
            f"At or below the affordable tariff, USD {b:.3f}/kWh, the {noun} is smallest at "
            f"USD {t:.3f}/kWh: {need}{share}."
        )
    cr_raw = (point or {}).get("cost_reflective_usd_kwh")
    body = (
        f" No tariff covers cost: there the system needs USD {float(cr_raw):.3f}/kWh, "
        f"USD {float(cr_raw) - t:.3f}/kWh above the tariff."
        if isinstance(cr_raw, int | float)
        else " No tariff recovers the cost of the demand it finds."
    )
    tie = float(statement.get("tie_share") or 0.1)
    second = statement.get("second_usd_kwh")
    if statement.get("flat"):
        body += (
            f" It is within {tie:.0%} of that at every tariff up to the bound, so no single "
            "tariff stands out: read the curve."
        )
    elif isinstance(second, int | float):
        body += (
            f" A second tariff, USD {float(second):.3f}/kWh, {near} {tie:.0%} of it, so no "
            "single tariff stands out: read the curve."
        )
    if ub:
        uw = str(ub.get("where") or "")
        tu = float(ub.get("tariff_usd_kwh") or 0.0)
        # the whole range's smallest on the same figure as the headline's
        pu = per_connection(unbounded)
        su = pu["shortfall"] if noun != "grant" else pu["grant"]
        fig = f": USD {_usd0(su)} per connection" if su is not None else ""
        where_u = {
            "ceiling": ", the top of block 3's curve, and still falls there",
            "priced_out": ", where households are priced out, and still falls there",
            "floor": ", the lowest tariff the loop runs, and still falls there",
        }.get(uw, "")
        body += f" Without that bound it is smallest at USD {tu:.3f}/kWh{where_u}{fig}."
    return f"{head}{body}"


def statement_text(
    statement: dict[str, Any] | None,
    point: dict[str, Any] | None,
    unbounded: dict[str, Any] | None = None,
) -> str | None:
    """The loop's result in a sentence, its cost figures from `point`, the verdict's point
    on the sizing shown (the preview's, or MicroGridsPy's once it is done): the same
    fields the pages' tiles read, never figures copied into the loop's own words. The
    whole range's smallest subsidy (`unbounded`) is given only on the sizing it was read
    on, the preview's."""
    if not statement:
        return None
    cr_raw = (point or {}).get("cost_reflective_usd_kwh")
    cr = float(cr_raw) if isinstance(cr_raw, int | float) else None
    kind = statement.get("id")
    if kind == "below_floor":
        floor = float(statement.get("min_tariff_usd_kwh") or 0.0)
        needs = f"the system needs USD {cr:.3f}/kWh, " if cr is not None else ""
        return (
            f"Every tariff covers cost: at the verdict's tariff {needs}at or under "
            f"USD {floor:.3f}/kWh, the lowest tariff the loop runs a pass at."
        )
    if kind == "no_tariff":
        return f"No tariff covers cost: {statement.get('why') or 'no tariff recovers the cost'}."
    if kind == "least_subsidy":
        text = least_subsidy_verdict(statement, point, unbounded)
        passes = statement.get("passes")
        if passes:
            text = (
                f"The loop did not settle in {passes} passes and the gap never changed sign, so "
                f"price and uptake do not meet in its range. {text}"
            )
        return text
    if kind == "least_gap":
        where = str(statement.get("where"))
        t = float(statement.get("tariff_usd_kwh") or 0.0)
        text = least_gap_verdict(
            t, cr, where in ("offer", "interior"), where == "priced_out", where == "offer"
        )
        passes = statement.get("passes")
        if passes:
            text = (
                f"The loop did not settle in {passes} passes and the gap never changed sign, so "
                f"price and uptake do not meet in its range. {text}"
            )
        return text
    return None


def least_gap_verdict(
    t: float, cr: float | None, interior: bool, priced_out: bool, at_offer: bool = False
) -> str:
    """The never-meet result in words: why no tariff covers the cost, and the tariff at
    which the gap is least with the gap there (on the full year)."""
    there = (
        f"the system needs USD {cr:.3f}/kWh, USD {cr - t:.3f}/kWh above the tariff"
        if cr is not None
        else "no tariff recovers the cost of the demand it finds"
    )
    headline = f"{lp.NO_TARIFF_COVERS[0].upper()}{lp.NO_TARIFF_COVERS[1:]}."
    if interior and at_offer:
        return (
            f"{headline} The gap is least at the offer, USD {t:.3f}/kWh, where {there}, and "
            "it widens above it."
        )
    if interior:
        return f"{headline} The gap is least at USD {t:.3f}/kWh, where {there}."
    if priced_out:
        return (
            f"No tariff covers cost before households are priced out at USD {t:.3f}/kWh: "
            f"the gap narrows all the way up to it, and there {there}."
        )
    return (
        f"No tariff up to USD {t:.3f}/kWh, the top of block 3's curve, covers cost: the gap "
        f"still narrows there, where {there}."
    )


# the steps the loop reads, as the run's graph declares them
LOOP_AFTER = ("block3", "block4", "block5", "block6", "block7", "block7_route", "block8", "block9")
_DID_NOT_FINISH = re.compile(r"^(\w+) did not finish")


def root_failure(state: Any, missing: list[str]) -> tuple[str, str]:
    """The step whose failure the missing inputs go back to, and its reason: a step
    that failed only because the one before it did names that one."""
    failures: dict[str, str] = dict(getattr(state, "failures", None) or {})
    step = missing[0]
    seen = {step}
    why = failures.get(step) or f"{step} did not finish"
    while True:
        m = _DID_NOT_FINISH.match(why)
        if m is None or m.group(1) in seen or m.group(1) not in failures:
            break
        step = m.group(1)
        seen.add(step)
        why = failures[step]
    return step, why


def _base(state: Any) -> tuple[AffordabilityResult, Any]:
    params_in = resolve(lp.PARAMS, state.params.for_block("loop"), "loop")
    base = AffordabilityResult(
        site_id=state.card.site_id,
        mode=str(state.params.mode),
        status="infeasible",
        rule=(lp.__doc__ or "").strip(),
        parameters={k: v.as_value() for k, v in params_in.items()},
    )
    return base, params_in


def infeasible(state: Any, step: str, why: str, at: float | None = None) -> Any:
    """The third outcome: a step could not compute, so there is no verdict; the page names the step
    and the reason instead of an error."""
    from gisele.api.runner import BlockOutput
    from gisele.core import graph

    base, _ = _base(state)
    node = graph.by_id().get(step)
    title = node.title if node is not None else step
    where = f" at USD {at:.3f}/kWh" if at is not None else ""
    message = f"infeasible: {title.lower()} ({step}) could not compute{where}: {why}"
    return BlockOutput(
        output=base.model_copy(
            update={
                "reason": step,
                "message": message,
                "infeasible": {
                    "step": step,
                    "title": title,
                    "page": node.page if node is not None else None,
                    "reason": why,
                    "tariff_usd_kwh": None if at is None else round(float(at), 5),
                },
            }
        )
    )


def evaluators(
    state: Any, design: Any, seconds: list[float]
) -> tuple[Callable[[float], lp.Pass], Callable[[list[float]], list[lp.Pass]]]:
    """A pass at a tariff on representative days as the search reads it, and passes at
    several tariffs at once, in their order (the least-subsidy search's grid, whose passes
    need nothing from each other): the loop's and the whole range's step alike. Each
    pass's seconds are appended to `seconds`."""

    def evaluate(t: float) -> lp.Pass:
        ps, b9p, _, secs = run_pass(state, design, t)
        seconds.append(round(secs, 3))
        pt = point(ps, b9p, t)
        return lp.Pass(
            tariff=t,
            cost_reflective=pt["cost_reflective_usd_kwh"],
            share=float(pt["connection_share_p50"] or 0.0),
            info={"point": pt},
            # the search minimises the grant per connection, the shortfall beside it
            subsidy=pt.get("grant_per_connection_usd"),
            shortfall=pt.get("subsidy_pv_per_connection_usd"),
        )

    def evaluate_many(ts: list[float]) -> list[lp.Pass]:
        # threads of one process: the grid's passes do not run in parallel (the interpreter
        # lock), separate processes are the speed sessions' fix to try (perf-notes)
        if len(ts) < 2:
            return [evaluate(t) for t in ts]
        with ThreadPoolExecutor(
            max_workers=min(GRID_WORKERS, len(ts)), thread_name_prefix="grid"
        ) as ex:
            return list(ex.map(evaluate, ts))

    return evaluate, evaluate_many


def curve_row(x: lp.Pass, lpar: lp.LoopParams) -> dict[str, Any]:
    """A point of the least-subsidy curve as the page draws it."""
    rule = str(x.info.get("rule") or "")
    pt = x.info.get("point") or {}
    return {
        "tariff_usd_kwh": round(x.tariff, 5),
        "grant_per_connection_usd": _r(x.subsidy, 2),
        "subsidy_pv_per_connection_usd": _r(x.shortfall, 2),
        "gap_usd_kwh": _r(x.gap, 5),
        "cost_reflective_usd_kwh": _r(x.cost_reflective, 5),
        "connection_share_p50": _r(x.share, 4),
        "connections_year5": pt.get("connections_year5"),
        "counted": x.subsidy is not None and x.share >= lpar.priced_out_share,
        "from": "grid"
        if rule == lp.GRID
        else "golden"
        if rule == lp.GOLDEN_STEP
        else "offer"
        if rule == OFFER_AGAIN
        else "loop",
    }


def _pass_state(x: lp.Pass) -> dict[str, Any]:
    """What the whole range's search reads of a pass the headline's ran, exactly."""
    return {
        "tariff": x.tariff,
        "cost_reflective": x.cost_reflective,
        "share": x.share,
        "subsidy": x.subsidy,
        "shortfall": x.shortfall,
        "rule": x.info.get("rule"),
    }


def hydro_sized(state: Any) -> bool:
    """Whether block 6 sized a hydro scheme on this run (its hydro record has candidates),
    the runs the hydro cost curve reaches: they print the step's version, every other run the one
    before it (`lp.OUTPUT_VERSION`)."""
    from gisele.api.runner import output_json

    try:
        hydro = output_json(state, "block6").get("hydro") or {}
    except (KeyError, ValueError, AttributeError):
        return False
    return isinstance(hydro, dict) and bool(hydro.get("candidates"))


def irrigation_counted(state: Any) -> bool:
    """Whether the run has irrigation points (`productive_wiring.irrigation_points`), the
    runs the count rule reaches: they print the step's version (26)."""
    from gisele.api.runner import output_json

    try:
        return bool(output_json(state, "block4").get("irrigation_points"))
    except (KeyError, ValueError, AttributeError):
        return False


def _printed(state: Any, res: Any) -> Any:
    """`res` with the version this run prints: 25 where the no-network label answers (set by
    `no_network`, `lp.NO_NETWORK_OUTPUT_VERSION`, and kept whatever else the run has), 28
    where it has irrigation points, 24 where block 6 sizes a hydro scheme, 23 otherwise. The
    cost-covering design (27) is a file of its own and moves no output byte."""
    if res.output.code_version != lp.OUTPUT_VERSION:
        return res  # the label's own format
    if irrigation_counted(state):
        res.output = res.output.model_copy(update={"code_version": lp.IRRIGATION_OUTPUT_VERSION})
    elif hydro_sized(state):
        res.output = res.output.model_copy(update={"code_version": lp.HYDRO_OUTPUT_VERSION})
    return res


def no_network(state: Any, b7: dict[str, Any]) -> Any:
    """Block 7 found no design on this lens, so there is no network to cost: the loop computes no
    grant, shortfall or tariff, which would leave the network out as if it were free, and answers
    the label with block 7's own reason. It is the infeasible outcome's form, so every reader that
    shows "no verdict" shows this one."""
    out = infeasible(state, "block7", str(b7.get("message") or "block 7 found no design"))
    inf = dict(out.output.infeasible or {})
    inf["label"] = NO_NETWORK
    out.output = out.output.model_copy(
        update={
            "message": f"{NO_NETWORK}: {inf['reason']}",
            "infeasible": inf,
            "code_version": lp.NO_NETWORK_OUTPUT_VERSION,
        }
    )
    return out


def affordability(state: Any) -> Any:
    """The loop, always ending in one of three outcomes: price and uptake meet, they
    never meet (with the least-gap tariff and why), or infeasible (the step and why).
    It runs even when a step it reads failed (the graph declares it tolerant)."""
    return _printed(state, _outcome(state))


def _outcome(state: Any) -> Any:
    from gisele.api.runner import output_json

    missing = [d for d in LOOP_AFTER if d not in state.results]
    if missing:
        step, why = root_failure(state, missing)
        return infeasible(state, step, why)
    try:
        b7 = output_json(state, "block7")
    except KeyError:  # a reader with no block 7 (a test's stand-in): nothing to label
        b7 = {}
    if b7.get("status") == "infeasible":
        return no_network(state, b7)
    try:
        return _affordability(state)
    except PassFailed as exc:
        return infeasible(state, exc.step, f"{type(exc.error).__name__}: {exc.error}", exc.tariff)


def _affordability(state: Any) -> Any:
    from gisele.api.network_run import _to_lonlat
    from gisele.api.runner import BlockOutput, block9_inputs, bundle_of, output_json, run_tariff
    from gisele.core.block7.network import prune_layer
    from gisele.core.block9.model import offer_grant
    from gisele.core.block9.rate_scenarios import BASIS_FILE, OFFER_FILE, financial_basis

    t_start = time.perf_counter()
    base, params_in = _base(state)
    lpar = lp.loop_params(values(params_in))
    mode = str(state.params.mode)
    b9 = output_json(state, "block9")
    t_offer = run_tariff(state)
    # the run's own block 9 inputs, read once where block 9 computed: the grant per connection at
    # the offer, which its stored output does not carry, and the offer's financial basis
    inputs0 = block9_inputs(state, lite=True) if b9.get("status") == "computed" else None
    at_offer = point(
        state, with_grant(b9, None if inputs0 is None else offer_grant(inputs0)), t_offer
    )
    if mode == "fixed_offer":
        return BlockOutput(
            output=base.model_copy(
                update={
                    "status": "fixed_offer",
                    "message": "fixed-offer mode: the gap at the offer, no loop ",
                    "at_offer": at_offer,
                    "verdict_supply": {
                        **_supply(
                            "offer", t_offer, "fixed-offer mode: the offer is the price", "run"
                        ),
                        "preview": supply_preview(state),
                    },
                }
            ),
            files={SUPPLY_LOAD: supply_load(state, None), **verdict_mgpy(state)},
        )
    if b9.get("status") != "computed":
        out = infeasible(
            state,
            "block9",
            f"block 9 did not compute ({b9.get('status')})"
            + (f": {b9['message']}" if b9.get("message") else ""),
        )
        out.output = out.output.model_copy(update={"at_offer": at_offer})
        return out
    design = _Design(state)
    # the affordable tariff's full-year pass needs nothing from the loop, so it runs on a
    # thread of its own beside the loop's passes (the LP solver releases the GIL)
    t_a = ((b9.get("tariffs") or {}).get("affordable") or {}).get("tariff_usd_kwh")
    beside = None
    if t_a is not None and abs(float(t_a) - t_offer) > lp.tolerance(t_offer, lpar):
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="affordable")
        beside = pool.submit(run_pass, state, design, float(t_a), True)
        pool.shutdown(wait=False)  # the pass runs on; the pool goes when it ends
    b3 = output_json(state, "block3")
    bundle = bundle_of(b3, state.params)
    curve = bundle.get("affordability_tariff") or {}
    out_t = priced_out_tariff(curve, lpar.priced_out_share)
    top = max((float(x) for x in curve.get("x") or []), default=None)
    ceiling = out_t if out_t is not None else top
    ceiling_basis = (
        f"block 3's curve prices households out at USD {out_t:g}/kWh (P50 take-up under "
        f"{lpar.priced_out_share:.0%})"
        if out_t is not None
        else f"the top of block 3's curve, USD {top:g}/kWh"
        if top is not None
        else f"no curve from block 3: the loop's own ceiling, USD {lpar.max_tariff:g}/kWh"
    )
    seconds: list[float] = [0.0]
    evaluate, evaluate_many = evaluators(state, design, seconds)

    first = lp.Pass(
        tariff=t_offer,
        cost_reflective=at_offer["cost_reflective_usd_kwh"],
        share=float(at_offer["connection_share_p50"] or 0.0),
        info={"point": at_offer},
        subsidy=at_offer.get("grant_per_connection_usd"),
        shortfall=at_offer.get("subsidy_pv_per_connection_usd"),
    )
    t_loop = time.perf_counter()
    result = lp.run_loop(evaluate, first, ceiling, lpar)
    loop_s = time.perf_counter() - t_loop
    from gisele.core.block7.network import PRUNE_RULE

    notes = [
        f"the network at each point: {PRUNE_RULE}",
        "each pass re-ranks the buildings by block 3's probabilities at its tariff (the "
        "likeliest first), so its connected set need not sit inside the offer's: a point "
        "counts the buildings beyond the P90 set the conductors were grown for",
        "the passes size the supply on block 6's representative days; the fixed point and "
        "the affordable tariff are sized again on the full year, and those are the sizes, "
        "costs and tariffs reported",
        "the network is the run's design pruned to each pass's connected set, never "
        "re-routed or re-sized: a smaller set could route shorter, and a larger one is "
        "held to the design's reach",
    ]
    layers: dict[str, Any] = {}
    fixed = None
    cost_covering: bytes | None = None
    detailed_s: float | None = None
    t_final = time.perf_counter()
    # the state at the verdict's tariff, whose load MicroGridsPy sizes on: the run's own at the
    # offer, a pass's elsewhere, its losses at the run's peak like the pass
    try:
        reference = _num(output_json(state, "block6"), "network_losses", "reference_peak_kw")
    except (KeyError, ValueError):
        reference = None
    at_verdict: tuple[Any, float | None, dict[str, Any]] = (
        state,
        None,
        _supply(
            "offer", t_offer, "the offer: price and uptake never meet at another tariff", "run"
        ),
    )
    if result.status == "fixed_point" and result.tariff is not None:
        ps, b9f, mask, _ = run_pass(state, design, result.tariff, final=True)
        at_verdict = (
            ps,
            reference,
            _supply("fixed_point", result.tariff, "where price and uptake meet"),
        )
        fixed = point(ps, b9f, result.tariff)
        # the full year's need against the loop's on representative days: both fields,
        # which the page compares (no figure copied into a note)
        fixed["cost_reflective_loop_usd_kwh"] = _r(result.passes[-1].cost_reflective, 5)
        need_raw = fixed.get("cost_reflective_usd_kwh")
        need = None if need_raw is None else float(need_raw)
        if need is not None and lp.outside(result.tariff, need, lpar):
            # the full year needs a tariff outside the loop's tolerance of the search's point: one
            # more pass on the full year, the detailed pass, which becomes the point reported and
            # the verdict's, the search's point beside it
            t_d, rule_d = lp.detailed_tariff(
                result.passes, need, float(result.ceiling or lpar.max_tariff), lpar
            )
            t0_d = time.perf_counter()
            ps_d, b9d, mask_d, _ = run_pass(state, design, t_d, final=True)
            detailed = point(ps_d, b9d, t_d)
            need_d = detailed.get("cost_reflective_usd_kwh")
            settled = None if need_d is None else not lp.outside(t_d, need_d, lpar)
            search = {
                **fixed,
                "basis": SEARCH_BASIS,
                "gap_usd_kwh": _r(need - result.tariff, 5),
                "tolerance_usd_kwh": _r(lp.tolerance(result.tariff, lpar), 5),
            }
            fixed = {
                **detailed,
                # the figure this point settled on is its own full year's need, so that
                # whatever compares it with the tariff (MicroGridsPy's outcome) compares
                # full years; the search's figure on representative days is its own
                "cost_reflective_loop_usd_kwh": need_d,
                "basis": DETAILED_BASIS,
                "rule": rule_d,
                "gap_usd_kwh": None if need_d is None else _r(float(need_d) - t_d, 5),
                "tolerance_usd_kwh": _r(lp.tolerance(t_d, lpar), 5),
                "within_tolerance": settled,
                "search_point": search,
            }
            ps, mask = ps_d, mask_d
            at_verdict = (
                ps_d,
                reference,
                _supply("fixed_point", t_d, "where price and uptake meet, on the full year"),
            )
            detailed_s = time.perf_counter() - t0_d
            notes.append(
                "the full year's need at the search's fixed point lies outside the loop's "
                "tolerance of its tariff: one more pass is sized on the full year at the "
                "tariff the full year's gap gives, the detailed pass, and it is the point "
                "reported, the supply sized for it and the verdict; the search's point on "
                "representative days is beside it"
            )
            if settled is False and need_d is not None:
                gap_d = float(need_d) - t_d
                notes.append(
                    f"the detailed pass at USD {t_d:.3f}/kWh still lies outside the loop's "
                    f"tolerance: its full year needs USD {float(need_d):.3f}/kWh, a gap of USD "
                    f"{gap_d:+.4f}/kWh against a tolerance of USD "
                    f"{lp.tolerance(t_d, lpar):.4f}/kWh; it is not iterated further"
                )
        # the design at the point reported (the detailed pass's where it ran), stored as the
        # affordable one is, for the Bankability route's cost-covering column; beside the
        # verdict, never a reason to lose it
        try:
            cost_covering = financial_basis(block9_inputs(ps, lite=True))
        except (KeyError, ValueError, AttributeError, TypeError) as exc:
            notes.append(f"the design where price and uptake meet could not be stored: {exc}")
        if (
            mask is not None
            and design.serial is not None
            and design.serial.design_set is not None
            and design.route is not None
        ):
            rsum = output_json(state, "block7_route")
            layers["pruned"] = prune_layer(
                design.serial,
                design.route.xy,
                np.asarray(design.serial.design_set, dtype=bool),
                mask,
                _to_lonlat(str(rsum["crs"])),
            )
    # three outcomes: a loop that did not settle never met within its passes (the least-gap search
    # says where the gap is least), and one whose cost needs less than the lowest tariff it runs is
    # covered at every tariff
    status, reason, message = result.status, result.reason, result.message
    if status == "not_converged":
        last = result.passes[-1]
        low = last.gap is not None and last.gap <= 0 and last.tariff <= lpar.min_tariff + 1e-9
        status, reason = "never_meet", "below_floor" if low else "not_converged"
    least = None
    verdict = None
    statement: dict[str, Any] | None = None
    range_search: bytes | None = None
    if status == "never_meet" and reason == "below_floor":
        verdict = "Every tariff covers cost."
        statement = {"id": "below_floor", "min_tariff_usd_kwh": round(lpar.min_tariff, 5)}
    if status == "never_meet" and reason == "no_tariff":
        why = message or "no tariff recovers the cost at the demand found"
        verdict = f"No tariff covers cost: {why}."
        statement = {"id": "no_tariff", "why": why}
    if status == "never_meet" and reason in (
        "above_ceiling",
        "households_priced_out",
        "not_converged",
    ):
        tried = [x.tariff for x in result.passes]
        hi = float(result.ceiling if result.ceiling is not None else max(tried))
        lo = lpar.min_tariff
        # like with like: the search's passes size on representative days, so the offer
        # is run again that way instead of read from the run's own full-year pass
        again = evaluate(t_offer)
        again.info["rule"] = OFFER_AGAIN
        # the headline is the smallest subsidy at or below the affordable tariff, which joins the
        # grid; the whole range, from the lowest tariff the loop runs to its ceiling, is searched as
        # well, the second line. The subsidy is the grant per connection
        rule_a = (b9.get("tariffs") or {}).get("affordable") or {}
        bound = (
            float(t_a)
            if t_a is not None
            and lo + lp.tolerance(lo, lpar) < float(t_a) < hi - lp.tolerance(hi, lpar)
            else None
        )
        seen = [again, *result.passes[1:]]
        full: lp.LeastSubsidy | None = None
        within: lp.LeastSubsidy | None = None
        below: list[lp.Pass] = []
        if bound is not None:
            # the headline first: the grid's tariffs at or below the bound, then the search below
            # it. The grid's tariffs above it, the whole range's search and its full-year pass are
            # the next step's (`affordability_range`), after the verdict, on the tariffs one search
            # would run
            ts = lp.grid_tariffs(lo, hi, lpar, extra=[bound], tried=[x.tariff for x in seen])
            below = evaluate_many([t for t in ts if t <= bound + 1e-9])
            for x in below:
                x.info.setdefault("rule", lp.GRID)
            within = lp.least_subsidy(
                evaluate, [*seen, *below], lo, bound, lpar, grid=0, refine_ends=False
            )
        if within is None:
            # no bound, or nothing at or below it counts: the whole range is the headline
            full = lp.least_subsidy(
                evaluate,
                [*seen, *below],
                lo,
                hi,
                lpar,
                evaluate_many=evaluate_many,
                extra=[bound] if bound is not None else [],
            )
        ls = within or full
        if ls is not None:
            best = ls.best
            at_min = at_offer  # the run's own pass, already on the full year
            offer_in = bound is None or t_offer <= bound + 1e-9
            if abs(best.tariff - t_offer) > 1e-9:
                at_bound = bound is not None and abs(best.tariff - bound) <= 1e-9
                sized: tuple[Any, Any] | None = None
                if at_bound and beside is not None:
                    # at the affordable tariff, the full-year pass beside the loop's
                    try:
                        ps, b9m, _, _ = beside.result()
                        sized = (ps, b9m)
                    except PassFailed:
                        sized = None
                if sized is None:
                    ps, b9m, _, _ = run_pass(state, design, best.tariff, final=True)
                else:
                    ps, b9m = sized
                found = point(ps, b9m, best.tariff)
                # the full year settles it against the offer, the one other point sized so, when the
                # offer is in the headline's range: on the grant
                s_f = found.get("grant_per_connection_usd")
                s_o = at_offer.get("grant_per_connection_usd")
                if s_f is not None and (not offer_in or s_o is None or s_f < s_o):
                    at_min = found
                    at_verdict = (
                        ps,
                        reference,
                        _supply(
                            "least_subsidy",
                            best.tariff,
                            "the tariff with the smallest subsidy"
                            + (" at or below the affordable tariff" if bound is not None else ""),
                        ),
                    )
                else:
                    best = again
            if at_min is at_offer:
                at_verdict = (
                    state,
                    None,
                    _supply(
                        "least_subsidy",
                        t_offer,
                        "the tariff with the smallest subsidy is the offer",
                        "run",
                    ),
                )
            t_min = best.tariff
            cr_min = at_min["cost_reflective_usd_kwh"]
            where = least_subsidy_where(
                ls.end, out_t is not None, at_min is at_offer, bounded=within is not None
            )
            # the words with no figure; with a bound the headline's sentence stands alone,
            # and the whole range's smallest is a second line from its own step, which
            # names where it sits in these words once it lands (`with_range`)
            verdict = least_subsidy_headline("interior" if within is not None else where)
            second = ls.second
            statement = {
                "id": "least_subsidy",
                "where": where,
                "tariff_usd_kwh": round(t_min, 5),
                "connection_share_p50": _r(best.share, 4),
                "stable": ls.stable,
                "end": ls.end,
                "second_usd_kwh": None if second is None else round(second.tariff, 5),
                "flat": ls.flat,
                "near_usd_kwh": [round(ls.near[0], 5), round(ls.near[1], 5)],
                "tie_share": ls.tie,
                "passes": len(result.passes) - 1 if reason == "not_converged" else None,
                # the affordable tariff the headline stays at or below, and the whole range's
                # smallest, the second line, from `affordability_range`
                "bound_usd_kwh": None if bound is None else round(bound, 5),
                "unbounded": None,
                "range": "pending" if within is not None else None,
            }
            if reason == "not_converged":
                verdict = (
                    f"The loop did not settle in {len(result.passes) - 1} passes and the gap "
                    f"never changed sign, so price and uptake do not meet in its range. "
                    f"{verdict}"
                )
            if full is not None:
                scan = [again, *below, *full.scan]
                pts = full.curve
            else:
                scan = [again, *below, *ls.scan]
                pts = [x for x in seen if lo - 1e-9 <= x.tariff <= hi + 1e-9] + below + ls.scan
            curve = sorted({id(x): x for x in pts}.values(), key=lambda x: x.tariff)
            least = {
                "tariff_usd_kwh": round(t_min, 5),
                "grant_per_connection_usd": at_min.get("grant_per_connection_usd"),
                "subsidy_pv_per_connection_usd": at_min.get("subsidy_pv_per_connection_usd"),
                "gap_usd_kwh": _r(None if cr_min is None else cr_min - t_min, 5),
                "cost_reflective_usd_kwh": cr_min,
                "cost_reflective_converged": at_min.get("cost_reflective_converged"),
                "cost_reflective_residual_usd_kwh": at_min.get("cost_reflective_residual_usd_kwh"),
                "grant_loop_usd": _r(best.subsidy, 2),
                "subsidy_loop_usd": _r(best.shortfall, 2),
                "gap_loop_usd_kwh": _r(best.gap, 5),
                "cost_reflective_loop_usd_kwh": _r(best.cost_reflective, 5),
                "connection_share_p50": _r(best.share, 4),
                "searched_usd_kwh": [round(lo, 5), round(hi, 5)],
                "bound_usd_kwh": None if bound is None else round(bound, 5),
                "bound_basis": affordable_basis(rule_a, bound, t_a, hi),
                "stable": ls.stable,
                "end": ls.end,
                "second": None if second is None else _brief(second),
                "flat": ls.flat,
                "near_usd_kwh": [round(ls.near[0], 5), round(ls.near[1], 5)],
                "tie_share": ls.tie,
                "minima": [_brief(m) for m in ls.minima],
                "unbounded": None,
                "range": "pending" if within is not None else None,
                "curve": [curve_row(x, lpar) for x in curve],
                "rule": "the grant per connection, block 9's capital gap in "
                "present value with the operating subsidy's where the running costs are not "
                "covered, at the lens's rate over the project's life, over the connections in "
                "year 5, the present value of the tariff shortfall on billed sales beside it and "
                "never minimised; the offer run again on representative days like the "
                "loop's passes, those passes, a grid of eight tariffs from the lowest the loop "
                "runs to the ceiling evenly spaced in their logarithm with the affordable "
                "tariff, then golden-section steps inside each valley within twice the tie "
                "share of the smallest until its lowest pass's neighbours lie within the "
                "tolerance; the headline is the smallest at or below the affordable tariff, "
                "the whole range's smallest beside it; each sized again on the full year, the "
                "headline kept if its grant there is smaller than the offer's on the run's "
                "own full-year pass when the offer is at or below the bound; no single tariff "
                "stands out when the smallest is at an end of its range, another valley is "
                "within the tie share, or every tariff is",
                "at": at_min,
                "scan": [_pass_row(k, x) for k, x in enumerate(scan, start=len(result.passes))],
            }
            if within is not None:
                # what the whole range's search reads, exactly as the headline's had it
                sens = [
                    {
                        "name": x.get("name"),
                        "tariff_usd_kwh": x.get("tariff_usd_kwh"),
                        "rule": x.get("rule"),
                    }
                    for x in (b9.get("tariffs") or {}).get("affordable_sensitivities") or []
                    if x.get("tariff_usd_kwh") is not None
                ]
                range_search = json.dumps(
                    {
                        "lo": lo,
                        "hi": hi,
                        "bound": bound,
                        "sensitivities": sens,
                        "priced_out": out_t is not None,
                        "headline_usd_kwh": within.best.tariff,
                        "scan_from": len(result.passes) + len(scan),
                        "passes": [_pass_state(x) for x in [*seen, *below]],
                    }
                ).encode()
            notes.append(
                "the search minimises the grant per connection, block 9's capital gap in "
                "present value with the operating subsidy's where the running costs are not "
                "covered, over the connections in year 5; the present value of the tariff "
                "shortfall on billed sales is shown beside it; the search runs on "
                "representative days like the passes, and the smallest is costed again on the "
                "full year"
            )
    affordable = None
    affordable_s = None
    headline_finance = None
    # the offer's own design for block 9's rate scenarios, kept whatever the switch
    offer_finance = financial_basis(
        inputs0 if inputs0 is not None else block9_inputs(state, lite=True)
    )
    if t_a is not None:
        if beside is None:
            affordable = {**at_offer, "same_as": "the offer"}
            headline_finance = offer_finance
        else:
            try:
                ps_a, b9a, _, affordable_s = beside.result()
                affordable = point(ps_a, b9a, float(t_a))
                headline_finance = financial_basis(block9_inputs(ps_a, lite=True))
            except PassFailed as exc:
                # the affordable tariff's pass is beside the verdict, never a reason to lose it
                affordable = {"tariff_usd_kwh": round(float(t_a), 5), "failed": str(exc)}
                notes.append(
                    "the affordable tariff's full-year pass could not compute (its point says why)"
                )
        rule = (b9.get("tariffs") or {}).get("affordable") or {}
        for k in (
            "basis",
            "share_of_offer",
            "offer_share",
            "target_share",
            "household",
            "consumption_usd_month",
            "consumption_lcu_month",
            "currency",
            "share_of_consumption",
            "package_kwh_year",
            "rule",
        ):
            affordable[k] = rule.get(k)
    else:
        notes.append(
            "no affordable tariff: block 3 gives neither the households' consumption nor a "
            "take-up at the offer to measure a tenth of the households against"
        )
    final_s = time.perf_counter() - t_final
    rows = [_pass_row(k, x) for k, x in enumerate(result.passes)]
    try:
        at_verdict[2]["preview"] = supply_preview(at_verdict[0])
    except (KeyError, ValueError, AttributeError):
        at_verdict[2]["preview"] = None
    out = base.model_copy(
        update={
            "status": status,
            "reason": reason,
            "message": message,
            "at_offer": at_offer,
            "fixed_point": fixed,
            "at_affordable": affordable,
            "passes": rows,
            "bracket": list(result.bracket) if result.bracket else None,
            "ceiling_usd_kwh": result.ceiling,
            "ceiling_basis": ceiling_basis,
            "verdict": verdict,
            "statement": statement,
            "least_subsidy": least,
            "verdict_supply": at_verdict[2],
            "notes": notes,
        }
    )
    # the detailed pass printed 22 where it ran; since 23 every run prints at least 23, and 24
    # is set where block 6 sized a hydro scheme (`_printed`)
    timings = {
        "loop_s": round(loop_s, 3),
        "final_s": round(final_s, 3),
        "total_s": round(time.perf_counter() - t_start, 3),
        "passes": len(result.passes) - 1,
        "pass_s": seconds,
        "affordable_s": None if affordable_s is None else round(affordable_s, 3),
    }
    if detailed_s is not None:
        timings["detailed_s"] = round(detailed_s, 3)
    files = {"timings.json": json.dumps(timings, sort_keys=True).encode()}
    if headline_finance is not None:
        files[BASIS_FILE] = headline_finance
    files[OFFER_FILE] = offer_finance
    if cost_covering is not None:
        files[COST_COVERING_FILE] = cost_covering
    if range_search is not None:
        files[RANGE_SEARCH] = range_search
    files.update(verdict_mgpy(at_verdict[0]))
    try:
        files[SUPPLY_LOAD] = supply_load(at_verdict[0], at_verdict[1])
    except (KeyError, ValueError, AttributeError) as exc:
        # beside the verdict, never a reason to lose it: MicroGridsPy says it has no load
        out.notes.append(f"the supply load for MicroGridsPy could not be written: {exc}")
    return BlockOutput(output=out, layers=layers, files=files)


# ------------------------------------------------------------ the whole range's smallest


class RangeResult(BaseModel):
    """The verdict's second line where price and uptake never meet: the whole range's smallest
    subsidy, searched and sized on the full year after the headline, so the page reads as a finished
    verdict first. `none` where there is no second line (price and uptake meet, no affordable tariff
    in the range, a run in fixed-offer mode or an infeasible loop), `failed` when the search could
    not compute (the verdict stands without it)."""

    site_id: str
    status: str  # computed, none, failed
    message: str | None = None
    unbounded: dict[str, Any] | None = None
    # the smallest subsidy at or below each sensitivity line's tariff
    sensitivities: list[dict[str, Any]] = Field(default_factory=list)
    # its facts for the words, as `statement.unbounded` held them
    statement: dict[str, Any] | None = None
    where: str | None = None
    # the curve's and the scan's points above the bound, which the headline's lack
    curve: list[dict[str, Any]] = Field(default_factory=list)
    scan: list[dict[str, Any]] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    # what a run prints: the step's version where its change reaches the run (a hydro
    # scheme block 6 sized), the version before it elsewhere, whose bytes it keeps (since
    # 23 the rows carry the grant, so that is 23)
    code_version: str = lp.OUTPUT_VERSION


def affordability_range(state: Any) -> Any:
    """The whole range's smallest subsidy, after the verdict: the grid's tariffs above the
    affordable tariff, the golden-section steps of the whole range's search and its smallest sized
    on the full year, from the passes the headline's search ran (`range_search.json`), so its
    numbers are the ones one search gave before. It waits for the pages' steps on both lenses (a
    background step)."""
    return _printed(state, _range(state))


def _range(state: Any) -> Any:
    from gisele.api.runner import BlockOutput, output_json

    site = state.card.site_id
    res = state.results.get("affordability")
    if (
        res is not None
        and (output_json(state, "affordability").get("infeasible") or {}).get("label") == NO_NETWORK
    ):
        # no network, so no headline and no second line: the label, printed where it reaches
        return BlockOutput(
            output=RangeResult(
                site_id=site,
                status="none",
                message=f"no second line: {NO_NETWORK}",
                code_version=lp.NO_NETWORK_OUTPUT_VERSION,
            )
        )
    data = None if res is None else res.files.get(RANGE_SEARCH)
    if data is None:
        return BlockOutput(
            output=RangeResult(
                site_id=site,
                status="none",
                message="no second line: the headline is the whole range's, or the loop "
                "gave no least-subsidy search",
            )
        )
    t0 = time.perf_counter()
    s = json.loads(data)
    _, params_in = _base(state)
    lpar = lp.loop_params(values(params_in))
    design = _Design(state)
    seconds: list[float] = [0.0]
    evaluate, evaluate_many = evaluators(state, design, seconds)
    passes = [
        lp.Pass(
            tariff=float(x["tariff"]),
            cost_reflective=x["cost_reflective"],
            share=float(x["share"]),
            info={"rule": x["rule"]} if x.get("rule") else {},
            subsidy=x["subsidy"],
            shortfall=x.get("shortfall"),
        )
        for x in s["passes"]
    ]
    lo, hi, bound = float(s["lo"]), float(s["hi"]), float(s["bound"])
    notes: list[str] = []
    sens_in = [x for x in s.get("sensitivities") or [] if x.get("tariff_usd_kwh") is not None]
    inside = [
        float(x["tariff_usd_kwh"])
        for x in sens_in
        if lo + lp.tolerance(lo, lpar) < float(x["tariff_usd_kwh"]) < hi - lp.tolerance(hi, lpar)
    ]
    try:
        full = lp.least_subsidy(
            evaluate, passes, lo, hi, lpar, evaluate_many=evaluate_many, extra=[bound, *inside]
        )
    except PassFailed as exc:
        return BlockOutput(
            output=RangeResult(
                site_id=site,
                status="failed",
                message=f"the whole range's search could not compute at {exc.step}: {exc.error}",
            )
        )
    if full is None:
        return BlockOutput(
            output=RangeResult(
                site_id=site, status="none", message="no tariff in the whole range counts"
            )
        )
    u_where = least_subsidy_where(full.end, bool(s["priced_out"]), False)
    unbounded: dict[str, Any] | None = None
    ub = full.best
    sizings = _Sizings(state, design, sizes_at_once(state))
    try:
        size_ub = abs(ub.tariff - float(s["headline_usd_kwh"])) > 1e-9
        if size_ub:
            sizings.start(ub.tariff)  # sized beside the lines' searches
        searched = _line_searches(evaluate, sens_in, [*passes, *full.scan], lo, hi, lpar, sizings)
        if size_ub:
            unbounded = _unbounded(sizings, full, ub, u_where, notes)
        sensitivities = _sensitivity_rows(sens_in, searched, hi, ub, unbounded, notes, sizings)
    finally:
        sizings.close()
    out = RangeResult(
        site_id=site,
        status="computed",
        unbounded=unbounded,
        sensitivities=sensitivities,
        statement=None
        if unbounded is None
        else {k: unbounded[k] for k in ("where", "tariff_usd_kwh", "end", "flat", "near_usd_kwh")},
        where=u_where,
        curve=[curve_row(x, lpar) for x in full.scan],
        scan=[_pass_row(k, x) for k, x in enumerate(full.scan, start=int(s["scan_from"]))],
        notes=notes,
    )
    timings = {
        "search_s": round(time.perf_counter() - t0, 3),
        "passes": len(full.scan),
        "pass_s": seconds,
    }
    return BlockOutput(
        output=out, files={"timings.json": json.dumps(timings, sort_keys=True).encode()}
    )


SIZE_AT_ONCE = True


def sizes_at_once(state: Any) -> bool:
    """Whether the whole range's full-year sizings run at once: not above block 0's warning on a
    site's buildings, `block0.buildings_warn` (8,000), where they run one after another. The rows
    are the same either way; only the memory and the time differ. A site whose count is unknown
    sizes them at once."""
    from gisele.core.block0.site import PARAMS as SITE_PARAMS

    if not SIZE_AT_ONCE:
        return False
    n = site_buildings(state)
    return n is None or n <= float(SITE_PARAMS["buildings_warn"].value)


def site_buildings(state: Any) -> int | None:
    """The site's buildings: the site card's count before the run, else block 2's."""
    from gisele.api.runner import output_json

    v = getattr(getattr(state.card, "buildings", None), "value", None)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(v)
    try:
        b2 = output_json(state, "block2")
    except KeyError:
        return None
    v = ((b2.get("summary") or {}).get("buildings") or {}).get("value")
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


class _Sizings:
    """The whole range's full-year sizings (its smallest and each sensitivity line's), each started
    on a thread of its own as soon as its tariff is known, so they run at once: block 6's programme
    over the year releases the interpreter, and three took 7.2 s at once against 19.3 s one after
    another. The same passes on the same inputs, read back in the step's order, so the same rows and
    notes. With `at_once` False each is sized when it is read, one after another."""

    def __init__(self, state: Any, design: Any, at_once: bool) -> None:
        self.state, self.design = state, design
        self.pool = (
            ThreadPoolExecutor(max_workers=4, thread_name_prefix="gisele-sizing")
            if at_once
            else None
        )
        self.started: dict[float, Future[dict[str, Any]]] = {}

    def _size(self, tariff: float) -> dict[str, Any]:
        ps, b9, _, _ = run_pass(self.state, self.design, tariff, final=True)
        return point(ps, b9, tariff)

    def start(self, tariff: float) -> None:
        key = round(tariff, 9)
        if self.pool is not None and key not in self.started:
            self.started[key] = self.pool.submit(self._size, tariff)

    def get(self, tariff: float) -> dict[str, Any]:
        """The full-year pass's point at `tariff`, or its `PassFailed`, as the pass raised."""
        fut = self.started.get(round(tariff, 9))
        return self._size(tariff) if fut is None else fut.result()

    def close(self) -> None:
        if self.pool is not None:
            self.pool.shutdown(wait=True, cancel_futures=True)


def _line_searches(
    evaluate: Any,
    sens: list[dict[str, Any]],
    passes: list[lp.Pass],
    lo: float,
    hi: float,
    lpar: Any,
    sizings: _Sizings,
) -> list[tuple[str, Any]]:
    """Each sensitivity line's search, one after another, its smallest's full-year sizing
    started as soon as it is known: below the range, failed (with the error), no tariff
    that counts, or the search."""
    out: list[tuple[str, Any]] = []
    for x in sens:
        t = float(x["tariff_usd_kwh"])
        if t <= lo + lp.tolerance(lo, lpar):
            out.append(("below", None))
            continue
        try:
            ls = lp.least_subsidy(evaluate, passes, lo, min(t, hi), lpar, grid=0, refine_ends=False)
        except PassFailed as exc:
            out.append(("failed", exc))
            continue
        if ls is None:
            out.append(("none", None))
            continue
        sizings.start(ls.best.tariff)
        out.append(("ok", ls))
    return out


def _sensitivity_rows(
    sens: list[dict[str, Any]],
    searched: list[tuple[str, Any]],
    hi: float,
    ub: lp.Pass,
    unbounded: dict[str, Any] | None,
    notes: list[str],
    sizings: _Sizings,
) -> list[dict[str, Any]]:
    """Read from the whole range's passes, a valley refined as the headline's is, and the smallest
    sized on the full year, once a tariff, the range's own smallest reused."""
    out: list[dict[str, Any]] = []
    sized: dict[float, dict[str, Any] | None] = {}
    if unbounded is not None:
        sized[round(ub.tariff, 9)] = unbounded.get("at")
    for x, (kind, ls) in zip(sens, searched, strict=True):
        t = float(x["tariff_usd_kwh"])
        row: dict[str, Any] = {
            "name": x.get("name"),
            "bound_usd_kwh": round(t, 5),
            "rule": x.get("rule"),
        }
        if kind == "below":
            row["status"] = "below the lowest tariff the loop runs"
            out.append(row)
            continue
        if kind == "failed":
            row["status"] = f"failed at {ls.step}: {ls.error}"
            out.append(row)
            continue
        if kind == "none":
            row["status"] = "no tariff at or below it counts"
            out.append(row)
            continue
        top = min(t, hi)
        best = ls.best
        key = round(best.tariff, 9)
        if key not in sized:
            try:
                sized[key] = sizings.get(best.tariff)
            except PassFailed as exc:
                sized[key] = None
                notes.append(f"the {x.get('name')} line's smallest could not be sized: {exc}")
        at = sized[key]
        row.update(
            {
                "status": "computed",
                "tariff_usd_kwh": round(best.tariff, 5),
                "at_bound": abs(best.tariff - top) <= 1e-9,
                "grant_per_connection_usd": None
                if at is None
                else at.get("grant_per_connection_usd"),
                "subsidy_pv_per_connection_usd": None
                if at is None
                else at.get("subsidy_pv_per_connection_usd"),
                "connection_share_p50": _r(best.share, 4),
                "grant_loop_usd": _r(best.subsidy, 2),
                "subsidy_loop_usd": _r(best.shortfall, 2),
                "end": ls.end,
                "flat": ls.flat,
                "above_range": t > hi,
            }
        )
        out.append(row)
    return out


def _unbounded(
    sizings: _Sizings, full: Any, ub: lp.Pass, u_where: str, notes: list[str]
) -> dict[str, Any]:
    """The whole range's smallest, sized on the full year, as the second line reads it."""
    try:
        at_u: dict[str, Any] | None = sizings.get(ub.tariff)
    except PassFailed as exc:
        at_u = None
        notes.append(f"the whole range's smallest could not be sized on the full year: {exc}")
    cr_u = None if at_u is None else at_u["cost_reflective_usd_kwh"]
    return {
        "tariff_usd_kwh": round(ub.tariff, 5),
        "grant_per_connection_usd": None if at_u is None else at_u.get("grant_per_connection_usd"),
        "subsidy_pv_per_connection_usd": None
        if at_u is None
        else at_u.get("subsidy_pv_per_connection_usd"),
        "gap_usd_kwh": _r(None if cr_u is None else cr_u - ub.tariff, 5),
        "cost_reflective_usd_kwh": cr_u,
        "grant_loop_usd": _r(ub.subsidy, 2),
        "subsidy_loop_usd": _r(ub.shortfall, 2),
        "gap_loop_usd_kwh": _r(ub.gap, 5),
        "connection_share_p50": _r(ub.share, 4),
        "where": u_where,
        "end": full.end,
        "second": None if full.second is None else _brief(full.second),
        "flat": full.flat,
        "near_usd_kwh": [round(full.near[0], 5), round(full.near[1], 5)],
        "at": at_u,
    }


def with_range(
    aff: dict[str, Any], rng: dict[str, Any] | None, status: str | None = None
) -> dict[str, Any]:
    """`least_subsidy.range` then says `done`, or `pending` until the step lands, `failed` when it
    could not compute (its step's `status` failed, or its output says so), `none` when it found
    nothing."""
    ls = aff.get("least_subsidy")
    if not isinstance(ls, dict) or ls.get("range") is None:
        return aff
    got = (rng or {}).get("status")
    if got != "computed":
        state = (
            "failed"
            if status == "failed" or got == "failed"
            else "none"
            if got == "none"
            else "pending"
        )
        return {
            **aff,
            "least_subsidy": {**ls, "range": state, "range_message": (rng or {}).get("message")},
        }
    assert rng is not None
    curve = sorted(
        [*(ls.get("curve") or []), *(rng.get("curve") or [])],
        key=lambda r: float(r["tariff_usd_kwh"]),
    )
    st = aff.get("statement")
    # the headline's step can only say why no tariff covers cost; the whole range's step
    # knows where its smallest sits (an output from before `where` has it in `unbounded`)
    where = rng.get("where") or (rng.get("unbounded") or {}).get("where")
    words = {"verdict": least_subsidy_headline(str(where))} if where else {}
    return {
        **aff,
        **words,
        "least_subsidy": {
            **ls,
            "range": "done",
            "unbounded": rng.get("unbounded"),
            "sensitivities": rng.get("sensitivities") or [],
            "curve": curve,
            "scan": [*(ls.get("scan") or []), *(rng.get("scan") or [])],
        },
        "statement": {**st, "unbounded": rng.get("statement")} if isinstance(st, dict) else st,
    }
