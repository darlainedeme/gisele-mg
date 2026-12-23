"""The DRE Atlas as a way in: its attributes, the comparison with the run's own figures, and its
demand rule applied to the run's buildings.

The Atlas (VIDA for ESMAP, the World Bank and IFC, CC BY 4.0) is one way in, never the
only one (principle 1). Its attributes are read and shown tagged proxy with the release.
They fill a gap where the tool has no layer of its own, sit beside ours where both
compute the same thing, and never start the run: block 3 never reads the Atlas demand.

The Atlas demand rule is a fixed kWh a day per building by footprint size class. The
release does not state it; it was recovered from Mozambique's release (56,510
settlements): demand = 0.335 x small + 0.65 x medium + 1.1 x large buildings reproduces
the published demand with a median error of 0.16% (the rest is the release's own
rounding). The size-class cut-offs are not in the release either: 15, 120 and 200 m2
match the Atlas counts best on 60 settlements sampled across the country (Overture
footprints, 7,384 small, 34 medium and 21 large against the Atlas's 7,083, 36 and 20).
Both are tagged proxy with that basis.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

# kWh a day per building, by the Atlas's size class (recovered from the release)
ATLAS_KWH_DAY = {"small": 0.335, "medium": 0.65, "large": 1.1}
# footprint cut-offs in m2: under 15 is a "very small structure", not counted
CUTS_M2 = (15.0, 120.0, 200.0)
RULE_BASIS = (
    "the DRE Atlas rule, 0.335, 0.65 and 1.1 kWh a day per small, medium and large "
    "building, recovered from the release (median error 0.16% over 56,510 settlements); "
    "size cut-offs 15, 120 and 200 m2 fitted on 60 settlements (not published)"
)

# the tool's thresholds for a disagreement worth a callout
DIFF_SHARE = 0.25
DIFF_GRID_KM = 1.0

# A release's fill where it holds no figure, read as no value, never as a figure. Rwanda's release
# (2025-06-10) gives all 9,003 of its settlements a PV yield of 255, the largest 8-bit value, where
# the other four countries' yields run from 954 to 1,932 kWh/kWp/year and none is 255.
NODATA: dict[str, float] = {"pv_value": 255.0}

# fields a release may carry; a field another country's release has and this one lacks
# says "not in this country's release"
KNOWN_FIELDS = ("distance_to_minigrid",)

# Every attribute: label, unit, where it goes (gap: fills a gap, beside: beside ours,
# info: shown for the record)
FIELDS: dict[str, tuple[str, str | None, str]] = {
    "village_name": ("Name", None, "info"),
    "geohash": ("Atlas id (geohash)", None, "info"),
    "admin_cgaz_1": ("Province", None, "info"),
    "admin_cgaz_2": ("District", None, "info"),
    "hull_area": ("Outline area", "km2", "info"),
    "building_density_percent": ("Building density", "%", "info"),
    "num_buildings": ("Buildings", "buildings", "beside"),
    "large_buildings": ("Large buildings", "buildings", "info"),
    "medium_buildings": ("Medium buildings", "buildings", "info"),
    "small_buildings": ("Small buildings", "buildings", "info"),
    "very_small_structures": ("Very small structures", "structures", "info"),
    "population": ("Population", "people", "beside"),
    "closest_distance_water": ("Distance to water", "km", "gap"),
    "main_road_access": ("Main road access", None, "gap"),
    "dist_main_road_km": ("Distance to a main road", "km", "gap"),
    "nearest_hub_name": ("Nearest hub", None, "gap"),
    "dist_nearest_hub_km": ("Distance to the nearest hub", "km", "gap"),
    "num_education_facilities": ("Education facilities", "facilities", "beside"),
    "has_education_facility": ("Has an education facility", None, "info"),
    "num_health_facilities": ("Health facilities", "facilities", "beside"),
    "has_health_facility": ("Has a health facility", None, "info"),
    "mean_rwi": ("Relative wealth index", None, "gap"),
    "distance_to_existing_transmission_lines": (
        "Distance to the grid (existing lines)",
        "km",
        "beside",
    ),
    "distance_to_planned_transmission_lines": ("Distance to planned lines", "km", "gap"),
    "distance_to_minigrid": ("Distance to a mini-grid", "km", "gap"),
    "has_nightlight": ("Night light", None, "beside"),
    "overlap_percentage": ("Overlap with lit area", "%", "info"),
    "distance_to_gridlight_targets": ("Distance to Gridlight targets", "km", "gap"),
    "pv_value": ("PV yield", "kWh/kWp/year", "beside"),
    "crop_types": ("Crops", None, "gap"),
    "ag_area": ("Agricultural area", "ha", "gap"),
    "ag_value": ("Agricultural value", "USD", "gap"),
    "ag_yield": ("Agricultural yield", "t", "gap"),
    "ag_value_area": ("Agricultural value per area", "USD/ha", "gap"),
    "fatalities_within_25km": ("Conflict fatalities within 25 km", None, "gap"),
    "fatalities_within_50km": ("Conflict fatalities within 50 km", None, "gap"),
    "total_incidents_50km": ("Conflict incidents within 50 km", "incidents", "gap"),
    "security_risk": ("Security risk", None, "gap"),
    "num_connections": ("Connections", "connections", "beside"),
    "demand": ("Demand", "kWh/day", "beside"),
    "demand_connection": ("Demand per connection", "kWh/day", "info"),
    "country_iso": ("Country", None, "info"),
}


def size_class(area_m2: np.ndarray) -> np.ndarray:
    """The Atlas's class of each footprint: very_small, small, medium or large."""
    a = np.asarray(area_m2, dtype=float)
    vs, sm, ml = CUTS_M2
    return np.where(
        a < vs, "very_small", np.where(a < sm, "small", np.where(a < ml, "medium", "large"))
    )


def atlas_demand(area_m2: Sequence[float] | np.ndarray) -> dict[str, Any]:
    """The Atlas rule applied to a set of footprints: kWh a day and the counts."""
    cls = size_class(np.asarray(area_m2, dtype=float))
    counts = {k: int((cls == k).sum()) for k in ("very_small", "small", "medium", "large")}
    kwh = sum(ATLAS_KWH_DAY[k] * counts[k] for k in ATLAS_KWH_DAY)
    return {
        "kwh_day": round(float(kwh), 2),
        "buildings": counts["small"] + counts["medium"] + counts["large"],
        "counts": counts,
        "basis": RULE_BASIS,
    }


def _plain(v: Any) -> Any:
    if isinstance(v, np.generic):
        return v.item()
    return v


def is_fill(field: str, v: Any) -> bool:
    """Whether a release's value is the field's no-data fill (`NODATA`)."""
    fill = NODATA.get(field)
    v = _plain(v)
    return (
        fill is not None
        and isinstance(v, int | float)
        and not isinstance(v, bool)
        and float(v) == fill
    )


def atlas_value(field: str, v: Any) -> Any:
    """A release's value as the tool reads it: None where it is the field's no-data fill."""
    return None if is_fill(field, v) else _plain(v)


def attributes(row: Mapping[str, Any], release: str) -> list[dict[str, Any]]:
    """Every Atlas attribute for a settlement, tagged proxy with the release. A field the
    release lacks says so."""
    src = f"DRE Atlas {release}"
    out = []
    for key, (label, unit, place) in FIELDS.items():
        if key in row and is_fill(key, row[key]):
            out.append(
                {
                    "field": key,
                    "label": label,
                    "value": None,
                    "unit": unit,
                    "tag": None,
                    "sources": [src],
                    "place": place,
                    "status": "unavailable",
                    "note": f"the release holds its no-data fill ({_plain(row[key]):g}) here",
                }
            )
        elif key in row:
            out.append(
                {
                    "field": key,
                    "label": label,
                    "value": _plain(row[key]),
                    "unit": unit,
                    "tag": "proxy",
                    "sources": [src],
                    "place": place,
                    "status": "computed",
                }
            )
        elif key in KNOWN_FIELDS:
            out.append(
                {
                    "field": key,
                    "label": label,
                    "value": None,
                    "unit": unit,
                    "tag": None,
                    "sources": [src],
                    "place": place,
                    "status": "unavailable",
                    "note": "not in this country's release",
                }
            )
    for key in sorted(set(row) - set(FIELDS) - {"geometry", "lat", "lon"}):
        out.append(
            {
                "field": key,
                "label": key.replace("_", " "),
                "value": _plain(row[key]),
                "unit": None,
                "tag": "proxy",
                "sources": [src],
                "place": "info",
                "status": "computed",
            }
        )
    return out


def compare(atlas: Mapping[str, Any], ours: Mapping[str, float | None]) -> list[dict[str, Any]]:
    """The figures both compute, side by side, with a flag where they disagree beyond the
    thresholds (buildings or population by more than 25%, grid distance by
    more than 1 km). `ours` holds buildings, population, grid_km, pv, lit, demand_kwh_day,
    connections, education, health; a missing figure is left blank."""
    rows = []
    pairs = (
        ("buildings", "num_buildings", "buildings", "share"),
        ("population", "population", "people", "share"),
        ("grid_km", "distance_to_existing_transmission_lines", "km", "km"),
        ("pv", "pv_value", "kWh/kWp/year", None),
        ("lit", "has_nightlight", None, None),
        ("connections", "num_connections", "connections", None),
        ("demand_kwh_day", "demand", "kWh/day", None),
        ("education", "num_education_facilities", "facilities", None),
        ("health", "num_health_facilities", "facilities", None),
    )
    for key, field, unit, rule in pairs:
        a = atlas_value(field, atlas.get(field))
        o = ours.get(key)
        flag = None
        diff = None
        if isinstance(a, int | float) and not isinstance(a, bool) and isinstance(o, int | float):
            diff = float(o) - float(a)
            if rule == "share" and a and abs(diff) / abs(float(a)) > DIFF_SHARE:
                flag = f"off by {abs(diff) / abs(float(a)):.0%}, more than {DIFF_SHARE:.0%}"
            if rule == "km" and abs(diff) > DIFF_GRID_KM:
                flag = f"off by {abs(diff):.1f} km, more than {DIFF_GRID_KM:g} km"
        rows.append(
            {
                "figure": key,
                "label": FIELDS[field][0],
                "unit": unit,
                "atlas": a,
                "ours": o,
                "difference": None if diff is None else round(diff, 3),
                "flag": flag,
            }
        )
    return rows


def adds(ours: Mapping[str, Any]) -> list[str]:
    """What this run adds to the Atlas record, in plain lines."""
    lines = []
    b = ours.get("buildings")
    if b:
        lines.append(
            f"{int(b):,} buildings, now each classified (house, shop, school and so on) with "
            "households per building"
        )
    lines.append(
        "demand from a willingness-to-pay decision per household and an hourly profile, "
        "against the Atlas's fixed kWh per building"
    )
    lines.append(
        "the network, the supply, the costs, the tariff and the subsidy, none of which the "
        "Atlas designs"
    )
    return lines
