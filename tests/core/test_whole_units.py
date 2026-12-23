"""The shared whole-unit search: a size is skipped only on a bound or on convexity, and the pruned
search picks the brute force's winner. Known answers from the example."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block6 import units as wu

RATED = 20.0
SIZES = [RATED * n for n in range(1, 6)]  # the 100 kW cap: five machines


def g(kw: float) -> float:
    return 2000.0 * abs(kw / RATED - 3.4)


def tie(kw: float) -> float:
    return 0.0 if kw <= 0 else (1000.0 if kw <= 2 * RATED else 8000.0)


def test_example_costs_and_the_two_machine_winner() -> None:
    """6,800, 3,800, 8,800 and 9,200 at zero, two, three and four machines: two wins, and
    the two neighbours of 3.4 with zero would have picked zero."""
    brute = wu.brute_force(SIZES, g, tie, zero_usd=g(0.0))
    cost = {c.units: c.cost_usd for c in brute.candidates}
    assert cost[0] == pytest.approx(6800.0)
    assert cost[2] == pytest.approx(3800.0)
    assert cost[3] == pytest.approx(8800.0)
    assert cost[4] == pytest.approx(9200.0)
    assert brute.best.units == 2
    neighbours = [c for c in brute.candidates if c.units in (0, 3, 4)]
    assert wu.best_of(neighbours).units == 0

    pruned = wu.search(
        SIZES, g, tie, zero_usd=g(0.0), bound_usd=0.0, relaxed_kw=3.4 * RATED, convex=True
    )
    assert pruned.best.units == 2
    assert pruned.best.cost_usd == pytest.approx(3800.0)
    grounds = {c.units: c.ground for c in pruned.candidates}
    # two is the band {1, 2}'s end nearest 3.4 and the best; one lies beyond it in the same band and
    # is solved once, since a smaller size tying it would win: at 5,800 it costs more, so the walk
    # stops; the band {3, 4, 5} has a lower bound of 0 + 8,000, which already reaches 3,800
    assert grounds == {0: "zero", 1: "solved", 2: "solved", 3: "bound", 4: "bound", 5: "bound"}
    assert pruned.solves == 2
    assert {c.units: c.cost_usd for c in pruned.candidates}[1] == pytest.approx(5800.0)


def _steps(rng: np.random.Generator, sizes: list[float]) -> dict[float, float]:
    """Random step costs in bands of consecutive sizes: some zero, some large."""
    out: dict[float, float] = {}
    level = float(rng.choice([0.0, rng.uniform(0, 3e4)]))
    for kw in sizes:
        if rng.random() < 0.35:
            level = float(rng.choice([0.0, rng.uniform(0, 3e4)]))
        out[kw] = level
    return out


@pytest.mark.parametrize("seed", range(300))
def test_pruned_and_brute_force_pick_the_same_winner_over_27_counts_and_zero(seed: int) -> None:
    """The 5, 20 and 50 kW classes under the 100 kW cap: 20, 5 and 2 machines, 27 counts and
    one shared zero. Each class has its own convex LP cost (its own price and profile) and
    its own step bands; the pruned search, class by class with the best so far carried,
    picks the brute force's winner, and no size it skipped costs less than that winner."""
    rng = np.random.default_rng(seed)
    cap = 100.0
    zero = float(rng.uniform(1e5, 2e5))
    true_cost: dict[tuple[float, float], float] = {}
    brute: list[wu.Candidate] = []
    pruned: list[wu.Candidate] = []
    best: float | None = None
    for rated in (5.0, 20.0, 50.0):
        a, m = float(rng.uniform(0.1, 50.0)), float(rng.uniform(0.0, cap))

        def cost(kw: float, a: float = a, m: float = m) -> float:
            # the class's LP cost at a held size: zero's at 0 kW, convex, least at m
            return zero - a * m * m + a * (kw - m) ** 2

        sizes = [rated * n for n in range(1, int(cap // rated) + 1)]
        st = _steps(rng, sizes)

        def step(kw: float, st: dict[float, float] = st) -> float:
            return st[kw]

        b = wu.brute_force(sizes, cost, step, zero_usd=zero)
        brute += list(b.candidates[1:])
        for c in b.candidates[1:]:
            true_cost[(rated, c.kw)] = float(c.cost_usd or 0.0)
        s = wu.search(
            sizes,
            cost,
            step,
            zero_usd=zero,
            bound_usd=cost(m),
            relaxed_kw=m,
            convex=True,
            best_usd=best,
        )
        pruned += [
            wu.Candidate(c.units, c.kw, c.step_usd, c.cost_usd, c.ground) for c in s.candidates[1:]
        ]
        for c in s.candidates[1:]:
            true_cost.setdefault((rated, c.kw), 0.0)
        best = min(zero if best is None else best, float(s.best.cost_usd or zero))
        for c in s.candidates[1:]:
            if c.cost_usd is None:
                assert round(true_cost[(rated, c.kw)], 2) >= round(best, 2) - 0.01
    z = wu.Candidate(0, 0.0, 0.0, zero, "zero")
    assert len(brute) == 27
    win = wu.best_of([z, *brute])
    got = wu.best_of([z, *pruned])
    assert (got.kw, round(got.cost_usd or 0, 2)) == (win.kw, round(win.cost_usd or 0, 2))


def test_a_class_the_lp_leaves_at_zero_gets_no_more_solves() -> None:
    """The relaxed LP leaves the class at zero: its objective is zero's cost, so every size
    plus a step of zero or more reaches it, and ground 1 skips them all."""
    zero = 1000.0

    def cost(kw: float) -> float:
        return zero + 3.0 * kw

    s = wu.search(
        [5.0 * n for n in range(1, 21)],
        cost,
        lambda kw: 0.0,
        zero_usd=zero,
        bound_usd=zero,
        relaxed_kw=0.0,
        convex=True,
    )
    assert s.solves == 0
    assert {c.ground for c in s.candidates[1:]} == {"bound"}
    assert s.best.units == 0


def test_without_convexity_every_size_the_bound_leaves_is_solved() -> None:
    """A ranking that reads a replay or a recount voids ground 2 (`convex=False`)."""
    s = wu.search(
        SIZES, g, tie, zero_usd=g(0.0), bound_usd=0.0, relaxed_kw=3.4 * RATED, convex=False
    )
    grounds = {c.units: c.ground for c in s.candidates}
    assert grounds[1] == grounds[2] == "solved"
    assert {grounds[3], grounds[4], grounds[5]} == {"bound"}
    no_bound = wu.search(
        SIZES, g, tie, zero_usd=g(0.0), bound_usd=None, relaxed_kw=3.4 * RATED, convex=False
    )
    assert no_bound.solves == 5
    assert no_bound.best.units == 2


def test_across_changing_diesel_banks_convexity_misses_a_cheaper_count() -> None:
    """The rise from one to two hides a cheaper three. Convexity would skip three and keep one; the
    search block 6 runs with whole generators on (`convex=False`, no bound) solves every count and
    keeps three."""
    bank_a = {1: 10.0, 2: 11.0, 3: 12.0}
    bank_b = {1: 24.0, 2: 12.0, 3: 8.0}
    sizes = [20.0, 40.0, 60.0]

    def cost(kw: float) -> float:
        n = round(kw / 20.0)
        return min(bank_a[n], bank_b[n])

    def no_step(kw: float) -> float:
        return 0.0

    wrong = wu.search(
        sizes, cost, no_step, zero_usd=30.0, bound_usd=None, relaxed_kw=28.0, convex=True
    )
    assert {c.units: c.ground for c in wrong.candidates}[3] == "convexity"
    assert wrong.best.units == 1  # the trap: convexity across banks keeps one at 10
    right = wu.search(
        sizes, cost, no_step, zero_usd=30.0, bound_usd=None, relaxed_kw=28.0, convex=False
    )
    assert right.solves == 3
    assert right.best.units == 3
    assert right.best.cost_usd == pytest.approx(8.0)
    assert right.best.record() == wu.brute_force(sizes, cost, no_step, zero_usd=30.0).best.record()


def test_a_tie_goes_to_the_smaller_size_and_zero_wins_its_ties() -> None:
    s = wu.search(
        [10.0, 20.0],
        lambda kw: 0.0,
        lambda kw: 0.0,
        zero_usd=0.0,
        bound_usd=None,
        relaxed_kw=0.0,
        convex=False,
    )
    assert s.best.units == 0
    s = wu.search(
        [10.0, 20.0],
        lambda kw: 5.0,
        lambda kw: 0.0,
        zero_usd=9.0,
        bound_usd=None,
        relaxed_kw=0.0,
        convex=False,
    )
    assert s.best.kw == 10.0


def test_each_candidate_prints_its_ground_and_time() -> None:
    s = wu.search(
        SIZES, g, tie, zero_usd=g(0.0), bound_usd=0.0, relaxed_kw=3.4 * RATED, convex=True
    )
    rec = [c.record() for c in s.candidates]
    assert rec[0] == {
        "units": 0,
        "kw": 0.0,
        "step_usd": 0.0,
        "cost_usd": 6800.0,
        "ground": "zero",
    }
    assert all(set(r) == {"units", "kw", "step_usd", "cost_usd", "ground"} for r in rec)
    assert set(wu.GROUNDS) == {"zero", "solved", "bound", "convexity"}


# -----------------------------------------------------------


def flat(kw: float) -> float:
    return 100.0


def no_step(kw: float) -> float:
    return 0.0


def test_a_smaller_size_at_equal_cost_wins_past_convexity() -> None:
    """Below the smaller size either side of the relaxed one, a size can only tie it, and a tie goes
    to the smaller size: the search walks down while each size ties, and agrees with brute force."""
    sizes = [1.0, 2.0, 3.0]
    brute = wu.brute_force(sizes, flat, no_step, zero_usd=200.0)
    assert brute.best.kw == 1.0
    pruned = wu.search(
        sizes, flat, no_step, zero_usd=200.0, bound_usd=100.0, relaxed_kw=3.0, convex=True
    )
    assert pruned.best.kw == 1.0
    assert pruned.best.record() == brute.best.record()


def test_the_bound_at_equality_compares_capacity() -> None:
    """A bound that equals the best found skips a size only when it is no smaller than the
    best: a 20 kW machine at the cost another class's 50 kW reached is solved and wins the
    tie, as brute force across the two classes would keep it; a 60 kW one is skipped."""
    small = wu.search(
        [20.0],
        flat,
        no_step,
        zero_usd=200.0,
        bound_usd=100.0,
        relaxed_kw=20.0,
        convex=True,
        best_usd=100.0,
        best_kw=50.0,
    )
    assert {c.kw: c.ground for c in small.candidates}[20.0] == "solved"
    assert small.best.kw == 20.0
    big = wu.search(
        [60.0],
        flat,
        no_step,
        zero_usd=200.0,
        bound_usd=100.0,
        relaxed_kw=60.0,
        convex=True,
        best_usd=100.0,
        best_kw=50.0,
    )
    assert {c.kw: c.ground for c in big.candidates}[60.0] == "bound"
    # with the best's size unknown, a size tying it is solved, never skipped
    unknown = wu.search(
        [60.0],
        flat,
        no_step,
        zero_usd=200.0,
        bound_usd=100.0,
        relaxed_kw=60.0,
        convex=True,
        best_usd=100.0,
    )
    assert {c.kw: c.ground for c in unknown.candidates}[60.0] == "solved"


@pytest.mark.parametrize("seed", range(40))
def test_pruned_and_brute_force_agree_with_ties(seed: int) -> None:
    """Costs on a coarse grid, so ties are common: the pruned search on a convex cost with
    its relaxed size picks brute force's winner, ties to the smaller size included."""
    rng = np.random.default_rng(seed)
    n = int(rng.integers(2, 8))
    sizes = [10.0 * (i + 1) for i in range(n)]
    centre = float(rng.uniform(0.0, 10.0 * n))
    slope = float(rng.choice([0.0, 1.0, 2.0]))
    floor = float(rng.choice([100.0, 101.0]))

    def cost(kw: float) -> float:
        return floor + slope * round(abs(kw - centre) / 10.0)

    zero = float(rng.choice([floor, floor + 5.0, floor + 50.0]))
    brute = wu.brute_force(sizes, cost, no_step, zero_usd=zero)
    pruned = wu.search(
        sizes, cost, no_step, zero_usd=zero, bound_usd=floor, relaxed_kw=centre, convex=True
    )
    assert pruned.best.record() == brute.best.record()
