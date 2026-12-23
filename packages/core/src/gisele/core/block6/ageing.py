"""Cohort PV yield and battery health, used only with ageing enabled."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from gisele.core.params import param, resolve
from gisele.core.types import Value

SOURCE = "docs/methods/07-supply.md"
KEY = "ws05.asset_ageing_enabled"
PV_FADE = 0.006
REPLACE_SOH = 0.80
CALENDAR_YEARS = 10.0
CYCLE_LIFE = 4500.0
DESIGN_YEAR = 20
# The mid-life sizing's year and the battery's mean state of health over a replacement cycle (it
# falls on a line from 1 to the replacement's 0.80)
MID_LIFE_YEAR = 10
MID_LIFE_SOH = (1.0 + REPLACE_SOH) / 2.0
DESIGN_BASES = ("year_20", "mid_life")
PARAMS = {
    "asset_ageing_enabled": param(
        True,
        None,
        "on by default; on, PV cohorts fade, battery SOH triggers "
        "replacement at 0.80 and year 20 binds",
        sources=(SOURCE,),
    ),
    "asset_ageing_design": param(
        "year_20",
        None,
        "what an aged run is sized on. year_20, as coded: the load, the PV yield and the "
        "battery (state of health 0.80) of year 20. mid_life: the load of the run's own design "
        "year, the PV yield of year 10 and the battery at 0.90, its mean state of health over a "
        "replacement cycle; the yearly replay reports the worst year's unserved share against "
        "the cap. Read only with ageing on. Our choice",
        choices=(
            ("year_20", "the load, PV and battery of year 20"),
            ("mid_life", "PV at year 10, the battery at its mean state of health"),
        ),
        sources=(SOURCE,),
    ),
}
RULES = {
    "pv_ageing_rule": param(
        "(1 - 0.006)^age per PV cohort",
        "share of new output",
        "global median 0.006/year; commissioning year has age 0",
        sources=(SOURCE,),
    ),
    "battery_soh_rule": param(
        "1 - 0.20 * max(age/10, EFC/4500); replace at SOH 0.80",
        "share of new usable kWh",
        "EFC is weighted discharge / new usable kWh; replace at year end, reset age and EFC "
        "next year; catalogue calendar/cycle lives override 10/4500",
        sources=(SOURCE,),
    ),
    "design_year_rule": param(
        DESIGN_YEAR,
        "project year",
        "year 20 binds, final available year for a shorter project; overrides "
        "block6.design_year when on",
        sources=(SOURCE,),
    ),
}
MID_LIFE_RULE = param(
    MID_LIFE_YEAR,
    "project year",
    "mid-life sizing: the PV yield of year 10 and the battery at 0.90, its mean state of health "
    "over a replacement cycle; the load is the run's own design year's",
    sources=(SOURCE,),
)
MID_LIFE_LINE = (
    "Asset ageing: PV cohorts at (1 - 0.006)^age; battery SOH = "
    "1 - 0.20 * max(age/10, EFC/4500), replaced at 0.80; sized at mid-life, PV at year 10's yield "
    "and the battery at 0.90."
)
LINE = (
    "Asset ageing: PV cohorts at (1 - 0.006)^age; battery SOH = "
    "1 - 0.20 * max(age/10, EFC/4500), replaced at 0.80; binding design year 20."
)


def enabled(assumptions: Mapping[str, Any] | None) -> bool:
    return bool(resolve(PARAMS, assumptions, "ws05")["asset_ageing_enabled"].value)


def parameters(assumptions: Mapping[str, Any] | None) -> dict[str, Value]:
    # Off adds nothing to the stored output, its parameter list included.
    if not enabled(assumptions):
        return {}
    switch = resolve(PARAMS, assumptions, "ws05")
    rules = dict(RULES)
    if design_basis(assumptions) == "year_20":
        switch.pop("asset_ageing_design")
    else:
        rules["design_year_rule"] = MID_LIFE_RULE
    return {f"ws05.{k}": p.as_value() for k, p in {**switch, **rules}.items()}


def design_basis(assumptions: Mapping[str, Any] | None) -> str:
    """What an aged run is sized on: `year_20` or `mid_life`."""
    basis = str(resolve(PARAMS, assumptions, "ws05")["asset_ageing_design"].value)
    if basis not in DESIGN_BASES:
        raise ValueError(f"ws05.asset_ageing_design must be one of {DESIGN_BASES}, not {basis!r}")
    return basis


def plant_year(
    years: Sequence[int], asset_ageing: Mapping[str, Any] | None, design_year: Any = "auto"
) -> int | None:
    """The year block 6 sizes the plant on, where it is set before the load is read: with ageing on
    its year-20 basis, year 20 (the last year of a shorter project); else block 6's design year
    where it is named and in the run; None for "auto", the year of largest demand, which block 7's
    own design year already is. Blocks 6 and 7 report their network losses on it."""
    run = sorted(int(y) for y in years)
    if not run:
        return None
    if enabled(asset_ageing) and design_basis(asset_ageing) == "year_20":
        return max((y for y in run if y <= DESIGN_YEAR), default=run[0])
    if str(design_year) != "auto" and int(design_year) in run:
        return int(design_year)
    return None


def design_pv_factor(basis: str, design_year: int) -> float:
    """The PV yield the sizing takes, as a share of new output."""
    return pv_factor((MID_LIFE_YEAR if basis == "mid_life" else design_year) - 1)


def design_soh(basis: str) -> float:
    """The battery's state of health the sizing takes."""
    return MID_LIFE_SOH if basis == "mid_life" else REPLACE_SOH


def line(assumptions: Mapping[str, Any] | None) -> str:
    """The run's note on its ageing."""
    return MID_LIFE_LINE if design_basis(assumptions) == "mid_life" else LINE


def pv_factor(age: int) -> float:
    return (1.0 - PV_FADE) ** max(age, 0)


def soh(
    age: float, efc: float, calendar: float = CALENDAR_YEARS, cycles: float = CYCLE_LIFE
) -> float:
    return max(0.0, 1.0 - (1.0 - REPLACE_SOH) * max(age / calendar, efc / cycles))


def battery_cohorts(
    additions: Mapping[int, float],
    discharge: Sequence[float],
    *,
    calendar: float = CALENDAR_YEARS,
    cycles: float = CYCLE_LIFE,
    horizon: int | None = None,
) -> dict[str, Any]:
    """End-year SOH, then replacement. Discharge is shared by installed new usable kWh.

    A cohort is commissioned at the start of its year. Every year is dispatched at
    its end-year SOH, including the year that reaches 0.80, before replacement.

    With `horizon`, the project's last year: a cohort that reaches 0.80 at the end of year `horizon`
    or later is not replaced, as block 8 buys no battery then; its row keeps its health with
    `replace` false and the ledger lists no replacement.
    """
    states: list[dict[str, Any]] = []
    replacements: list[dict[str, Any]] = []
    annual: list[dict[str, Any]] = []
    for year, discharged in enumerate(discharge, 1):
        if additions.get(year, 0.0) > 1e-9:
            states.append({"from_year": year, "kwh": float(additions[year]), "age": 0, "efc": 0.0})
        installed = sum(c["kwh"] for c in states)
        efc_year = max(float(discharged), 0.0) / installed if installed > 1e-9 else 0.0
        rows = []
        for c in states:
            c["age"] += 1
            c["efc"] += efc_year
            health = soh(c["age"], c["efc"], calendar, cycles)
            bought = horizon is None or year < horizon
            replace = health <= REPLACE_SOH + 1e-12 and bought
            rows.append({**c, "soh": health, "replace": replace})
            if replace:
                replacements.append(
                    {"year": year, "from_year": c["from_year"], "kwh": c["kwh"], "soh": health}
                )
                c["age"], c["efc"] = 0, 0.0
        annual.append(
            {
                "year": year,
                "cohorts": rows,
                "usable_kwh": sum(c["kwh"] * c["soh"] for c in rows),
                "discharge_kwh": float(discharged),
            }
        )
    return {
        "annual": annual,
        "replacements": replacements,
        "calendar_years": calendar,
        "cycle_life": cycles,
        "replacement_soh": REPLACE_SOH,
    }
