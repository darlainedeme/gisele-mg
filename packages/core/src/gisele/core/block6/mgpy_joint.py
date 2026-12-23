"""MicroGridsPy chooses every source at the verdict's point (`mgpy.sources` "joint").

Block 6 chooses its sources in turn: hydro, then wind, then biomass, each around the last.
MicroGridsPy then sized the PV, the battery and the generator around that choice. Here it
chooses too:

1. The relaxed solve: every wind class that passes at the plot and every biomass genset with a
   year of fuel is a size of its own, with the PV, the battery and the generator, inside block
   6's caps and the fuel's year. One solve without hydro and one with each admitted scheme.
2. The neighbours: no unit or the whole units either side of each relaxed size, in every
   combination, and block 6's own choice beside them. One wind class, as block 6 buys.
3. Each is solved with the generator continuous, whose cost none of its whole-unit plants can
   beat. From the cheapest up, each is then solved with whole generators; one whose continuous
   cost already reaches the best whole-unit plant is skipped. The winner is dispatched on the
   final year's 8,760 hours, held inside the unserved cap where the run asks.

The ranking is MicroGridsPy's own net present cost, which the bound holds on, plus the held
hydro scheme's. The comparison reports block 6's accounting, as every page does.

With no wind class, no biomass fuel and no scheme there is nothing to choose, and the step is
the one before this module, byte for byte. With biomass alone, the reduced year is that step's
too, so a search that lands on block 6's choice gives its plant.
"""

from __future__ import annotations

import dataclasses
import itertools
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import mgpy_ageing
from gisele.core.block6 import mgpy_bridge as mb
from gisele.core.block6.lp import representative_days
from gisele.core.params import resolve, values

Solver = Callable[[dict[str, Any]], dict[str, Any]]

# the free-capacity solve (`unit_costs`) is one more solve: from this many choices up it can pay
FREE_SOLVE_FROM = 3
# two sizings this far apart in net present cost are named on the page (the plan's 2%)
FLAG_SHARE = 0.02
# a size under this is none, and costs compare to the cent
NONE_KW = 1e-6
CENT = 0.005
MAX_SCHEMES = 4

RULE = (
    "MicroGridsPy sizes every source together, then each neighbouring choice of whole units, and "
    "block 6's own choice beside them, is solved in full: the cheapest is the plant"
)


SKIPPED = "skipped: its cost with the generator continuous already reaches the best plant's"


@dataclass(frozen=True)
class Choice:
    """One choice of sources: whole machines of one wind class, each fuel's genset (kWe, 0 for
    none) and the hydro scheme."""

    wind_class: str = ""
    wind_units: int = 0
    biomass: tuple[tuple[str, float], ...] = ()
    reach: int | None = None

    def kw(self) -> float:
        return sum(x for _, x in self.biomass)

    def record(self) -> dict[str, Any]:
        return {
            "wind": None
            if self.wind_units == 0
            else {"turbine_class": self.wind_class, "units": self.wind_units},
            "biomass_kw": dict(self.biomass),
            "hydro_reach": self.reach,
        }


@dataclass(frozen=True)
class JointSources:
    """What the search may choose from, and what block 6's own search chose."""

    wind: tuple[mb.WindMix, ...] = ()  # one class each
    hydro: tuple[mb.HydroHeld, ...] = ()  # the admitted schemes
    staged: Choice = Choice()


def anything(inp: mb.MgpyInputs, src: JointSources) -> bool:
    """Whether there is a choice to make."""
    p = values(resolve(mb.PARAMS, inp.assumptions, "mgpy"))
    return (
        p["sources"] == "joint"
        and not p["milp"]
        and bool(src.wind or src.hydro or mb.biomass_types(inp))
    )


def shared_days(
    inp: mb.MgpyInputs, src: JointSources
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """The reduced year every candidate shares: block 6's days on the final year's load, the
    PV, and every class and scheme on offer. None with neither, or on the full resolution: the
    payload then takes the days it always took."""
    p = values(resolve(mb.PARAMS, inp.assumptions, "mgpy"))
    shapes = [w.profile for w in src.wind] + [h.available_kw for h in src.hydro]
    if not shapes or str(p["resolution"]) == "full":
        return None
    served = mb.served_by_year(inp)
    idx, weights = representative_days(
        served[max(served)],
        np.asarray(inp.pv_per_kwp, dtype=np.float64),
        int(p["representative_days"]),
        seed=0,
        wind=tuple(np.asarray(x, dtype=np.float64) for x in shapes),
    )
    repeats = np.maximum(1, np.round(weights * int(p["reduced_year_days"]) / 365.0)).astype(int)
    return np.repeat(idx, repeats), idx, weights


def held(
    inp: mb.MgpyInputs,
    src: JointSources,
    c: Choice,
    days: tuple[np.ndarray, np.ndarray, np.ndarray] | None,
) -> mb.MgpyInputs:
    """The inputs with a choice held at every step."""
    wind = None
    if c.wind_units:
        w = next(x for x in src.wind if x.largest_class == c.wind_class)
        kw = c.wind_units * w.largest_rated_kw
        wind = dataclasses.replace(
            w,
            held_kw=kw,
            units=c.wind_units,
            classes=((w.largest_class, w.largest_rated_kw, round(kw, 3)),),
        )
    return dataclasses.replace(
        inp,
        wind=wind,
        wind_options=(),
        wind_dropped=None,
        biomass_held_kw=dict(c.biomass) if mb.biomass_types(inp) else inp.biomass_held_kw,
        hydro=next((h for h in src.hydro if h.reach_id == c.reach), None),
        days=days,
    )


def neighbours(kw: float, sizes: Sequence[float]) -> list[float]:
    """The sizes either side of a relaxed one (`sizes` ascending, 0 first); 0 alone for none."""
    if kw <= NONE_KW:
        return [0.0]
    lo = max((s for s in sizes if s <= kw + NONE_KW), default=0.0)
    hi = min((s for s in sizes if s >= kw - NONE_KW), default=sizes[-1])
    return sorted({lo, hi})


def choices(
    inp: mb.MgpyInputs, src: JointSources, relaxed: Mapping[str, Any], reach: int | None
) -> list[Choice]:
    """The whole-unit choices around one relaxed solve."""
    top = max(relaxed["steps"])
    cap = float(inp.block6["biomass_max_kw"])
    pools = []
    for g, fuel in mb.biomass_types(inp):
        sizes = [0.0, *(kw for kw in bs.UNITS_KWE[fuel.pool] if kw <= cap + NONE_KW)]
        kw = float(relaxed["biomass_w"][g][top]) / 1000.0
        pools.append([(fuel.pool, x) for x in neighbours(kw, sizes)])
    wind: list[tuple[str, int]] = [("", 0)]
    by_class = [float(x) for x in relaxed.get("wind_kw_by_source") or []]
    if sum(by_class) > NONE_KW:
        w = src.wind[max(range(len(by_class)), key=lambda i: by_class[i])]
        rated = w.largest_rated_kw
        sizes = [rated * n for n in range(int(w.max_kw / rated + 1e-9) + 1)]
        units = {round(x / rated) for x in neighbours(sum(by_class), sizes)}
        wind = [(w.largest_class, n) if n else ("", 0) for n in sorted(units)]
    return [
        Choice(cls, n, tuple(combo), reach)
        for (cls, n), combo in itertools.product(wind, itertools.product(*pools))
    ]


PRUNED = (
    "skipped: a lower bound already reaches the best plant's cost (the relaxed optimum, or the "
    "plane a solved choice's reduced costs give: the cost is convex in the held sizes)"
)


def point(c: Choice) -> dict[str, float]:
    """A choice as a point: each biomass pool's kW and the wind class's kW."""
    out = {f"bio:{pool}": kw for pool, kw in c.biomass}
    if c.wind_units:
        out[f"wind:{c.wind_class}"] = float(c.wind_units)  # scaled to kW below
    return out


def same_wind(a: Mapping[str, float], b: Mapping[str, float]) -> bool:
    """Whether a plane at `a` bounds a choice at `b`: it has a slope for every wind class `b`
    holds. A choice with none sits at 0 on the plane's own class, which the plane bounds; a
    class the plane's solve did not carry has no slope there, so that plane says nothing."""
    wa = {k for k in a if k.startswith("wind:")}
    wb = {k for k in b if k.startswith("wind:")}
    return wb <= wa


def point_kw(c: Choice, src: JointSources) -> dict[str, float]:
    """A choice's held kW by source, wind in kW of its class."""
    out = {f"bio:{pool}": kw for pool, kw in c.biomass}
    if c.wind_units:
        w = next(x for x in src.wind if x.largest_class == c.wind_class)
        out[f"wind:{c.wind_class}"] = c.wind_units * w.largest_rated_kw
    return out


def _npc_per_w(cost: float, om: float, life: float, years: int, rate: float) -> float:
    """MicroGridsPy's net present cost of a watt held at every step: its investment in year 0,
    its O&M each year, less its salvage at the end (signed), as its constraints count them."""
    annuity = sum((1.0 + rate) ** -y for y in range(1, years + 1))
    return cost * (1.0 + om * annuity - (life - years) / life / (1.0 + rate) ** years)


def unit_costs(pl: Mapping[str, Any], inp: mb.MgpyInputs, src: JointSources) -> dict[str, float]:
    """Each holdable source's own net present cost, USD a kW held at every step: linear in its size,
    the only term of the objective its size enters."""
    p = pl["params"]
    years, rate = int(p["Years"]), float(p["Real_Discount_Rate"])
    out = {}
    for g, fuel in mb.biomass_types(inp):
        out[f"bio:{fuel.pool}"] = 1000.0 * _npc_per_w(
            float(p["Generator_Specific_Investment_Cost"][g]),
            float(p["Generator_Specific_OM_Cost"][g]),
            float(p["Generator_Lifetime"][g]),
            years,
            rate,
        )
    for i, w in enumerate(src.wind, start=mb.WIND_SOURCE):
        if i in p["RES_Specific_Investment_Cost"]:
            out[f"wind:{w.largest_class}"] = 1000.0 * _npc_per_w(
                float(p["RES_Specific_Investment_Cost"][i]),
                float(p["RES_Specific_OM_Cost"][i]),
                float(p["RES_Lifetime"][i]),
                years,
                rate,
            )
    return out


def free_units(params: Mapping[str, Any], inp: mb.MgpyInputs, src: JointSources) -> dict[str, Any]:
    """The parameters with every holdable source's investment at nothing, so neither it nor its
    O&M nor its salvage counts: the solve's optimum is the least the rest of the plant can cost."""
    out = dict(params)
    gens = {g for g, _ in mb.biomass_types(inp)}
    out["Generator_Specific_Investment_Cost"] = {
        g: (0.0 if g in gens else c)
        for g, c in params["Generator_Specific_Investment_Cost"].items()
    }
    winds = set(range(mb.WIND_SOURCE, mb.WIND_SOURCE + len(src.wind)))
    out["RES_Specific_Investment_Cost"] = {
        r: (0.0 if r in winds else c) for r, c in params["RES_Specific_Investment_Cost"].items()
    }
    return out


def _point_of_relaxed(r: Mapping[str, Any]) -> dict[str, float]:
    return {f"bio:{pool}": float(kw) for pool, kw in (r.get("biomass_kw") or {}).items()}


def distance(c: Choice, centre: Mapping[str, float]) -> float:
    p = point(c)
    return float(sum((p.get(k, 0.0) - centre.get(k, 0.0)) ** 2 for k in set(p) | set(centre)))


def _slopes(raw: Mapping[str, Any], inp: mb.MgpyInputs) -> dict[str, float] | None:
    """A solve's slopes, USD a kW of each held source, keyed as `point` keys it; None without."""
    got = (raw["main"].get("report") or {}).get("slopes_usd_kw")
    if not got:
        return None
    pools = {str(g): f.pool for g, f in mb.biomass_types(inp)}
    out = {
        f"bio:{pools[k[4:]]}": v for k, v in got.items() if k.startswith("bio:") and k[4:] in pools
    }
    if "wind" in got and inp.wind is not None:
        # per unit of the held machines' kW; a point counts units of the class
        out[f"wind:{inp.wind.largest_class}"] = got["wind"] * inp.wind.largest_rated_kw
    return out


def _npc(raw: Mapping[str, Any], inp: mb.MgpyInputs) -> float:
    """MicroGridsPy's net present cost of a solve, with the held scheme's."""
    return float(raw["main"]["npc"]) + (0.0 if inp.hydro is None else inp.hydro.column_npc_usd)


def _row(r: mb.MgpyResult, inp: mb.MgpyInputs) -> dict[str, float | None]:
    """A sizing's capacities, net present cost and renewable share, for the comparison."""

    def v(key: str) -> float:
        x = r.sizes.get(key)
        return 0.0 if x is None else float(x.value or 0.0)

    fy = r.final_year
    served = float(fy.get("served_kwh") or 0.0)
    return {
        "pv_kwp": v("pv_kwp"),
        "battery_kwh": v("battery_kwh_usable"),
        "genset_kw": v("genset_kw"),
        "wind_kw": v("wind_kw"),
        "gasifier_kw": v("gasifier_kw"),
        "biogas_kw": v("biogas_kw"),
        "hydro_kw": 0.0 if inp.hydro is None else round(float(inp.hydro.rating_kw), 3),
        "npc_usd": r.costed.get("npc_usd"),
        "renewable_share": round(1.0 - float(fy.get("genset_kwh") or 0.0) / served, 6)
        if served > 0
        else None,
        "unserved_share": fy.get("unserved_share"),
    }


def run_joint(
    inp: mb.MgpyInputs, src: JointSources, solver: Solver | None = None
) -> tuple[mb.MgpyResult, dict[str, bytes], mb.MgpyInputs]:
    """MicroGridsPy's joint sizing: the result, its files, and the inputs of the plant it chose,
    which the costing reads. With nothing to choose, the step before this module."""
    loads = [float(np.asarray(v, dtype=np.float64).sum()) for v in inp.load_by_year.values()]
    if not anything(inp, src) or not loads or max(loads) <= 0:
        return (*mb.run_mgpy(inp, solver), inp)
    t0 = time.perf_counter()
    try:
        chosen, raws, record = _search(inp, src, solver or mb.solve_payload)
    except Exception as exc:
        params = resolve(mb.PARAMS, inp.assumptions, "mgpy")
        failed = mb.MgpyResult(
            site_id=inp.site_id,
            status="failed",
            message=f"MicroGridsPy's joint sizing could not solve: {type(exc).__name__}: {exc}"[
                :1000
            ],
            tariff=dict(inp.tariff),
            parameters=mb.shown(params),
        )
        return failed, {}, inp
    built = {}
    for c, (one, raw) in raws.items():
        pl, params_in, used, notes = mb.payload(one)
        built[c] = (one, *mb.build_result(one, raw, pl, params_in, used, notes))
    win, result, files = built[chosen]
    staged = built[src.staged][1]
    a, b = _row(staged, built[src.staged][0]), _row(result, win)
    npc_a, npc_b = a["npc_usd"], b["npc_usd"]
    change = None if not npc_a or npc_b is None else round(float(npc_b) / float(npc_a) - 1.0, 6)
    result.joint = {
        **record,
        "compare": {
            "staged": a,
            "joint": b,
            "npc_change": change,
            "flag": change is not None and abs(change) > FLAG_SHARE,
            "flag_share": FLAG_SHARE,
            "basis": "the net present cost on block 6's accounting, as the pages report it; the "
            "renewable share and the unserved share are the final year's",
        },
    }
    result.solve["timings_s"]["wall_s"] = round(time.perf_counter() - t0, 3)
    return result, files, win


def _search(
    inp: mb.MgpyInputs, src: JointSources, solver: Solver
) -> tuple[Choice, dict[Choice, tuple[mb.MgpyInputs, dict[str, Any]]], dict[str, Any]]:
    """The cheapest choice, the solved plants (its own and block 6's), and the record."""
    days = shared_days(inp, src)

    def solve(
        one: mb.MgpyInputs, stage: str, solved: Any = None, bounds_held: bool = False
    ) -> dict[str, Any]:
        pl = mb.payload(one)[0]
        if bounds_held:
            # held by bounds, not fixed, so the solve returns each source's reduced cost
            pl["bounds"] = True
            if "biomass" in pl:
                pl["biomass"] = {**pl["biomass"], "bounds": True}
        near = solved or first
        if pl.get("asset_ageing") and near is not None:
            # the batteries' health where a solve before this one left it: fewer passes to the
            # same answer
            start = mgpy_ageing.health(near["main"]["asset_ageing"])
            pl["asset_ageing"] = {**pl["asset_ageing"], "start": start}
        return solver({**pl, "stage": stage, **({} if solved is None else {"solved": solved})})

    first: dict[str, Any] | None = None
    p_all = values(resolve(mb.PARAMS, inp.assumptions, "mgpy"))
    prune, signed = bool(p_all["joint_prune"]), bool(p_all["signed_salvage"])
    # the second bound and the planes rest on the solves being plain LPs (convex in the held sizes;
    # the rest only cheaper with capacity): with the integer formulation, its minimum load and whole
    # units, only the relaxed optimum is a bound
    exact = not bool(p_all["milp"])
    floor_rest: dict[int | None, tuple[float, dict[str, float]]] = {}
    frees: dict[int | None, mb.MgpyInputs] = {}
    relaxed: list[dict[str, Any]] = []
    zero: dict[int | None, dict[str, Any]] = {}
    found: dict[Choice, None] = {}
    for h in (None, *src.hydro[:MAX_SCHEMES]):
        free = dataclasses.replace(
            inp,
            wind=None,
            wind_options=src.wind,
            wind_dropped=None,
            hydro=h,
            biomass_held_kw=None,
            days=days,
        )
        out = first = solve(free, "expand")
        main = out["main"]
        reach = None if h is None else h.reach_id
        frees[reach] = free
        top = max(main["steps"])
        got = choices(inp, src, main, reach)
        found.update(dict.fromkeys(got))
        relaxed.append(
            {
                "hydro_reach": reach,
                "npc_usd": round(_npc(out, free), 2),
                "wind_kw": {
                    w.largest_class: round(float(kw), 3)
                    for w, kw in zip(src.wind, main.get("wind_kw_by_source") or (), strict=False)
                },
                "biomass_kw": {
                    f.pool: round(float(main["biomass_w"][g][top]) / 1000.0, 3)
                    for g, f in mb.biomass_types(inp)
                },
            }
        )
        if not src.wind and len(got) == 1 and got[0].kw() <= NONE_KW:
            # the relaxed plant buys none, so it is that choice's own expansion
            zero[reach] = out
    found.setdefault(src.staged)
    if prune and exact and signed and len(found) >= FREE_SOLVE_FROM:
        for reach, free in frees.items():
            # the least everything else can cost, the units free: their own cost added to it is
            # a true lower bound on every choice of this reach (`unit_costs`); one more solve,
            # worth it from three choices up
            pl = mb.payload(free)[0]
            per_kw = unit_costs(pl, inp, src)
            pl["params"] = free_units(pl["params"], inp, src)
            gfree = solver({**pl, "stage": "expand"})
            floor_rest[reach] = (_npc(gfree, free), per_kw)

    bounds: dict[Choice, tuple[mb.MgpyInputs, dict[str, Any]]] = {}
    # every lower bound known so far: (hydro reach, point, its cost, its slopes); the relaxed
    # optimum of each reach is one, flat, since every choice of that reach is a case of it
    planes: list[tuple[int | None, dict[str, float], float, dict[str, float] | None]] = [
        (r["hydro_reach"], {}, float(r["npc_usd"]) - CENT, None) for r in relaxed
    ]
    centre = {r["hydro_reach"]: _point_of_relaxed(r) for r in relaxed}

    def expand(c: Choice) -> tuple[mb.MgpyInputs, dict[str, Any]]:
        one = held(inp, src, c, days)
        none = c.wind_units == 0 and c.kw() <= NONE_KW
        reuse = none and c.reach in zero
        out = zero[c.reach] if reuse else solve(one, "expand", bounds_held=prune)
        bounds[c] = (one, out)
        slopes = _slopes(out, one) if exact else None
        if slopes is not None:
            planes.append((c.reach, point(c), _npc(out, one), slopes))
        elif reuse:
            # the relaxed optimum itself: a flat bound, already among the planes
            pass
        return one, out

    def lower(c: Choice) -> float:
        rest = floor_rest.get(c.reach)
        own = (
            rest[0] + sum(rest[1].get(d, 0.0) * x for d, x in point_kw(c, src).items())
            if rest is not None
            else -np.inf
        )
        return max(
            [
                own,
                *(
                    cost
                    + sum(
                        g.get(d, 0.0) * (point(c).get(d, 0.0) - at.get(d, 0.0))
                        for d in set(at) | set(point(c))
                    )
                    if g is not None
                    else cost
                    for reach, at, cost, g in planes
                    if reach == c.reach and (g is None or same_wind(at, point(c)))
                ),
            ]
        )

    best: Choice | None = None
    best_usd = np.inf
    solved: dict[Choice, tuple[mb.MgpyInputs, dict[str, Any]]] = {}
    rows: dict[Choice, dict[str, Any]] = {}
    order: list[Choice] = []
    left = list(found)
    if not prune:
        # as first built: every choice's continuous cost first, then the cheapest first
        for c in left:
            expand(c)
        left.sort(key=lambda c: (round(_npc(bounds[c][1], bounds[c][0]), 2), c.kw()))
    while left:
        if prune:
            # the lowest bound first, the one nearest the relaxed optimum among equals
            c = min(left, key=lambda c: (round(lower(c), 2), distance(c, centre[c.reach])))
            lb = lower(c)
        else:
            c = left[0]
            lb = -np.inf
        left.remove(c)
        order.append(c)
        rows[c] = {**c.record(), "bound_usd": None, "npc_usd": None}
        if prune and lb >= best_usd - CENT:
            # every choice left has a bound at least this one's: none can win
            for x in [c, *left]:
                rows.setdefault(x, {**x.record(), "npc_usd": None})
                rows[x].update({"bound_usd": round(lower(x), 2), "ground": PRUNED})
            order.extend(left)
            break
        one, out = bounds[c] if c in bounds else expand(c)
        bound = _npc(out, one)
        rows[c]["bound_usd"] = round(bound, 2)
        if bound >= best_usd - CENT:
            rows[c]["ground"] = SKIPPED
            continue
        out = solve(one, "units", out)
        rows[c]["npc_usd"] = round(_npc(out, one), 2)
        rows[c]["ground"] = "solved with whole generators"
        if _npc(out, one) >= best_usd - CENT:
            continue
        out = solve(one, "finish", out)
        rows[c]["npc_usd"] = round(_npc(out, one), 2)
        solved[c] = (one, out)
        if _npc(out, one) < best_usd - CENT:
            best, best_usd = c, _npc(out, one)
    assert best is not None
    if src.staged not in solved:
        one, out = bounds[src.staged] if src.staged in bounds else expand(src.staged)
        out = solve(one, "finish", solve(one, "units", out))
        rows[src.staged]["npc_usd"] = round(_npc(out, one), 2)
        solved[src.staged] = (one, out)
    record = {
        "rule": RULE,
        "relaxed": relaxed,
        "candidates": [{**rows[c], "chosen": c == best, "staged": c == src.staged} for c in order],
        "chosen": best.record(),
        "staged": src.staged.record(),
        "same": best == src.staged,
    }
    return best, {c: solved[c] for c in (best, src.staged)}, record
