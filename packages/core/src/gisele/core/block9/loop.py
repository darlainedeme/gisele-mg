"""The affordability loop: the tariff at which price and uptake meet.

A pass takes a tariff, decides who connects at it (blocks 3 and 4), cuts the network
back to them (block 7's prune, never re-routed), resizes the supply (block 6's preview
on representative days), costs the system (block 8) and solves the tariff that
recovers that cost on that demand (block 9's `solve_tariff`). The loop looks for the
tariff t whose pass needs t itself, g(t) = c(t) - t = 0, between the lowest tariff it
tries and a ceiling: the tariff at which block 3's curve prices households out, or
the top of the curve, above which its willingness to pay is not read.

- the first pass is the run's own, at the offer, the first guess;
- the second is at the tariff the first pass needs, c(t0), the plain fixed-point
  step, held under the ceiling;
- then the secant through the last two passes, its step held between half and four
  times the plain step (the damping) while the passes stay on one side of the fixed
  point, and regula falsi, kept off the ends, once two passes bracket it;
- when the cost rises at least as fast as the tariff (no fixed point ahead), the next
  pass is at the ceiling, which settles whether they meet at all.

It stops at a fixed point, the tariff within the larger of USD 0.002 and 1% of what its pass needs,
or reports that price and uptake never meet: no tariff recovers the cost at the demand a pass finds,
households are priced out (take-up under 1%) before the tariff meets the cost, or at the ceiling the
cost still needs the tariff or more. A fixed point is never reported on the ends of the loop's
range: on the ceiling a pass within the tolerance whose cost still needs more is the tolerance
meeting the curve's edge, not price meeting uptake, and is reported as still narrowing at the
ceiling; one whose cost needs less has its fixed point below, and the loop goes on inside. At most
eight passes after the first; a loop that has bracketed the fixed point by then gets as many again,
in the bracket only, since a change of sign means price and uptake meet inside it. A loop still open
after that is reported as not converged, with its bracket, and the caller reads it as never meeting
within the passes, with the least-gap tariff.

When they never meet, the result says so with the tariff that needs the smallest subsidy, per
connection, since a results-based grant clears per connection. The tariff gap on the kWh sold, in
present value per connection, is kept beside it as the present value of the tariff shortfall on
billed sales. The search covers the whole range, from the lowest tariff the loop runs a pass at to
its ceiling: the passes already run, a grid of tariffs evenly spaced in their logarithm, then
golden-section steps inside each valley of that curve close enough to the smallest to matter, until
the lowest pass's neighbours lie within the tolerance. The result says whether one tariff stands
out: not when the smallest sits at an end of the range (the subsidy still falls beyond it), when
another valley comes within the tie share of it, or when the whole curve does (flat); the page then
shows the curve and the smallest subsidy rather than a single tariff.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from gisele.core.params import Param, param

NEVER_MEET = "price and uptake never meet"
NO_TARIFF_COVERS = "no tariff covers cost: use falls faster than tariff rises"
GOLDEN = (math.sqrt(5.0) - 1.0) / 2.0
SPEC = "docs/methods/11-business-model.md"

AFFORDABILITY_VERSION = "affordability/37"
# what a run with irrigation points prints: its output is 28's byte for byte
IRRIGATION_OUTPUT_VERSION = "affordability/28"
# what a run prints without a hydro scheme: its output is 23's byte for byte
OUTPUT_VERSION = "affordability/23"
# what a run prints where block 6 sizes a hydro scheme: its output is 24's byte for byte
HYDRO_OUTPUT_VERSION = "affordability/24"
# what the no-feasible-network label prints (25): a later key leaves its output's bytes alone
NO_NETWORK_OUTPUT_VERSION = "affordability/25"

# the loop's own inputs, edited as "loop.<name>" (the Assumptions drawer)
PARAMS: dict[str, Param] = {
    "max_passes": param(
        8, "passes", f"{SPEC}: at most eight passes after the run's own, at the offer"
    ),
    "tolerance_usd_kwh": param(
        0.002,
        "USD/kWh",
        "a fixed point: the tariff within this of what its pass needs (or the share below)",
    ),
    "tolerance_share": param(
        0.01, "share of the tariff", "a fixed point: the tariff within this share of its need"
    ),
    "priced_out_share": param(
        0.01,
        "share of households",
        "household take-up under which households count as priced out",
    ),
    "tie_share": param(
        0.1,
        "share of the smallest subsidy",
        "where price and uptake never meet, another valley whose lowest subsidy is within this "
        "share of the smallest, or every tariff searched within it (a flat curve), means no "
        "single tariff stands out",
    ),
}


@dataclass(frozen=True)
class LoopParams:
    max_passes: int = 8  # after the first, the run's own pass at the offer
    abs_tol: float = 0.002  # USD/kWh
    rel_tol: float = 0.01  # of the tariff
    min_tariff: float = 0.01  # USD/kWh, the lowest tariff a pass is run at
    max_tariff: float = 10.0  # USD/kWh, the ceiling when the caller gives none
    priced_out_share: float = 0.01  # household take-up under which households are out
    min_step: float = 0.5  # the secant's step, in plain steps (c(t) - t), at least
    max_step: float = 4.0  # and at most
    tie_share: float = 0.1  # of the smallest subsidy: a second valley or a flat curve


@dataclass
class Pass:
    """One pass: the tariff demand was decided at, the tariff its costs need (None: no
    tariff recovers them), the household take-up (P50), and what the caller records."""

    tariff: float
    cost_reflective: float | None
    share: float
    info: dict[str, Any] = field(default_factory=dict)
    subsidy: float | None = None
    # beside it, never minimised: the present value of the tariff shortfall on billed sales, per
    # connection
    shortfall: float | None = None

    @property
    def gap(self) -> float | None:
        return None if self.cost_reflective is None else self.cost_reflective - self.tariff


@dataclass
class LoopResult:
    status: str  # fixed_point, never_meet, not_converged
    reason: str | None  # never_meet: no_tariff, households_priced_out, above_ceiling
    message: str | None
    tariff: float | None  # the fixed point's tariff
    passes: list[Pass]
    bracket: tuple[float, float] | None = None
    ceiling: float | None = None


def loop_params(v: dict[str, Any]) -> LoopParams:
    """LoopParams from the resolved parameter values."""
    return LoopParams(
        max_passes=int(v["max_passes"]),
        abs_tol=float(v["tolerance_usd_kwh"]),
        rel_tol=float(v["tolerance_share"]),
        priced_out_share=float(v["priced_out_share"]),
        tie_share=float(v["tie_share"]),
    )


def tolerance(t: float, p: LoopParams) -> float:
    return max(p.abs_tol, p.rel_tol * abs(t))


def _stop(cur: Pass, p: LoopParams, ceiling: float) -> tuple[str, str | None, str | None] | None:
    """The loop's verdict on its latest pass, or None to go on."""
    g = cur.gap
    if g is None:
        return (
            "never_meet",
            "no_tariff",
            f"{NEVER_MEET}: no tariff recovers the cost at the demand found at "
            f"USD {cur.tariff:.3f}/kWh",
        )
    out = cur.share < p.priced_out_share
    # no fixed point on the ends of the loop's range: the tariff and the tariff its pass needs both
    # strictly inside, or the tolerance, not price and uptake, is what meets there; the loop goes on
    # inside when the gap points there
    at_ceiling = cur.tariff >= ceiling - 1e-9
    at_floor = cur.tariff <= p.min_tariff + 1e-9
    need = cur.tariff + g
    inside = p.min_tariff + 1e-9 < min(cur.tariff, need) and max(cur.tariff, need) < ceiling - 1e-9
    if abs(g) <= tolerance(cur.tariff, p):
        if out:
            return (
                "never_meet",
                "households_priced_out",
                f"{NEVER_MEET} for households: they meet at USD {cur.tariff:.3f}/kWh only once "
                f"no household connects (take-up {cur.share:.1%})",
            )
        if inside:
            return "fixed_point", None, None
    if g > 0 and out:
        return (
            "never_meet",
            "households_priced_out",
            f"{NEVER_MEET}: households are priced out (take-up {cur.share:.1%}) at "
            f"USD {cur.tariff:.3f}/kWh and the cost still needs more",
        )
    if g >= 0 and at_ceiling:
        return (
            "never_meet",
            "above_ceiling",
            f"{NEVER_MEET}: at USD {cur.tariff:.3f}/kWh, the highest tariff the loop reads "
            f"block 3's curve at, {cur.share:.0%} of households still connect and the cost "
            "needs more",
        )
    if g <= 0 and at_floor:
        return (
            "not_converged",
            None,
            f"the cost needs no more than USD {cur.tariff:.3f}/kWh, the lowest tariff the loop "
            "runs a pass at",
        )
    return None


def _bracket(passes: list[Pass]) -> tuple[Pass, Pass] | None:
    """Two passes on either side of the fixed point, adjacent in tariff, the pair
    nearest the latest pass."""
    pts = sorted((x for x in passes if x.gap is not None), key=lambda x: x.tariff)
    pairs = [(a, b) for a, b in pairwise(pts) if (a.gap or 0.0) * (b.gap or 0.0) < 0]
    if not pairs:
        return None
    last = passes[-1].tariff
    return min(pairs, key=lambda ab: min(abs(ab[0].tariff - last), abs(ab[1].tariff - last)))


def next_tariff(passes: list[Pass], ceiling: float, p: LoopParams) -> tuple[float, str]:
    """The next pass's tariff, between the lowest tariff and the ceiling, and the rule
    that chose it."""
    cur = passes[-1]
    g = float(cur.gap or 0.0)
    pair = _bracket(passes)
    if pair is not None:
        a, b = pair
        ga, gb = float(a.gap or 0.0), float(b.gap or 0.0)
        t = b.tariff - gb * (b.tariff - a.tariff) / (gb - ga)
        width = b.tariff - a.tariff
        if not (a.tariff + 0.1 * width <= t <= b.tariff - 0.1 * width):
            return max(0.5 * (a.tariff + b.tariff), p.min_tariff), "bisection in the bracket"
        return max(t, p.min_tariff), "regula falsi in the bracket"
    rule = "the plain step, the tariff the last pass needs"
    t = cur.tariff + g
    prev = next((x for x in reversed(passes[:-1]) if x.gap is not None), None)
    if prev is not None and abs(cur.tariff - prev.tariff) > 1e-12:
        slope = (g - float(prev.gap or 0.0)) / (cur.tariff - prev.tariff)
        if slope < 0:
            step = -g / slope
            lo, hi = p.min_step * abs(g), p.max_step * abs(g)
            t = cur.tariff + (1.0 if g > 0 else -1.0) * min(max(abs(step), lo), hi)
            rule = "the secant through the last two passes, damped"
        elif g > 0:
            t = ceiling
            rule = "the cost rises at least as fast as the tariff: the ceiling"
    if t > ceiling:
        t = ceiling
        rule += ", held at the ceiling"
    return max(t, p.min_tariff), rule


def run_loop(
    evaluate: Callable[[float], Pass],
    first: Pass,
    ceiling: float | None = None,
    p: LoopParams | None = None,
) -> LoopResult:
    """Iterate from `first` (the run's own pass at the offer) with `evaluate`, never
    above `ceiling` (the loop's own maximum when None)."""
    p = p or LoopParams()
    top = max(min(ceiling, p.max_tariff) if ceiling is not None else p.max_tariff, first.tariff)
    passes = [first]
    first.info.setdefault("rule", "the run's own pass, at the offer")
    limit = p.max_passes
    for k in range(2 * p.max_passes + 1):
        cur = passes[-1]
        verdict = _stop(cur, p, top)
        if verdict is not None:
            status, reason, message = verdict
            return LoopResult(
                status=status,
                reason=reason,
                message=message,
                tariff=cur.tariff if status == "fixed_point" else None,
                passes=passes,
                bracket=_span(_bracket(passes)),
                ceiling=top,
            )
        if k == limit:
            # bracketed but not settled: as many passes again, in the bracket only
            if limit == p.max_passes and _bracket(passes) is not None:
                limit = 2 * p.max_passes
            else:
                break
        t, rule = next_tariff(passes, top, p)
        if k >= p.max_passes:
            rule += " (the bracket's extra passes)"
        if any(abs(x.tariff - t) < 1e-9 for x in passes):
            break  # nowhere new to go
        nxt = evaluate(t)
        nxt.info.setdefault("rule", rule)
        passes.append(nxt)
    pair = _bracket(passes)
    return LoopResult(
        status="not_converged",
        reason=None,
        message=f"no fixed point within {len(passes) - 1} passes"
        + (
            f"; it lies between USD {pair[0].tariff:.3f} and {pair[1].tariff:.3f}/kWh"
            if pair is not None
            else ""
        ),
        tariff=None,
        passes=passes,
        bracket=_span(pair),
        ceiling=top,
    )


def outside(tariff: float, need: float | None, p: LoopParams) -> bool:
    """Whether a tariff's need lies outside the loop's tolerance of it (no need: no)."""
    return need is not None and abs(float(need) - tariff) > tolerance(tariff, p)


def detailed_tariff(
    passes: list[Pass], need: float, ceiling: float, p: LoopParams
) -> tuple[float, str]:
    """The detailed pass's tariff, at a fixed point (the last of `passes`) whose need on
    the full year, `need`, lies outside the tolerance of its tariff: the full year's gap
    over the slope of the gap through the loop's last two passes, which lie near the point
    on representative days, its step held between half and four times the plain step as
    the loop's secant is. The plain step, the tariff the full year needs, when there is no
    such slope or it does not fall. Held under the ceiling, above the lowest tariff."""
    cur = passes[-1]
    g = float(need) - cur.tariff
    t = float(need)
    rule = "the plain step, the tariff the full year needs"
    prev = next((x for x in reversed(passes[:-1]) if x.gap is not None), None)
    if prev is not None and cur.gap is not None and abs(cur.tariff - prev.tariff) > 1e-12:
        slope = (float(cur.gap) - float(prev.gap or 0.0)) / (cur.tariff - prev.tariff)
        if slope < 0:
            lo, hi = p.min_step * abs(g), p.max_step * abs(g)
            t = cur.tariff + (1.0 if g > 0 else -1.0) * min(max(abs(g / slope), lo), hi)
            rule = (
                "the full year's gap over the slope of the loop's last two passes, damped as "
                "the loop's secant is"
            )
    if t > ceiling:
        t = ceiling
        rule += ", held at the ceiling"
    return max(t, p.min_tariff), rule


def _span(pair: tuple[Pass, Pass] | None) -> tuple[float, float] | None:
    return None if pair is None else (pair[0].tariff, pair[1].tariff)


GRID = "the least-subsidy search: a grid over the tariffs"
GOLDEN_STEP = "the least-subsidy search: a golden-section step"


@dataclass
class LeastSubsidy:
    """Where price and uptake never meet: the pass that needs the smallest subsidy between `lo` and
    `hi`, the passes the search ran besides the loop's, every pass it read in the range by tariff
    (the curve), each valley's lowest pass (smallest first), and what says whether one tariff stands
    out: the smallest at an end of the range (`end`, floor or ceiling), another valley's lowest
    within the tie share (`second`), or every counted pass within it (`flat`). `near` spans the
    tariffs within the tie share."""

    best: Pass
    scan: list[Pass]
    curve: list[Pass]
    minima: list[Pass]
    lo: float
    hi: float
    end: str | None
    second: Pass | None
    flat: bool
    near: tuple[float, float]
    tie: float

    @property
    def stable(self) -> bool:
        return self.end is None and self.second is None and not self.flat


def _valleys(curve: list[Pass], value: Callable[[Pass], float]) -> list[tuple[float, float, float]]:
    """Each valley of a curve sorted by tariff, as (its lowest value, the tariff of the
    pass left of it, of the pass right of it); at an end, the end itself; a plateau once."""
    out: list[tuple[float, float, float]] = []
    v = [value(x) for x in curve]
    n = len(curve)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and v[j + 1] == v[i]:
            j += 1
        if (i == 0 or v[i - 1] > v[i]) and (j == n - 1 or v[j + 1] > v[i]):
            a = curve[i - 1].tariff if i > 0 else curve[i].tariff
            b = curve[j + 1].tariff if j < n - 1 else curve[j].tariff
            out.append((v[i], a, b))
        i = j + 1
    return sorted(out)


def _fresh(t: float, among: Sequence[float], p: LoopParams) -> bool:
    return not any(abs(x - t) <= 0.5 * tolerance(t, p) for x in among)


def grid_tariffs(
    lo: float,
    hi: float,
    p: LoopParams | None = None,
    grid: int = 8,
    extra: Sequence[float] = (),
    tried: Sequence[float] = (),
) -> list[float]:
    """The least-subsidy search's grid, in order: `grid` tariffs from `lo` to `hi` evenly spaced in
    their logarithm (ends included) and the `extra` tariffs in the range, less any within half the
    tolerance of a tariff `tried` or already on the grid. The headline runs the part at or below the
    affordable tariff, and the whole range's search the rest after the verdict, on the same tariffs
    as one search would."""
    p = p or LoopParams()
    lo = max(lo, p.min_tariff)
    hi = max(hi, lo)
    if not hi > lo:
        return []
    ts: list[float] = []
    for i in range(grid if grid > 1 else 0):
        t = lo * (hi / lo) ** (i / (grid - 1))
        if _fresh(t, [*tried, *ts], p):
            ts.append(t)
    for t in extra:
        if lo - 1e-9 <= t <= hi + 1e-9 and _fresh(t, [*tried, *ts], p):
            ts.append(t)
    return sorted(ts)


def least_subsidy(
    evaluate: Callable[[float], Pass],
    passes: list[Pass],
    lo: float,
    hi: float,
    p: LoopParams | None = None,
    grid: int = 8,
    refine: int = 8,
    evaluate_many: Callable[[list[float]], list[Pass]] | None = None,
    extra: Sequence[float] = (),
    refine_ends: bool = True,
) -> LeastSubsidy | None:
    """The tariff in [lo, hi] whose pass needs the smallest subsidy (`Pass.subsidy`): the
    passes already run in the range, `grid` tariffs evenly spaced in their logarithm (ends
    included) with the `extra` tariffs in the range (the affordable tariff, a bound the
    caller searches below next), run together where the caller can (`evaluate_many`, in
    their order), then up to `refine` golden-section steps inside each valley of that curve
    whose lowest subsidy lies within twice the tie share of the smallest (three valleys at
    most), each into the larger side of its lowest pass until the pass's neighbours lie
    within the tolerance; with `refine_ends` False, not in a valley whose lowest pass is an
    end of the range, where the steps could only confirm it. Only a pass households still
    connect at, with a subsidy, counts. None when no pass in the range counts."""
    p = p or LoopParams()
    lo = max(lo, p.min_tariff)
    hi = max(hi, lo)

    def counts(x: Pass) -> bool:
        return x.subsidy is not None and x.share >= p.priced_out_share

    def value(x: Pass) -> float:
        return float(x.subsidy) if x.subsidy is not None else math.inf

    pts = [x for x in passes if lo - 1e-9 <= x.tariff <= hi + 1e-9]
    tried = [x.tariff for x in passes]
    scan: list[Pass] = []

    def fresh(t: float, among: list[float]) -> bool:
        return _fresh(t, among, p)

    def keep(x: Pass, rule: str) -> None:
        x.info.setdefault("rule", rule)
        scan.append(x)
        tried.append(x.tariff)
        pts.append(x)

    ts = grid_tariffs(lo, hi, p, grid, extra, tried)
    many = evaluate_many or (lambda xs: [evaluate(t) for t in xs])
    for x in many(ts) if ts else []:
        keep(x, GRID)

    def counted() -> list[Pass]:
        return sorted((x for x in pts if counts(x)), key=lambda x: x.tariff)

    if not counted():
        return None
    valleys = _valleys(counted(), value)

    def refine_in(a: float, b: float) -> None:
        for _ in range(refine):
            inside = [x for x in counted() if a - 1e-9 <= x.tariff <= b + 1e-9]
            if not inside:
                return
            k = min(range(len(inside)), key=lambda i: value(inside[i]))
            best = inside[k]
            left = inside[k - 1].tariff if k > 0 else best.tariff
            right = inside[k + 1].tariff if k < len(inside) - 1 else best.tariff
            if right - left <= tolerance(best.tariff, p):
                return
            lw, rw = best.tariff - left, right - best.tariff
            t = best.tariff + (1.0 - GOLDEN) * rw if rw >= lw else best.tariff - (1.0 - GOLDEN) * lw
            if not fresh(t, tried):
                return
            keep(evaluate(t), GOLDEN_STEP)

    def at_end(t: float) -> bool:
        return t <= lo + tolerance(lo, p) or t >= hi - tolerance(hi, p)

    for k, (v0, a, b) in enumerate(valleys[:3]):
        if k > 0:
            s0 = min(value(x) for x in counted())
            if v0 - s0 > 2.0 * p.tie_share * abs(s0):
                break
        if not refine_ends:
            low = min(
                (x for x in counted() if a - 1e-9 <= x.tariff <= b + 1e-9), key=value, default=None
            )
            if low is not None and at_end(low.tariff):
                continue
        refine_in(a, b)
    curve = counted()
    best = min(curve, key=value)
    s0 = value(best)
    band = p.tie_share * abs(s0)
    minima: list[Pass] = []
    for _, a, b in valleys:
        inside = [x for x in curve if a - 1e-9 <= x.tariff <= b + 1e-9]
        if inside:
            m = min(inside, key=value)
            if all(m is not y for y in minima):
                minima.append(m)
    minima.sort(key=value)
    second = next((m for m in minima if m is not best and value(m) - s0 <= band), None)
    near = [x.tariff for x in curve if value(x) - s0 <= band]
    end = (
        "floor"
        if best.tariff <= lo + tolerance(lo, p)
        else "ceiling"
        if best.tariff >= hi - tolerance(hi, p)
        else None
    )
    return LeastSubsidy(
        best=best,
        scan=scan,
        curve=sorted(pts, key=lambda x: x.tariff),
        minima=minima,
        lo=lo,
        hi=hi,
        end=end,
        second=second,
        flat=len(curve) >= 3 and all(value(x) - s0 <= band for x in curve),
        near=(min(near), max(near)),
        tie=p.tie_share,
    )
