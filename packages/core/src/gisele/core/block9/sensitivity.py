"""One-at-a-time and named-scenario studies the user chooses.

It is a rescore, never a redesign: the sizes, the network, the uptake and the costs' quantities stay
as the design has them, so no point here says what a re-sized plant would need.

The study is stated before it is computed: the user picks the factors (`row11.factors`) and the
named scenarios (`row11.scenarios`); each factor's low and high are declared parameters
(`row11.range_<id>`), tagged D placeholders until sourced, and a user's edit is tagged U. There is
no default study: with the switch on and no factor chosen the step says so.

The output is the signed subsidy per connection at the design's tariff (cashflow's `subsidy`), with
its numerator (the subsidy's present value) and its denominator (the connections of year 5) beside
it. Each point carries its status:

- solved: a number;
- rejected: a value outside the input's domain (a payment rate above 1, a negative
  multiplier); refused before the solve, never clipped;
- not_viable, not_converged: the cost-reflective solve found no tariff or did not converge;
- zero_connections: no connection in year 5, so no per-connection figure (the numerator
  stays reported);
- failed: the solve raised.

Only solved points give a number. A range is a chosen bound, not a probability: nothing here is a
P10 to P90 or a distribution.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from gisele.core.block9 import cashflow as cf
from gisele.core.block9 import morris as mo
from gisele.core.params import Param, param
from gisele.core.types import Tag, Value

CODE_VERSION = "row11_study/2"
DESIGN_MODE = "finance_only_fixed_design"
LABEL = (
    "a finance-only rescore of the fixed affordable-tariff design, never a redesign: the "
    "plant, the network, the uptake and the cost quantities stay as designed, and only the "
    "chosen finance inputs move"
)
SOURCE = "first scope finance_only_fixed_design"
TORNADO = "block 9's tornado, its fallback band"
OUTPUT = {
    "name": "subsidy per connection at the design's tariff",
    "unit": "USD/connection",
    "sign": "positive: the gap a subsidy closes; negative: the tariff recovers more than the cost",
    "numerator": "the subsidy's present value at the lens's rate, USD",
    "denominator": "the connections of year 5",
}
POINT_STATUSES = (
    "solved",
    "rejected",
    "not_viable",
    "not_converged",
    "zero_connections",
    "failed",
)


@dataclass(frozen=True)
class Spec:
    """A factor of the catalogue: how a value applies to the stored design's finance."""

    id: str
    label: str
    unit: str
    kind: str  # "multiplier" (times the design's value) or "delta" (added to it)
    low: float
    high: float
    basis: str


CATALOGUE: dict[str, Spec] = {
    s.id: s
    for s in (
        Spec("capex", "Capital cost", "x the design's", "multiplier", 0.85, 1.2, TORNADO),
        Spec("opex", "Operating cost", "x the design's", "multiplier", 0.8, 1.2, TORNADO),
        Spec("demand_kwh", "kWh sold", "x the design's", "multiplier", 0.8, 1.2, TORNADO),
        Spec(
            "connections",
            "Connected households",
            "x the design's",
            "multiplier",
            0.8,
            1.2,
            TORNADO,
        ),
        Spec(
            "payment_rate",
            "Payment rate, households and productive users",
            "added, share",
            "delta",
            -0.10,
            0.05,
            TORNADO,
        ),
        Spec("wacc", "WACC, real", "added, share a year", "delta", -0.03, 0.03, TORNADO),
        Spec(
            "cost_of_debt",
            "Cost of debt, real, every tranche",
            "added, share a year",
            "delta",
            -0.02,
            0.02,
            TORNADO,
        ),
        Spec(
            "inflation_differential",
            "Local over USD inflation",
            "added, share a year",
            "delta",
            0.0,
            0.03,
            TORNADO,
        ),
        Spec("tax_rate", "Profit tax rate", "added, share", "delta", -0.10, 0.10, TORNADO),
        Spec(
            "tariff",
            "Household tariff (the other classes in proportion)",
            "x the design's",
            "multiplier",
            0.8,
            1.2,
            TORNADO,
        ),
    )
}


def _range_param(s: Spec) -> Param:
    return param(
        [s.low, s.high],
        s.unit,
        f"{s.label}: the low and high a study varies it between; placeholder, {s.basis}, "
        "a chosen bound, not a probability",
    )


PARAMS: dict[str, Param] = {
    "sensitivity": param(
        False,
        "on/off",
        "one-at-a-time and named-scenario studies the user chooses, a finance-only rescore of "
        "the fixed affordable-tariff design, never a redesign. Off by default; nothing else "
        "reads it",
    ),
    "factors": param(
        [],
        None,
        "the factors the study varies one at a time, by id from the catalogue; none by "
        "default, since a study is the user's to state",
    ),
    "scenarios": param(
        [],
        None,
        "named scenarios, each {name, set: {factor id: value}} in the factors' units; none "
        "by default",
    ),
    **{f"range_{s.id}": _range_param(s) for s in CATALOGUE.values()},
    "morris": param(
        False,
        "on/off",
        "the Morris screen of the chosen factors over their ranges, on the same finance-only "
        "rescore of the fixed design. Off by default; nothing else reads it",
    ),
    "morris_trajectories": param(
        10,
        "trajectories",
        "the Morris screen's random trajectories, each k + 1 rescores; placeholder, a D "
        "control of the study, not a convergence result",
    ),
    "morris_levels": param(
        4,
        "levels",
        "the grid's levels p (even), steps of p / (2 (p - 1)) in normalised units; "
        "placeholder, a D control of the study",
    ),
    "morris_seed": param(
        0, None, "the Morris screen's seed: the same seed and study give the same paths (D)"
    ),
    "morris_resamples": param(
        200,
        "resamples",
        "the trajectory-cluster resampling diagnostic's resamples, 0 for none; placeholder, "
        "a D control with no nominal coverage claim",
    ),
    "morris_max_points": param(
        2000,
        "rescores",
        "the screen's point budget: past it the screen stops incomplete with its ledger"
        "; placeholder, a D control",
    ),
}
# the keys this step reads, so the yield record's edits do not re-run it (and back)
KEYS = tuple(f"row11.{k}" for k in PARAMS)


@dataclass(frozen=True)
class Factor:
    """One factor of a study: its range and the value that leaves the design as it is."""

    id: str
    label: str
    unit: str
    kind: str
    low: float
    high: float
    base: float
    tag: Tag = Tag.DEFAULT
    basis: str = ""


Point = dict[str, Any]
Evaluate = Callable[[Mapping[str, float]], Point]


def _minus(a: Point, b: Point) -> float | None:
    if a.get("status") != "solved" or b.get("status") != "solved":
        return None
    return float(a["value"]) - float(b["value"])


def one_at_a_time(
    evaluate: Evaluate,
    factors: Sequence[Factor],
    scenarios: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """The baseline, each factor at its low and its high with every other factor at its
    base, and each named scenario. A swing is high minus low, signed; a difference that
    touches a point that did not solve is None, never zero. Factors sort by the size of
    their swing, those without one last, in the order given."""
    base_values = {f.id: f.base for f in factors}
    baseline = evaluate(base_values)
    points = [baseline]
    rows: list[dict[str, Any]] = []
    for f in factors:
        lo = evaluate({**base_values, f.id: f.low})
        hi = evaluate({**base_values, f.id: f.high})
        points += [lo, hi]
        swing = _minus(hi, lo)
        bad = [
            f"{w} {p['status']}" for w, p in (("low", lo), ("high", hi)) if p["status"] != "solved"
        ]
        rows.append(
            {
                "id": f.id,
                "label": f.label,
                "unit": f.unit,
                "kind": f.kind,
                "base": f.base,
                "low_value": Value(value=f.low, unit=f.unit, tag=f.tag, note=f.basis).model_dump(
                    mode="json"
                ),
                "high_value": Value(value=f.high, unit=f.unit, tag=f.tag, note=f.basis).model_dump(
                    mode="json"
                ),
                "low": lo,
                "high": hi,
                "swing": swing,
                "low_minus_base": _minus(lo, baseline),
                "high_minus_base": _minus(hi, baseline),
                "note": "high minus low, signed"
                if swing is not None
                else f"no swing: {', '.join(bad)}; a failed point is never a number",
            }
        )
    rows.sort(key=lambda r: (r["swing"] is None, -abs(r["swing"] or 0.0)))
    known = {f.id for f in factors}
    out_scenarios: list[dict[str, Any]] = []
    for s in scenarios:
        name = str(s.get("name", "unnamed"))
        sets = {str(k): v for k, v in dict(s.get("set") or {}).items()}
        unknown = sorted(set(sets) - known)
        if unknown:
            point: Point = {
                "status": "rejected",
                "value": None,
                "reason": f"unknown factor {', '.join(unknown)}: a scenario sets only the "
                "study's chosen factors",
            }
        else:
            point = evaluate({**base_values, **{k: float(v) for k, v in sets.items()}})
        points.append(point)
        out_scenarios.append(
            {"name": name, "set": sets, "point": point, "minus_base": _minus(point, baseline)}
        )
    counts = {"attempted": len(points), "valid": 0, "failed": 0, "rejected": 0}
    for p in points:
        if p["status"] == "solved":
            counts["valid"] += 1
        elif p["status"] == "rejected":
            counts["rejected"] += 1
        else:
            counts["failed"] += 1
    return {"baseline": baseline, "factors": rows, "scenarios": out_scenarios, "counts": counts}


# ---------------------------------------------------------------- the finance rescore


def _apply(
    tariff: cf.Tariff, demand: cf.Demand, case: cf.Case, values: Mapping[str, float]
) -> tuple[cf.Tariff, cf.Demand, cf.Case]:
    """The stored design's finance with each factor's value applied; ValueError for a
    value outside the input's domain (never clipped)."""
    f = case.finance
    for fid, v in values.items():
        spec = CATALOGUE[fid]
        if not math.isfinite(v):
            raise ValueError(f"{spec.label}: {v} is not a number")
        if spec.kind == "multiplier" and v < 0:
            raise ValueError(f"{spec.label}: a multiplier below 0 ({v})")
    m = {k: float(values.get(k, 1.0)) for k in ("capex", "opex", "demand_kwh", "connections")}
    d = {
        k: float(values.get(k, 0.0))
        for k in ("payment_rate", "wacc", "cost_of_debt", "inflation_differential", "tax_rate")
    }
    changes: dict[str, Any] = {}
    if m["capex"] != 1.0:
        changes["capex"] = case.costs.capex * m["capex"]
    if m["opex"] != 1.0:
        changes["opex"] = case.costs.opex * m["opex"]
    if d["payment_rate"]:
        hh = case.collection.household + d["payment_rate"]
        pr = case.collection.productive + d["payment_rate"]
        if not (0.0 <= hh <= 1.0 and 0.0 <= pr <= 1.0):
            raise ValueError(
                f"payment rate outside 0 to 1 (households {hh:.3f}, productive {pr:.3f})"
            )
        changes["household"], changes["productive"] = hh, pr
    if d["wacc"]:
        w = f.wacc_real + d["wacc"]
        if w < 0:
            raise ValueError(f"WACC below 0 ({w:.4f}): outside this study's domain")
        changes["wacc_real"] = w
    if d["cost_of_debt"]:
        rates = [t.rate_real + d["cost_of_debt"] for t in f.tranches]
        if any(r < 0 for r in rates):
            raise ValueError("a tranche's cost of debt below 0: outside this study's domain")
        changes["tranches"] = tuple(
            replace(t, rate_real=r) for t, r in zip(f.tranches, rates, strict=True)
        )
    if d["inflation_differential"]:
        x = case.currency.inflation_differential + d["inflation_differential"]
        if x <= -1:
            raise ValueError(f"inflation differential at or below -100% ({x:.4f})")
        changes["inflation_differential"] = x
    if d["tax_rate"]:
        t = f.tax_rate + d["tax_rate"]
        if not 0.0 <= t <= 1.0:
            raise ValueError(f"tax rate outside 0 to 1 ({t:.3f})")
        changes["tax_rate"] = t
    case2 = cf.with_changes(case, **changes) if changes else case
    demand2 = (
        demand.scaled(households=m["connections"], kwh=m["demand_kwh"])
        if (m["connections"], m["demand_kwh"]) != (1.0, 1.0)
        else demand
    )
    k = float(values.get("tariff", 1.0))
    tariff2 = tariff.scaled(tariff.household * k) if k != 1.0 else tariff
    return tariff2, demand2, case2


def finance_point(
    tariff: cf.Tariff, demand: cf.Demand, case: cf.Case, values: Mapping[str, float]
) -> Point:
    """One point of the rescore: the subsidy per connection at the (varied) design's
    tariff, with its numerator, its denominator and its status."""
    applied = {k: float(v) for k, v in values.items()}
    try:
        t, d, c = _apply(tariff, demand, case, applied)
    except ValueError as exc:
        return {"status": "rejected", "value": None, "applied": applied, "reason": str(exc)}
    try:
        solved = cf.solve_tariff(t, d, c)
        status = str(solved.get("status"))
        cr = solved.get("tariff_usd_kwh")
        if status != "solved" or cr is None:
            return {
                "status": status if status in POINT_STATUSES else "not_viable",
                "value": None,
                "applied": applied,
                "reason": str(solved.get("message") or "no cost-reflective tariff"),
            }
        sub = cf.subsidy(t, d, c, float(cr))
    except Exception as exc:  # a solve that raises is a failed point, never a zero
        return {
            "status": "failed",
            "value": None,
            "applied": applied,
            "reason": f"{type(exc).__name__}: {exc}",
        }
    base = {
        "applied": applied,
        "tariff_usd_kwh": t.household,
        "cost_reflective_tariff_usd_kwh": float(cr),
        "gap_usd_kwh": sub["gap_usd_kwh"],
        "numerator_pv_usd": sub["pv_usd"],
        "denominator_connections_year5": sub["connections_year5"],
        "rate": sub["rate"],
    }
    if sub["pv_per_connection_usd"] is None:
        return {
            **base,
            "status": "zero_connections",
            "value": None,
            "reason": "no connection in year 5: no per-connection figure (the total stays)",
        }
    return {**base, "status": "solved", "value": float(sub["pv_per_connection_usd"])}


def _factors(params: Mapping[str, Param]) -> tuple[list[Factor], list[str]]:
    chosen = [str(x) for x in (params["factors"].value or [])]
    unknown = [x for x in chosen if x not in CATALOGUE]
    out: list[Factor] = []
    for fid in dict.fromkeys(chosen):
        if fid not in CATALOGUE:
            continue
        spec = CATALOGUE[fid]
        p = params[f"range_{fid}"]
        low, high = (float(x) for x in p.value)
        out.append(
            Factor(
                id=fid,
                label=spec.label,
                unit=spec.unit,
                kind=spec.kind,
                low=low,
                high=high,
                base=1.0 if spec.kind == "multiplier" else 0.0,
                tag=p.tag,
                basis=p.basis,
            )
        )
    return out, unknown


def study(
    basis: tuple[cf.Tariff, cf.Demand, cf.Case] | None, params: Mapping[str, Param]
) -> dict[str, Any]:
    """The step's output for one lens: off, unavailable without a stored design, or the
    study."""
    if not params["sensitivity"].value and not params["morris"].value:
        return {"status": "off"}
    if basis is None:
        return {
            "status": "unavailable",
            "design_mode": DESIGN_MODE,
            "message": "No affordable-tariff design stored for this lens.",
        }
    return finance_study(*basis, params)


def finance_study(
    tariff: cf.Tariff, demand: cf.Demand, case: cf.Case, params: Mapping[str, Param]
) -> dict[str, Any]:
    factors, unknown = _factors(params)
    scenarios = list(params["scenarios"].value or [])
    head: dict[str, Any] = {
        "design_mode": DESIGN_MODE,
        "label": LABEL,
        "code_version": CODE_VERSION,
        "source": SOURCE,
        "output": OUTPUT,
        "unknown_factors": unknown,
        "catalogue": [
            {"id": s.id, "label": s.label, "unit": s.unit, "kind": s.kind}
            for s in CATALOGUE.values()
        ],
        "limits": [
            "a range is a chosen bound, not a probability: no row is a P10 to P90",
            "a rescore of the fixed design: no point says what a re-sized plant would need",
            "a failed, rejected or unconverged point is never a number and never a zero",
        ],
    }
    oat, screen = bool(params["sensitivity"].value), bool(params["morris"].value)
    if not factors and (not scenarios or not oat):
        return {
            **head,
            "status": "no_study",
            "message": "No factor or scenario chosen: a study is the user's to state.",
        }

    def evaluate(values: Mapping[str, float]) -> Point:
        return finance_point(tariff, demand, case, values)

    out: dict[str, Any] = {**head, "status": "computed"}
    if oat:
        out.update(one_at_a_time(evaluate, factors, scenarios))
    else:
        out["one_at_a_time"] = {"status": "off"}
    if screen:
        out["morris"] = morris_study(evaluate, factors, params)
    return out


def morris_study(
    evaluate: Callable[[Mapping[str, float]], Point],
    factors: Sequence[Factor],
    params: Mapping[str, Param],
) -> dict[str, Any]:
    """The Morris screen of the chosen factors: each factor's normalised u in [0, 1] is its value L
    + (U - L) u between its declared low and high, so an elementary effect is in USD per connection
    over the factor's whole range."""
    if not factors:
        return {"status": "no_study", "message": "No factor chosen for the screen."}
    by_id = {f.id: f for f in factors}

    def on_unit(u: Mapping[str, float]) -> Point:
        return evaluate(
            {k: by_id[k].low + (by_id[k].high - by_id[k].low) * v for k, v in u.items()}
        )

    got = mo.screen(
        on_unit,
        [f.id for f in factors],
        trajectories=int(params["morris_trajectories"].value),
        levels=int(params["morris_levels"].value),
        seed=int(params["morris_seed"].value),
        resamples=int(params["morris_resamples"].value),
        max_points=int(params["morris_max_points"].value),
    )
    for row in got["factors"]:
        f = by_id[row["id"]]
        row.update(
            label=f.label,
            unit=OUTPUT["unit"] + " over the range",
            low_value=Value(value=f.low, unit=f.unit, tag=f.tag, note=f.basis).model_dump(
                mode="json"
            ),
            high_value=Value(value=f.high, unit=f.unit, tag=f.tag, note=f.basis).model_dump(
                mode="json"
            ),
        )
    got["controls"] = {
        k: params[k].as_value().model_dump(mode="json")
        for k in (
            "morris_trajectories",
            "morris_levels",
            "morris_seed",
            "morris_resamples",
            "morris_max_points",
        )
    }
    return got
