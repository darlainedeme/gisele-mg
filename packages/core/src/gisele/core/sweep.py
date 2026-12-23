"""Morris screening of a run's inputs across sites.

A factor is one input, or a group of inputs that move together (all LV line costs as one,
Campolongo et al. 2007), each over its own range [low, high]. A design is r trajectories
in the unit cube on a grid of p levels (Morris 1991, as Saltelli et al. 2008 ch. 3 set it
out): a trajectory starts at a random grid point and moves one factor at a time by
delta = p / (2 (p - 1)), each factor once, in a random order. A factor's elementary effect
on an output is the output's change over the step divided by the step in unit space, so
it reads in the output's units per full range of the factor. Over the trajectories,
mu* (the mean of the absolute effects) ranks the factors, mu keeps their sign and sigma
says how much a factor's effect depends on where the others sit (interaction or
curvature).

Everything here is arithmetic on numbers handed in: the runs are the
caller's, the outputs the runs' own stored figures. Nothing reads a dataset.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

CODE_VERSION = "sweep/1"

DEFAULT_LEVELS = 4
DEFAULT_BOOT = 1000


@dataclass(frozen=True)
class Member:
    """One input of a factor and its range, in the input's own units."""

    key: str
    low: float
    high: float

    def at(self, u: float) -> float:
        return self.low + u * (self.high - self.low)


@dataclass(frozen=True)
class Factor:
    """A factor of the screen: one input, or a group whose inputs share one coordinate."""

    name: str
    members: tuple[Member, ...]

    def values(self, u: float) -> dict[str, float]:
        return {m.key: m.at(u) for m in self.members}


@dataclass(frozen=True)
class Point:
    """A design point: its trajectory, its place on it (0 is the start), the factor its
    step moved and the step's sign (none at the start), and each factor's unit coordinate."""

    trajectory: int
    step: int
    moved: str | None
    sign: int
    unit: Mapping[str, float] = field(hash=False)


def delta(levels: int) -> float:
    """Morris's step on a grid of `levels` levels: p / (2 (p - 1))."""
    if levels < 2 or levels % 2:
        raise ValueError("Morris needs an even number of levels, at least 2")
    return levels / (2 * (levels - 1))


def check(factors: Sequence[Factor]) -> None:
    """Refuse a design that cannot run: no factor, a repeated name or input, an empty
    group, or a range that is not low < high."""
    if not factors:
        raise ValueError("a screen needs at least one factor")
    names = [f.name for f in factors]
    if len(set(names)) != len(names):
        raise ValueError("factor names repeat")
    keys = [m.key for f in factors for m in f.members]
    if len(set(keys)) != len(keys):
        raise ValueError("an input appears in two factors")
    for f in factors:
        if not f.members:
            raise ValueError(f"factor {f.name} has no input")
        for m in f.members:
            if not (math.isfinite(m.low) and math.isfinite(m.high)) or not m.low < m.high:
                raise ValueError(f"{m.key}: the range must be finite with low < high")


def trajectories(factors: Sequence[Factor], r: int, levels: int, seed: int) -> list[Point]:
    """r Morris trajectories of k + 1 points each, reproducible from `seed`."""
    check(factors)
    if r < 1:
        raise ValueError("r must be at least 1")
    d = delta(levels)
    grid = np.arange(levels) / (levels - 1)
    rng = np.random.default_rng(seed)
    names = [f.name for f in factors]
    out: list[Point] = []
    for t in range(r):
        x = {n: float(rng.choice(grid)) for n in names}
        out.append(Point(t, 0, None, 0, dict(x)))
        for s, i in enumerate(rng.permutation(len(names)), start=1):
            n = names[int(i)]
            up = x[n] + d <= 1.0 + 1e-12
            down = x[n] - d >= -1e-12
            sign = int(rng.choice([1, -1])) if up and down else (1 if up else -1)
            x[n] = round(x[n] + sign * d, 12)
            out.append(Point(t, s, n, sign, dict(x)))
    return out


def values(factors: Sequence[Factor], point: Point) -> dict[str, float]:
    """The inputs' values at a design point."""
    out: dict[str, float] = {}
    for f in factors:
        out.update(f.values(point.unit[f.name]))
    return out


def effects(
    points: Sequence[Point],
    y: Mapping[tuple[int, int], float | None],
    levels: int,
    floor: float = 0.0,
) -> dict[str, list[float]]:
    """Each factor's elementary effects on one output. `y` maps (trajectory, step) to the output
    there, None where the run failed: a step with either end missing is left out. A change smaller
    than `floor` in the output's units reads as zero."""
    d = delta(levels)
    by = {(p.trajectory, p.step): p for p in points}
    out: dict[str, list[float]] = {}
    for p in points:
        if p.moved is None:
            continue
        out.setdefault(p.moved, [])
        a, b = y.get((p.trajectory, p.step - 1)), y.get((p.trajectory, p.step))
        if (p.trajectory, p.step - 1) not in by or a is None or b is None:
            continue
        change = float(b) - float(a)
        if abs(change) < floor:
            change = 0.0
        out[p.moved].append(change / (p.sign * d))
    return out


@dataclass(frozen=True)
class Screen:
    """A factor's statistics on one output: n effects, mu, mu*, sigma, and mu*'s
    bootstrap interval (2.5 and 97.5 percentiles)."""

    factor: str
    n: int
    mu: float | None
    mu_star: float | None
    sigma: float | None
    mu_star_lo: float | None
    mu_star_hi: float | None


def screen(
    effects_by_factor: Mapping[str, Sequence[float]],
    boot: int = DEFAULT_BOOT,
    seed: int = 0,
) -> list[Screen]:
    """mu, mu* and sigma per factor, ranked by mu* (largest first, ties by name), with a
    seeded bootstrap of mu* over the effects."""
    rng = np.random.default_rng(seed)
    out: list[Screen] = []
    for name in sorted(effects_by_factor):
        e = np.asarray(effects_by_factor[name], dtype=float)
        if e.size == 0:
            out.append(Screen(name, 0, None, None, None, None, None))
            continue
        a = np.abs(e)
        lo = hi = float(a.mean())
        if boot > 0 and e.size > 1:
            idx = rng.integers(0, e.size, size=(boot, e.size))
            means = a[idx].mean(axis=1)
            lo, hi = (float(v) for v in np.percentile(means, [2.5, 97.5]))
        out.append(
            Screen(
                name,
                int(e.size),
                float(e.mean()),
                float(a.mean()),
                float(e.std(ddof=1)) if e.size > 1 else 0.0,
                lo,
                hi,
            )
        )
    out.sort(key=lambda s: (-(s.mu_star if s.mu_star is not None else -1.0), s.factor))
    return out


def runs_per_site(n_factors: int, r: int) -> int:
    """A Morris design's runs at one site: r (k + 1)."""
    return r * (n_factors + 1)
