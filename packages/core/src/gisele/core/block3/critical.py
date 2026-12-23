"""The critical subset of the public facilities' load.

For each facility d, C_d(t) = r_d P_d(t) on the same entity, clock and meter, so 0 <= C <= P and the
rest, N = P - C, is its noncritical part. r is IRENA and SELCO's critical over total for five
Mozambique centre classes, and 1 for the other nine health classes (a whole-total screen). Both are
default (D) timing on the selected total, not a device inventory: a screen adds no energy,
and its critical energy matches IRENA's only on IRENA's own total, so the record names the energy
basis. Schools, water, administration and worship carry no critical subset: each needs its own
designated service, inventory and windows. Off (`block3.critical_screen`,
the default), nothing here is computed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.block3 import profiles as prof
from gisele.core.types import Tag, Value

SCREEN = "D_SCREEN_D35_PROPORTIONAL_OR_WHOLE_V1"
# block 3's parameters that exist only while the screen is on: kept out of its stored
# output otherwise, so a run that leaves the switch is the default's bytes
PARAM_KEYS = ("critical_screen", "critical_unclassed_health_share")
SOURCE = (
    "IRENA and SELCO Foundation 2025, Electrification with renewables: enhancing healthcare "
    "delivery in Mozambique, critical over total by class "
    "critical_screening.json"
)
METHOD = "one total, a nested critical subset"
RULE = (
    "C(t) = r P(t) for each facility on its own hourly shape, N = P - C; r IRENA's critical "
    "over total for five centre classes and 1 (the whole total) for the other nine health "
    "classes; a screen adds no energy, and a critical series outside [0, P] is rejected, "
    "never clipped"
)
COVERAGE = (
    "00:00 to 24:00 is the screen's coverage, not clinical runtime: the share applies to "
    "the facility's whole hourly shape"
)
NOT_DESIGNATED = (
    "schools, water, administration and worship carry no critical subset: water, "
    "communications, safety lighting or an emergency school function each needs its own "
    "designated service, inventory and windows"
)
# IRENA and SELCO's critical over total (critical_screening.json); the other nine classes
# of `prof.HEALTH_CLASS_FACTOR` take the whole total
PROPORTIONAL: dict[str, float] = {
    "Centro de Saúde Rural II": 0.6028,
    "Centro de Saúde Rural I": 0.8058,
    "Centro de Saúde Urbano C": 0.6199,
    "Centro de Saúde Urbano B": 0.6336,
    "Centro de Saúde Urbano A": 0.7716,
}
TOLERANCE_KW = 1e-9


@dataclass(frozen=True)
class Screen:
    share: float
    basis: str


def screen(kind: str, facility_class: str | None, unclassed_health: float) -> Screen:
    """A facility's critical share r and its basis."""
    if kind != "health":
        return Screen(0.0, f"not designated: {NOT_DESIGNATED}")
    if facility_class in PROPORTIONAL:
        return Screen(
            PROPORTIONAL[facility_class],
            f"proportional screen, IRENA's critical over total for {facility_class} (D)",
        )
    if facility_class in prof.HEALTH_CLASS_FACTOR:
        return Screen(1.0, f"whole-total screen: IRENA does not split {facility_class} (D)")
    if not 0.0 <= unclassed_health <= 1.0:
        raise ValueError("critical_unclassed_health_share must be between 0 and 1")
    return Screen(
        unclassed_health,
        "placeholder (D): a health facility with no listed class, block3."
        "critical_unclassed_health_share of its total",
    )


def check(critical: np.ndarray, total: np.ndarray) -> None:
    """The nesting: 0 <= C <= P in every hour, or the screen is rejected (never clipped)."""
    if critical.shape != total.shape:
        raise ValueError("the critical series and its total must share a clock")
    if bool((critical < -TOLERANCE_KW).any()) or bool((critical > total + TOLERANCE_KW).any()):
        raise ValueError("the critical subset must lie within its total in every hour")


def record(
    rows: list[dict[str, Any]],
    critical: np.ndarray,
    public: np.ndarray,
    *,
    sourced_health: bool,
) -> dict[str, Any]:
    """Block 3's `critical` record: the screen, its rule and basis, each facility's share
    and the site's critical energy and peak, at the meters."""
    check(critical, public)
    day = float(critical.sum()) / 365.0
    public_day = float(public.sum()) / 365.0

    def v(value: float, unit: str, note: str) -> Value:
        return Value(value=round(value, 4), unit=unit, tag=Tag.DEFAULT, note=note)

    return {
        "status": "computed",
        "screen": SCREEN,
        "rule": RULE,
        "method": METHOD,
        "sources": [SOURCE],
        "energy_basis": (
            "IRENA's critical energy holds only where the total is IRENA's own"
            if sourced_health
            else "the legacy class factors (block3.health_energy_02 off): not IRENA's total, "
            "so the critical energy is the screen's timing on another total"
        ),
        "coverage": COVERAGE,
        "not_designated": NOT_DESIGNATED,
        "kwh_day": v(day, "kWh/day", "the public facilities' critical subset, at the meters"),
        "share_of_public": v(
            day / public_day if public_day > 0 else 0.0,
            "share",
            "the critical subset over the public facilities' load",
        ),
        "peak_kw": v(float(critical.max()) if critical.size else 0.0, "kW", "hourly"),
        "facilities": rows,
    }
