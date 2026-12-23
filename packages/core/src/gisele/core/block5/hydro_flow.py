"""Hydro's flow, the water left to abstract and the power it makes. The reaches reading
(`hydro_reaches`) and the sizing read it.

- **One flow function.** A reach's flow is a daily series with its source and its label, and
  everything after it (the residual, Q30 and Q95, power) reads that series, so a better
  source replaces the series and nothing else.
- **RiverATLAS is the interim source.** A constant series at the reach's lowest monthly mean
  (`dis_m3_pmn`). Q30, Q95 and the mean then collapse to that one number, and since a mean month can
  read above the true daily Q95, the label says so. Seasonality, empirical yield percentiles and
  firm credit are not available from it; firm credit is zero.
- **A zero lowest month reads "not evaluated"**, never a failed gate and never the mean,
  including a zero lowest month beside a positive highest month.
- **GEOGloWS is stopped**: its five-case check ended at 0 of 5 evaluable with no source judged, and
  gauge validation is the route to reopen it. The flow stays one pluggable function, and RiverATLAS
  is its only source.

The consistency rule: a RiverATLAS row whose annual mean is below its highest month times 28/365.25
also reads "not evaluated". No year of non-negative monthly flows has a mean below its highest
month's share of the shortest month, so the row's mean and months disagree, and 990 of Mozambique's
reaches would otherwise hand the gate a positive lowest month from such a row.

The abstraction rule: each day, the water that may be taken is the smaller of
the share of that day's natural flow and the natural flow less the environmental reserve, less any
committed use, never below zero. The share is 0.20 at the centre and 0.33 the looser case; the
reserve is 20% of the day's flow (D); committed use is 0 (D).

Every number here is provisional and labelled D until the validation.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Final, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict

from gisele.core.types import Tag

RHO_KG_M3: Final = 1000.0
G_M_S2: Final = 9.81
DAYS: Final = 365
# the shortest month's share of a year: no year of non-negative monthly means has a mean
# below its highest month times this
SHORTEST_MONTH_SHARE: Final = 28.0 / 365.25
# float32 rounding in RiverATLAS's columns, so an order check never fails on the last bit
TOLERANCE_M3S: Final = 1e-6

RIVERATLAS: Final = "riveratlas_lowest_month"
GEOGLOWS: Final = "geoglows_daily"
FlowSource = Literal["riveratlas_lowest_month", "geoglows_daily"]

# The wording, word for word
RIVERATLAS_LABEL: Final = (
    "Provisional hydro flow. RiverATLAS lowest monthly mean repeated daily. This monthly mean "
    "can exceed true daily Q95."
)

# the abstraction defaults, each a placeholder (D) until the validation
SHARE_CENTRE: Final = 0.20  # Richter et al. 2012
SHARE_LOOSER: Final = 0.33  # the looser case, Thima's design flow as its basis (D)
RESERVE_FRACTION: Final = 0.20
COMMITTED_M3S: Final = 0.0
RETAINED_HEAD: Final = 0.90  # The share of the gross fall kept as net head (D)
EFFICIENCY: Final = 0.60  # The water-to-wire centre on net head (D)
EFFICIENCY_LOW: Final = 0.44
EFFICIENCY_HIGH: Final = 0.67

Outcome = Literal["evaluated", "not_evaluated"]


class FlowSeries(BaseModel):
    """A reach's natural flow, one value a day on the run's calendar, or the reason it is
    not evaluated. `q_m3s` is None exactly when the outcome is not evaluated."""

    model_config = ConfigDict(frozen=True)

    source: FlowSource
    reach_id: int | None
    outcome: Outcome
    q_m3s: tuple[float, ...] | None
    label: str
    reason: str | None = None
    # the source's own figures the series was built from, kept as read
    inputs: dict[str, float | None]
    tag: Tag = Tag.PROXY
    firm_credit_kw: float = 0.0

    @property
    def evaluated(self) -> bool:
        return self.outcome == "evaluated"


def _finite(x: float | None) -> bool:
    return x is not None and math.isfinite(x)


def riveratlas_series(
    reach_id: int | None,
    mean_m3s: float | None,
    lowest_month_m3s: float | None,
    highest_month_m3s: float | None,
    *,
    days: int = DAYS,
    refuse_inconsistent: bool = True,
) -> FlowSeries:
    """The interim source: a constant daily series at the reach's lowest monthly mean, or "not
    evaluated" with the reason."""
    inputs = {
        "dis_m3_pyr": mean_m3s,
        "dis_m3_pmn": lowest_month_m3s,
        "dis_m3_pmx": highest_month_m3s,
    }

    def refused(reason: str) -> FlowSeries:
        return FlowSeries(
            source=RIVERATLAS,
            reach_id=reach_id,
            outcome="not_evaluated",
            q_m3s=None,
            label=RIVERATLAS_LABEL,
            reason=reason,
            inputs=inputs,
        )

    if not (_finite(mean_m3s) and _finite(lowest_month_m3s) and _finite(highest_month_m3s)):
        return refused("RiverATLAS has no discharge for this reach")
    pyr, pmn, pmx = float(mean_m3s), float(lowest_month_m3s), float(highest_month_m3s)  # type: ignore[arg-type]
    if min(pyr, pmn, pmx) < 0:
        return refused("RiverATLAS reads a negative discharge for this reach")
    if pmn > pyr + TOLERANCE_M3S or pyr > pmx + TOLERANCE_M3S:
        return refused("RiverATLAS's lowest month, mean and highest month are out of order")
    if pmn == 0.0:
        if pmx > 0.0:
            return refused(
                "RiverATLAS's lowest month is 0 m3/s beside a highest month of "
                f"{pmx:.3f} m3/s: a zero lowest month is not evaluated, never read as dry"
            )
        return refused("RiverATLAS reads 0 m3/s in every month: not evaluated")
    if refuse_inconsistent and pyr < pmx * SHORTEST_MONTH_SHARE - TOLERANCE_M3S:
        return refused(
            "RiverATLAS's mean is below the shortest month's share of its highest month "
            f"({pyr:.3f} against {pmx:.3f} × 28/365.25 = {pmx * SHORTEST_MONTH_SHARE:.3f} "
            "m3/s), so its mean and months disagree"
        )
    return FlowSeries(
        source=RIVERATLAS,
        reach_id=reach_id,
        outcome="evaluated",
        q_m3s=tuple([pmn] * days),
        label=RIVERATLAS_LABEL,
        inputs=inputs,
    )


def residual(
    q_m3s: Sequence[float] | np.ndarray,
    share: float = SHARE_CENTRE,
    reserve_fraction: float = RESERVE_FRACTION,
    committed_m3s: float = COMMITTED_M3S,
) -> np.ndarray:
    """The flow that may be taken each interval: the smaller of `share` of the natural flow and the
    natural flow less the environmental reserve, less committed use once, never below zero."""
    if not 0.0 <= share <= 1.0:
        raise ValueError(f"the abstraction share {share} is outside 0 to 1")
    if not 0.0 <= reserve_fraction <= 1.0:
        raise ValueError(f"the reserve fraction {reserve_fraction} is outside 0 to 1")
    if committed_m3s < 0:
        raise ValueError(f"committed use {committed_m3s} m3/s is negative")
    q = np.asarray(q_m3s, dtype=float)
    if q.size == 0 or not np.all(np.isfinite(q)) or np.any(q < 0):
        raise ValueError("the flow series must be non-empty, finite and non-negative")
    take = np.minimum(share * q, q * (1.0 - reserve_fraction)) - committed_m3s
    return np.maximum(take, 0.0)


def exceeded(
    q_m3s: Sequence[float] | np.ndarray,
    percent: float,
    durations: Sequence[float] | np.ndarray | None = None,
) -> float:
    """The flow equalled or exceeded `percent` of the time (Q95 at 95, Q30 at 30): the
    duration-weighted inverse empirical cumulative distribution at 1 - percent/100, the
    smallest flow whose share of the duration at or below it reaches that level."""
    if not 0.0 < percent < 100.0:
        raise ValueError(f"the exceedance {percent}% must lie strictly between 0 and 100")
    q = np.asarray(q_m3s, dtype=float)
    w = np.ones_like(q) if durations is None else np.asarray(durations, dtype=float)
    if q.size == 0 or q.shape != w.shape:
        raise ValueError("the flow and its durations must be non-empty and of one length")
    if not (np.all(np.isfinite(q)) and np.all(np.isfinite(w)) and np.all(w >= 0)) or w.sum() <= 0:
        raise ValueError("the flow and its durations must be finite, durations non-negative")
    order = np.argsort(q, kind="stable")
    qs, cum = q[order], np.cumsum(w[order]) / w.sum()
    level = 1.0 - percent / 100.0
    i = int(np.searchsorted(cum, level - 1e-12, side="left"))
    return float(qs[min(i, qs.size - 1)])


def power_kw(
    q_m3s: float | np.ndarray,
    gross_head_m: float,
    efficiency: float = EFFICIENCY,
    retained_head: float = RETAINED_HEAD,
) -> float | np.ndarray:
    """Electrical power from a flow over a gross fall: rho g Q (H x retained) x efficiency, in kW.
    With the centres the overall factor on gross head is 0.90 x 0.60 = 0.54."""
    if gross_head_m < 0:
        raise ValueError(f"the head {gross_head_m} m is negative")
    if not (0.0 < efficiency <= 1.0 and 0.0 < retained_head <= 1.0):
        raise ValueError("efficiency and retained head must lie in (0, 1]")
    return (
        RHO_KG_M3 * G_M_S2 * np.asarray(q_m3s) * gross_head_m * retained_head * efficiency / 1000.0
    )


def guarded_head_m(
    fall_m: float, guard_m: float = 8.0, retained_head: float = RETAINED_HEAD
) -> float:
    """The head a batch admits a reach on: the fall less the guard, never below zero, times the
    retained share. Admission only: sizing reads the gross fall."""
    return max(0.0, fall_m - guard_m) * retained_head


class FlowCase(BaseModel):
    """One abstraction case on one series: the residual's Q30 (design flow), Q95 (the dry
    season) and mean, in m3/s."""

    model_config = ConfigDict(frozen=True)

    share: float
    reserve_fraction: float
    committed_m3s: float
    residual_q30_m3s: float
    residual_q95_m3s: float
    residual_mean_m3s: float
    natural_q30_m3s: float
    natural_q95_m3s: float
    natural_mean_m3s: float


def flow_case(
    series: FlowSeries,
    share: float = SHARE_CENTRE,
    reserve_fraction: float = RESERVE_FRACTION,
    committed_m3s: float = COMMITTED_M3S,
) -> FlowCase | None:
    """The case's statistics, or None when the series is not evaluated."""
    if not series.evaluated or series.q_m3s is None:
        return None
    q = np.asarray(series.q_m3s, dtype=float)
    r = residual(q, share, reserve_fraction, committed_m3s)
    return FlowCase(
        share=share,
        reserve_fraction=reserve_fraction,
        committed_m3s=committed_m3s,
        residual_q30_m3s=exceeded(r, 30.0),
        residual_q95_m3s=exceeded(r, 95.0),
        residual_mean_m3s=float(r.mean()),
        natural_q30_m3s=exceeded(q, 30.0),
        natural_q95_m3s=exceeded(q, 95.0),
        natural_mean_m3s=float(q.mean()),
    )
