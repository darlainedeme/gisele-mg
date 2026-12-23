"""Hourly load shapes, scaled to a target energy, and coincidence.

Households and the health and school facilities take their hourly shapes from the RAMP archetype
library (Stevanato 2026, Zenodo doi 10.5281/zenodo.22832973, CC BY 4.0): 8760 hours of a synthetic
year in local solar time, one series per wealth tier, latitude zone and cooling regime (W per 100
households), and per facility tier (W per facility). Each service level takes the shape of the RAMP
tier whose appliance basket matches it, rescaled to the level's own energy, so the energy comes from
the decision and only the timing from RAMP. The library's weekday pattern and seasonal
lighting and cooling windows come with the shape.

Administrative and religious buildings have no RAMP archetype and keep the
placeholder daily shapes below, repeated over the year. So does everything when
the library is unavailable, and the result says so.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from gisele.core.params import Param, param

HOURS = 8760
SHAPE_BASIS = (
    "placeholder daily shape repeated over the year (RAMP archetypes unavailable for this run)"
)
RAMP_BASIS = (
    "RAMP archetypes (Stevanato 2026, doi 10.5281/zenodo.22832973, CC BY 4.0): the tier "
    "matching each service level (50 W tier 2, 100 W tier 3, 200 W tier 4, 500 W tier 5), "
    "the site's latitude zone and cooling regime, rescaled to the level's energy"
)


def _norm(values: Sequence[float]) -> np.ndarray:
    a = np.asarray(values, dtype=np.float64)
    out: np.ndarray = a / a.sum()
    return out


# hour 0 to 23, share of daily energy (placeholders)
RESIDENTIAL = _norm(
    [2, 2, 2, 2, 2, 3, 4, 4, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5, 3, 5, 10, 13, 13, 10, 6, 3]
)
SCHOOL = _norm([0.5] * 7 + [4, 8, 9, 9, 8, 6, 8, 8, 6, 3] + [0.5] * 7)
HEALTH = _norm([3] * 6 + [4, 5, 7, 8, 8, 8, 7, 7, 7, 7, 6, 6, 6, 5, 4, 4, 3, 3])
ADMIN = _norm([0.5] * 7 + [3, 8, 9, 9, 9, 6, 8, 8, 7, 3] + [0.5] * 7)
RELIGIOUS = _norm([0.5] * 5 + [3, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 6, 10, 10, 6, 2, 0.5, 0.5])

SHAPES = {
    "residential": RESIDENTIAL,
    "school": SCHOOL,
    "health": HEALTH,
    "admin": ADMIN,
    "religious": RELIGIOUS,
}

# Public facilities: daily kWh by subtype for a small footprint, scaled by size class. Placeholders,
# public source to find.
FACILITY_KWH_DAY: dict[str, Param] = {
    "school": param(4.0, "kWh/day", "placeholder, public source to find"),
    "health": param(6.0, "kWh/day", "placeholder, public source to find"),
    "admin": param(3.0, "kWh/day", "placeholder, public source to find"),
    "religious": param(1.0, "kWh/day", "placeholder, public source to find"),
}
SIZE_MULTIPLIER = {"tiny": 1.0, "small": 1.0, "medium": 1.5, "large": 2.0}

# A facility an official list places is scaled by what the list says of it, not by its footprint: a
# school by its classrooms against the school the placeholder stands for, a health unit by its class
# against a rural health centre. Both are placeholders on the placeholders.
SCHOOL_REFERENCE_CLASSROOMS = param(
    4.0,
    "classrooms",
    "the school the 4 kWh/day placeholder stands for: four classrooms, the median of "
    "INGD's national school network (2022); a listed school's energy scales with its "
    "classrooms against it",
)
_H = "x the 6 kWh/day placeholder, placeholder by class; the placeholder stands for a "
HEALTH_CLASS_FACTOR: dict[str, Param] = {
    "Posto de Saúde": param(0.5, "x", _H + "rural health centre, type II"),
    "Centro de Saúde Rural II": param(1.0, "x", _H + "rural health centre, type II"),
    "Centro de Saúde Rural I": param(2.0, "x", _H + "rural health centre, type II"),
    "Centro de Saúde Urbano C": param(1.5, "x", _H + "rural health centre, type II"),
    "Centro de Saúde Urbano B": param(2.5, "x", _H + "rural health centre, type II"),
    "Centro de Saúde Urbano A": param(4.0, "x", _H + "rural health centre, type II"),
    "Centro de Saúde Mental": param(1.5, "x", _H + "rural health centre, type II"),
    "Hospital Rural": param(8.0, "x", _H + "rural health centre, type II"),
    "Hospital Distrital": param(8.0, "x", _H + "rural health centre, type II"),
    "Hospital Geral": param(15.0, "x", _H + "rural health centre, type II"),
    "Hospital Militar": param(10.0, "x", _H + "rural health centre, type II"),
    "Hospital Psiquiátrico": param(10.0, "x", _H + "rural health centre, type II"),
    "Hospital Provincial": param(20.0, "x", _H + "rural health centre, type II"),
    "Hospital Central": param(40.0, "x", _H + "rural health centre, type II"),
}

# Not local audits.
HEALTH_WHO_02 = "WHO p.97, efficient equipment, 2026-10-18"
HEALTH_IRENA_02 = "IRENA Tables 4.9 and 4.10, 2026-10-18"
HEALTH_KWH_DAY_02: dict[str, tuple[float, str, str]] = {
    "Posto de Saúde": (1.9, "low", HEALTH_WHO_02),
    "Centro de Saúde Rural II": (8.334, "medium", HEALTH_IRENA_02),
    "Centro de Saúde Rural I": (27.6, "medium", HEALTH_IRENA_02),
    "Centro de Saúde Urbano C": (8.072, "low", HEALTH_IRENA_02),
    "Centro de Saúde Urbano B": (19.94, "low", HEALTH_IRENA_02),
    "Centro de Saúde Urbano A": (35.435, "low", HEALTH_IRENA_02),
}
POSTO_ALTERNATIVE_02 = param(
    4.5,
    "kWh/day",
    f"Posto de Saúde alternative to the efficient-equipment 1.9 kWh/day: {HEALTH_WHO_02}",
    sources=(HEALTH_WHO_02,),
)


def listed_kwh_day(
    kind: str,
    classrooms: float | None,
    facility_class: str | None,
    *,
    sourced_health: bool = False,
) -> tuple[float, str] | None:
    """A listed facility's daily energy and basis, or None for the footprint fallback."""
    if kind == "school" and classrooms is not None and np.isfinite(classrooms) and classrooms > 0:
        ref = float(SCHOOL_REFERENCE_CLASSROOMS.value)
        kwh = float(FACILITY_KWH_DAY["school"].value) * float(classrooms) / ref
        return kwh, f"{classrooms:g} classrooms against {ref:g}"
    if kind == "health" and sourced_health and facility_class in HEALTH_KWH_DAY_02:
        kwh, confidence, source = HEALTH_KWH_DAY_02[facility_class]
        return kwh, f"{facility_class}, {kwh:g} kWh/day, {confidence} confidence; {source}"
    if kind == "health" and facility_class in HEALTH_CLASS_FACTOR:
        f = float(HEALTH_CLASS_FACTOR[facility_class].value)
        return float(FACILITY_KWH_DAY["health"].value) * f, f"{facility_class}, x{f:g}"
    return None


# RAMP facility archetype whose shape a public building takes: a health post
# (outpatient, daytime) unless the footprint is large, then a health centre with
# maternity and extended hours; the rural primary school. Energies stay block 3's.
FACILITY_ARCHETYPE = {
    ("health", "tiny"): "HF_T1",
    ("health", "small"): "HF_T1",
    ("health", "medium"): "HF_T1",
    ("health", "large"): "HF_T2",
    ("school", "tiny"): "SCH_T1",
    ("school", "small"): "SCH_T1",
    ("school", "medium"): "SCH_T1",
    ("school", "large"): "SCH_T1",
}

COOLING = ("NC", "AY", "OM", "AS")


def tier_for_power(power_w: float) -> str:
    """The RAMP household tier whose appliance basket a service level can run."""
    if power_w < 50:
        return "T1"  # two lamps and phone charging
    if power_w < 100:
        return "T2"  # lamps, radio, phone
    if power_w < 200:
        return "T3"  # plus a TV (and a fan in cooling months)
    if power_w < 500:
        return "T4"  # plus a fridge
    return "T5"


def latitude_zone(lat: float) -> str:
    """RAMP latitude zone (F1 10 to 20N, F2 10N to 10S, F3 10 to 20S, F4 20 to 30S,
    F5 south of 30S). North of 20N is outside the library; F1 is the nearest."""
    if lat >= 10:
        return "F1"
    if lat >= -10:
        return "F2"
    if lat >= -20:
        return "F3"
    if lat >= -30:
        return "F4"
    return "F5"


def cooling_regime(lat: float, choice: str = "auto") -> str:
    """RAMP cooling regime: the user's choice, or by latitude (all year within 10
    degrees of the equator, the austral summer south of it, the boreal north)."""
    if choice in COOLING:
        return choice
    if abs(lat) < 10:
        return "AY"
    return "OM" if lat < 0 else "AS"


def solar_shift_hours(lon: float, utc_offset_h: float) -> int:
    """Whole hours to add to local solar time to get the country's standard time."""
    return round((15.0 * utc_offset_h - lon) / 15.0)


@dataclass(frozen=True)
class Archetypes:
    """The RAMP series one site uses, as read from the library by the data layer."""

    zone: str
    cooling: str
    households: Mapping[str, np.ndarray]  # "T1".."T5", W per 100 households, 8760 h
    facilities: Mapping[str, np.ndarray]  # "HF_T1".."HF_T5", "SCH_T1", W per facility
    version: str
    source: str  # dataset@version for provenance
    shift_hours: int = 0  # solar time to the country's standard time
    columns: tuple[str, ...] = field(default=())

    def _shape(self, series: np.ndarray) -> np.ndarray:
        a = np.asarray(series, dtype=np.float64)
        if a.shape != (HOURS,):
            raise ValueError(f"an archetype series has {a.shape} values, expected {HOURS}")
        total = a.sum()
        if total <= 0:
            raise ValueError("an archetype series has no energy")
        out: np.ndarray = np.roll(a / total, self.shift_hours)
        return out

    def household_shape(self, tier: str) -> np.ndarray:
        """Share of a household's annual energy in each hour (sums to 1)."""
        return self._shape(self.households[tier])

    def facility_shape(self, archetype: str) -> np.ndarray:
        return self._shape(self.facilities[archetype])


def _placeholder_year(day: np.ndarray) -> np.ndarray:
    out: np.ndarray = np.tile(day, 365) / 365.0
    return out


def household_year_shape(archetypes: Archetypes | None, power_w: float) -> np.ndarray:
    """8760 shares of a service level's annual energy: its RAMP tier, or the placeholder."""
    if archetypes is not None:
        return archetypes.household_shape(tier_for_power(power_w))
    return _placeholder_year(RESIDENTIAL)


# a listed hospital's shape: RAMP's crosswalk (facility_type_crosswalk.csv, rules 3 and 4) puts
# hospitals at HF_T3 to HF_T5, open 24/7 with inpatients, and HF_T4 and HF_T5 are HF_T3 scaled by
# 1.5 and 2 (health_facility_tiers.csv), so every hospital takes HF_T3's shape. Its energy stays
# block 3's (`listed_kwh_day`); a health centre or post keeps the footprint's rule.
HOSPITAL_ARCHETYPE = "HF_T3"

# Urbano services are unknown.
HEALTH_CLASS_ARCHETYPE = {
    "Centro de Saúde Rural I": "HF_T2",
    "Centro de Saúde Rural II": "HF_T2",
    "Centro de Saúde Urbano A": "HF_T2",
    "Centro de Saúde Urbano B": "HF_T2",
    "Centro de Saúde Urbano C": "HF_T2",
    "Posto de Saúde": "HF_T1",
    "Centro de Saúde Mental": "HF_T1",
}


def listed_archetype(
    subtype: str, facility_class: str | None, *, by_class: bool = False
) -> str | None:
    """The RAMP archetype a listed facility's class names, None when it names none."""
    if subtype == "health" and facility_class and facility_class.startswith("Hospital"):
        return HOSPITAL_ARCHETYPE
    if subtype == "health" and by_class:
        return HEALTH_CLASS_ARCHETYPE.get(facility_class or "")
    return None


def health_class_note(
    facility_class: str | None, *, sourced_health: bool = False, by_class: bool = False
) -> str | None:
    """Evidence limits of the selected health rules, absent under the legacy rules."""
    notes = []
    if sourced_health and facility_class == "Posto de Saúde":
        notes.append(f"{POSTO_ALTERNATIVE_02.value:g} kWh/day alternative; {HEALTH_WHO_02}")
    if (
        sourced_health
        and facility_class in HEALTH_CLASS_FACTOR
        and facility_class not in HEALTH_KWH_DAY_02
    ):
        notes.append("legacy placeholder class factor; inventory not established")
    if (
        by_class
        and facility_class
        and facility_class in HEALTH_CLASS_ARCHETYPE
        and facility_class.startswith("Centro de Saúde Urbano")
    ):
        notes.append("maternity or beds unknown; HF_T2 assumed")
    return "; ".join(notes) or None


def facility_year_shape(
    archetypes: Archetypes | None,
    subtype: str,
    size_class: str,
    facility_class: str | None = None,
    *,
    by_class: bool = False,
) -> tuple[np.ndarray, str]:
    """8760 shares of a public building's annual energy, and what the shape is: the
    archetype a listed facility's class names, else the footprint's."""
    arch = listed_archetype(subtype, facility_class, by_class=by_class) or FACILITY_ARCHETYPE.get(
        (subtype, size_class)
    )
    if archetypes is not None and arch is not None and arch in archetypes.facilities:
        return archetypes.facility_shape(arch), arch
    return _placeholder_year(SHAPES[subtype]), f"placeholder:{subtype}"


def scaled(shape: np.ndarray, kwh_day: np.ndarray | float) -> np.ndarray:
    """kWh in each hour (so kW on an hourly average) for a daily energy."""
    out: np.ndarray = np.multiply.outer(np.asarray(kwh_day, dtype=np.float64), shape)
    return out


def mean_day(series: np.ndarray) -> np.ndarray:
    """The average day of an hourly year (kW by hour of day)."""
    a = np.asarray(series, dtype=np.float64)
    out: np.ndarray = a.reshape(-1, 24).mean(axis=0)
    return out


def coincidence(n_households: int) -> float:
    """A placeholder: 1.6 at 20 households or fewer, 1.0 from 200, log-linear between."""
    if n_households <= 20:
        return 1.6
    if n_households >= 200:
        return 1.0
    t = (np.log(n_households) - np.log(20)) / (np.log(200) - np.log(20))
    return float(1.6 - 0.6 * t)


def year_8760(daily: np.ndarray, days: int = 365) -> np.ndarray:
    """An hourly year from a daily profile (the placeholder path, no seasonality)."""
    return np.tile(np.asarray(daily, dtype=np.float64), days)
