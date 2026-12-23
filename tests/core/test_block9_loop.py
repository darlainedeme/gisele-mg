"""The affordability loop's iteration, on price and uptake curves built by hand."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pytest

from gisele.core.block9 import loop as lp
from gisele.core.block9.loop import (
    GOLDEN_STEP,
    GRID,
    LoopParams,
    Pass,
    least_subsidy,
    next_tariff,
    run_loop,
    tolerance,
)


def chain(
    cost: Callable[[float], float | None],
    share: Callable[[float], float],
    subsidy: Callable[[float], float | None] | None = None,
) -> Callable[[float], Pass]:
    """A pass from hand-built curves; its subsidy per connection `subsidy(t)`, or where
    none is given the gap times a thousand kWh a connection (None where no tariff covers)."""

    def ev(t: float) -> Pass:
        c = cost(t)
        s = subsidy(t) if subsidy else (None if c is None else (c - t) * 1000.0)
        return Pass(tariff=t, cost_reflective=c, share=share(t), subsidy=s)

    return ev


def test_a_cost_that_rises_slower_than_the_tariff_meets_it() -> None:
    """c(t) = 0.3 + 0.2 t meets t at 0.375: the plain step, then the secant (exact on a
    line)."""
    ev = chain(lambda t: 0.3 + 0.2 * t, lambda t: 0.5)
    out = run_loop(ev, ev(0.14))
    assert out.status == "fixed_point" and out.reason is None
    assert out.tariff == pytest.approx(0.375, abs=1e-9)
    assert [round(x.tariff, 4) for x in out.passes] == [0.14, 0.328, 0.375]
    assert out.passes[1].info["rule"].startswith("the plain step")
    assert out.passes[2].info["rule"].startswith("the secant")


def test_a_fixed_point_below_the_offer_is_found_going_down() -> None:
    ev = chain(lambda t: 0.1 + 0.1 * t, lambda t: 0.6)
    out = run_loop(ev, ev(0.3))
    assert out.status == "fixed_point"
    assert out.tariff == pytest.approx(0.1 / 0.9, abs=1e-6)
    assert all(x.tariff < 0.3 for x in out.passes[1:])


def test_an_overshoot_is_bracketed_and_closed_by_regula_falsi() -> None:
    """c(t) = 0.6 - 0.8 t: the plain step overshoots to 0.488, where the pass needs
    less, and the bracket [0.14, 0.488] closes on 1/3."""
    ev = chain(lambda t: 0.6 - 0.8 * t, lambda t: 0.5)
    out = run_loop(ev, ev(0.14))
    assert out.status == "fixed_point"
    assert out.tariff == pytest.approx(1 / 3, abs=1e-6)
    assert out.passes[2].info["rule"] == "regula falsi in the bracket"


def test_the_offer_can_be_the_fixed_point() -> None:
    ev = chain(lambda t: 0.2005, lambda t: 0.4)
    out = run_loop(ev, ev(0.2))
    assert out.status == "fixed_point" and len(out.passes) == 1 and out.tariff == 0.2


def test_uptake_that_collapses_faster_than_the_cost_falls_never_meets() -> None:
    """Take-up 1 - 2t and a cost of 0.2 + 0.05 per unit of take-up: 2t^2 - 1.4t + 0.25
    has no real root, so the cost stays above the tariff until households are priced
    out at 0.5 (the curve's priced-out tariff), where productive users still pay."""

    def up(t: float) -> float:
        return max(0.0, 1.0 - 2.0 * t)

    ev = chain(lambda t: 0.2 + 0.05 / max(up(t), 0.01), up)
    out = run_loop(ev, ev(0.14), ceiling=0.5)
    assert out.status == "never_meet" and out.reason == "households_priced_out"
    assert out.tariff is None and out.message and "never meet" in out.message
    assert out.passes[-1].tariff == 0.5
    assert out.passes[-1].info["rule"].startswith("the cost rises at least as fast")
    assert all((x.gap or 0.0) > 0 for x in out.passes)


def test_no_tariff_recovering_the_cost_never_meets() -> None:
    ev = chain(lambda t: None if t > 0.2 else 0.5, lambda t: 0.3)
    out = run_loop(ev, ev(0.14))
    assert out.status == "never_meet" and out.reason == "no_tariff"
    assert len(out.passes) == 2 and out.passes[-1].tariff == 0.5


def test_meeting_only_with_households_gone_is_not_a_fixed_point() -> None:
    ev = chain(lambda t: 0.9, lambda t: 0.004 if t > 0.5 else 0.3)
    out = run_loop(ev, ev(0.14))
    assert out.status == "never_meet" and out.reason == "households_priced_out"
    assert "only once no household connects" in (out.message or "")


def test_the_loop_stops_after_its_passes_and_reports_the_bracket() -> None:
    """A slow case cut at one pass after the first: bracketed there, it gets one more in the
    bracket, and still open after it, reports its bracket."""
    ev = chain(lambda t: 0.6 - 0.8 * t + 0.3 * t * t, lambda t: 0.5)
    out = run_loop(ev, ev(0.14), p=LoopParams(max_passes=1))
    assert out.status == "not_converged" and len(out.passes) == 3
    assert "the bracket's extra passes" in out.passes[-1].info["rule"]
    assert out.bracket is not None and out.bracket[0] < out.bracket[1]
    assert "no fixed point within 2 passes" in (out.message or "")


def test_the_secant_step_is_damped_to_four_plain_steps() -> None:
    """A nearly flat gap would send the secant far: it is held at four plain steps."""
    passes = [Pass(0.10, 0.30, 0.5), Pass(0.30, 0.49, 0.5)]  # gaps 0.20 and 0.19
    t, rule = next_tariff(passes, 10.0, LoopParams())
    assert rule.startswith("the secant")
    assert t == pytest.approx(0.30 + 4 * 0.19)


def test_the_passes_stay_under_the_ceiling_and_stop_there() -> None:
    """A cost always five dollars above the tariff: the plain step is held at the top of
    block 3's curve, where the cost still needs more, and the loop says so."""
    ev = chain(lambda t: 5.0 + t, lambda t: 0.4)
    out = run_loop(ev, ev(0.14), ceiling=1.5)
    assert out.status == "never_meet" and out.reason == "above_ceiling"
    assert [x.tariff for x in out.passes] == [0.14, 1.5]
    assert out.passes[1].info["rule"].endswith("held at the ceiling")
    assert out.ceiling == 1.5 and "40% of households still connect" in (out.message or "")


def test_where_they_never_meet_the_smallest_subsidy_is_found_inside() -> None:
    """The subsidy per connection, not the gap per kWh, is what the search minimises. S(t) = 100 +
    400 (t - 0.6)^2 over [0.01, 1.5] is smallest at 0.6: the grid of eight tariffs evenly spaced in
    their logarithm finds its valley, golden-section steps close on it, and one tariff stands
    out."""
    ev = chain(lambda t: t + 1.0, lambda t: 0.5, lambda t: 100.0 + 400.0 * (t - 0.6) ** 2)
    offer = ev(0.14)
    ls = least_subsidy(ev, [offer], 0.01, 1.5)
    assert ls is not None and ls.stable
    assert ls.end is None and ls.second is None and not ls.flat
    assert ls.best.tariff == pytest.approx(0.6, abs=2 * tolerance(0.6, LoopParams()))
    assert ls.best.subsidy == pytest.approx(100.0, abs=0.5)
    # the grid first, then the golden-section steps; the offer is never run again
    rules = [x.info["rule"] for x in ls.scan]
    assert rules[0] == GRID and rules[-1] == GOLDEN_STEP
    assert all(abs(x.tariff - offer.tariff) > 1e-6 for x in ls.scan)
    assert next(round(x.tariff, 4) for x in ls.scan if x.info["rule"] == GRID) == 0.01
    # the tariffs within the tie share (10%) of it: 400 (t - 0.6)^2 <= 10
    assert 0.44 < ls.near[0] < 0.6 < ls.near[1] < 0.76
    assert ls.curve == sorted(ls.curve, key=lambda x: x.tariff)


def test_a_subsidy_still_falling_at_either_end_is_flagged_there() -> None:
    """Smallest at the top of block 3's curve (a subsidy falling all the way) or at the
    lowest tariff the loop runs: the end is named, and no single tariff stands out."""
    top = least_subsidy(
        chain(lambda t: 2.0, lambda t: 0.5, lambda t: 2000.0 - 1000.0 * t), [], 0.01, 1.5
    )
    assert top is not None and top.end == "ceiling" and not top.stable
    assert top.best.tariff == pytest.approx(1.5)
    low = least_subsidy(
        chain(lambda t: 2.0, lambda t: 0.5, lambda t: 500.0 + 1000.0 * t), [], 0.01, 1.5
    )
    assert low is not None and low.end == "floor" and low.best.tariff == pytest.approx(0.01)


def test_a_second_valley_within_the_tie_share_is_flagged() -> None:
    """Two valleys, 1000 at USD 0.05 and 1050 at USD 0.9 (5% apart, inside the 10% tie
    share), a hump of about 1300 between: both are found and the second is named."""

    def s(t: float) -> float:
        return 1000.0 * (1.0 + min(np.log10(t / 0.05) ** 2, 0.05 + np.log10(t / 0.9) ** 2))

    ls = least_subsidy(chain(lambda t: 2.0, lambda t: 0.5, s), [], 0.01, 1.5)
    assert ls is not None and not ls.stable and not ls.flat
    assert ls.best.tariff == pytest.approx(0.05, rel=0.05)
    assert ls.second is not None and ls.second.tariff == pytest.approx(0.9, rel=0.05)
    assert len(ls.minima) == 2


def test_a_flat_curve_is_flagged() -> None:
    """A subsidy within 2% of 1000 at every tariff: flat, no tariff stands out."""
    ev = chain(lambda t: 2.0, lambda t: 0.5, lambda t: 1000.0 + 20.0 * np.sin(8.0 * t))
    ls = least_subsidy(ev, [], 0.01, 1.5)
    assert ls is not None and ls.flat and not ls.stable
    assert ls.near == (pytest.approx(0.01), pytest.approx(1.5))


def test_the_smallest_subsidy_counts_only_tariffs_households_connect_at() -> None:
    """Above 0.6 households are priced out: the subsidy there does not count, however
    small; with no subsidy anywhere there is nothing to report."""
    ev = chain(lambda t: 2.0, lambda t: 0.3 if t <= 0.6 else 0.0, lambda t: 2000.0 - 1000.0 * t)
    ls = least_subsidy(ev, [ev(0.14)], 0.01, 1.2)
    assert ls is not None and ls.best.tariff <= 0.6 and ls.best.share >= 0.01
    assert least_subsidy(chain(lambda t: None, lambda t: 0.3), [], 0.01, 1.0) is None


def test_the_grid_runs_through_evaluate_many_in_its_order() -> None:
    """The grid's passes need nothing from each other: the caller may run them together
    (the API does, in threads), and gets them back in order."""
    ev = chain(lambda t: 2.0, lambda t: 0.5, lambda t: 100.0 + 400.0 * (t - 0.6) ** 2)
    batches: list[list[float]] = []

    def many(ts: list[float]) -> list[Pass]:
        batches.append(list(ts))
        return [ev(t) for t in ts]

    ls = least_subsidy(ev, [], 0.01, 1.5, evaluate_many=many)
    assert ls is not None and len(batches) == 1 and len(batches[0]) == 8
    assert batches[0] == sorted(batches[0])
    assert [x.tariff for x in ls.scan[:8]] == batches[0]


def test_a_meet_on_the_ceiling_is_the_tolerance_not_a_fixed_point() -> None:
    """That is the tolerance meeting the curve's edge, not price meeting uptake: still narrowing at
    the ceiling, like the candidate, with the smallest subsidy there."""
    ts, needs = [0.14, 0.86985, 1.5], [0.86985, 1.25605, 1.50579]  # the hosted run's passes

    def cost(t: float) -> float:
        return float(np.interp(t, ts, needs))

    ev = chain(cost, lambda t: 0.4)
    out = run_loop(ev, ev(0.14), ceiling=1.5)
    assert [round(x.tariff, 5) for x in out.passes] == ts
    assert abs(out.passes[-1].gap or 0.0) <= tolerance(1.5, LoopParams())  # within it
    assert out.status == "never_meet" and out.reason == "above_ceiling"
    assert out.tariff is None
    ls = least_subsidy(ev, out.passes, 0.01, 1.5)
    assert ls is not None and ls.end == "ceiling" and ls.best.tariff == 1.5


CEILINGS = (0.9, 1.5)
OFFERS = (0.14, 0.6, "ceiling")
SLOPES = (-0.8, 0.0, 0.2, 0.5, 0.9)  # how the need moves with the tariff, under one
NEAR = (-0.3, -0.02, -0.01, -0.005, -0.001, 0.0, 0.001, 0.005, 0.01, 0.3)


@pytest.mark.parametrize("ceiling", CEILINGS)
def test_a_fixed_point_is_never_reported_at_the_grid_boundary(ceiling: float) -> None:
    """Over needs c(t) = r + k (t - r), each with its one fixed point r below the floor, inside,
    just under, on and just over the ceiling, from offers low, middling and on the ceiling: a fixed
    point is reported only with its tariff and the tariff its pass needs strictly inside the loop's
    range. With the need rising at most half as fast as the tariff, a root inside by more than the
    tolerance is found, one on or over the ceiling is reported as still narrowing there and one
    under the floor is never a fixed point. (A need rising nearly as fast as the tariff keeps its
    gap within the tolerance over a wider span, so a pass inside can meet it there, and the damped
    secant can run out of passes before it reaches a far root.)"""
    p = LoopParams()
    roots = [0.005, 0.05, 0.3, *(ceiling + d for d in NEAR)]
    for r in roots:
        for k in SLOPES:
            for offer in OFFERS:
                t0 = ceiling if offer == "ceiling" else float(offer)

                def need(t: float, r: float = r, k: float = k) -> float:
                    return r + k * (t - r)

                ev = chain(need, lambda t: 0.5)
                out = run_loop(ev, ev(t0), ceiling=ceiling, p=p)
                case = (r, k, t0, out.status, out.reason, [x.tariff for x in out.passes])
                if out.status == "fixed_point":
                    last = out.passes[-1]
                    assert out.tariff == last.tariff, case
                    for x in (last.tariff, float(last.cost_reflective or 0.0)):
                        assert p.min_tariff + 1e-9 < x < ceiling - 1e-9, case
                    assert abs(last.gap or 0.0) <= tolerance(last.tariff, p), case
                if 0.02 < r < ceiling - 0.02 and k <= 0.5:
                    assert out.status == "fixed_point", case
                    assert out.tariff == pytest.approx(r, abs=tolerance(r, p) / (1 - k)), case
                if r >= ceiling and k <= 0.5:
                    assert out.status == "never_meet" and out.reason == "above_ceiling", case
                if r < p.min_tariff and k <= 0.5:
                    assert out.status != "fixed_point", case


def test_a_bracketed_loop_gets_its_extra_passes_and_settles() -> None:
    """A loop that has bracketed the fixed point when its passes run out gets as many again, in the
    bracket only, and settles there instead of reporting that it did not converge."""
    from gisele.core.block9 import loop as lp

    def evaluate(t: float) -> lp.Pass:
        return lp.Pass(tariff=t, cost_reflective=1.0 - t, share=0.5)

    first = evaluate(0.14)
    result = lp.run_loop(evaluate, first, ceiling=2.0, p=lp.LoopParams(max_passes=1))
    assert result.status == "fixed_point"
    assert result.tariff == pytest.approx(0.5)
    assert len(result.passes) == 3
    assert "the bracket's extra passes" in result.passes[-1].info["rule"]

    # without a bracket the loop stops at its passes, as before
    def rising(t: float) -> lp.Pass:
        return lp.Pass(tariff=t, cost_reflective=t * 1.5 + 0.2, share=0.5)

    open_loop = lp.run_loop(rising, rising(0.14), ceiling=100.0, p=lp.LoopParams(max_passes=1))
    assert open_loop.status in ("not_converged", "never_meet")
    assert len(open_loop.passes) == 2


def test_the_affordable_tariff_joins_the_grid_and_bounds_a_second_search() -> None:
    """The headline is the smallest subsidy at or below the affordable tariff. The bound joins the
    whole range's grid (run together with it), and the bounded search reads those passes again: none
    new where its smallest is the bound itself, since golden-section steps there could only confirm
    it."""
    ev = chain(lambda t: 2.0, lambda t: 0.5, lambda t: 2000.0 - 1000.0 * t)
    batches: list[list[float]] = []

    def many(ts: list[float]) -> list[Pass]:
        batches.append(list(ts))
        return [ev(t) for t in ts]

    full = least_subsidy(ev, [], 0.01, 1.5, evaluate_many=many, extra=[0.53])
    assert full is not None and full.end == "ceiling" and full.best.tariff == pytest.approx(1.5)
    assert len(batches) == 1 and 0.53 in batches[0] and len(batches[0]) == 9
    calls: list[float] = []

    def counted(t: float) -> Pass:
        calls.append(t)
        return ev(t)

    within = least_subsidy(counted, full.curve, 0.01, 0.53, grid=0, refine_ends=False)
    assert within is not None and within.best.tariff == pytest.approx(0.53)
    assert within.end == "ceiling" and calls == [] and within.scan == []
    # a valley inside the bound is still refined
    dip = chain(lambda t: 2.0, lambda t: 0.5, lambda t: 100.0 + 400.0 * (t - 0.3) ** 2)
    full2 = least_subsidy(dip, [], 0.01, 1.5, extra=[0.53])
    assert full2 is not None
    within2 = least_subsidy(dip, full2.curve, 0.01, 0.53, grid=0, refine_ends=False)
    assert within2 is not None and within2.end is None
    assert within2.best.tariff == pytest.approx(0.3, abs=2 * tolerance(0.3, LoopParams()))


# the detailed pass (affordability/22): at a fixed point whose full-year need lies outside
# the tolerance, one more full-year pass at the tariff `detailed_tariff` gives


def test_outside_reads_the_loops_own_tolerance() -> None:
    p = lp.LoopParams()
    assert not lp.outside(0.5, 0.504, p)  # 1% of 0.5 is 0.005
    assert lp.outside(0.5, 0.506, p) and lp.outside(0.5, 0.494, p)
    assert not lp.outside(0.1, 0.1019, p)  # the floor of USD 0.002
    assert lp.outside(0.1, 0.1021, p)
    assert not lp.outside(0.5, None, p)


def test_the_detailed_tariff_steps_along_the_loops_slope() -> None:
    p = lp.LoopParams()
    # representative days need 0.5 + 0.3 t: the loop's last two passes give the gap's slope,
    # -0.7, and a full year needing 0.03 more lands on its own fixed point, 0.53 / 0.7
    passes = [lp.Pass(t, 0.5 + 0.3 * t, 0.5) for t in (0.6, 0.5 / 0.7)]
    t, rule = lp.detailed_tariff(passes, 0.53 + 0.3 * passes[-1].tariff, 10.0, p)
    assert t == pytest.approx(0.53 / 0.7)
    assert rule.startswith("the full year's gap over the slope")
    # a full year needing less moves the tariff down the same way
    t, _ = lp.detailed_tariff(passes, 0.47 + 0.3 * passes[-1].tariff, 10.0, p)
    assert t == pytest.approx(0.47 / 0.7)


def test_the_detailed_step_is_damped_as_the_loops_secant() -> None:
    p = lp.LoopParams()
    t1 = 0.5
    # a gap that barely falls would send the step far: held at four plain steps
    flat = [lp.Pass(0.4, 0.401, 0.5), lp.Pass(t1, t1, 0.5)]
    t, _ = lp.detailed_tariff(flat, t1 + 0.02, 10.0, p)
    assert t == pytest.approx(t1 + 4 * 0.02)
    # one that falls steeply: held at half a plain step
    steep = [lp.Pass(0.49, 0.49 + 0.5, 0.5), lp.Pass(t1, t1, 0.5)]
    t, _ = lp.detailed_tariff(steep, t1 + 0.02, 10.0, p)
    assert t == pytest.approx(t1 + 0.5 * 0.02)


def test_the_detailed_tariff_falls_back_to_the_plain_step_and_holds_the_ceiling() -> None:
    p = lp.LoopParams()
    # no earlier pass with a gap: the plain step, the tariff the full year needs
    t, rule = lp.detailed_tariff([lp.Pass(0.5, 0.5, 0.5)], 0.55, 10.0, p)
    assert (t, rule) == (0.55, "the plain step, the tariff the full year needs")
    # a gap that rises with the tariff gives no slope to step along
    rising = [lp.Pass(0.4, 0.3, 0.5), lp.Pass(0.5, 0.5, 0.5)]
    assert lp.detailed_tariff(rising, 0.55, 10.0, p)[0] == 0.55
    # never above the ceiling
    t, rule = lp.detailed_tariff([lp.Pass(0.5, 0.5, 0.5)], 0.55, 0.52, p)
    assert t == 0.52 and rule.endswith(", held at the ceiling")
