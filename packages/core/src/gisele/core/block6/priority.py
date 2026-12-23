"""The critical load served first, a fixed-plant replay of the design year.

Of the method's three modes this is the fixed-plant replay: the sizes block 6 chose are held, and
the design year's 8,760 hours are dispatched again in order, with the shortage split between the
critical subset and the rest. Sizing on the classes (priority design) is a later case; no investment
here is bought for the critical load.

The replay is one linear programme on one bus:

- each hour's unserved is two terms, critical Uc <= C and noncritical Un <= N = L - C;
- strict priority: noncritical service cannot coexist with unmet critical load in an hour.
  The method's exact form is the disjunction Uc <= C z, Sn <= N (1 - z) with z binary. On
  one bus with one controllable group the linear programme meets it at every optimum
  without the binary, as long as an unserved critical kWh costs more than a noncritical
  one: shifting a kW of service from the rest to the critical part leaves the hour's
  balance as it was and lowers the cost. Each hour is checked after the solve, and the
  record says how many hours break it (none, or the replay is not a priority result);
- lexicographic in two stages: the year's critical unserved is minimised first, then the cost is
  minimised with that minimum held. In the second stage a critical kWh unserved costs the
  noncritical one times `block6.critical_unserved_weight`, which keeps strict priority within each
  hour; a finite weight alone would not fix the minimum (a generator dearer than the weight's lost
  load would be left idle);
- one state of charge, in two parts: the free part and an optional reserve of
  `block6.critical_reserve_kwh` (0 by default, no reserve; a request above the bank's usable
  kWh is held at the bank and reported as a partial reserve), each with its own balance and
  efficiencies applied once. Reserve energy serves only the critical load; it is charged
  back from the same plant. The total stays within the bank's usable kWh;
- chronological and without the cyclic wrap: the year starts at the sizing dispatch's
  state of charge at its last hour (its steady state, D) with the reserve full where the bank
  holds it, and the bank's total ends no lower than it started, so no free full storage and
  no terminal depletion. The reserve's own level at the year's end is reported, not required;
- a perfect-forecast benchmark: the optimiser sees the whole year's load and PV, so an hour's
  dispatch can depend on later hours. It is what the fixed plant can do with full knowledge, not a
  causal controller with limited forecasts;
- the same service promise as the sizing: the year's unserved at most block 6's
  `max_unserved_share` of the load, with the same unit costs of fuel and lost load.

The grouping is "assumed separable": GISEle has no documented controllable circuits, so the critical
load is taken as one group the controller can serve alone. MicroGridsPy is not replayed: its
priority result would be unsupported (it starts each year with a full battery).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import highspy
import numpy as np
from scipy import sparse

from gisele.core.types import Tag, Value

INF = highspy.kHighsInf
# block 6's parameters that exist only while the replay is on: kept out of its stored
# output otherwise, so a run that leaves the switch is the default's bytes
PARAM_KEYS = ("critical_priority", "critical_reserve_kwh", "critical_unserved_weight")
TOLERANCE_KW = 1e-6
# a reserve kWh released costs this share of a lost kWh, so the bank's free part serves first
# and the reserve is drawn only where the free part, the PV and the generator cannot serve
# the critical load (a tie-break: without it the solver may cycle the reserve every day)
RESERVE_TIE = 1e-6
MODE = (
    "fixed-plant chronological perfect-forecast replay of the design year: the sizes held, the "
    "hours dispatched again in order with the critical subset served first, the whole year's "
    "load and PV known to the optimiser; a benchmark of what the plant can do, not a causal "
    "controller"
)
GROUPING = (
    "assumed separable: one bus and one controllable critical group; GISEle has no documented "
    "facility circuits"
)
INITIAL = (
    "the sizing dispatch's state of charge at the year's last hour, its steady state (D), with "
    "the reserve full where the bank holds it; the bank's total ends the year no lower than it "
    "started, and the reserve's own level at the end is reported, not required"
)
PROMISE = "the sizing's promise: the year's unserved at most block 6's max_unserved_share"
RULE = (
    "Uc <= C, Un <= L - C; lexicographic in two stages: the year's critical unserved minimised "
    "first, then the cost with that minimum held, where a critical kWh unserved costs the "
    "noncritical one times block6.critical_unserved_weight; strict priority checked each hour "
    "(no hour with unmet critical load and noncritical service), on a fixed plant"
)
# a second-stage cap a hair above the first stage's minimum, for the solver's tolerance
STAGE_TOL_KWH = 1e-9
NOT_ENERGY = (
    "energy in hourly bins: not uptime, transfer time, power quality or clinical continuity"
)


@dataclass(frozen=True)
class Plant:
    """The fixed plant the replay holds: block 6's sizes."""

    pv_kwp: float
    battery_kwh: float
    inverter_kw: float
    genset_kw: float
    eta_charge: float
    eta_discharge: float
    battery_soh: float = 1.0


@dataclass(frozen=True)
class Replay:
    status: str
    critical_unserved: np.ndarray
    noncritical_unserved: np.ndarray
    genset: np.ndarray
    soc_free: np.ndarray
    soc_reserve: np.ndarray
    discharge_reserve: np.ndarray
    charge_reserve: np.ndarray
    violations: int
    # the reserve as solved: what was asked, what the bank could hold, what it held at the start,
    # and the first stage's minimum
    reserve_requested: float = 0.0
    reserve_effective: float = 0.0
    reserve_initial: float = 0.0
    critical_minimum: float = 0.0


def replay(
    load: np.ndarray,
    pv_per_kwp: np.ndarray,
    critical: np.ndarray,
    plant: Plant,
    *,
    genset_cost: float,
    unserved_cost: float,
    max_unserved_share: float | None,
    soc_start: float,
    reserve_kwh: float = 0.0,
    critical_weight: float = 1000.0,
    hold_terminal: bool = True,
) -> Replay:
    """The design year dispatched again in order on the fixed plant, critical first, in two
    stages: the year's critical unserved minimised, then the cost with that minimum held.
    `hold_terminal` keeps the bank's total at the year's end at least at its start (no
    terminal depletion); off only for a short fixture that drains a stored bank."""
    load = np.asarray(load, dtype=np.float64)
    crit = np.asarray(critical, dtype=np.float64)
    cf = np.asarray(pv_per_kwp, dtype=np.float64)
    n = len(load)
    if crit.shape != load.shape or cf.shape != load.shape:
        raise ValueError("the critical series, the load and the PV must share a clock")
    if bool((crit < -TOLERANCE_KW).any()) or bool((crit > load + TOLERANCE_KW).any()):
        raise ValueError("the critical subset must lie within the load in every hour")
    if reserve_kwh < 0 or critical_weight <= 1.0:
        raise ValueError("the reserve is at least 0 and the critical weight above 1")
    crit = np.clip(crit, 0.0, load)
    usable = plant.battery_kwh * plant.battery_soh
    reserve = min(float(reserve_kwh), usable)
    soc_start = min(max(float(soc_start), 0.0), usable)
    r0 = min(reserve, soc_start)
    f0 = soc_start - r0
    t = np.arange(n)
    # columns per hour: ch_f, ch_r, dis_f, dis_r, soc_f, soc_r, gen, u_c, u_n
    names = ("chf", "chr", "disf", "disr", "socf", "socr", "gen", "uc", "un")
    col = {k: i * n for i, k in enumerate(names)}
    ncol = len(names) * n
    cost = np.zeros(ncol)
    cost[col["gen"] : col["gen"] + n] = genset_cost
    cost[col["un"] : col["un"] + n] = unserved_cost
    cost[col["uc"] : col["uc"] + n] = unserved_cost * critical_weight
    cost[col["disr"] : col["disr"] + n] = unserved_cost * RESERVE_TIE
    lower = np.zeros(ncol)
    upper = np.full(ncol, INF)
    upper[col["socr"] : col["socr"] + n] = reserve
    upper[col["gen"] : col["gen"] + n] = plant.genset_kw
    upper[col["uc"] : col["uc"] + n] = crit
    upper[col["un"] : col["un"] + n] = load - crit
    if reserve <= 0:
        upper[col["chr"] : col["chr"] + n] = 0.0
        upper[col["disr"] : col["disr"] + n] = 0.0

    rows: list[np.ndarray] = []
    cols: list[np.ndarray] = []
    vals: list[np.ndarray] = []
    lo: list[np.ndarray] = []
    hi: list[np.ndarray] = []
    k = 0
    one = np.ones(n)

    def put(r: np.ndarray, c: np.ndarray, v: np.ndarray) -> None:
        rows.append(r)
        cols.append(c)
        vals.append(v)

    def block(terms: list[tuple[str, float]], low: np.ndarray, high: np.ndarray) -> None:
        nonlocal k
        r = k + t
        for name, coef in terms:
            put(r, col[name] + t, one * coef)
        lo.append(low)
        hi.append(high)
        k += n

    pv = cf * plant.pv_kwp
    # the bus: PV + discharge - charge + generator + unserved >= load (surplus spilled)
    block(
        [("disf", 1), ("disr", 1), ("chf", -1), ("chr", -1), ("gen", 1), ("uc", 1), ("un", 1)],
        load - pv,
        np.full(n, INF),
    )
    # reserve energy serves only the critical load: dis_r + u_c <= C
    block([("disr", 1), ("uc", 1)], np.full(n, -INF), crit)
    # each part's state of charge, in order from the start (no wrap)
    for soc, ch, dis, start in (("socf", "chf", "disf", f0), ("socr", "chr", "disr", r0)):
        r = k + t
        put(r, col[soc] + t, one)
        put(r[1:], col[soc] + t[:-1], -one[1:])
        put(r, col[ch] + t, np.full(n, -plant.eta_charge))
        put(r, col[dis] + t, np.full(n, 1.0 / plant.eta_discharge))
        rhs = np.zeros(n)
        rhs[0] = start
        lo.append(rhs)
        hi.append(rhs.copy())
        k += n
    # one bank: the two parts within its usable kWh; one inverter-charger each way
    block([("socf", 1), ("socr", 1)], np.full(n, -INF), np.full(n, usable))
    block([("chf", 1), ("chr", 1)], np.full(n, -INF), np.full(n, plant.inverter_kw))
    block([("disf", 1), ("disr", 1)], np.full(n, -INF), np.full(n, plant.inverter_kw))
    if hold_terminal:
        # the year ends no lower than it started
        put(np.array([k, k]), np.array([col["socf"] + n - 1, col["socr"] + n - 1]), np.ones(2))
        lo.append(np.array([f0 + r0]))
        hi.append(np.array([INF]))
        k += 1
    if max_unserved_share is not None:
        put(np.full(n, k), col["uc"] + t, one)
        put(np.full(n, k), col["un"] + t, one)
        lo.append(np.array([-INF]))
        hi.append(np.array([max_unserved_share * float(load.sum())]))
        k += 1

    a = sparse.csc_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(k, ncol)
    )
    h = highspy.Highs()  # type: ignore[no-untyped-call]
    h.setOptionValue("output_flag", False)
    h.setOptionValue("threads", 1)
    h.setOptionValue("random_seed", 0)
    lp = highspy.HighsLp()
    lp.num_col_ = ncol
    lp.num_row_ = k
    lp.col_lower_ = lower
    lp.col_upper_ = upper
    lp.row_lower_ = np.concatenate(lo)
    lp.row_upper_ = np.concatenate(hi)
    lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
    lp.a_matrix_.start_ = a.indptr
    lp.a_matrix_.index_ = a.indices
    lp.a_matrix_.value_ = a.data
    # stage 1: the least critical energy unserved the plant allows within the promise
    stage1 = np.zeros(ncol)
    stage1[col["uc"] : col["uc"] + n] = 1.0
    lp.col_cost_ = stage1
    h.passModel(lp)
    h.run()
    status = h.modelStatusToString(h.getModelStatus())
    z = np.zeros(n)
    meta = {
        "reserve_requested": float(reserve_kwh),
        "reserve_effective": reserve,
        "reserve_initial": r0,
    }
    if status != "Optimal":
        return Replay(status, z, z, z, z, z, z, z, 0, **meta)
    minimum = max(float(h.getInfo().objective_function_value), 0.0)
    # stage 2: the cost, with the critical unserved held at that minimum
    uc_idx = np.arange(col["uc"], col["uc"] + n, dtype=np.int32)
    h.addRow(-INF, minimum + STAGE_TOL_KWH, n, uc_idx, np.ones(n))
    h.changeColsCost(ncol, np.arange(ncol, dtype=np.int32), cost)
    h.run()
    status = h.modelStatusToString(h.getModelStatus())
    x = np.asarray(h.getSolution().col_value, dtype=np.float64)
    if status != "Optimal" or len(x) != ncol:
        return Replay(status, z, z, z, z, z, z, z, 0, **meta, critical_minimum=minimum)
    x = np.maximum(x, 0.0)

    def get(name: str) -> np.ndarray:
        out: np.ndarray = x[col[name] : col[name] + n]
        return out

    uc, un = get("uc"), get("un")
    served_n = (load - crit) - un
    violations = int(((uc > TOLERANCE_KW) & (served_n > TOLERANCE_KW)).sum())
    return Replay(
        status,
        uc,
        un,
        get("gen"),
        get("socf"),
        get("socr"),
        get("disr"),
        get("chr"),
        violations,
        **meta,
        critical_minimum=minimum,
    )


def episodes(short: np.ndarray) -> list[int]:
    """The lengths of the runs of consecutive hours with a shortage, on a continuous clock."""
    out: list[int] = []
    run = 0
    for s in np.asarray(short, dtype=bool):
        if s:
            run += 1
        elif run:
            out.append(run)
            run = 0
    if run:
        out.append(run)
    return out


def record(
    rp: Replay,
    critical: np.ndarray,
    load: np.ndarray,
    sizing_unserved: np.ndarray,
    *,
    reserve_kwh: float,
    critical_weight: float,
    period: str,
    reserve_tag: Tag = Tag.DEFAULT,
    weight_tag: Tag = Tag.DEFAULT,
    reserve_basis: str = "",
    weight_basis: str = "",
) -> dict[str, Any]:
    """The `priority` part of block 6's critical record. The reserve is reported as it was solved:
    requested, effective (at most the bank's usable kWh), held at the start, its shortfall and its
    level at the year's end, never the request as an achieved reserve. An edited reserve or weight
    keeps its own U or M tag."""
    requested_r = float(reserve_kwh)
    effective_r = float(rp.reserve_effective)
    initial_r = float(rp.reserve_initial)
    shortfall = max(requested_r - min(effective_r, initial_r), 0.0)
    if requested_r <= 0:
        reserve_status, reserve_why = "none", "no reserve requested"
    elif shortfall > TOLERANCE_KW:
        reserve_status = "partial"
        reserve_why = (
            f"the request of {requested_r:g} kWh is above what the bank holds: "
            f"{effective_r:g} kWh of usable storage, {initial_r:g} kWh held at the start"
        )
    else:
        reserve_status, reserve_why = "held", "the request is held from the start"
    base: dict[str, Any] = {
        "mode": MODE,
        "period": period,
        "grouping": GROUPING,
        "initial_state": INITIAL,
        "promise": PROMISE,
        "rule": RULE,
        "note": NOT_ENERGY,
        "reserve_kwh": Value(
            value=round(requested_r, 3),
            unit="kWh",
            tag=reserve_tag,
            note=(f"{reserve_basis}; " if reserve_basis else "")
            + "block6.critical_reserve_kwh, the reserve requested: held for the critical "
            "load, released in its shortage, charged back from the plant; 0, no reserve, a "
            "placeholder (D)",
        ),
        "reserve_effective_kwh": Value(
            value=round(effective_r, 3),
            unit="kWh",
            tag=Tag.DEFAULT,
            note="the reserve the replay solved with: the request, at most the bank's usable kWh",
        ),
        "reserve_initial_kwh": Value(
            value=round(initial_r, 3),
            unit="kWh",
            tag=Tag.DEFAULT,
            note="the reserve held at the year's start, at most the starting state of charge",
        ),
        "reserve_shortfall_kwh": Value(
            value=round(shortfall, 3),
            unit="kWh",
            tag=Tag.DEFAULT,
            note="the request less what was held at the start",
        ),
        "reserve_status": reserve_status,
        "reserve_reason": reserve_why,
        "critical_weight": Value(
            value=float(critical_weight),
            unit="x",
            tag=weight_tag,
            note=(f"{weight_basis}; " if weight_basis else "")
            + "block6.critical_unserved_weight: in the second stage a critical kWh unserved "
            "costs the noncritical one times this, which keeps strict priority within each "
            "hour; the first stage already minimises the year's critical unserved (D)",
        ),
        "forecast": "perfect: the optimiser sees the whole design year's load and PV; a "
        "benchmark, not a causal controller",
    }
    if rp.status != "Optimal":
        return {
            **base,
            "status": "infeasible",
            "reason": f"the replay returned {rp.status}: the reserve cannot be held within "
            "the sizing's promise on this plant",
        }
    c = np.asarray(critical, dtype=np.float64)
    requested = float(c.sum())
    uc, un = rp.critical_unserved, rp.noncritical_unserved
    short_c = uc > TOLERANCE_KW
    runs = episodes(short_c)

    def v(value: float | int | None, unit: str, note: str) -> Value:
        return Value(value=value, unit=unit, tag=Tag.DEFAULT, note=note)

    return {
        **base,
        "status": "computed" if rp.violations == 0 else "priority_not_met",
        "critical_requested_kwh": v(round(requested, 3), "kWh/year", "at the busbar"),
        "critical_minimum_kwh": v(
            round(float(rp.critical_minimum), 3),
            "kWh/year",
            "the first stage: the least critical energy unserved the plant allows within the "
            "promise",
        ),
        "critical_unserved_kwh": v(round(float(uc.sum()), 3), "kWh/year", "solved allocation"),
        "critical_unserved_share": v(
            round(float(uc.sum()) / requested, 6) if requested > 0 else None,
            "share",
            "of the critical energy requested"
            if requested > 0
            else "no critical energy requested: no fraction",
        ),
        "noncritical_unserved_kwh": v(round(float(un.sum()), 3), "kWh/year", "solved"),
        "total_unserved_kwh": v(
            round(float((uc + un).sum()), 3),
            "kWh/year",
            f"the sizing dispatch's {float(np.maximum(sizing_unserved, 0).sum()):.3f} beside it",
        ),
        "critical_shortage_hours": v(int(short_c.sum()), "h/year", "hours with unmet critical"),
        "critical_episodes": v(len(runs), "episodes", "runs of consecutive shortage hours"),
        "critical_longest_episode_h": v(max(runs) if runs else 0, "h", "the longest run"),
        "reserve_released_kwh": v(
            round(float(rp.discharge_reserve.sum()), 3),
            "kWh/year",
            "to the critical load, only where the bank's free part, the PV and the generator "
            "could not serve it",
        ),
        "reserve_release_hours": v(
            int((rp.discharge_reserve > TOLERANCE_KW).sum()), "h/year", "hours it was drawn"
        ),
        "reserve_recharged_kwh": v(
            round(float(rp.charge_reserve.sum()), 3), "kWh/year", "charged back from the plant"
        ),
        "reserve_end_kwh": v(
            round(float(rp.soc_reserve[-1]) if len(rp.soc_reserve) else 0.0, 3),
            "kWh",
            "the reserve at the year's last hour: reported, not required to be full",
        ),
        "priority_violations": v(
            rp.violations,
            "h",
            "hours with unmet critical load and noncritical service (0: strict priority holds)",
        ),
        "load_kwh": v(round(float(np.asarray(load).sum()), 3), "kWh/year", "at the busbar"),
    }
