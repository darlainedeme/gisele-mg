"""MicroGridsPy as a step of the run: `block6_mgpy`, once per lens, after the affordability loop, at
the tariff its verdict reports.

The loop writes the load the supply serves at that tariff (`supply_load.parquet`: the meters' P50
load by year and block 7's losses on top) and block 6's full-year sizing there
(`verdict_supply.preview`), so MicroGridsPy sizes on exactly what the preview LP sized on and the
agreement test compares like with like. The solve runs in a worker process of the run worker on the
hosted profile, where the whole run is computed away from the API container (nothing a run computes
blocks the page), and in a worker process of the server locally, so the run's threads never wait on
its GIL.
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import replace
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

_POOL: ProcessPoolExecutor | None = None
# how many steps below the run's own process the solves run (GISELE_MGPY_NICE): they start at the
# pages beside the whole range's two searches, on the run worker's 4 cores, and the verdict's second
# line waited on them, 25 to 40 s after the pages since the freeze. Below it, a solve still takes
# every core the searches leave idle
MGPY_NICE = 10
# a batch run's step when the batch leaves its site on block 6's quick sizing
OFF = (
    "MicroGridsPy is off for this batch run: the quick sizing stands; the batch's shortlist runs it"
)
# a run on the MicroGridsPy engine with the wind reading on: the engine gate (`runner.size_supply`)
# keeps its loop on block 6's LP, so the loop keeps no MicroGridsPy sizing, and the re-cost runs
# only on a run on block 6's LP (the methods record and the step say the same)
WIND_ENGINE_GATE = (
    "MicroGridsPy is not run on this engine with the Study options switch Wind reading on: "
    "the loop ran on block 6's LP, since MicroGridsPy carries the preview's wind only as one "
    "fixed mix, so the loop kept no MicroGridsPy sizing. MicroGridsPy's re-cost with wind runs "
    "on a run on block 6's LP"
)
# a run on the MicroGridsPy engine with the hydro reading on: the engine gate keeps its loop on
# block 6's LP, as with wind, so the loop keeps no MicroGridsPy sizing; the re-cost carrying the
# held scheme runs on a run on block 6's LP
HYDRO_ENGINE_GATE = (
    "MicroGridsPy is not run on this engine with the Study options switch Hydro reading on: "
    "the loop ran on block 6's LP, which chooses and holds the confirmed scheme, so the loop "
    "kept no MicroGridsPy sizing. MicroGridsPy's re-cost carrying the held scheme runs on a run "
    "on block 6's LP"
)
# With a held scheme the re-cost stands as the verdict's sizing only when MicroGridsPy's plant
# passes the checks block 6's sizing imposes; a cost inside the agreement band does not make the two
# sizings equally reliable
FLOOR_DIAGNOSTIC = (
    "MicroGridsPy's re-cost is a diagnostic only: {why}. The quick sizing holds the floor, so its "
    "figures stand"
)
HYDRO_DIAGNOSTIC = (
    "MicroGridsPy's re-cost with the held hydro scheme is a diagnostic only: {why}. A cost "
    "inside the agreement band does not make the two sizings equally reliable, so the "
    "quick sizing's figures stand"
)
# withheld when the run holds a hydro scheme (`inp.hydro`), not for the reading alone: the
# reading is on by default, and a run with no scheme is offered the re-run
HYDRO_NO_RERUN = (
    "The detailed sizing isn't offered as a re-run here: this run holds a hydro scheme, which "
    "the quick sizing chooses and holds, so the loop stays on the quick sizing. The detailed "
    "sizing above still re-costs the verdict's point with the same scheme."
)
SOURCES_NO_RERUN = (
    "The detailed sizing isn't offered as a re-run here: this run includes wind or biomass, "
    "which the detailed sizing can't yet size on its own, so the loop stays on the quick "
    "sizing. The detailed sizing above still re-costs the verdict's point with the same "
    "machines and units."
)


# the readings a re-run on MicroGridsPy turns off where they sized nothing: with one on, the loop
# stays on the quick sizing
READINGS_OFF = {
    "block5.wind_option": False,
    "block5.biomass_option": False,
    "block5.hydro_option": False,
}


def rerun_offer(inp: Any, flips: bool) -> dict[str, Any]:
    """The verdict's re-run on MicroGridsPy: offered only when the outcome turns and no
    hydro scheme, wind or biomass is in the run; otherwise the reason it is not offered.

    With `mgpy.sources` "joint" it reads what the plant has, not what the run looked for: the
    biomass reading is on in every run, so the offer was never made."""
    if not flips:
        return {"rerun": None}
    if inp.hydro is not None:
        return {"rerun": None, "rerun_note": HYDRO_NO_RERUN}
    if joint_on(getattr(inp, "assumptions", None)):
        held = (getattr(inp, "biomass_held_kw", None) or {}).values()
        if inp.wind is not None or any(float(kw) > 0 for kw in held):
            return {"rerun": None, "rerun_note": SOURCES_NO_RERUN}
        return {"rerun": {"supply_engine": "mgpy", "assumptions": dict(READINGS_OFF)}}
    if inp.wind is not None or getattr(inp, "biomass", None) is not None:
        return {"rerun": None, "rerun_note": SOURCES_NO_RERUN}
    return {"rerun": {"supply_engine": "mgpy"}}


def joint_switches_on(assumptions: Any) -> bool:
    """Whether any of the joint sizing's switches is on, by default or by hand: the run prints its
    version (`mgpy_bridge.JOINT_OUTPUT_VERSION`)."""
    from gisele.core.block6.mgpy_bridge import PARAMS as PM
    from gisele.core.params import resolve, values

    p = values(resolve(PM, assumptions, "mgpy"))
    return bool(
        p["sources"] == "joint"
        or p["signed_salvage"]
        or p["cap_final_year"]
        or p["steps_when_built"]
    )


def joint_on(assumptions: Any) -> bool:
    """Whether MicroGridsPy chooses every source at the verdict's point."""
    from gisele.core.block6.mgpy_bridge import PARAMS as PM
    from gisele.core.params import resolve

    return bool(resolve(PM, assumptions, "mgpy")["sources"].value == "joint")


def joint_sources(state: Any, inp: Any) -> Any:
    """What MicroGridsPy may choose from at the verdict's point: the wind classes block 5 passed at
    the plot, the biomass fuels (`inp.biomass`), the hydro scheme block 6's run holds, and the
    choice block 6 made. None with the switch off, or where block 6 chose no whole units to set
    beside it."""
    from gisele.api.runner import wind_inputs
    from gisele.core.block6 import wind_supply as ws
    from gisele.core.block6.mgpy_bridge import biomass_types, mix_classes
    from gisele.core.block6.mgpy_joint import Choice, JointSources

    if not joint_on(inp.assumptions):
        return None
    fuels = [f for _, f in biomass_types(inp)]
    if (fuels and inp.biomass_held_kw is None) or (
        inp.wind is not None and inp.wind.held_kw is None
    ):
        return None
    wi = wind_inputs(state)
    p6 = inp.block6
    wind = []
    for c in () if wi is None or wi.default is None else wi.default.classes:
        mix = mix_classes(
            (c,),
            {c.name: 1.0},
            usd_kw=ws.class_price_usd_kw(c.rated_kw, p6),
            om_share=float(p6["wind_om_share"]),
            life_years=float(p6["wind_life_years"]),
            max_kw=float(p6["wind_max_kw"]),
        )
        if mix is not None:
            wind.append(replace(mix, price_installed=True))
    units = inp.biomass_held_kw or {}
    return JointSources(
        wind=tuple(wind),
        hydro=() if inp.hydro is None else (inp.hydro,),
        staged=Choice(
            wind_class="" if inp.wind is None else inp.wind.largest_class,
            wind_units=0 if inp.wind is None else int(inp.wind.units),
            biomass=tuple((f.pool, float(units.get(f.pool, 0.0))) for f in fuels),
            reach=None if inp.hydro is None else inp.hydro.reach_id,
        ),
    )


def joint_wind_record(state: Any, inp: Any) -> Any:
    """Block 6's wind record with the joint search's machines as its default case, which block 8
    prices and the page shows; None where the plant has none."""
    from gisele.api.runner import output_json

    if inp.wind is None:
        return None
    rec = dict(output_json(state, "block6").get("wind") or {})
    rec["default"] = {
        **dict(rec.get("default") or {}),
        "placement": "plot",
        "kw": round(float(inp.wind.held_kw or 0.0), 3),
        "units": int(inp.wind.units),
        "turbine_class": inp.wind.largest_class,
        "rated_kw": inp.wind.largest_rated_kw,
        "price_usd_kw": round(float(inp.wind.usd_kw), 2),
        "status": "built",
        "note": "chosen by MicroGridsPy with every other source",
    }
    return rec


def _pool() -> ProcessPoolExecutor:
    """Worker processes for MicroGridsPy's solves, two so a run's lenses solve side by
    side as they do on separate machines: a solve holds its process's GIL while Pyomo builds
    the model, which the run's other steps must not wait on (GISELE_MGPY_WORKERS). They
    run `MGPY_NICE` steps below the run's process, so the run's own steps win the cores."""
    global _POOL
    if _POOL is None:
        import atexit

        from gisele.api.pools import spawn_pool_below

        _POOL = spawn_pool_below(
            max(1, int(os.environ.get("GISELE_MGPY_WORKERS", "2"))),
            int(os.environ.get("GISELE_MGPY_NICE", str(MGPY_NICE))),
        )
        atexit.register(_close_pool)
    return _POOL


def _close_pool() -> None:
    global _POOL
    if _POOL is not None:
        from gisele.api.pools import close_pool

        close_pool(_POOL)
        _POOL = None


def _solve_local(pl: dict[str, Any]) -> dict[str, Any]:
    from gisele.core.block6.mgpy_bridge import solve_payload

    return solve_payload(pl)


# set by the run worker (`gisele.api.worker`): the run is computed in that container, and
# the timings name it
WHERE_ENV = "GISELE_MGPY_WHERE"


def solver(how: dict[str, Any]) -> Any:
    """Where the solve runs: a worker process of the process computing the run, the run
    worker's container on the hosted profile, the server's locally. Two solves at once in
    one process would share Pyomo's capture of the output (the two lenses, or the loop's
    pass and the affordable pass beside it on the MicroGridsPy engine), so each has a
    process of its own. GISELE_MGPY_INLINE=1 runs it in this process, for tests. `how`
    records which ran."""

    def run(pl: dict[str, Any]) -> dict[str, Any]:
        if os.environ.get("GISELE_MGPY_INLINE") == "1":
            how["where"] = "the API process"
            return _solve_local(pl)
        how["where"] = os.environ.get(WHERE_ENV) or "a worker process"
        try:
            return _pool().submit(_solve_local, pl).result()
        except BrokenProcessPool:
            # a worker that died (out of memory, say) breaks its pool for good: the next
            # solve starts a new one
            _close_pool()
            raise

    return run


# the loop's passes on MicroGridsPy size on a coarser reduced year, as the preview's
# passes size on its representative days; the verdict's point and the affordable tariff
# too (run_pass sizes them lite); only the run's own pass at the offer on the full settings
PASS_SETTINGS = {"representative_days": 12, "reduced_year_days": 36}
# MicroGridsPy's result beside its block-6-shaped output (the MicroGridsPy engine)
RESULT_FILE = "mgpy_result.json"
# a move beyond this share in NPC, lifetime cost or gap per connection shows a banner
BANNER_SHARE = 0.03
# the verdict's point on MicroGridsPy's sizing, in full, beside its output: what the
# supply, costs and business pages render once it is done (one sizing per page)
VERDICT_FILES = {
    "block6": "verdict_block6.json",
    "block8": "verdict_block8.json",
    "block9": "verdict_block9.json",
}
VERDICT_ANNUAL = "verdict_block9_annual.parquet"


def _by_year(table: pa.Table, column: str) -> dict[int, np.ndarray]:
    years = table["year"].to_numpy()
    values = table[column].to_numpy().astype(np.float64)
    return {int(y): values[years == y] for y in sorted(set(years.tolist()))}


def _settings(edits: dict[str, Any], lite: bool) -> dict[str, Any]:
    """MicroGridsPy's settings: the user's, and on a loop pass at most the pass's coarser
    reduced year."""
    from gisele.core.block6.mgpy_bridge import PARAMS as PM
    from gisele.core.params import resolve, values

    if not lite:
        return dict(edits)
    now = values(resolve(PM, edits, "mgpy"))
    out = dict(edits)
    for name, cap in PASS_SETTINGS.items():
        out[f"mgpy.{name}"] = min(int(now[name]), cap)
    return out


def mgpy_inputs(
    state: Any,
    load_by_year: dict[int, np.ndarray],
    losses_by_year: dict[int, np.ndarray] | None,
    *,
    tariff: dict[str, Any],
    preview: dict[str, Any] | None = None,
    lite: bool = False,
    power_floor_by_year: dict[int, float] | None = None,
    wind: Any = None,
    biomass: Any = None,
    wind_dropped: Any = None,
    hydro: Any = None,
    biomass_held_kw: dict[str, float] | None = None,
) -> Any:
    """MicroGridsPy's inputs from the run: the load it serves, block 5's typical PV year, block 8's
    catalogue, the pump price, the lens's rate and block 6's parameters, and the power floor its
    sizing is checked against; with `wind`, block 6's default-case wind as its second source
    (`wind_mix`), and with `wind_dropped` the verdict's wind it could not carry (`recost_wind`);
    with `biomass`, block 5's biomass reading as block 6 sizes it (`runner.biomass_inputs`), each
    fuel's genset a generator type of its own, and with `biomass_held_kw` held at block 6's whole
    units (`biomass_units_held`)."""
    from gisele.api.runner import (
        cost_catalogue,
        diesel_price,
        resource_series,
        run_discount_rate,
        safety_margin,
    )
    from gisele.core import finance
    from gisele.core.block6.mgpy_bridge import MgpyInputs
    from gisele.core.block6.supply import PARAMS as P6
    from gisele.core.params import resolve, values

    series = resource_series(state)
    return MgpyInputs(
        site_id=state.card.site_id,
        load_by_year=load_by_year,
        losses_by_year=losses_by_year,
        pv_per_kwp=series.get("typical", np.zeros(8760)),
        catalogue=cost_catalogue(state),
        diesel_usd_l=diesel_price(state),
        discount_rate=run_discount_rate(state),
        block6=values(resolve(P6, state.params.for_block("block6"), "block6")),
        project_years=finance.project_years(state.params.for_block("finance")),
        config=state.params.supply,
        preview=preview,
        tariff=tariff,
        # the calendar MicroGridsPy dates its tables by: the run's as-of year, 2026 otherwise
        start_year=int(state.params.as_of_year or 2026),
        assumptions=_settings(state.params.for_block("mgpy"), lite),
        asset_ageing=state.params.for_block("ws05"),
        safety_margin=safety_margin(state),
        power_floor_by_year=power_floor_by_year,
        wind=wind,
        biomass=biomass,
        wind_dropped=wind_dropped,
        hydro=hydro,
        biomass_held_kw=biomass_held_kw,
    )


def biomass_units_held(state: Any) -> dict[str, float] | None:
    """The whole biomass units the run's block 6 chose, each pool's kWe, 0 for none built, so
    MicroGridsPy sizes the same choice; None when block 6 ran no whole-unit biomass search (the
    biomass reading off, no fuel, or `block6.biomass_units` off)."""
    from gisele.api.runner import output_json

    units = ((output_json(state, "block6").get("biomass") or {}).get("units")) or {}
    chosen = units.get("chosen") if isinstance(units, dict) else None
    if not isinstance(chosen, dict):
        return None
    return {str(pool): float(kw or 0.0) for pool, kw in chosen.items()}


def hydro_held(state: Any) -> Any:
    """The hydro scheme the run's block 6 holds, as MicroGridsPy carries it: block 5's scheme's
    available power each hour at its unrounded rating, and block 6's held column's NPC (its bill and
    tie line). None with no scheme in the run's sizing. Where block 6 holds a scheme that can't be
    rebuilt here, the reason as a string, so the re-cost says it is unavailable rather than sizing
    without it."""
    from gisele.api.runner import hydro_inputs, output_json
    from gisele.core.block6 import hydro_supply as hs
    from gisele.core.block6 import tie as tl
    from gisele.core.block6.mgpy_bridge import HydroHeld

    record = output_json(state, "block6").get("hydro") or {}
    reach = record.get("run_sizing")
    if reach is None:
        return None
    run = record.get("run") or {}
    hi = hydro_inputs(state)
    why = None
    scheme = None
    if not run or "column_npc_usd" not in run:
        why = "block 6's record names it but carries no held scheme's cost"
    elif hi is None:
        why = "the hydro reading is not on block 5's output for this run"
    else:
        scheme = next((s for s in hi.schemes if s.reach_id == int(reach)), None)
        if scheme is None:
            why = "it is no longer among block 5's schemes"
    if scheme is None:
        return f"block 6 holds hydro scheme {reach}, which can't be rebuilt: {why}"
    # E7: the power arriving at the mini-grid power house after the tie, as block 6 sized the run on
    # it; a record from before the tie method carries no electrics and gives the terminals' power,
    # as it was sized then
    electrics = (run.get("tie_line") or {}).get("electrics")
    available = scheme.available_kw
    if isinstance(electrics, dict):
        sent = tl.deliver(scheme.available_kw, electrics)
        if sent["status"] != tl.PASSED:
            return (
                f"block 6 holds hydro scheme {reach}, whose tie to the power house no longer "
                f"carries it: {sent.get('binding')} binds"
            )
        available = tuple(float(x) for x in sent["receive"])
    try:
        # block 6's per-kW profile times the rating: the scheme's kW each hour, as held
        prof = hs.hourly_profile(available, scheme.rating_kw) * scheme.rating_kw
    except ValueError as e:
        return f"block 6 holds hydro scheme {reach}, whose available power can't be read: {e}"
    return HydroHeld(
        reach_id=scheme.reach_id,
        rating_kw=float(scheme.rating_kw),
        available_kw=prof,
        column_npc_usd=float(run["column_npc_usd"]),
        record=record,
    )


def floor_diagnostic(result: Any) -> str | None:
    """Why MicroGridsPy's re-cost is a diagnostic only when the power floor is enforced on every
    run: its plant still falls short of the floor, or None."""
    floor = dict(getattr(result, "power_floor", None) or {})
    if floor.get("status") != "fail":
        return None
    return (
        f"its plant falls {float(floor.get('shortfall_kw') or 0.0):,.1f} kW short of the power "
        f"floor at step {floor.get('worst_step')}, which every run now carries"
    )


def hydro_diagnostic(result: Any) -> str | None:
    """Why MicroGridsPy's re-cost carrying a held scheme is a diagnostic only, or None: its plant
    fails the power floor block 6 imposes (the switch on), or its final year leaves more unserved
    energy than the cap."""
    floor = dict(getattr(result, "power_floor", None) or {})
    fy = dict(getattr(result, "final_year", None) or {})
    why: list[str] = []
    if floor.get("status") == "fail" and floor.get("switch"):
        why.append(
            f"its plant falls {float(floor.get('shortfall_kw') or 0.0):,.1f} kW short of the "
            f"power floor at step {floor.get('worst_step')}, which block 6's sizing imposes"
        )
    if fy.get("within_cap") is False:
        why.append("its final year leaves more unserved energy than the cap")
    return "; ".join(why) or None


def wind_mix(state: Any) -> Any:
    """Block 6's default-case wind as one MicroGridsPy source: the kW-weighted mix of the classes
    the run's block 6 sized at the plot (`mgpy_bridge.mix_classes`), each one's output per kW the
    curve block 6 sized it on (`runner.wind_inputs`), at the catalogue's wind_small price with block
    6's O&M share, life and cap."""
    from gisele.api.runner import cost_catalogue, output_json, wind_inputs
    from gisele.core.block6.mgpy_bridge import mix_classes
    from gisele.core.block6.supply import PARAMS as P6
    from gisele.core.params import resolve, values

    wi = wind_inputs(state)
    if wi is None or wi.default is None:
        return None
    record = (output_json(state, "block6").get("wind") or {}).get("default") or {}
    sized = {
        str(c.get("turbine_class")): float(c.get("kw") or 0.0)
        for c in record.get("classes") or []
        if isinstance(c, dict)
    }
    if not any(kw > 1e-6 for kw in sized.values()):
        return None
    p6 = values(resolve(P6, state.params.for_block("block6"), "block6"))
    costs = output_json(state, "block6").get("unit_costs") or {}
    price = (costs.get("wind_usd_kw") or {}).get("value")
    installed = bool((costs.get("wind_price_installed") or {}).get("value"))
    mix = mix_classes(
        wi.default.classes,
        sized,
        usd_kw=(
            float(price)
            if price is not None
            else float(cost_catalogue(state)["wind_small"].value("central"))
        ),
        om_share=float(p6["wind_om_share"]),
        life_years=float(p6["wind_life_years"]),
        max_kw=float(p6["wind_max_kw"]),
    )
    if mix is None or record.get("units") is None:
        return mix
    # Block 6's whole machines, held at their kW at every step, at the class price block 6 bought
    # them at, so both engines size the same choice
    return replace(
        mix,
        held_kw=float(record.get("kw") or 0.0),
        units=int(record["units"]),
        price_installed=installed,
    )


def recost_wind(state: Any, verdict: dict[str, Any]) -> tuple[Any, Any]:
    """The wind MicroGridsPy's re-cost carries: the mix (`wind_mix`) when the verdict pass's preview
    sized wind, and None otherwise. The gate reads the verdict pass's preview and the mix the
    offer's block 6, which can differ: with wind at the verdict and no class sized at the offer
    there is no mix, and the second value, a `WindDropped`, says so, so the PV-only re-cost carries
    a named note and a row in its agreement table. (None, None) with no wind at the verdict."""
    from gisele.api.runner import output_json
    from gisele.core.block6.mgpy_bridge import WindDropped

    at_verdict = float((verdict.get("preview") or {}).get("wind_kw") or 0.0)
    if at_verdict <= 1e-6:
        return None, None
    mix = wind_mix(state)
    if mix is not None:
        return mix, None
    size = (output_json(state, "block6").get("sizes") or {}).get("wind_kw")
    at_offer = float((size.get("value") if isinstance(size, dict) else size) or 0.0)
    return None, WindDropped(verdict_wind_kw=round(at_verdict, 3), offer_wind_kw=round(at_offer, 3))


def preview_floors(preview: dict[str, Any] | None) -> dict[int, float] | None:
    """Block 6's power floor each year at the verdict's point, from the preview LP's sizing there
    (`affordability.supply_preview`): the floor MicroGridsPy's sizing is checked against, on the
    same load. None when the preview has none."""
    got = (preview or {}).get("power_floor_by_year")
    if not isinstance(got, dict) or not got:
        return None
    return {int(y): float(v) for y, v in got.items()}


def _loss_view(
    load: dict[int, np.ndarray],
    losses: dict[int, np.ndarray] | None,
    info: dict[str, Any],
    margin: float = 0.0,
) -> dict[str, Any]:
    """Block 6's network-loss fields for MicroGridsPy's supply: the losses' share of what
    it serves in the largest year (the meters', block 3's safety margin on them when block
    6's switch is on, and the losses), and the peak the losses scale to."""
    if not losses or not load:
        return {}
    year = max(load, key=lambda y: float(load[y].sum()))
    lost = float(np.sum(losses.get(year, 0.0)))
    served = float(load[year].sum()) * (1.0 + margin) + lost
    return {
        "share": {"value": round(lost / served, 6) if served > 0 else 0.0, "unit": "share"},
        "reference_peak_kw": {"value": info.get("reference_peak_kw"), "unit": "kW"},
        "no_load_kw": {"value": info.get("no_load_kw"), "unit": "kW"},
    }


def mgpy_supply(
    state: Any,
    resolution: str = "full",
    lite: bool = False,
    loss_reference_kw: float | None = None,
    with_losses: bool = True,
) -> Any:
    """Block 6's output on the MicroGridsPy engine (the loop re-run on MicroGridsPy):
    MicroGridsPy sizes the served load and block 7's losses, and its result goes into
    block 6's shape for blocks 8 and 9 and the loop. A solve that fails fails the step, or
    the pass, which the loop then names."""
    from dataclasses import replace

    from gisele.api.runner import BlockOutput, _Raw, floor_inputs, network_losses, served_load
    from gisele.core import canonical
    from gisele.core.block6.mgpy_bridge import as_block6, run_mgpy, served_by_year
    from gisele.core.block6.supply import margin_share, night_hours, power_floors, with_uplift

    years, total = served_load(state)
    load = {int(y): total[years == y] for y in sorted(set(years.tolist()))}
    if not load or max(float(v.sum()) for v in load.values()) <= 0:
        # no load to serve on any engine: block 6's own answer, as the preview gives it
        from gisele.api.runner import _block6

        return _block6(state, resolution, lite, loss_reference_kw, with_losses)
    losses, info = (
        network_losses(state, years, total, loss_reference_kw) if with_losses else (None, {})
    )
    inp = mgpy_inputs(
        state,
        load,
        losses,
        tariff={"kind": "sizing", "rule": "the run's supply on the MicroGridsPy engine"},
        lite=lite or resolution == "representative",
    )
    # block 6's power floor on the load MicroGridsPy serves, its sizing checked against it
    given = with_uplift(floor_inputs(state), bool(inp.block6.get("power_floor_coincidence")))
    floors = power_floors(
        served_by_year(inp), margin_share(inp.safety_margin), given, night_hours(inp.pv_per_kwp)
    )
    inp = replace(inp, power_floor_by_year={y: f.floor_kw for y, f in floors.items()})
    how: dict[str, Any] = {}
    result, files = run_mgpy(inp, solver(how))
    if result.status != "computed":
        raise RuntimeError(result.message or "MicroGridsPy could not size the supply")
    design_year = max(load, key=lambda y: float(load[y].sum())) if load else None
    out = as_block6(
        result,
        inp,
        design_year=design_year,
        network_losses=_loss_view(load, losses, info, margin_share(inp.safety_margin)),
    )
    result.solve.pop("timings_s", None)
    files[RESULT_FILE] = canonical.canonical_json(result)
    return BlockOutput(output=_Raw(out), files=files)


# ------------------------------------------------------------------ the verdict, costed again

# the figures compared at the verdict's point: (key, label, unit, path, banner)
COMPARED: tuple[tuple[str, str, str, tuple[str, ...], bool], ...] = (
    # block 6's cost of the generation system only (PV, battery, inverters, generator, fuel
    # and O&M, replacements and salvage); the network and the connections are block 8's
    (
        "npc_usd",
        "Net present cost of the generation system (PV, battery, generator, fuel and O&M; "
        "network and connections excluded)",
        "USD",
        ("supply", "npc_usd"),
        True,
    ),
    (
        "lifetime_cost_usd",
        "Lifetime cost (capital, operating and replacement, present value)",
        "USD",
        ("lifetime_cost_usd",),
        True,
    ),
    (
        "gap_per_connection_usd",
        "Capital gap per connection",
        "USD",
        ("gap", "capital", "per_connection_usd"),
        True,
    ),
    # the headline: the grant per connection, block 9's capital gap with the operating subsidy where
    # the running costs are not covered, present value
    (
        "grant_per_connection_usd",
        "Grant per connection (present value)",
        "USD",
        ("grant_per_connection_usd",),
        True,
    ),
    # beside it, never called a grant, a subsidy or a funding need
    (
        "subsidy_pv_per_connection_usd",
        "The present value of the tariff shortfall on billed sales, per connection",
        "USD",
        ("subsidy_pv_per_connection_usd",),
        False,
    ),
    (
        "cost_reflective_usd_kwh",
        "Cost-reflective tariff",
        "USD/kWh",
        ("cost_reflective_usd_kwh",),
        False,
    ),
    ("pv_kwp", "PV", "kWp", ("supply", "pv_kwp"), False),
    ("battery_kwh", "Battery, usable", "kWh", ("supply", "battery_kwh"), False),
    ("genset_kw", "Generator", "kW", ("supply", "genset_kw"), False),
    ("capex_usd", "Capital cost", "USD", ("costs", "capex_usd"), False),
    (
        "cost_per_connection_usd",
        "Cost per connection",
        "USD",
        ("costs", "cost_per_connection_usd"),
        False,
    ),
    ("lcoe_usd_kwh", "Generation cost", "USD/kWh", ("supply", "lcoe_usd_kwh"), False),
)


def _at(o: Any, path: tuple[str, ...]) -> float | None:
    for k in path:
        o = o.get(k) if isinstance(o, dict) else None
    return float(o) if isinstance(o, (int, float)) and not isinstance(o, bool) else None


def compare(preview: dict[str, Any], mgpy: dict[str, Any]) -> list[dict[str, Any]]:
    """The verdict's figures on both sizings, with the relative change and whether it
    moves beyond the banner's share (NPC, lifetime cost and gap per connection)."""
    rows = []
    for key, label, unit, path, banner in COMPARED:
        a, b = _at(preview, path), _at(mgpy, path)
        change: float | None = None
        over = False
        if a is not None and b is not None:
            if abs(a) > 1e-9:
                change = round((b - a) / abs(a), 5)
                over = abs(change) > BANNER_SHARE
            else:
                over = abs(b) > 1e-6  # from nothing to something
        rows.append(
            {
                "key": key,
                "quantity": label,
                "unit": unit,
                "preview": a,
                "mgpy": b,
                "change": change,
                "over_banner_share": bool(over and banner),
                "banner_test": banner,
            }
        )
    return rows


def covered(status: str | None, reason: str | None, cr: float | None, t: float, tol: float) -> bool:
    """Whether price and uptake meet at the verdict's point: the loop's fixed point does,
    a tariff that covers the cost everywhere does, never meeting does not; in fixed-offer
    mode, whether the offer covers the cost."""
    if status == "fixed_point":
        return True
    if status == "never_meet":
        return reason == "below_floor"
    return cr is not None and cr <= t + tol


def costed_on(
    state: Any, result: Any, inp: Any, t: float, on: Any = "pass"
) -> tuple[Any, Any, Any, dict[str, Any]]:
    """A point costed on MicroGridsPy's sizing at the tariff `t`: its result as block 6's
    output, the pass at `t` with that supply (the run's own state at the offer when `on` is
    "run"), block 9 in full there and the point. The verdict's re-cost and MicroGridsPy's
    pass both cost their point this way."""
    from gisele.api.affordability import _Design, _json, point_with_grant, run_pass
    from gisele.api.runner import BlockOutput, _block8, _block9, _Raw, output_json
    from gisele.core.block6.mgpy_bridge import as_block6, served_by_year

    served = served_by_year(inp)
    losses = inp.losses_by_year or {}
    last = max(served) if served else None
    share = (
        float(np.sum(losses.get(last, 0.0))) / float(served[last].sum())
        if last is not None and float(served[last].sum()) > 0
        else 0.0
    )
    b6_run = output_json(state, "block6")
    adapted = as_block6(
        result,
        inp,
        design_year=b6_run.get("design_year"),
        network_losses={"share": {"value": round(share, 6), "unit": "share"}},
        # Block 6's wind record kept in its shape on the swapped page
        wind_record=inp.wind_record or b6_run.get("wind"),
        # and its hydro record, whose held scheme block 8 prices
        hydro_record=b6_run.get("hydro") if inp.hydro is not None else None,
    )

    def supply(ps: Any, *_: Any, **__: Any) -> Any:
        return BlockOutput(output=_Raw(adapted))

    if on == "run":
        # the verdict is the run's own state at the offer: its blocks 8 and 9 again
        ps = replace(state, results=dict(state.results), keys=dict(state.keys), futures={})
        ps.results["block6"] = supply(ps)
        ps.results["block8"] = _block8(ps)
    else:
        ps, _, _, _ = run_pass(state, _Design(state), t, final=True, supply=supply)
    # block 9 in full at the point (the loop's passes run it lite), with its cash flows, and the
    # grant per connection at it, block 9's split on MicroGridsPy's sizing
    b9_out = _block9(ps)
    mg = point_with_grant(ps, _json(b9_out.output), t)
    return adapted, ps, b9_out, mg


def recost(
    state: Any, result: Any, inp: Any, aff: dict[str, Any], verdict: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, bytes]]:
    """The verdict's point costed again on MicroGridsPy's sizing: the same pass as the loop's final
    one, its supply MicroGridsPy's, then blocks 8 and 9 in full; the figures beside the preview's,
    the banner when NPC, lifetime cost or gap per connection moves by more than 3% or the outcome
    turns, and the loop re-run on MicroGridsPy offered when it does. Nothing re-runs by itself.
    Returns the comparison and the files of blocks 6, 8 and 9 at the point, which the pages render
    once it is done, every number from one sizing."""
    from gisele.api.affordability import _base
    from gisele.api.runner import _Raw
    from gisele.core import canonical
    from gisele.core.block9 import loop as lp

    kind = str(verdict.get("kind"))
    t = float(verdict["tariff_usd_kwh"])
    adapted, ps, b9_out, mg = costed_on(state, result, inp, t, on=verdict.get("on"))
    files = {
        VERDICT_FILES["block6"]: canonical.canonical_json(_Raw(adapted)),
        VERDICT_FILES["block8"]: canonical.canonical_json(ps.results["block8"].output),
        VERDICT_FILES["block9"]: canonical.canonical_json(b9_out.output),
    }
    if "annual.parquet" in b9_out.files:
        files[VERDICT_ANNUAL] = b9_out.files["annual.parquet"]
    pv = {
        "fixed_point": aff.get("fixed_point"),
        "least_subsidy": (aff.get("least_subsidy") or {}).get("at"),
        "least_gap": (aff.get("least_gap") or {}).get("at"),
        "offer": aff.get("at_offer"),
    }.get(kind) or {}
    rows = compare(pv, mg)
    _, params_in = _base(state)
    from gisele.core.params import values

    tol = lp.tolerance(t, lp.loop_params(values(params_in)))
    status, reason = aff.get("status"), aff.get("reason")
    cr_p, cr_m = pv.get("cost_reflective_usd_kwh"), mg.get("cost_reflective_usd_kwh")
    before = covered(status, reason, cr_p, t, tol)
    # like with like: the loop settled its fixed point on its own figure (representative
    # days), so MicroGridsPy moves that figure by its difference from the preview's full
    # year at the point; elsewhere the full years compare directly
    base = pv.get("cost_reflective_loop_usd_kwh", t) if status == "fixed_point" else cr_p
    moved_cr = (
        float(base) + float(cr_m) - float(cr_p)
        if base is not None and cr_m is not None and cr_p is not None
        else None
    )
    after = covered(None, None, moved_cr, t, tol)
    flips = before != after
    moved = [r for r in rows if r["over_banner_share"]]
    words = {True: "price and uptake meet", False: "price and uptake do not meet"}
    if not flips:
        outcome = f"The outcome holds on MicroGridsPy's sizing: at USD {t:.3f}/kWh {words[before]}."
    elif before:
        outcome = (
            f"At USD {t:.3f}/kWh, where the preview's loop met, MicroGridsPy's system needs "
            f"USD {cr_m:.3f}/kWh against the preview's {cr_p:.3f}: on its sizing price and "
            "uptake would not meet there. The loop ran on the preview; re-running it on "
            "MicroGridsPy finds the verdict on its sizing."
        )
    else:
        outcome = (
            f"At USD {t:.3f}/kWh, where the preview's gap was least, MicroGridsPy's system "
            f"needs USD {cr_m:.3f}/kWh, at or under the tariff: on its sizing price and "
            "uptake would meet. The loop ran on the preview; re-running it on MicroGridsPy "
            "finds the verdict on its sizing."
        )
    changed = [
        f"{r['quantity'].split(' (')[0].lower()} {r['preview']:,.2f} to {r['mgpy']:,.2f}"
        + (f" ({r['change']:+.1%})" if r["change"] is not None else "")
        for r in moved
    ]
    return {
        "status": "computed",
        "kind": kind,
        "on": verdict.get("on"),
        "tariff_usd_kwh": round(t, 5),
        "rule": verdict.get("rule"),
        "preview": pv,
        "mgpy": mg,
        "rows": rows,
        "banner_share": BANNER_SHARE,
        "outcome": {
            "preview": "meets" if before else "does not meet",
            "mgpy": "meets" if after else "does not meet",
            "flips": flips,
            "tolerance_usd_kwh": round(tol, 6),
            "compared_usd_kwh": None if moved_cr is None else round(moved_cr, 5),
            "statement": outcome,
        },
        "banner": bool(flips or moved),
        "statement": (
            ("MicroGridsPy's sizing moves " + "; ".join(changed) + ". " if changed else "")
            + (outcome if flips else "")
        ).strip()
        or "MicroGridsPy's sizing moves no headline by more than 3% and the outcome holds.",
        **rerun_offer(inp, flips),
        "note": "MicroGridsPy sizes the loop's final point only; the loop iterated on the "
        "preview. Block 8 costs MicroGridsPy's last expansion step installed in year 1, as it "
        "costs the preview's.",
        "files": sorted(files),
    }, files


# MicroGridsPy's pass: at the verdict's fixed point, where MicroGridsPy's compared figure lies
# outside the loop's tolerance of the tariff, MicroGridsPy runs once more at the tariff its gap
# gives, on the load that tariff brings, and stops there. The headline stays on the loop's point,
# the plant block 8 costs; the pass is the detailed check beside it, and the outcome sentence reads
# on it what a run with MicroGridsPy's pass prints: the step's version; every other run keeps its
# bytes and prints its version before
PASS_OUTPUT_VERSION = "mgpy/33"
# The verdict's points carry the grant per connection and its row, the headline, beside the tariff
# shortfall; every run whose verdict was costed prints mgpy/34
GRANT_OUTPUT_VERSION = "mgpy/34"
PASS_PLAIN = "the plain step, the tariff MicroGridsPy's compared figure gives"
# the sizes the pass reports beside the first sizing (MicroGridsPy's own keys)
PASS_SIZES = ("pv_kwp", "battery_kwh_usable", "genset_kw", "gasifier_kw", "wind_kw")
PASS_SLOPE = (
    "MicroGridsPy's gap over the slope of the loop's last two passes, damped as the loop's "
    "secant is"
)


def pass_needed(first: dict[str, Any]) -> bool:
    """Whether MicroGridsPy's pass runs: the verdict's point is the loop's fixed point, its
    re-cost computed, and MicroGridsPy's compared figure lies outside the loop's tolerance
    of the tariff, on either side."""
    if first.get("status") != "computed" or first.get("kind") != "fixed_point":
        return False
    oc = first.get("outcome") or {}
    c, tol, t = oc.get("compared_usd_kwh"), oc.get("tolerance_usd_kwh"), first.get("tariff_usd_kwh")
    if c is None or tol is None or t is None:
        return False
    return abs(float(c) - float(t)) > float(tol)


def pass_failed(verdict: dict[str, Any] | None) -> bool:
    """Whether MicroGridsPy's pass ran and failed: it raised, or its solve did not solve. Such an
    output is shown for its run and never stored, so the next run with the same key tries the pass
    again, as it tries a failed first solve again."""
    done = ((verdict or {}).get("outcome") or {}).get("pass")
    return isinstance(done, dict) and done.get("status") == "failed"


def pass_tariff(
    passes: list[dict[str, Any]], t: float, compared: float, ceiling: float, p: Any
) -> tuple[float, str]:
    """The pass's tariff, `loop.detailed_tariff`'s rule taken at the verdict's tariff `t`:
    MicroGridsPy's gap (its compared figure less `t`) over the slope of the gap through the
    loop's last two passes, its step held between half and four times the plain step as the
    loop's secant is; the plain step, the tariff the compared figure gives, when there is no
    such slope or it does not fall. Held under the ceiling, above the lowest tariff."""
    g = float(compared) - float(t)
    out, rule = float(compared), PASS_PLAIN
    pts = [
        (
            float(x["tariff_usd_kwh"]),
            float(x["cost_reflective_usd_kwh"]) - float(x["tariff_usd_kwh"]),
        )
        for x in passes
        if isinstance(x.get("tariff_usd_kwh"), (int, float))
        and isinstance(x.get("cost_reflective_usd_kwh"), (int, float))
    ]
    if len(pts) >= 2 and abs(pts[-1][0] - pts[-2][0]) > 1e-12:
        slope = (pts[-1][1] - pts[-2][1]) / (pts[-1][0] - pts[-2][0])
        if slope < 0:
            lo, hi = p.min_step * abs(g), p.max_step * abs(g)
            out = float(t) + (1.0 if g > 0 else -1.0) * min(max(abs(g / slope), lo), hi)
            rule = PASS_SLOPE
    if out > ceiling:
        out, rule = float(ceiling), rule + ", held at the ceiling"
    return max(out, float(p.min_tariff)), rule


def with_pass(
    first: dict[str, Any],
    t2: float,
    rule: str,
    mg2: dict[str, Any],
    tol2: float,
    sizes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The verdict with MicroGridsPy's pass beside its first comparison: the pass's tariff,
    MicroGridsPy's own need there, its compared figure (moved as the first comparison's
    was, so the two stand on one basis), the gap, the tolerance, whether it lands inside,
    and the outcome sentence, which now reads on the pass."""
    t = float(first["tariff_usd_kwh"])
    oc = dict(first.get("outcome") or {})
    c1 = float(oc["compared_usd_kwh"])
    cr1 = (first.get("mgpy") or {}).get("cost_reflective_usd_kwh")
    # the first comparison moved MicroGridsPy's own need onto the loop's figure; the pass's
    # moves by the same amount (none where the loop's point is the detailed pass)
    shift = 0.0 if cr1 is None else c1 - float(cr1)
    need = mg2.get("cost_reflective_usd_kwh")
    c2 = None if need is None else float(need) + shift
    gap = None if c2 is None else c2 - t2
    within = None if gap is None else abs(gap) <= tol2
    # the sentence quotes MicroGridsPy's own needs, as the first comparison's sentence does
    # (its figure against the preview's); the test against the tolerance reads the figures
    # moved onto the loop's basis, which the outcome carries beside them
    own1 = c1 if cr1 is None else float(cr1)
    cr_p = (first.get("preview") or {}).get("cost_reflective_usd_kwh")
    against = "" if cr_p is None else f" against the preview's {float(cr_p):.3f}"
    here = (
        f"At USD {t:.3f}/kWh, where the preview's loop met, MicroGridsPy's system needs "
        f"USD {own1:.3f}/kWh{against}"
    )
    if within and need is not None:
        sentence = (
            f"On MicroGridsPy's sizing price and uptake meet at USD {t2:.3f}/kWh. {here}, "
            "outside the loop's tolerance, so MicroGridsPy ran once more at the tariff that "
            f"gap gives, where it needs USD {float(need):.3f}/kWh, within the tolerance."
        )
    elif within is False and need is not None:
        sentence = (
            f"{here}, outside the loop's tolerance. One more MicroGridsPy pass at USD "
            f"{t2:.3f}/kWh needs USD {float(need):.3f}/kWh, a gap of USD {gap:+.4f}/kWh on "
            f"the loop's basis against a tolerance of USD {tol2:.4f}/kWh: it is not iterated "
            "further."
        )
    else:
        sentence = (
            f"{here}, outside the loop's tolerance. One more MicroGridsPy pass at USD "
            f"{t2:.3f}/kWh gave no cost-reflective tariff."
        )
    the_pass = {
        "tariff_usd_kwh": round(t2, 5),
        "rule": rule,
        "need_usd_kwh": None if need is None else round(float(need), 5),
        "compared_usd_kwh": None if c2 is None else round(c2, 5),
        "gap_usd_kwh": None if gap is None else round(gap, 5),
        "tolerance_usd_kwh": round(tol2, 6),
        "within_tolerance": within,
        "meets": None if c2 is None else bool(c2 <= t2 + tol2),
        **({"sizes": sizes} if sizes else {}),
        "point": mg2,
        "statement": sentence,
    }
    old = oc.get("statement")
    statement = str(first.get("statement") or "")
    if old and old in statement:
        statement = statement.replace(old, sentence)
    else:
        statement = f"{statement} {sentence}".strip()
    oc.update({"gap_usd_kwh": round(c1 - t, 5), "pass": the_pass, "statement": sentence})
    return {**first, "outcome": oc, "statement": statement}


def mgpy_pass(
    state: Any,
    aff: dict[str, Any],
    verdict: dict[str, Any],
    first: dict[str, Any],
    *,
    held: Any = None,
    biomass: Any = None,
    joint: Any = None,
    how: dict[str, Any] | None = None,
    timings: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """MicroGridsPy's pass at the verdict's fixed point (`pass_needed`): the tariff its gap gives
    (`pass_tariff`), with `joint` holding its sources, the preview's pass there on the full year for
    the load that tariff brings, MicroGridsPy sized on that load, and the point costed on its sizing
    (`costed_on`). None where no pass runs. It is not iterated. `timings`, when given, gets the
    seconds of each part, for timings.json beside the output, never in it."""
    from gisele.api.affordability import _base, _Design, _num, run_pass, supply_load, supply_preview
    from gisele.api.runner import output_json
    from gisele.core.block6.mgpy_bridge import run_mgpy
    from gisele.core.block9 import loop as lp
    from gisele.core.params import values

    if not pass_needed(first):
        return None
    _, params_in = _base(state)
    p = lp.loop_params(values(params_in))
    t = float(first["tariff_usd_kwh"])
    c1 = float(first["outcome"]["compared_usd_kwh"])
    ceiling = float(aff.get("ceiling_usd_kwh") or p.max_tariff)
    t2, rule = pass_tariff(list(aff.get("passes") or []), t, c1, ceiling, p)
    # the load that tariff brings: the preview's pass there on the full year, as at the
    # verdict, its losses at the run's peak
    clock = time.perf_counter()
    spent = timings if timings is not None else {}
    ps2, _, _, _ = run_pass(state, _Design(state), t2, final=True)
    try:
        reference = _num(output_json(state, "block6"), "network_losses", "reference_peak_kw")
    except (KeyError, ValueError):
        reference = None
    table = pq.read_table(pa.BufferReader(supply_load(ps2, reference)))
    preview2 = supply_preview(ps2)
    verdict2 = {**verdict, "tariff_usd_kwh": round(t2, 5), "rule": rule, "on": "pass"}
    if joint is None:
        wind, dropped = recost_wind(state, {**verdict2, "preview": preview2})
    else:
        wind, dropped = joint.wind, None
    inp2 = mgpy_inputs(
        state,
        _by_year(table, "meters_kw"),
        _by_year(table, "losses_kw"),
        tariff=verdict2,
        preview=preview2,
        power_floor_by_year=preview_floors(preview2),
        wind=wind,
        biomass=biomass,
        wind_dropped=dropped,
        hydro=held,
        biomass_held_kw=(biomass_units_held(state) if biomass is not None else None)
        if joint is None
        else joint.biomass_held_kw,
    )
    if joint is not None:
        inp2 = replace(inp2, wind_record=joint.wind_record)
    spent["preview_s"] = round(time.perf_counter() - clock, 3)
    clock = time.perf_counter()
    result2, _ = run_mgpy(inp2, solver(how if how is not None else {}))
    spent["solve_s"] = round(time.perf_counter() - clock, 3)
    solve_parts = (getattr(result2, "solve", None) or {}).pop("timings_s", None)
    if solve_parts:
        spent["solve"] = solve_parts
    tol2 = lp.tolerance(t2, p)
    if result2.status != "computed":
        oc = dict(first.get("outcome") or {})
        oc["pass"] = {
            "tariff_usd_kwh": round(t2, 5),
            "rule": rule,
            "status": "failed",
            "message": f"MicroGridsPy's pass at USD {t2:.3f}/kWh did not solve: "
            f"{result2.message or result2.status}"[:600],
        }
        return {**first, "outcome": oc}
    clock = time.perf_counter()
    _, _, _, mg2 = costed_on(state, result2, inp2, t2)
    spent["cost_s"] = round(time.perf_counter() - clock, 3)
    sizes: dict[str, float] = {}
    for k, v in (result2.sizes or {}).items():
        x: Any = getattr(v, "value", v)
        if k in PASS_SIZES and isinstance(x, (int, float)):
            sizes[k] = round(float(x), 3)
    return with_pass(first, t2, rule, mg2, tol2, sizes=sizes or None)


def _from_loop(state: Any, aff: dict[str, Any], verdict: dict[str, Any]) -> Any:
    """On the MicroGridsPy engine the loop sized every pass on MicroGridsPy, so the
    verdict's supply is MicroGridsPy's already: its result, no second solve and nothing
    to compare."""
    from gisele.api.affordability import VERDICT_MGPY
    from gisele.api.runner import BlockOutput, _Raw
    from gisele.core.block6.mgpy_bridge import not_run

    data = state.results["affordability"].files.get(VERDICT_MGPY)
    if data is None:
        return BlockOutput(
            output=not_run(state.card.site_id, "the loop kept no MicroGridsPy sizing", verdict)
        )
    out = json.loads(data)
    out["tariff"] = {k: v for k, v in verdict.items() if k != "preview"}
    out["verdict"] = {
        "status": "engine",
        "engine": "MicroGridsPy",
        "statement": "The loop ran on MicroGridsPy: every pass and the verdict's point are "
        "MicroGridsPy's, so there is no preview to compare.",
    }
    return BlockOutput(output=_Raw(out))


def block6_mgpy(state: Any) -> Any:
    """MicroGridsPy at the verdict's tariff, on the run's lens branch, and the verdict's
    point costed again on its sizing."""
    from gisele.api.affordability import SUPPLY_LOAD
    from gisele.api.runner import (
        BlockOutput,
        hydro_option,
        output_json,
        supply_engine,
        wind_option,
    )
    from gisele.core.block6.mgpy_bridge import JOINT_OUTPUT_VERSION, not_run, run_mgpy
    from gisele.core.block6.mgpy_joint import run_joint

    site = state.card.site_id
    aff = output_json(state, "affordability")
    verdict = aff.get("verdict_supply") or {}
    if state.params.supply_engine == "preview_only":
        # a batch run left on block 6's quick sizing: nothing to solve
        return BlockOutput(output=not_run(site, OFF, verdict))
    # A run with the biomass reading on carries each fuel's genset on its fuel's year; the wind is
    # the re-cost's (`recost_wind`, below)
    from gisele.api.runner import biomass_inputs

    biomass = biomass_inputs(state)
    data = state.results["affordability"].files.get(SUPPLY_LOAD)
    if not verdict or data is None:
        why = (
            f"the loop is infeasible at {(aff.get('infeasible') or {}).get('step')}: "
            "no tariff to size the supply at"
            if aff.get("status") == "infeasible"
            else "the loop gave no load to size the supply on"
        )
        return BlockOutput(output=not_run(site, why, verdict))
    if supply_engine(state.params) == "mgpy":
        if wind_option(state.params):
            # the engine gate kept the loop on block 6's LP: no MicroGridsPy sizing to show
            return BlockOutput(output=not_run(site, WIND_ENGINE_GATE, verdict))
        if hydro_option(state.params):
            return BlockOutput(output=not_run(site, HYDRO_ENGINE_GATE, verdict))
        return _from_loop(state, aff, verdict)
    # A run with wind sized carries it as MicroGridsPy's second source, and a verdict's wind it
    # could not carry is named
    wind, dropped = recost_wind(state, verdict)
    held = hydro_held(state)
    if isinstance(held, str):
        return BlockOutput(
            output=not_run(site, f"MicroGridsPy's re-cost is unavailable: {held}", verdict)
        )
    table = pq.read_table(pa.BufferReader(data))
    b5 = output_json(state, "block5")
    inp = mgpy_inputs(
        state,
        _by_year(table, "meters_kw"),
        _by_year(table, "losses_kw"),
        tariff={k: v for k, v in verdict.items() if k != "preview"},
        preview=verdict.get("preview"),
        power_floor_by_year=preview_floors(verdict.get("preview")),
        wind=wind,
        biomass=biomass,
        wind_dropped=dropped,
        hydro=held,
        biomass_held_kw=biomass_units_held(state) if biomass is not None else None,
    )
    how: dict[str, Any] = {}
    joint = None
    if (sources := joint_sources(state, inp)) is not None:
        # MicroGridsPy chooses the sources too; the costing reads its choice
        result, files, inp = run_joint(inp, sources, solver(how))
        inp = replace(inp, wind_record=joint_wind_record(state, inp))
        held, joint = inp.hydro, inp
    else:
        result, files = run_mgpy(inp, solver(how))
    resource = b5.get("resource") or {}
    if isinstance(resource, dict) and resource.get("note"):
        result.inputs["pv_source"] = resource.get("note")
    if result.status == "computed":
        try:
            result.verdict, costed = recost(state, result, inp, aff, verdict)
            files.update(costed)
            from gisele.core.block6.mgpy_bridge import floor_enforced

            diag = hydro_diagnostic(result) if inp.hydro is not None else None
            template = HYDRO_DIAGNOSTIC
            if diag is None and inp.hydro is None and floor_enforced(inp):
                # the floor carried on every run: a plant still short of it leaves the verdict on
                # the quick sizing, as a held scheme's does
                diag, template = floor_diagnostic(result), FLOOR_DIAGNOSTIC
            if diag is not None:
                # the comparison stays on the tab as a diagnostic; the pages keep the
                # preview's sizing as the verdict's, with no banner and no re-run
                result.verdict = {
                    **result.verdict,
                    "status": "diagnostic",
                    "message": template.format(why=diag),
                    "banner": False,
                    "rerun": None,
                }
        except Exception as exc:  # the sizing stands; the page says the costing failed
            result.verdict = {
                "status": "failed",
                "message": "the verdict's point could not be costed on MicroGridsPy's "
                f"sizing: {type(exc).__name__}: {exc}"[:600],
            }
    pass_s: float | None = None
    pass_parts: dict[str, Any] = {}
    if result.status == "computed" and pass_needed(result.verdict or {}):
        # MicroGridsPy's pass: its compared figure lies outside the loop's tolerance, so it runs
        # once more at the tariff its gap gives
        t0 = time.perf_counter()
        try:
            done = mgpy_pass(
                state,
                aff,
                verdict,
                result.verdict,
                held=held,
                biomass=biomass,
                joint=joint,
                how={},
                timings=pass_parts,
            )
        except Exception as exc:  # the first comparison stands; the pass says it failed
            oc = dict(result.verdict.get("outcome") or {})
            oc["pass"] = {
                "status": "failed",
                "message": f"MicroGridsPy's pass failed: {type(exc).__name__}: {exc}"[:600],
            }
            done = {**result.verdict, "outcome": oc}
        if done is not None:
            result.verdict = done
            result.code_version = PASS_OUTPUT_VERSION
            pass_s = time.perf_counter() - t0
    if result.status == "computed" and (result.verdict or {}).get("mgpy") is not None:
        # the verdict's points carry the grant, the pass's included
        result.code_version = GRANT_OUTPUT_VERSION
    if inp.hydro is not None:
        # a held scheme's cost is the provisional curve's, so the run prints the bridge's
        # version (mgpy/35) above the pass's and the grant's
        from gisele.core.block6.mgpy_bridge import HYDRO_OUTPUT_VERSION as B1_VERSION

        result.code_version = B1_VERSION
    if joint_switches_on(state.params.for_block("mgpy")):
        result.code_version = JOINT_OUTPUT_VERSION
    # the wall-clock timings, the memory and where the solve ran go beside the output
    # (timings.json), never in it, so the output stays byte-identical on both profiles
    timings = dict(result.solve.pop("timings_s", None) or {})
    timings["ran_on"] = how.get("where")
    if pass_s is not None:
        timings["pass_s"] = round(pass_s, 3)
        timings["pass"] = pass_parts
    files["timings.json"] = json.dumps(timings, sort_keys=True).encode()
    # a solve that failed, or a pass that failed, is shown for this run and tried again by
    # the next
    stored = result.status != "failed" and not pass_failed(result.verdict)
    return BlockOutput(output=result, files=files, cache=stored)
