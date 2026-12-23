"""The critical load exposed in the design year's shortage hours.

Assessment only: the dispatch has one unserved term per hour, so it does not allocate a shortage
between the critical and the rest. What it can say is how much critical load sat in hours with any
shortage, and the possible allocations: in each hour, max(0, U - N) <= Uc <= min(C, U), with C the
critical load at the busbar, N the rest and U the unserved. Those are bounds, not a solved
allocation; strict priority is what would serve the critical part first.

The critical subset reaches the busbar as the meters' load does: with block 3's safety
margin and block 7's losses in proportion to its share of the meters' load in that hour
(a D choice; counting every loss as noncritical is the alternative). With no critical
load, or no full-year dispatch, the record says not evaluated.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from gisele.core.types import Tag, Value

MODE = "assessment only: exposure and bounds, no priority dispatch"
LOSS_SPLIT = (
    "the critical subset's share of the meters' load in each hour carries the same share of "
    "the safety margin and the network's losses at the busbar (D)"
)
BOUNDS_NOTE = (
    "in each hour max(0, U - N) <= Uc <= min(C, U): possible allocations of the hour's "
    "shortage, not a solved allocation; the dispatch has one unserved term per hour"
)
NOT_EVALUATED_DISPATCH = "a full chronological 8,760-hour dispatch is not available"
# The connection cost cap reports the share of the load it keeps, not which facilities, so the
# subset follows that share (D)
MEMBERSHIP = "membership not resolved: pro rata of the cap's kept share"


def at_busbar(meters: np.ndarray, serve: np.ndarray, critical: np.ndarray) -> np.ndarray:
    """The critical subset at the busbar: its share of the meters' load each hour carries
    the same share of the safety margin and the network's losses (`LOSS_SPLIT`)."""
    out: np.ndarray = np.where(
        meters > 0, critical * serve / np.where(meters > 0, meters, 1.0), 0.0
    )
    return out


def exposure(
    meters_kw: np.ndarray,
    serve_kw: np.ndarray,
    critical_kw: np.ndarray | None,
    unserved_kw: np.ndarray,
    *,
    period: str,
    full_year: bool,
) -> dict[str, Any]:
    """Block 6's `critical` record for one year's dispatch."""
    base: dict[str, Any] = {
        "mode": MODE,
        "period": period,
        "loss_split": LOSS_SPLIT,
        "membership": MEMBERSHIP,
    }
    if not full_year:
        return {**base, "status": "not_evaluated", "note": NOT_EVALUATED_DISPATCH}
    if critical_kw is None:
        return {**base, "status": "not_evaluated", "note": "block 3 holds no critical series"}
    meters = np.asarray(meters_kw, dtype=np.float64)
    serve = np.asarray(serve_kw, dtype=np.float64)
    c_meter = np.asarray(critical_kw, dtype=np.float64)
    if not (meters.shape == serve.shape == c_meter.shape == np.shape(unserved_kw)):
        raise ValueError("the critical series, the load and the dispatch must share a clock")
    # float32 files: a relative and an absolute tolerance
    if bool((c_meter < -1e-9).any()) or bool((c_meter > meters * (1 + 1e-6) + 1e-6).any()):
        raise ValueError("the critical subset must lie within the meters' load in every hour")
    c_bus = at_busbar(meters, serve, c_meter)
    n_bus = np.maximum(serve - c_bus, 0.0)
    # negative solver residuals are not shortages (as service_continuity reads them)
    u = np.maximum(np.asarray(unserved_kw, dtype=np.float64), 0.0)
    lower = np.maximum(u - n_bus, 0.0)
    upper = np.minimum(c_bus, u)
    exposed = (u > 0) & (c_bus > 0)
    critical_kwh = float(c_bus.sum())

    def v(value: float | int, unit: str, note: str) -> Value:
        return Value(value=value, unit=unit, tag=Tag.DEFAULT, note=note)

    if critical_kwh <= 0:
        return {
            **base,
            "status": "no_critical_load",
            "note": "the run holds no critical load (no health facility, or every share 0)",
        }
    return {
        **base,
        "status": "computed",
        "critical_kwh": v(round(critical_kwh, 3), "kWh/year", "at the busbar"),
        "critical_peak_kw": v(round(float(c_bus.max()), 3), "kW", "at the busbar"),
        "exposed_hours": v(
            int(exposed.sum()), "h/year", "hours with any shortage and critical load"
        ),
        "exposed_critical_kwh": v(
            round(float(c_bus[exposed].sum()), 3),
            "kWh/year",
            "the critical load in those hours, served or not",
        ),
        "critical_unserved_kwh_low": v(round(float(lower.sum()), 3), "kWh/year", BOUNDS_NOTE),
        "critical_unserved_kwh_high": v(round(float(upper.sum()), 3), "kWh/year", BOUNDS_NOTE),
        "critical_unserved_share_high": v(
            round(float(upper.sum()) / critical_kwh, 6),
            "share",
            "the high bound over the critical energy",
        ),
    }
