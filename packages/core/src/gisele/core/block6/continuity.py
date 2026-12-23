"""Service continuity from the existing hourly dispatch, reports only."""

from __future__ import annotations

from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from gisele.core.types import Tag, Value

NOT_EVALUATED = "A full chronological hourly dispatch is not available."
METHOD = (
    "Modelled energy shortages, not customer interruptions or SAIFI/SAIDI. "
    "Any positive unserved load counts as a shortage hour, including partial shortages. "
    "Consecutive shortage hours form an outage; the period's ends are not joined. "
    "Hour of day is dispatch hour modulo 24, with no clock conversion. "
    "Customer-level continuity is not evaluated."
)


class ServiceContinuity(BaseModel):
    status: Literal["computed", "not_evaluated"] = "not_evaluated"
    period: str | None = None
    note: str = NOT_EVALUATED
    demand_kwh: Value = Field(default_factory=lambda: Value.unavailable(NOT_EVALUATED, "kWh"))
    unserved_kwh: Value = Field(default_factory=lambda: Value.unavailable(NOT_EVALUATED, "kWh"))
    unserved_percent: Value = Field(default_factory=lambda: Value.unavailable(NOT_EVALUATED, "%"))
    hours_with_unserved_load: Value = Field(
        default_factory=lambda: Value.unavailable(NOT_EVALUATED, "h")
    )
    longest_outage_hours: Value = Field(
        default_factory=lambda: Value.unavailable(NOT_EVALUATED, "h")
    )
    # Index 0 to 23, total kWh across the period, not an average daily profile.
    unserved_by_hour_kwh: list[Value] = Field(default_factory=list)


def service_continuity(
    load_kw: np.ndarray, unserved_kw: np.ndarray, *, period: str
) -> ServiceContinuity:
    """Summarize a chronological series of one-hour intervals starting at hour 0."""
    load = np.asarray(load_kw, dtype=np.float64)
    unserved = np.asarray(unserved_kw, dtype=np.float64)
    if load.ndim != 1 or unserved.shape != load.shape or load.size == 0:
        raise ValueError("Continuity needs nonempty, matching one-dimensional hourly series")
    if not np.isfinite(load).all() or not np.isfinite(unserved).all():
        raise ValueError("Continuity needs finite hourly load and unserved load")
    # Ignore negative solver residuals in this report only. Never alter the dispatch.
    unserved = np.maximum(unserved, 0.0)
    shortage = unserved > 0.0
    edges = np.diff(np.r_[False, shortage, False].astype(np.int8))
    lengths = np.flatnonzero(edges == -1) - np.flatnonzero(edges == 1)
    demand = float(load.sum())
    energy = float(unserved.sum())

    def v(value: float | int, unit: str) -> Value:
        return Value(
            value=value,
            unit=unit,
            tag=Tag.DEFAULT,
            note=f"{period}; derived from the hourly dispatch.",
        )

    return ServiceContinuity(
        status="computed",
        period=period,
        note=METHOD,
        demand_kwh=v(demand, "kWh"),
        unserved_kwh=v(energy, "kWh"),
        unserved_percent=v(100.0 * energy / demand, "%")
        if demand > 0
        else Value.unavailable("Demand is zero; the percentage is undefined.", "%"),
        hours_with_unserved_load=v(int(shortage.sum()), "h"),
        longest_outage_hours=v(int(lengths.max()) if lengths.size else 0, "h"),
        unserved_by_hour_kwh=[v(float(unserved[h::24].sum()), "kWh") for h in range(24)],
    )
