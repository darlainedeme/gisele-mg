"""A fuel's stock as cohorts over the design year, shared by block 5's residue cohorts and block 6's
sizing: the days a cohort can be burnt on, one step of its stock, and the chronological replay of
the stock from its daily withdrawals.

The design year is 365 days.

The replay refuses what it cannot check: a withdrawal vector that is not 365 finite, nonnegative
values, a cohort whose kWh, release or life is out of range, a withdrawal on a day the cohort is not
usable beyond `REPLAY_TOLERANCE_KWH`, and a pool's generated kWh that does not match its cohorts'
withdrawals day by day. Each raises `ReplayError` with its reason, so a replay never reads as
computed while it records a forbidden draw.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

DAYS = 365
OPENINGS = ("steady", "zero")
# the solver's noise on a kWh stock, below which a stock or a step reads as zero
TOLERANCE_KWH = 1e-6
# the replay's tolerance: a cohort's draws on days it is not usable, over the year, and the gap
# between a pool's generated kWh and its cohorts' withdrawals on any one day, above which the replay
# fails. A placeholder (D): one watt-hour, far above the solver's feasibility noise on a day's kWh
# and far below any cohort's day
REPLAY_TOLERANCE_KWH = 1e-3
REPLAY_TOLERANCE_BASIS = (
    "a placeholder (D): one watt-hour, above the solver's feasibility noise on a day's kWh and "
    "far below any cohort's day of fuel"
)


class ReplayError(ValueError):
    """The chronological replay refused its inputs or failed its check: the message says why."""


def _vector(name: str, v: Sequence[float] | np.ndarray | Any, length: int) -> np.ndarray:
    """A day-by-day kWh vector the replay reads: `length` finite values, none negative."""
    a = np.asarray(v, dtype=float)
    if a.ndim != 1 or len(a) != length:
        raise ReplayError(f"{name} has {a.size} values, not one a day ({length})")
    if not np.isfinite(a).all():
        raise ReplayError(f"{name} has a value that is not finite")
    if (a < -TOLERANCE_KWH).any():
        raise ReplayError(f"{name} has a negative value ({float(a.min()):g} kWh)")
    out: np.ndarray = np.maximum(a, 0.0)
    return out


def cohort_days(release: int, usable: int, opening: str) -> list[int]:
    """The design year's days a cohort can be burnt on: from its release, for `usable` days,
    carried across 1 January in the steady year and cut there in the commissioning year."""
    if opening not in OPENINGS:
        raise ValueError(f"residue_opening must be one of {OPENINGS}, not {opening!r}")
    span = range(release, release + min(int(usable), DAYS))
    if opening == "zero":
        return [d for d in span if d < DAYS]
    return [d % DAYS for d in span]


def stock_step(
    opening: float, arrival: float, withdrawal: float, loss: float = 0.0, expiry: float = 0.0
) -> float:
    """One step of a cohort's stock: closing = opening + arrival - withdrawal - loss - expiry, every
    term at least zero. A withdrawal beyond the stock there is, before the arrival or after it ran
    out, fails; so do a loss and an expiry that would take the same kilogram twice."""
    terms = {"opening": opening, "arrival": arrival, "withdrawal": withdrawal}
    terms |= {"loss": loss, "expiry": expiry}
    for name, v in terms.items():
        if v < -TOLERANCE_KWH:
            raise ValueError(f"a cohort's {name} is never negative, not {v}")
    there = max(opening, 0.0) + max(arrival, 0.0)
    if withdrawal > there + TOLERANCE_KWH:
        raise ValueError(f"a withdrawal of {withdrawal:g} from a stock of {there:g}")
    left = there - max(withdrawal, 0.0)
    if max(loss, 0.0) + max(expiry, 0.0) > left + TOLERANCE_KWH:
        raise ValueError(
            f"a loss of {loss:g} and an expiry of {expiry:g} from {left:g}: one kilogram twice"
        )
    return max(left - max(loss, 0.0) - max(expiry, 0.0), 0.0)


def ledger(
    cohorts: Sequence[tuple[float, int, int]],
    use: Sequence[Sequence[float]] | Sequence[np.ndarray],
    opening: str,
    generated: Sequence[float] | np.ndarray | None = None,
) -> list[dict[str, float]]:
    """The chronological replay of each cohort's stock over the design year from its daily
    withdrawals, day by day through `stock_step` in the zero-loss scenario. `cohorts` gives
    each cohort's kWh, its release day and its usable days, `use` its withdrawal each day of
    the year (zero where it is not usable), and `generated`, when given, the pool's generated
    kWh each day, which must equal the day's withdrawals. In the steady year a cohort that
    crosses 1 January opens the year with the part of itself it carries, its mass less what it
    gave from its release to 31 December, and that carried part expires on its own date. Each
    row gives the opening stock, the arrival, what it gave, what expired, the closing stock and
    what was withdrawn on a day it was not usable, at full precision. A draw on days it was not
    usable above `REPLAY_TOLERANCE_KWH`, a withdrawal its stock cannot cover, a vector that is
    not 365 finite, nonnegative values, and generation that does not match the withdrawals
    each raise `ReplayError` with the reason."""
    if opening not in OPENINGS:
        raise ValueError(f"residue_opening must be one of {OPENINGS}, not {opening!r}")
    if len(cohorts) != len(use):
        raise ReplayError(f"{len(use)} withdrawal vectors for {len(cohorts)} cohorts")
    draws = [_vector(f"cohort {i}'s withdrawals", u, DAYS) for i, u in enumerate(use)]
    out = []
    for i, ((kwh, release, usable), w) in enumerate(zip(cohorts, draws, strict=True)):
        kwh = float(kwh)
        if not np.isfinite(kwh) or kwh < -TOLERANCE_KWH:
            raise ReplayError(f"cohort {i}'s kWh is {kwh:g}, not a finite amount at least zero")
        if int(release) != release or not 0 <= int(release) < DAYS:
            raise ReplayError(f"cohort {i}'s release day is {release}, not 0 to {DAYS - 1}")
        if int(usable) != usable or not 1 <= int(usable) <= DAYS:
            raise ReplayError(f"cohort {i}'s life is {usable} days, not 1 to {DAYS}")
        kwh = max(kwh, 0.0)
        end = int(release) + int(usable)
        wraps = opening == "steady" and end > DAYS
        carry_end = end - DAYS if wraps else 0  # the carried part is usable before this day
        mask = np.zeros(DAYS, dtype=bool)
        mask[int(release) : min(end, DAYS)] = True
        mask[:carry_end] = True
        outside = float(w[~mask].sum())
        if outside > REPLAY_TOLERANCE_KWH:
            first = int(np.flatnonzero((w > 0) & ~mask)[0])
            raise ReplayError(
                f"cohort {i} gave {outside:g} kWh on days it was not usable (first on day "
                f"{first}, before its release on day {int(release)} or after its expiry), above "
                f"the replay's tolerance of {REPLAY_TOLERANCE_KWH:g} kWh"
            )
        given_this_year = float(w[int(release) : min(end, DAYS)].sum())
        carried = kwh - given_this_year if wraps else 0.0
        old, new, expired = carried, 0.0, 0.0
        try:
            for d in range(DAYS):
                take = float(w[d]) if mask[d] else 0.0
                if wraps and d < carry_end:
                    old = stock_step(old, 0.0, take)
                else:
                    new = stock_step(new, kwh if d == release else 0.0, take)
                if wraps and d + 1 == carry_end:
                    expired += old
                    old = stock_step(old, 0.0, 0.0, expiry=old)
                if end <= DAYS and d + 1 == end:
                    expired += new
                    new = stock_step(new, 0.0, 0.0, expiry=new)
        except ValueError as e:
            raise ReplayError(f"cohort {i} on day {d}: {e}") from e
        out.append(
            {
                "kwh": kwh,
                "opening": carried,
                "given": float(w[mask].sum()),
                "expired": expired,
                "closing": new,
                "outside": outside,
            }
        )
    if generated is not None:
        made = _vector("the pool's generated kWh", generated, DAYS)
        drawn = np.sum(np.vstack(draws), axis=0) if draws else np.zeros(DAYS)
        gap = np.abs(made - drawn)
        if float(gap.max()) > REPLAY_TOLERANCE_KWH:
            d = int(np.argmax(gap))
            raise ReplayError(
                f"on day {d} the pool's generators made {float(made[d]):g} kWh and its cohorts "
                f"gave {float(drawn[d]):g} kWh: they differ by more than the replay's tolerance "
                f"of {REPLAY_TOLERANCE_KWH:g} kWh"
            )
    return out
