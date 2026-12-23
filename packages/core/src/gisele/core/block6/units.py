"""Whole units: the candidate search wind and biomass share.

A source bought in whole units (wind machines of one class) is sized by fixed solves: zero, shared
by every class, and each admissible size held at that size. The lowest complete cost wins, ties
going to the smaller size, so zero wins a tie.

A size is skipped, never solved, on one of two stated grounds only:

1. **A bound.** The relaxed LP's objective (the source continuous, on the same basis) plus the
   cost that steps with the size (a tie line, a plant item) already reaches the best complete
   cost found. The relaxed objective is the least any fixed size can cost before its step, so
   that size cannot win.
2. **Convexity.** The size lies beyond a solved size in the same band of constant step costs,
   on the far side from the relaxed LP's size. This holds only when the ranking cost is the
   LP's own objective plus those step costs, on one time resolution: the LP's cost at a held
   size is then convex in that size, with its least at the relaxed size. Where the ranking
   reads anything else (a replay, a recount, a minimum over whole generators), the caller
   passes `convex=False` and every size the bound leaves is solved.

Every other size is solved. With no tie, ground 2 leaves the two sizes either side of the
relaxed one, and that is the only reason they suffice.

A tie goes to the smaller size, so neither ground skips a size that could tie the best and is
smaller than it: the bound skips at equality only a size no smaller than the best found, and below
the smaller of the sizes either side of the relaxed one the search walks down while each size ties
the one above it, stopping at the first that costs more (the LP's cost being convex, every size
below that one costs more too).
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Literal

Ground = Literal["zero", "solved", "bound", "convexity"]

GROUNDS: dict[str, str] = {
    "zero": "the shared zero case: none built, no step cost",
    "solved": "solved at this fixed size",
    "bound": "skipped: the relaxed LP's objective plus this size's step cost already reaches "
    "the best complete cost found",
    "convexity": "skipped: beyond a solved size in the same band of constant step costs, on "
    "the far side from the relaxed LP's size (the LP's cost at a held size is convex in it)",
}

# costs compare to the cent, as block 6 rounds every ranked cost
CENT = 2


@dataclass(frozen=True)
class Candidate:
    """One size of one class: its units (machines; 0 the zero case), its kW, the cost that
    steps with it outside the LP, and its complete cost where solved."""

    units: int
    kw: float
    step_usd: float
    cost_usd: float | None
    ground: Ground
    seconds: float = 0.0

    def record(self) -> dict[str, Any]:
        """The candidate as an output prints it: no wall-clock time, so a run's output keeps
        its bytes from one machine to the next (the time goes to `Search.seconds`)."""
        return {
            "units": self.units,
            "kw": round(self.kw, 3),
            "step_usd": round(self.step_usd, 2),
            "cost_usd": None if self.cost_usd is None else round(self.cost_usd, 2),
            "ground": self.ground,
        }


@dataclass(frozen=True)
class Search:
    """One class's search: every admissible size with its ground, and its best size."""

    candidates: tuple[Candidate, ...]  # by kW, zero first
    bound_usd: float | None
    relaxed_kw: float
    convex: bool

    @property
    def solved(self) -> tuple[Candidate, ...]:
        return tuple(c for c in self.candidates if c.cost_usd is not None)

    @property
    def solves(self) -> int:
        return sum(1 for c in self.candidates if c.ground == "solved")

    @property
    def seconds(self) -> float:
        return sum(c.seconds for c in self.candidates if c.ground == "solved")

    @property
    def best(self) -> Candidate:
        return best_of(self.solved)


def rank_key(c: Candidate) -> tuple[float, float]:
    """Cheapest complete cost first, to the cent; a tie goes to the smaller size."""
    assert c.cost_usd is not None
    return (round(c.cost_usd, CENT), c.kw)


def best_of(cands: Sequence[Candidate]) -> Candidate:
    ok = [c for c in cands if c.cost_usd is not None]
    if not ok:
        raise ValueError("no candidate was solved")
    return min(ok, key=rank_key)


def _bands(sizes: Sequence[float], steps: Sequence[float]) -> list[list[int]]:
    """Runs of consecutive sizes with one step cost (to the cent), as indices."""
    out: list[list[int]] = []
    for i, s in enumerate(steps):
        if out and round(steps[out[-1][-1]], CENT) == round(s, CENT):
            out[-1].append(i)
        else:
            out.append([i])
    return out


def _nearest(band: Sequence[int], sizes: Sequence[float], relaxed_kw: float) -> list[int]:
    """The band's sizes either side of the relaxed size: both neighbours where it falls
    inside the band, else the band's end nearer to it."""
    below = [i for i in band if sizes[i] <= relaxed_kw + 1e-9]
    above = [i for i in band if sizes[i] >= relaxed_kw - 1e-9]
    picks = ([below[-1]] if below else []) + ([above[0]] if above else [])
    return sorted(set(picks))


def search(
    sizes: Sequence[float],
    solve: Callable[[float], float],
    step: Callable[[float], float],
    *,
    zero_usd: float,
    bound_usd: float | None,
    relaxed_kw: float,
    convex: bool,
    best_usd: float | None = None,
    best_kw: float | None = None,
    units: Sequence[int] | None = None,
) -> Search:
    """Search one class's admissible sizes (kW, ascending) against the zero case.

    `solve(kw)` is the LP's cost with the source held at `kw`, before its step; `step(kw)`
    the cost that steps with the size, outside the LP. `bound_usd` is the relaxed LP's
    objective on the same basis, or None where it bounds nothing (then ground 1 never
    applies). `relaxed_kw` is the relaxed LP's size, where ground 2 starts. `best_usd` is the
    best complete cost found before this class (another class's, or zero's); zero's cost
    otherwise. `best_kw` is that best's size, for ties (zero's 0 when it is zero's; unknown, a
    size tying it is solved). `units` labels each size (machines), 1, 2, ... by default."""
    if any(b <= a for a, b in pairwise(sizes)):
        raise ValueError("sizes must ascend")
    labels = list(units) if units is not None else list(range(1, len(sizes) + 1))
    steps = [float(step(kw)) for kw in sizes]
    # the best so far and its size, for ties: zero's is 0; the caller's best is another
    # class's (its size unknown: inf, so a size tying it is solved, never skipped)
    best, best_size = float(zero_usd), 0.0
    if best_usd is not None:
        other = (round(float(best_usd), CENT), math.inf if best_kw is None else float(best_kw))
        if other < (round(best, CENT), best_size):
            best, best_size = float(best_usd), other[1]
    found: dict[int, Candidate] = {}

    def lower(i: int) -> float | None:
        return None if bound_usd is None else float(bound_usd) + steps[i]

    def bounded(i: int) -> bool:
        """The bound skips size i: its lower bound passes the best, or equals it and the size
        is no smaller than the best's, so it cannot win even a tie."""
        lb = lower(i)
        if lb is None:
            return False
        lb_c, best_c = round(lb, CENT), round(best, CENT)
        return lb_c > best_c or (lb_c == best_c and float(sizes[i]) >= best_size)

    def skip(i: int, ground: Ground) -> None:
        found.setdefault(i, Candidate(labels[i], float(sizes[i]), steps[i], None, ground))

    def try_solve(i: int) -> None:
        nonlocal best, best_size
        if bounded(i):
            skip(i, "bound")
            return
        t0 = time.perf_counter()
        cost = float(solve(float(sizes[i]))) + steps[i]
        found[i] = Candidate(
            labels[i], float(sizes[i]), steps[i], cost, "solved", time.perf_counter() - t0
        )
        if (round(cost, CENT), float(sizes[i])) < (round(best, CENT), best_size):
            best, best_size = cost, float(sizes[i])

    bands = _bands(sizes, steps)
    # the band with the lowest lower bound first, so the best cost falls early
    order = sorted(
        bands,
        key=lambda b: (
            (lower(b[0]) if bound_usd is not None else 0.0),
            min(abs(sizes[i] - relaxed_kw) for i in b),
        ),
    )
    for band in order:
        if all(bounded(i) for i in band):
            for i in band:
                skip(i, "bound")
            continue
        picks = _nearest(band, sizes, relaxed_kw) if convex else list(band)
        for i in picks:
            try_solve(i)
        if convex and picks:
            # below the smaller pick, a size can only tie it, and a tie goes to the smaller
            # size: where the smaller pick ties the best, walk down while each solved size ties
            # the one above, and stop at the first that costs more (convexity puts every size
            # below it higher still); where it costs more than the best, nothing below can tie
            pos = band.index(min(picks))
            above = found[band[pos]]
            for i in reversed(band[:pos]):
                if above.cost_usd is None or round(above.cost_usd, CENT) != round(best, CENT):
                    break
                try_solve(i)
                here = found[i]
                if here.cost_usd is None or round(here.cost_usd, CENT) != round(
                    above.cost_usd, CENT
                ):
                    break
                above = here
        for i in band:
            if i not in found:
                skip(i, "convexity")
    zero = Candidate(0, 0.0, 0.0, float(zero_usd), "zero")
    return Search(
        candidates=(zero, *(found[i] for i in range(len(sizes)))),
        bound_usd=None if bound_usd is None else float(bound_usd),
        relaxed_kw=float(relaxed_kw),
        convex=convex,
    )


def brute_force(
    sizes: Sequence[float],
    solve: Callable[[float], float],
    step: Callable[[float], float],
    *,
    zero_usd: float,
    units: Sequence[int] | None = None,
) -> Search:
    """Every size solved: the reference the pruned search must agree with."""
    labels = list(units) if units is not None else list(range(1, len(sizes) + 1))
    cands = [Candidate(0, 0.0, 0.0, float(zero_usd), "zero")]
    for u, kw in zip(labels, sizes, strict=True):
        st = float(step(kw))
        t0 = time.perf_counter()
        cost = float(solve(float(kw))) + st
        cands.append(Candidate(u, float(kw), st, cost, "solved", time.perf_counter() - t0))
    return Search(candidates=tuple(cands), bound_usd=None, relaxed_kw=0.0, convex=False)
