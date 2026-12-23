"""Productive seasonality: a business's hourly day scaled by month.

Block 4 repeats one productive day all year. With block 4's `productive_seasonality` switch on, each
business whose activity follows the harvest in productive use v2's catalogue keeps its year's energy
but takes v2's monthly factors for the site's calendar zone in the site's hourly year: a mill or a
rice huller at the off-season factor outside the main harvest, a sheller or a dryer only in it
(`v2.business.seasonality`, from FEWS NET's Mozambique seasonal calendar). Every other load keeps
its day.

v2's factors average 1 over the twelve months. The hourly year has 365 days (8,760 hours,
no leap day), whose months are not the same length, so the factors are scaled again to
average 1 over the days: the year's energy of a scaled day is then the day's times 365,
exactly as for the repeated day.

No I/O; the run's 8760 calls `year_8760` once per year.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import numpy as np

# the days of each month of the 8,760-hour year
MONTH_DAYS = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31], dtype=np.int64)
# the month (0 to 11) of each hour of the year
HOUR_MONTH = np.repeat(np.arange(12), MONTH_DAYS * 24)


def day_weighted(factors: Sequence[float] | np.ndarray) -> np.ndarray:
    """Twelve monthly factors scaled so their mean over the year's 365 days is 1."""
    f = np.asarray(factors, dtype=np.float64)
    if f.shape != (12,) or not np.all(np.isfinite(f)) or bool((f < 0).any()):
        raise ValueError(f"twelve non-negative monthly factors expected, got {list(factors)}")
    days = float(np.dot(MONTH_DAYS, f))
    if days <= 0:
        raise ValueError("monthly factors that are zero all year")
    out: np.ndarray = f * (365.0 / days)
    return out


def year_8760(
    day: Sequence[float] | np.ndarray,
    parts: Iterable[tuple[Sequence[float] | np.ndarray, Sequence[float] | np.ndarray]],
) -> np.ndarray:
    """One year's hourly load (8,760 values, kW): `day` repeated, with each seasonal part
    (its own 24-hour day, which `day` holds, and its twelve monthly factors) scaled by
    month. The year's energy is `day`'s times 365."""
    total = np.asarray(day, dtype=np.float64)
    flat = total.copy()
    out = np.zeros(8760, dtype=np.float64)
    for part_day, factors in parts:
        d = np.asarray(part_day, dtype=np.float64)
        flat = flat - d
        out += np.tile(d, 365) * day_weighted(factors)[HOUR_MONTH]
    # what is left of the day is the loads that keep it; a part never exceeds the day it is
    # in, so anything below zero is rounding
    if bool((flat < -1e-9 * max(1.0, float(np.abs(total).max(initial=0.0)))).any()):
        raise ValueError("a seasonal part exceeds the productive day it is part of")
    result: np.ndarray = out + np.tile(np.maximum(flat, 0.0), 365)
    return result
