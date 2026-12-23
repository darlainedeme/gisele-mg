"""Public-facility inventory and independently sourced timing/energy.

The selected energy remains separate from the timing source. REopt schedules are
screening proxies, never observations of these facilities. No network reads here.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import shapely
from pydantic import BaseModel, Field
from shapely.ops import nearest_points

from gisele.core.block3 import profiles as prof
from gisele.core.pins import Pin
from gisele.core.types import FeatureSet, Tag

KEY = "all_public_facilities"
SWITCH = f"block3.{KEY}"
# The inventory changes which point customers the routing step sees. 4: more facility
# categories, an unnamed point joins a named footprint, and a pin without its own energy tags that
# energy as its estimate, not user.
CODE_VERSION = "public_facilities/4"
REOPT_URL = (
    "https://github.com/NatLabRockies/REopt.jl/blob/v0.19.0/"
    "src/core/doe_commercial_reference_building_loads.jl"
)
RAMP_URL = "https://doi.org/10.5281/zenodo.22832973"
AMDA_URL = "https://africamda.org/benchmarking-africas-minigrids/"
SPHERE_URL = "https://spherestandards.org/handbook-2018/"
LABELS = {
    "school": "School",
    "health": "Health facility",
    "admin": "Administration",
    "religious": "Place of worship",
    "market": "Market",
    "water": "Water point",
}
# Explicit canonical/building categories, Overture v1.18 place values, the basic-level
# values block 2's facility layer stores (`basic_category`, twin.py) and the water
# classes of Overture's infrastructure that it stores. Never match tokens:
# animal_hospital and food_court are not public services.
ALIASES = {
    "school": (
        "school",
        "education",
        "college",
        "university",
        "kindergarten",
        "academy",
        "college_university",
        "elementary_school",
        "high_school",
        "middle_school",
        "preschool",
        "public_school",
        "private_school",
        "religious_school",
        "charter_school",
        "montessori_school",
        "waldorf_school",
    ),
    "health": (
        "health",
        "hospital",
        "clinic",
        "medical",
        "doctor",
        "maternity",
        "health_and_medical",
        "health_post",
        "medical_center",
        "childrens_hospital",
        "community_health_center",
        "public_health_clinic",
        "urgent_care_clinic",
        "womens_health_clinic",
        "walk_in_clinic",
        "mobile_clinic",
        "storefront_clinic",
    ),
    "religious": (
        "religious",
        "church",
        "mosque",
        "chapel",
        "cathedral",
        "shrine",
        "temple",
        "worship",
        "synagogue",
        "place_of_worship",
        "religious_organization",
        "church_cathedral",
        "anglican_church",
        "baptist_church",
        "catholic_church",
        "episcopal_church",
        "evangelical_church",
        "pentecostal_church",
        "buddhist_temple",
        "hindu_temple",
        "sikh_temple",
    ),
    "admin": (
        "admin",
        "government",
        "civic",
        "townhall",
        "town_hall",
        "police",
        "fire_station",
        "court",
        "post_office",
        "community",
        "municipal",
        "library",
        "public_service_and_government",
        "government_services",
        "central_government_office",
        "federal_government_offices",
        "local_and_state_government_offices",
        "courthouse",
        "police_department",
        "police_station",
        "fire_department",
        "government_office",
        "community_center",
        "community_centre",
    ),
    "market": (
        "market",
        "marketplace",
        "public_market",
        "farmers_market",
        "flea_market",
        "night_market",
    ),
    "water": (
        "water",
        "water_point",
        "water_tap",
        "well",
        "borehole",
        "tap",
        "fountain",
        "pump",
        "drinking_water",
        "water_well",
    ),
}


def kind_of(category: str) -> str | None:
    text = re.sub(r"[^a-z]+", "_", category.lower()).strip("_")
    if text == "public":
        return "admin"
    for kind, aliases in ALIASES.items():
        if text in aliases:
            return kind
    return None


def switch_value(raw: Any) -> bool:
    value = raw.get("value") if isinstance(raw, dict) else raw
    if not isinstance(value, bool):
        raise ValueError(f"{SWITCH} must be a boolean")
    return value


def public_pin(pin: Pin) -> bool:
    if pin.kind in ("water_pumping", "water_kiosk"):
        return False  # explicitly productive pumps retain their rated equipment and ownership
    return pin.public or kind_of(pin.kind) is not None


class FacilityLoad(BaseModel):
    id: str
    kind: str
    label: str
    facility_class: str | None = None
    building_id: str | None = None
    lon: float | None = None
    lat: float | None = None
    source: str
    kwh_day: float
    daily_kw: list[float]
    peak_kw: float
    profile: str
    profile_source: str
    profile_url: str
    energy_basis: str
    energy_source: str | None = None
    # the daily energy's tag; a user's pin also tags its place, kept only where set
    tag: Tag = Tag.DEFAULT
    place_tag: Tag | None = Field(default=None, exclude_if=lambda v: v is None)
    note: str


@dataclass(frozen=True)
class FacilityPoint:
    id: str
    kind: str
    label: str
    lon: float
    lat: float
    source: str
    facility_class: str | None = None


def unplaced(
    buildings: FeatureSet,
    features: Sequence[Mapping[str, Any]],
    pins: Sequence[Pin] = (),
) -> tuple[FacilityPoint, ...]:
    """Exclude existing customers and duplicate public places using spatial indexes.

    Containment is enough for a building already carrying a load. Near a public
    footprint of the same kind, a point joins it when their names match (100 m), or
    when either has no name (25 m). Differently named neighbouring facilities remain
    separate.
    """
    ids = set(map(str, buildings.columns.get("id", [])))
    official_ids = set(map(str, buildings.columns.get("facility_id", [])))
    klass = buildings.column("class", "")
    roles = buildings.column("institution_role", "")
    inst_kind = buildings.column("institution_kind", "")
    subtypes = buildings.column("subtype", "")
    kinds = [kind_of(str(inst_kind[i] or subtypes[i])) for i in range(len(buildings))]
    names = [str(x or "").strip().casefold() for x in buildings.column("facility_name", "")]
    customers = np.isin(klass, ("residential", "public", "commercial", "industrial"))
    customers |= np.isin(roles, ("seed", "member"))
    customers |= buildings.column("facility_part", False).astype(bool)
    tree = shapely.STRtree(buildings.geometry)
    centroids = shapely.centroid(buildings.geometry)
    candidates: list[tuple[Mapping[str, Any], str, str, Any]] = []
    # Official records take precedence over place records describing the same facility.
    ordered = sorted(
        features, key=lambda f: "official" not in str(f.get("properties", {}).get("from", ""))
    )
    for feature in ordered:
        props = feature.get("properties") or {}
        if not props.get("within_site") or not feature.get("geometry"):
            continue
        kind = kind_of(str(props.get("category") or ""))
        fid = str(props.get("id") or "")
        if kind is None or not fid or fid in ids or fid in official_ids:
            continue
        point = shapely.geometry.shape(feature["geometry"]).centroid
        if point.is_empty or not np.isfinite([point.x, point.y]).all():
            continue
        candidates.append((props, kind, fid, point))
    point_tree = shapely.STRtree([c[3] for c in candidates])
    retained: set[int] = set()
    seen: set[str] = set()
    points: list[FacilityPoint] = []
    for index, (props, kind, fid, point) in enumerate(candidates):
        if fid in seen:
            continue
        name = str(props.get("name") or "").strip().casefold()
        near = _search_box(point, 100)
        duplicate = False
        for i in tree.query(near):
            geom = buildings.geometry[i]
            if customers[i] and geom.covers(point):
                duplicate = True
                break
            if kinds[i] != kind or (klass[i] != "public" and roles[i] not in ("seed", "member")):
                continue
            if name and names[i] == name:
                other = centroids[i]
                duplicate = _distance(point.x, point.y, other.x, other.y) <= 100
            elif not name or not names[i]:
                # an unnamed point beside a named footprint is that facility, not a second
                other = nearest_points(point, geom)[1]
                duplicate = _distance(point.x, point.y, other.x, other.y) <= 25
            if duplicate:
                break
        if duplicate:
            continue
        if name and any(
            j in retained
            and candidates[j][1] == kind
            and str(candidates[j][0].get("name") or "").strip().casefold() == name
            and _distance(point.x, point.y, candidates[j][3].x, candidates[j][3].y) <= 100
            for j in point_tree.query(near)
        ):
            continue
        if any(
            pin.lon is not None
            and pin.lat is not None
            and (
                kind_of(pin.kind) == kind
                or (kind == "water" and pin.kind in ("water_pumping", "water_kiosk"))
            )
            and _distance(point.x, point.y, float(pin.lon), float(pin.lat))
            <= float(pin.precision_m or 25)
            for pin in pins
        ):
            continue
        points.append(
            FacilityPoint(
                id=f"facility:{fid}",
                kind=kind,
                label=str(props.get("name") or LABELS[kind]),
                lon=point.x,
                lat=point.y,
                source=str(props.get("source") or "Overture Maps, run's facility layer"),
                facility_class=props.get("class"),
            )
        )
        seen.add(fid)
        retained.add(index)
    return tuple(points)


def _search_box(point: Any, metres: float) -> Any:
    dx = metres / (111320 * max(0.001, abs(float(np.cos(np.radians(point.y))))))
    dy = metres / 110574
    return shapely.box(point.x - dx, point.y - dy, point.x + dx, point.y + dy)


def _distance(lon: float, lat: float, x: float, y: float) -> float:
    return float(np.hypot((lon - x) * 111320 * np.cos(np.radians(lat)), (lat - y) * 110574))


def timing(
    archetypes: prof.Archetypes | None,
    kind: str,
    size: str,
    facility_class: str | None,
    *,
    by_class: bool,
) -> tuple[np.ndarray, str, str, str, str]:
    """Annual energy shares and provenance; the daily record is their mean day."""
    if kind in ("school", "health"):
        shape, key = prof.facility_year_shape(
            archetypes, kind, size, facility_class, by_class=by_class
        )
        if archetypes is not None and not key.startswith("placeholder:"):
            return (
                shape,
                key,
                f"RAMP archetypes, Stevanato 2026 ({archetypes.source})",
                RAMP_URL,
                "Synthetic archetype timing, scaled to the separately stated daily energy.",
            )
    # REopt's schedule definitions: 09:00-17:00, 06:00-22:00, or all hours.
    # The assignment to each local kind is a disclosed screening assumption.
    start, stop = (
        (0, 24) if kind == "health" else (6, 22) if kind in ("religious", "market") else (9, 17)
    )
    day = np.zeros(24)
    day[start:stop] = 1 / (stop - start)
    key = "FlatLoad" if stop - start == 24 else f"FlatLoad_{stop - start}_7"
    return (
        np.tile(day / 365, 365),
        f"REopt:{key}",
        f"REopt.jl v0.19.0, {key} operating schedule (Apache-2.0)",
        REOPT_URL,
        f"Screening proxy: {start:02}:00 to {stop:02}:00 every day. The choice of schedule "
        "for this facility is assumed, not measured; confirm its hours and equipment.",
    )


def energy(
    kind: str,
    size: str,
    facility_class: str | None,
    classrooms: float | None,
    *,
    sourced_health: bool,
) -> tuple[float, str, str | None]:
    if kind in prof.FACILITY_KWH_DAY:
        listed = prof.listed_kwh_day(
            kind, classrooms, facility_class, sourced_health=sourced_health
        )
        if listed:
            kwh, basis = listed
            sourced = (
                kind == "health" and sourced_health and facility_class in prof.HEALTH_KWH_DAY_02
            )
            return (
                kwh,
                basis if sourced else f"Not yet sourced: {basis}",
                (
                    "https://www.irena.org/Publications/2025/Jan/Electrification-with-renewables-Enhancing-healthcare-delivery-in-Mozambique"
                    if sourced and facility_class != "Posto de Saúde"
                    else "https://www.who.int/publications/i/item/9789240066960"
                    if sourced
                    else None
                ),
            )
        return (
            float(prof.FACILITY_KWH_DAY[kind].value) * prof.SIZE_MULTIPLIER.get(size, 1),
            "Not yet sourced: existing facility energy and footprint multiplier retained.",
            None,
        )
    if kind == "market":
        return (
            13.1 / 30,
            (
                "Proxy for one shared market service: AMDA 2024 Table 7, Eastern and Southern "
                "Africa commercial mean 13.1 kWh/month, divided by 30 days. "
                "Stalls are not inventoried."
            ),
            AMDA_URL,
        )
    if kind == "water":
        return (
            1000 * 9.81 * 7.5 * 20 / (3.6e6 * 0.4),
            (
                "Pumped-water scenario, not observed electrification: Sphere 2018 water supply "
                "standard 2.1, 15 L/person/day; assumed 500 people, 20 m head and 40% efficiency. "
                "Energy = density x gravity x volume x head / efficiency. Confirm pump and head."
            ),
            SPHERE_URL,
        )
    return (
        3.0,
        "Not yet sourced: unrecognised public type uses the 3 kWh/day administration proxy.",
        None,
    )


def record(
    *,
    id: str,
    kind: str,
    label: str,
    source: str,
    kwh: float,
    shape: np.ndarray,
    timing_info: tuple[str, str, str, str],
    energy_info: tuple[str, str | None],
    building_id: str | None = None,
    lon: float | None = None,
    lat: float | None = None,
    facility_class: str | None = None,
    tag: Tag | None = None,
    place_tag: Tag | None = None,
) -> FacilityLoad:
    key, profile_source, url, note = timing_info
    return FacilityLoad(
        id=id,
        kind=kind,
        label=label,
        source=source,
        building_id=building_id,
        lon=lon,
        lat=lat,
        facility_class=facility_class,
        kwh_day=kwh,
        daily_kw=prof.mean_day(kwh * 365 * shape).round(4).tolist(),
        peak_kw=float(kwh * 365 * shape.max()),
        profile=key,
        profile_source=profile_source,
        profile_url=url,
        energy_basis=energy_info[0],
        energy_source=energy_info[1],
        tag=tag or (Tag.PROXY if energy_info[1] else Tag.DEFAULT),
        place_tag=place_tag,
        note=note,
    )


def layer(records: Sequence[FacilityLoad]) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [r.lon, r.lat]},
                "properties": {"id": r.id, "kind": r.kind, "label": r.label},
            }
            for r in records
            if r.lon is not None and r.lat is not None
        ],
    }
