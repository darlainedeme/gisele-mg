"""The single-year supply LP (block 6's preview engine).

Ported from gisele-local v0.7.2, `code/mgpy_bridge.py::size_microgrid` (commit a934759, MIT licence,
notice in NOTICE): PV, battery and diesel sized on one year of hourly load at least net present
cost, with a cap on unserved energy. The port keeps the model's structure (capacities, hourly
dispatch, a cyclic state of charge, a reliability cap) and changes four things, each documented
where it is made:

- The objective is the net present cost itself: each component's capex with its
  replacements and salvage, its fixed O&M over the project, and the energy
  costs of a year repeated over the project (the v0.7.2 objective multiplied
  annualised costs by the project years, so it was not the NPC it reported).
- The battery inverter-charger is sized as its own capacity, the battery in
  usable kWh (the catalogue prices usable kWh), so no depth-of-discharge row.
- An existing generator can be kept (brownfield) at no capex, up to its size.
- Surplus PV is dumped through an inequality in the balance, not a curtailment
  variable, which removes a variable and a constraint per hour.

Wind, when given, is one size column per turbine class, kW of nameplate (a run holds one class at
whole machines), each with its own hourly output per kW, appended after the hourly columns so every
other column keeps its place, and at most `wind_max_kw` of them together. Wind's surplus is dumped
through the same inequality as PV's. Wind counts for none of the power floor. With no wind the model
is the one before it, column for column and row for row.

Biomass, when given, is one generator per fuel on a finite yearly fuel (annual-cap mode): a kW
column, a floor-credit column and an output column an hour, appended after the wind columns. Each
hour's output is at most the nameplate times its availability, and each fuel pool's weighted year of
output at most its budget of net electricity, shared by the generators on that pool. A generator
counts for the power floor only through its credit column, at most its nameplate and at most the
bound it is given (a labelled conditional-availability case checked against the year's fuel, never
firm service). With no biomass the model is the one before it.

The seasonal residue limit, when a pool's generators carry cohorts, is a chronological inventory on
that pool in place of its yearly row: one withdrawal column a cohort for each day it is usable, each
day's output of the pool's generators equal to that day's withdrawals, and each cohort's withdrawals
at most its net electricity. A cohort is never drawn before its release or after its expiry, and no
stock resets at 1 January. Representative days cannot hold a stock, so on them the pool keeps its
yearly row at the cohorts' total. Without cohorts the model is the one before it.

A power floor, when one is given, is one more row: the firm power, the battery inverter-charger and
the generators new and kept, at least the floor. PV counts for none of it, since the floor falls at
the evening peak. The new generator has no upper bound, so the row can always be met. The row is
added only when the optimum without it falls short of the floor, and the model is then solved again
from that optimum's basis: an optimum that meets the floor is optimal with the row too, so a floor
that does not bind moves nothing, not even which of the LP's equally cheap dispatches comes back.

Time can be the full year or representative days: each day then carries a
weight (the days it stands for) and its state of charge wraps within the day.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, replace

import highspy
import numpy as np
from scipy import sparse

INF = highspy.kHighsInf
# the firm power an optimum may fall short of the power floor before its row is added: the
# solver's feasibility tolerance, in kW
FLOOR_TOLERANCE_KW = 1e-6


@dataclass(frozen=True)
class Technology:
    eta_charge: float = 0.95
    eta_discharge: float = 0.95
    c_rate: float = 0.5  # inverter-charger kW per usable kWh at most
    genset_existing_kw: float = 0.0


@dataclass(frozen=True)
class UnitNPC:
    """Net present cost per unit of each decision (USD)."""

    pv_kwp: float
    battery_kwh: float
    battery_inverter_kw: float
    genset_kw: float
    genset_kept_kw: float
    energy_genset_kwh: float  # fuel and running O&M over the project, per kWh a year
    unserved_kwh: float  # cost of lost load over the project, per kWh a year


@dataclass(frozen=True)
class WindColumn:
    """One turbine class's size column: its net output per kW of nameplate each hour (the generic
    curve at its hub, losses applied once) and its net present cost per kW. A continuous kW is a
    fractional-class screen, not whole turbines; `held_kw` holds the column at that kW (whole
    machines of one class, the count the candidate search chose), None leaving it free, as
    before."""

    name: str
    profile: np.ndarray
    npc_per_kw: float
    held_kw: float | None = None


@dataclass(frozen=True)
class Cohort:
    """A batch of a pool's fuel: its net electricity, kWh, and the days of the year (0 to days - 1)
    it can be burnt on."""

    kwh: float
    days: tuple[int, ...]


@dataclass(frozen=True)
class CappedGenerator:
    """A generator on a finite yearly fuel: kW of nameplate at a net present cost per kW, its output
    each hour at most the nameplate times `availability`, its fuel and running cost per kWh a year,
    and its pool's weighted year of output at most `budget_kwh` of net electricity, a budget the
    pool's generators share. It counts for the power floor up to `firm_kw_max` (None: not at all)
    and never above its nameplate times its availability."""

    name: str
    pool: str
    budget_kwh: float
    npc_per_kw: float
    npc_per_kwh: float
    availability: float = 1.0
    max_kw: float | None = None
    firm_kw_max: float | None = None
    # the pool's fuel as cohorts: empty, the yearly budget alone
    cohorts: tuple[Cohort, ...] = ()
    # holds the nameplate at this kW (a whole unit from the table the candidate search chose, zero
    # for none), None leaving it free, as before
    held_kw: float | None = None


@dataclass
class Solution:
    status: str
    objective: float
    pv_kwp: float
    battery_kwh: float
    battery_inverter_kw: float
    genset_new_kw: float
    genset_kept_kw: float
    charge: np.ndarray
    discharge: np.ndarray
    soc: np.ndarray
    genset: np.ndarray
    unserved: np.ndarray
    build_s: float
    solve_s: float
    rows: int
    cols: int
    floored: bool = False  # the power floor's row added and solved again: the floor binds
    genset_choice: GensetOption | None = None
    genset_bound: float | None = None
    genset_candidates: tuple[UnitCandidate, ...] = ()
    # each wind column's kW, in the order given; empty without wind
    wind_kw: tuple[float, ...] = ()
    # each hydro scheme's kW, held at its rating; empty without hydro
    hydro_kw: tuple[float, ...] = ()
    # each capped generator's kW, its output each hour and its credit in the power floor, in the
    # order given; empty without biomass
    capped_kw: tuple[float, ...] = ()
    capped: tuple[np.ndarray, ...] = ()
    capped_firm_kw: tuple[float, ...] = ()
    # each seasonal pool's cohorts' withdrawals each day of the year, kWh, pool by pool in the order
    # the generators give them; empty without cohorts
    cohort_use: tuple[np.ndarray, ...] = ()

    @property
    def genset_kw(self) -> float:
        return self.genset_new_kw + self.genset_kept_kw


@dataclass(frozen=True)
class GensetOption:
    kw: float
    capital_npc: float


@dataclass(frozen=True)
class UnitCandidate:
    kw: float
    capital_npc: float
    rest_npc: float | None
    status: str

    @property
    def npc(self) -> float | None:
        return None if self.rest_npc is None else self.capital_npc + self.rest_npc


def solve(
    load: np.ndarray,
    pv_per_kwp: np.ndarray,
    unit: UnitNPC,
    tech: Technology,
    max_unserved_share: float,
    day_weights: np.ndarray | None = None,
    max_genset_share: float | None = None,
    firm_min_kw: float | None = None,
    genset_options: Sequence[GensetOption] | None = None,
    genset_fixed_kw: float | None = None,
    battery_soh: float = 1.0,
    fixed: tuple[float, float, float, float, float] | None = None,
    wind: Sequence[WindColumn] = (),
    wind_max_kw: float | None = None,
    fixed_wind: Sequence[float] | None = None,
    capped: Sequence[CappedGenerator] = (),
    fixed_capped: Sequence[float] | None = None,
    hydro: Sequence[WindColumn] = (),
    hydro_kw: Sequence[float] = (),
    size_caps: tuple[float, float, float] | None = None,
) -> Solution:
    """Least-NPC sizes and dispatch. `day_weights`, when given, makes the series representative days
    of 24 hours, each standing for its weight in days. `max_genset_share` caps the generator's share
    of the energy served (the cost-against-renewable-share frontier). `firm_min_kw`, when given, is
    the power floor: the battery inverter-charger and the generators, new and kept, at least that,
    its row added and the model solved again only where the optimum without it falls short
    (`floored`); None never adds it, the LP as it was before the floor. `genset_options` searches
    whole-unit capacities with a bound on the rest of NPC (no step passes it, the tests alone);
    `genset_fixed_kw` holds the new generator at one capacity. With neither, the model and solve
    remain unchanged. `capped` adds the generators on a finite yearly fuel after the wind columns
    and `fixed_capped` holds their kW; with none the model is the one before. `hydro` adds one
    column per hydro scheme after the wind columns, each held at its kW in `hydro_kw`: its output
    each hour at most its profile times its kW, the rest spilled, never in wind's cap and never
    firm; with no hydro the model is the one before. `size_caps` holds PV (kWp), the battery (kWh)
    and its inverter (kW) at most these; None, no cap."""
    if len(hydro) != len(hydro_kw):
        raise ValueError("hydro_kw needs one kW a hydro column")
    # hydro's columns sit after wind's and share their place in the layout: held at their kW,
    # outside wind's cap, reported apart
    nwind = len(wind)
    wind = (*wind, *hydro)
    t_build = time.perf_counter()
    load = np.asarray(load, dtype=np.float64)
    cf = np.asarray(pv_per_kwp, dtype=np.float64)
    n = len(load)
    t = np.arange(n)
    if day_weights is None:
        w = np.ones(n)
        prev = (t - 1) % n
    else:
        days = len(day_weights)
        if days * 24 != n:
            raise ValueError("representative days must be 24 hours each")
        w = np.repeat(np.asarray(day_weights, dtype=np.float64), 24)
        prev = (t // 24) * 24 + (t - 1) % 24  # the state of charge wraps within each day

    # columns: Ppv, Eb, Pbi, Pgn (new), Pgk (kept), then per hour ch, dis, soc, gen, un,
    # then one kW column per wind class (none without wind), then per capped generator its
    # kW, its floor credit and its output each hour (none without biomass)
    ich, idis, isoc, igen, iun = 5, 5 + n, 5 + 2 * n, 5 + 3 * n, 5 + 4 * n
    nw = len(wind)
    iw = 5 + 5 * n
    nb = len(capped)
    ib = iw + nw
    budgets = _pool_budgets(capped)
    # the seasonal residue limit: a pool with cohorts, on a chronological year, gets a withdrawal
    # column a cohort for each day it is usable, after every other column; on representative days it
    # keeps its yearly row
    seasonal = _pool_cohorts(capped) if day_weights is None and n % 24 == 0 else {}
    ic = 5 + 5 * n + nw + nb * (n + 2)
    layout: list[tuple[int, np.ndarray]] = []
    for cohorts in seasonal.values():
        for c in cohorts:
            d = np.asarray(sorted(set(c.days)), dtype=np.int64)
            if len(d) and (d.min() < 0 or d.max() >= n // 24):
                raise ValueError("a cohort's days must lie in the year")
            layout.append((ic + sum(len(x) for _, x in layout), d))
    ncol = ic + sum(len(d) for _, d in layout)
    cost = np.zeros(ncol)
    cost[:5] = [
        unit.pv_kwp,
        unit.battery_kwh,
        unit.battery_inverter_kw,
        unit.genset_kw,
        unit.genset_kept_kw,
    ]
    cost[igen : igen + n] = unit.energy_genset_kwh * w
    cost[iun : iun + n] = unit.unserved_kwh * w
    for j, col in enumerate(wind):
        if len(col.profile) != n:
            raise ValueError("a wind profile must have one value an hour")
        cost[iw + j] = col.npc_per_kw
    lower = np.zeros(ncol)
    upper = np.full(ncol, INF)
    upper[4] = max(tech.genset_existing_kw, 0.0)
    upper[iun : iun + n] = load
    if genset_options is not None:
        if not genset_options:
            raise ValueError("genset_options must contain at least one capacity")
        cost[3] = 0.0
        upper[3] = max(o.kw for o in genset_options)
    elif genset_fixed_kw is not None:
        lower[3] = upper[3] = genset_fixed_kw
    if size_caps is not None:
        upper[:3] = size_caps
    if fixed is not None:
        lower[:5] = fixed
        upper[:5] = fixed
    if fixed_wind is not None:
        if len(fixed_wind) != nwind:
            raise ValueError("fixed_wind needs one kW a wind column")
        lower[iw : iw + nwind] = fixed_wind
        upper[iw : iw + nwind] = fixed_wind
    else:
        for j, col in enumerate(wind[:nwind]):
            if col.held_kw is not None:
                lower[iw + j] = upper[iw + j] = float(col.held_kw)
    if hydro:
        lower[iw + nwind : iw + nw] = hydro_kw
        upper[iw + nwind : iw + nw] = hydro_kw
    if fixed_capped is not None and len(fixed_capped) != nb:
        raise ValueError("fixed_capped needs one kW a capped generator")
    for j, g in enumerate(capped):
        b = ib + j * (n + 2)
        cost[b] = g.npc_per_kw
        cost[b + 2 : b + 2 + n] = g.npc_per_kwh * w
        if g.max_kw is not None:
            upper[b] = max(float(g.max_kw), 0.0)
        upper[b + 1] = max(float(g.firm_kw_max), 0.0) if g.firm_kw_max is not None else 0.0
        if fixed_capped is not None:
            lower[b] = upper[b] = fixed_capped[j]
        elif g.held_kw is not None:
            lower[b] = upper[b] = max(float(g.held_kw), 0.0)

    rows: list[np.ndarray] = []
    cols: list[np.ndarray] = []
    vals: list[np.ndarray] = []
    lo: list[np.ndarray] = []
    hi: list[np.ndarray] = []
    k = 0

    def put(r: np.ndarray, c: np.ndarray, v: np.ndarray) -> None:
        rows.append(r)
        cols.append(c)
        vals.append(v)

    one = np.ones(n)
    # supply at least meets load: cf*Ppv + dis - ch + gen + un >= load (surplus dumped)
    r = k + t
    put(r, np.zeros(n, dtype=np.int64), cf)
    put(r, idis + t, one)
    put(r, ich + t, -one)
    put(r, igen + t, one)
    put(r, iun + t, one)
    for j, col in enumerate(wind):
        put(r, np.full(n, iw + j, dtype=np.int64), np.asarray(col.profile, dtype=np.float64))
    for j in range(nb):
        put(r, ib + j * (n + 2) + 2 + t, one)
    lo.append(load)
    hi.append(np.full(n, INF))
    k += n
    # state of charge: soc[t] - soc[prev] - eta_c ch[t] + dis[t] / eta_d = 0
    r = k + t
    put(r, isoc + t, one)
    put(r, isoc + prev, -one)
    put(r, ich + t, np.full(n, -tech.eta_charge))
    put(r, idis + t, np.full(n, 1.0 / tech.eta_discharge))
    lo.append(np.zeros(n))
    hi.append(np.zeros(n))
    k += n
    # soc <= Eb, ch <= Pbi, dis <= Pbi, gen <= Pgn + Pgk
    for var, caps in ((isoc, (1,)), (ich, (2,)), (idis, (2,)), (igen, (3, 4))):
        r = k + t
        put(r, var + t, one)
        for cap in caps:
            put(r, np.full(n, cap), -one * battery_soh if cap == 1 else -one)
        lo.append(np.full(n, -INF))
        hi.append(np.zeros(n))
        k += n
    # the inverter-charger is at most c_rate kW per usable kWh: Pbi - c Eb <= 0
    put(np.array([k]), np.array([2]), np.array([1.0]))
    put(np.array([k]), np.array([1]), np.array([-tech.c_rate]))
    lo.append(np.array([-INF]))
    hi.append(np.array([0.0]))
    k += 1
    # reliability: weighted unserved energy at most the share of weighted load
    put(np.full(n, k), iun + t, w)
    lo.append(np.array([-INF]))
    hi.append(np.array([max_unserved_share * float((w * load).sum())]))
    k += 1
    if max_genset_share is not None:
        # generator energy at most the share of the energy served: gen + share*un <= share*load
        share = max(float(max_genset_share), 0.0)
        put(np.full(n, k), igen + t, w)
        put(np.full(n, k), iun + t, share * w)
        lo.append(np.array([-INF]))
        hi.append(np.array([share * float((w * load).sum())]))
        k += 1
    if nwind and wind_max_kw is not None:
        # the wind classes together at most the candidate's cap (a D screening bound)
        put(np.full(nwind, k), iw + np.arange(nwind), np.ones(nwind))
        lo.append(np.array([-INF]))
        hi.append(np.array([max(float(wind_max_kw), 0.0)]))
        k += 1
    for j, g in enumerate(capped):
        b = ib + j * (n + 2)
        # each hour's output at most the nameplate times its availability: out - a P <= 0
        r = k + t
        put(r, b + 2 + t, one)
        put(r, np.full(n, b), np.full(n, -float(g.availability)))
        lo.append(np.full(n, -INF))
        hi.append(np.zeros(n))
        k += n
        # the floor credit at most the nameplate times its availability: c - a P <= 0
        put(np.array([k]), np.array([b + 1]), np.array([1.0]))
        put(np.array([k]), np.array([b]), np.array([-float(g.availability)]))
        lo.append(np.array([-INF]))
        hi.append(np.array([0.0]))
        k += 1
    at = 0
    for pool, budget in budgets.items():
        if pool in seasonal:
            # each day's output of the pool's generators equals that day's withdrawals from
            # the cohorts usable that day: a day with none usable burns nothing
            ndays = n // 24
            for j, g in enumerate(capped):
                if g.pool == pool:
                    put(k + t // 24, ib + j * (n + 2) + 2 + t, one)
            mine = layout[at : at + len(seasonal[pool])]
            for start, d in mine:
                put(k + d, start + np.arange(len(d)), -np.ones(len(d)))
            lo.append(np.zeros(ndays))
            hi.append(np.zeros(ndays))
            k += ndays
            # each cohort gives at most its net electricity over its days
            for (start, d), c in zip(mine, seasonal[pool], strict=True):
                put(np.full(len(d), k), start + np.arange(len(d)), np.ones(len(d)))
                lo.append(np.array([-INF]))
                hi.append(np.array([max(float(c.kwh), 0.0)]))
                k += 1
            at += len(mine)
            continue
        # the pool's weighted year of output at most its budget of net electricity
        for j, g in enumerate(capped):
            if g.pool == pool:
                put(np.full(n, k), ib + j * (n + 2) + 2 + t, w)
        lo.append(np.array([-INF]))
        hi.append(np.array([max(budget, 0.0)]))
        k += 1
    for pool, pool_cap in _pool_credit_caps(capped).items():
        # the pool's floor credit, summed over its generators, at most what its year keeps up
        # (bounded one by one, two generators on one pool earned it twice). One generator's column
        # bound already says it, so the row is added only for two
        js = [j for j, g in enumerate(capped) if g.pool == pool and g.firm_kw_max is not None]
        if len(js) > 1:
            put(
                np.full(len(js), k),
                np.array([ib + j * (n + 2) + 1 for j in js]),
                np.ones(len(js)),
            )
            lo.append(np.array([-INF]))
            hi.append(np.array([pool_cap]))
            k += 1
    # the power floor's columns: the inverter-charger, the generators new and kept, and each
    # capped generator's credit
    firm_cols = np.array([2, 3, 4, *(ib + j * (n + 2) + 1 for j in range(nb))], dtype=np.int32)

    a = sparse.csc_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(k, ncol)
    )
    h = highspy.Highs()  # type: ignore[no-untyped-call]
    h.setOptionValue("output_flag", False)
    # one thread whatever the cores, a fixed seed; the simplex stops at the optimum, never on the
    # clock. The objective and the sizes are the same on any thread count, but the LP has many
    # equally cheap dispatches and which one comes back depends on the threads and on the last bits
    # of the inputs
    h.setOptionValue("threads", 1)
    h.setOptionValue("random_seed", 0)
    lp = highspy.HighsLp()
    lp.num_col_ = ncol
    lp.num_row_ = k
    lp.col_cost_ = cost
    lp.col_lower_ = lower
    lp.col_upper_ = upper
    lp.row_lower_ = np.concatenate(lo)
    lp.row_upper_ = np.concatenate(hi)
    lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
    lp.a_matrix_.start_ = a.indptr
    lp.a_matrix_.index_ = a.indices
    lp.a_matrix_.value_ = a.data
    h.passModel(lp)
    build_s = time.perf_counter() - t_build
    if genset_options is not None:
        found = _search_gensets(
            h, genset_options, firm_min_kw, n, k, build_s, nw, capped, firm_cols, ncol, layout
        )
        return (
            replace(found, wind_kw=found.wind_kw[:nwind], hydro_kw=found.wind_kw[nwind:])
            if hydro
            else found
        )
    t_solve = time.perf_counter()
    h.run()
    solve_s = time.perf_counter() - t_solve
    status = h.modelStatusToString(h.getModelStatus())
    x = np.asarray(h.getSolution().col_value, dtype=np.float64)
    floored = False
    if (
        firm_min_kw is not None
        and status == "Optimal"
        and len(x) == ncol
        and _firm(x, n, nw, capped) < float(firm_min_kw) - FLOOR_TOLERANCE_KW
    ):
        # the power floor: firm power, Pbi + Pgn + Pgk >= floor, added to the solved model and
        # solved again from its optimal basis. PV gives nothing at the evening peak the floor stands
        # for; Pgn has no upper bound, so the row is always met
        h.addRow(
            max(float(firm_min_kw), 0.0),
            INF,
            len(firm_cols),
            firm_cols,
            np.ones(len(firm_cols), dtype=np.float64),
        )
        t_again = time.perf_counter()
        h.run()
        solve_s += time.perf_counter() - t_again
        status = h.modelStatusToString(h.getModelStatus())
        x = np.asarray(h.getSolution().col_value, dtype=np.float64)
        k += 1
        floored = True
    if len(x) != ncol:
        x = np.zeros(ncol)
    x = np.maximum(x, 0.0)  # clear solver noise below zero
    ckw, cout, cfirm = _capped_out(x, n, nw, capped)
    return Solution(
        status=status,
        objective=float(h.getInfo().objective_function_value),
        pv_kwp=float(x[0]),
        battery_kwh=float(x[1]),
        battery_inverter_kw=float(x[2]),
        genset_new_kw=float(x[3]),
        genset_kept_kw=float(x[4]),
        charge=x[ich : ich + n],
        discharge=x[idis : idis + n],
        soc=x[isoc : isoc + n],
        genset=x[igen : igen + n],
        unserved=x[iun : iun + n],
        build_s=build_s,
        solve_s=solve_s,
        rows=k,
        cols=ncol,
        floored=floored,
        wind_kw=tuple(float(v) for v in x[iw : iw + nwind]),
        hydro_kw=tuple(float(v) for v in x[iw + nwind : iw + nw]),
        capped_kw=ckw,
        capped=cout,
        capped_firm_kw=cfirm,
        cohort_use=_cohort_out(x, n, layout),
    )


def _pool_cohorts(capped: Sequence[CappedGenerator]) -> dict[str, tuple[Cohort, ...]]:
    """Each fuel pool's cohorts, once, for the pools that have them: the generators on one
    pool share them."""
    out: dict[str, tuple[Cohort, ...]] = {}
    seen: set[str] = set()
    for g in capped:
        if g.pool in seen and out.get(g.pool, ()) != tuple(g.cohorts):
            raise ValueError(f"the generators on pool {g.pool!r} must give one set of cohorts")
        seen.add(g.pool)
        if g.cohorts:
            out[g.pool] = tuple(g.cohorts)
    return out


def _cohort_out(
    x: np.ndarray, n: int, layout: Sequence[tuple[int, np.ndarray]]
) -> tuple[np.ndarray, ...]:
    """Each cohort's withdrawal each day of the year (zero on the days it is not usable)."""
    out = []
    for start, d in layout:
        use = np.zeros(n // 24 if n else 0)
        use[d] = x[start : start + len(d)]
        out.append(use)
    return tuple(out)


def _pool_budgets(capped: Sequence[CappedGenerator]) -> dict[str, float]:
    """Each fuel pool's budget, once: the generators on one pool share it."""
    out: dict[str, float] = {}
    for g in capped:
        if g.pool in out and abs(out[g.pool] - float(g.budget_kwh)) > 1e-9:
            raise ValueError(f"the generators on pool {g.pool!r} must give one budget")
        out[g.pool] = float(g.budget_kwh)
    return out


def _pool_credit_caps(capped: Sequence[CappedGenerator]) -> dict[str, float]:
    """Each fuel pool's floor credit cap, once: what the pool's year keeps up over the
    conditional-availability hours, shared by every credit-bearing generator on it."""
    out: dict[str, float] = {}
    for g in capped:
        if g.firm_kw_max is None:
            continue
        cap = max(float(g.firm_kw_max), 0.0)
        if g.pool in out and abs(out[g.pool] - cap) > 1e-9:
            raise ValueError(f"the generators on pool {g.pool!r} must give one floor credit cap")
        out[g.pool] = cap
    return out


def pool_credit(kw: Sequence[float], capped: Sequence[CappedGenerator]) -> list[float]:
    """Each capped generator's floor credit at its kW: its pool's available nameplate, capped once
    by what the pool's year keeps up, shared among the pool's generators by their available
    nameplate. One generator on a pool reads its available nameplate and its bound, the lower."""
    caps = _pool_credit_caps(capped)
    avail = [
        float(g.availability) * max(float(p), 0.0) if g.firm_kw_max is not None else 0.0
        for g, p in zip(capped, kw, strict=True)
    ]
    total: dict[str, float] = {}
    for g, a in zip(capped, avail, strict=True):
        total[g.pool] = total.get(g.pool, 0.0) + a
    out: list[float] = []
    for g, a in zip(capped, avail, strict=True):
        if g.firm_kw_max is None or a <= 0.0:
            out.append(0.0)
            continue
        pooled = total[g.pool]
        out.append(a if pooled <= caps[g.pool] else caps[g.pool] * a / pooled)
    return out


def _firm(x: np.ndarray, n: int, nw: int, capped: Sequence[CappedGenerator]) -> float:
    """The firm power of a solution without the floor's row: the inverter-charger, the
    generators new and kept, and what the capped generators' credit may give (each pool's
    available nameplate and its cap, the lower, once a pool), since the credit columns are
    free until the row exists."""
    out = float(x[2] + x[3] + x[4])
    ib = 5 + 5 * n + nw
    kw = [float(x[ib + j * (n + 2)]) for j in range(len(capped))]
    return out + sum(pool_credit(kw, capped))


def _capped_out(
    x: np.ndarray, n: int, nw: int, capped: Sequence[CappedGenerator]
) -> tuple[tuple[float, ...], tuple[np.ndarray, ...], tuple[float, ...]]:
    """Each capped generator's kW, its output each hour and its floor credit."""
    ib = 5 + 5 * n + nw
    base = [ib + j * (n + 2) for j in range(len(capped))]
    return (
        tuple(float(x[b]) for b in base),
        tuple(x[b + 2 : b + 2 + n] for b in base),
        tuple(float(x[b + 1]) for b in base),
    )


def _search_gensets(
    h: highspy.Highs,
    options: Sequence[GensetOption],
    floor: float | None,
    n: int,
    rows: int,
    build_s: float,
    nw: int = 0,
    capped: Sequence[CappedGenerator] = (),
    firm_cols: np.ndarray | None = None,
    ncol: int | None = None,
    layout: Sequence[tuple[int, np.ndarray]] = (),
) -> Solution:
    """Exact capital-plus-rest bound, reusing the free-capacity LP's basis."""
    started = time.perf_counter()
    floor_row = False
    cols = np.array([2, 3, 4], dtype=np.int32) if firm_cols is None else firm_cols

    def optimize() -> Solution:
        nonlocal floor_row
        if floor_row:
            h.changeRowBounds(rows, -INF, INF)
        h.run()
        status = h.modelStatusToString(h.getModelStatus())
        x = np.asarray(h.getSolution().col_value, dtype=np.float64)
        floored = False
        if (
            status == "Optimal"
            and floor is not None
            and _firm(x, n, nw, capped) < floor - FLOOR_TOLERANCE_KW
        ):
            if floor_row:
                h.changeRowBounds(rows, max(floor, 0.0), INF)
            else:
                h.addRow(max(floor, 0.0), INF, len(cols), cols, np.ones(len(cols)))
                floor_row = True
            h.run()
            status = h.modelStatusToString(h.getModelStatus())
            x = np.asarray(h.getSolution().col_value, dtype=np.float64)
            floored = True
        x = np.maximum(x, 0.0)
        ckw, cout, cfirm = _capped_out(x, n, nw, capped)
        return Solution(
            status=status,
            objective=float(h.getInfo().objective_function_value),
            pv_kwp=float(x[0]),
            battery_kwh=float(x[1]),
            battery_inverter_kw=float(x[2]),
            genset_new_kw=float(x[3]),
            genset_kept_kw=float(x[4]),
            charge=x[5 : 5 + n],
            discharge=x[5 + n : 5 + 2 * n],
            soc=x[5 + 2 * n : 5 + 3 * n],
            genset=x[5 + 3 * n : 5 + 4 * n],
            unserved=x[5 + 4 * n : 5 + 5 * n],
            build_s=build_s,
            solve_s=0.0,
            rows=rows + int(floored),
            cols=ncol if ncol is not None else 5 + 5 * n + nw,
            floored=floored,
            wind_kw=tuple(float(v) for v in x[5 + 5 * n : 5 + 5 * n + nw]),
            capped_kw=ckw,
            capped=cout,
            capped_firm_kw=cfirm,
            cohort_use=_cohort_out(x, n, layout),
        )

    bound = optimize()
    if bound.status != "Optimal":
        return replace(bound, solve_s=time.perf_counter() - started)
    basis = h.getBasis()
    basis_floor = floor_row
    best: Solution | None = None
    candidates: list[UnitCandidate] = []
    for option in sorted(options, key=lambda o: (o.capital_npc, o.kw)):
        if best is not None and option.capital_npc + bound.objective >= best.objective - 1e-9:
            break
        # A candidate may add the floor's row to a bound that did not need it.
        if floor_row and not basis_floor:
            h.deleteRows(1, np.array([rows], dtype=np.int32))
            floor_row = False
        h.changeColBounds(3, option.kw, option.kw)
        h.setBasis(basis)
        trial = optimize()
        candidate = UnitCandidate(
            option.kw,
            option.capital_npc,
            trial.objective if trial.status == "Optimal" else None,
            trial.status,
        )
        candidates.append(candidate)
        npc = candidate.npc
        if npc is not None and (
            best is None
            or npc < best.objective - 1e-9
            or (abs(npc - best.objective) <= 1e-9 and option.kw < best.genset_new_kw)
        ):
            best = replace(trial, objective=npc, genset_choice=option)
    return replace(
        best if best is not None else bound,
        status=best.status if best is not None else "Infeasible",
        genset_bound=bound.objective,
        genset_candidates=tuple(candidates),
        solve_s=time.perf_counter() - started,
    )


def representative_days(
    load: np.ndarray,
    pv_per_kwp: np.ndarray,
    k: int = 24,
    seed: int = 0,
    wind: Sequence[np.ndarray] = (),
) -> tuple[np.ndarray, np.ndarray]:
    """K representative days of a year (indices and weights in days).

    k-means on each day's load and PV shape (each scaled to the year's maximum), the member closest
    to each centre stands for its cluster. Members equally close (within a billionth) all stand for
    it and share its weight, identical days once: a cluster of two days has its centre at their
    midpoint, so the two are always equally close, and picking one let the last bits of the inputs
    choose. The day with the largest load not covered by the sun (the year's hardest day) is always
    kept, weight one, so the sizes see it.

    The hardest day still reads the sun only: wind gets no firm credit.
    """
    from scipy.cluster.vq import kmeans2

    days = len(load) // 24
    lx = np.asarray(load[: days * 24], dtype=np.float64).reshape(days, 24)
    px = np.asarray(pv_per_kwp[: days * 24], dtype=np.float64).reshape(days, 24)
    blocks = [lx / max(lx.max(), 1e-9), px / max(px.max(), 1e-9)]
    for prof in wind:
        wx = np.asarray(prof[: days * 24], dtype=np.float64).reshape(days, 24)
        blocks.append(wx / max(wx.max(), 1e-9))
    feats = np.hstack(blocks)
    k = max(1, min(k, days - 1))
    centres, label = kmeans2(feats, k - 1 if k > 1 else 1, seed=seed, minit="++")
    picks: list[int] = []
    weights: list[float] = []
    for c in range(len(centres)):
        members = np.flatnonzero(label == c)
        if len(members) == 0:
            continue
        d = ((feats[members] - centres[c]) ** 2).sum(axis=1)
        closest = members[np.isclose(d, d.min(), rtol=1e-9, atol=1e-15)]
        # the same day twice is the same constraints twice, so identical days stand once
        _, first = np.unique(feats[closest], axis=0, return_index=True)
        keep = closest[np.sort(first)]
        for day in keep:
            picks.append(int(day))
            weights.append(float(len(members)) / len(keep))
    hard = int(np.argmax((lx - px * (lx.sum() / max(px.sum(), 1e-9))).sum(axis=1)))
    if hard in picks:
        return np.array(picks), np.array(weights)
    owner = int(label[hard])
    idx = [i for i, p in enumerate(picks) if label[p] == owner]
    if idx and weights[idx[0]] > 1:
        weights[idx[0]] -= 1.0
    picks.append(hard)
    weights.append(1.0)
    order = np.argsort(picks)
    return np.array(picks)[order], np.array(weights)[order]
