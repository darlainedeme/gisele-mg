"""Reserve site circulation, drainage and equipment before any modules are packed."""

from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import GeometryCollection, LineString, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .geometry import EPS
from .infrastructure import _house_candidates
from .models import PowerHouseSpec, SearchLimitError, SearchOptions, SiteAllowances


@dataclass
class SiteZones:
    available: BaseGeometry
    layers: dict[str, BaseGeometry]
    failure: dict


def reserve_perimeter(
    site: Polygon, buildable: BaseGeometry, edge_distance: float, spec: SiteAllowances
) -> SiteZones:
    if not spec.enabled:
        return SiteZones(buildable, {}, {})
    outer = Polygon(site.exterior)
    inner_edge = outer.buffer(-edge_distance, join_style="mitre")
    inner_road = outer.buffer(-edge_distance - spec.perimeter_road_width_m, join_style="mitre")
    inner_drain = outer.buffer(
        -edge_distance - spec.perimeter_road_width_m - spec.drainage_width_m, join_style="mitre"
    )
    road = inner_edge.difference(inner_road)
    drain = inner_road.difference(inner_drain).intersection(buildable)
    layers = {
        "fence": LineString(site.exterior.coords),
        "fence_setback": site.difference(inner_edge),
        "perimeter_road": road.intersection(buildable),
        "drainage_reservation": drain,
    }
    available = buildable.difference(unary_union([road, drain]))
    # A clipped strip must not silently masquerade as a continuous perimeter road.
    if not buildable.buffer(EPS).covers(road):
        return SiteZones(
            available,
            layers,
            {
                "code": "PERIMETER_ROAD_BLOCKED",
                "message": "The requested perimeter road crosses a hole or exclusion setback. Change its width or supply a different site design.",
            },
        )
    if available.is_empty:
        return SiteZones(
            available,
            layers,
            {
                "code": "SITE_ALLOWANCES_EXHAUST_PLOT",
                "message": "Fence/edge setbacks, the perimeter road and drainage reservation leave no interior for equipment and PV.",
            },
        )
    return SiteZones(available, layers, {})


def place_equipment(
    available: BaseGeometry, reference: BaseGeometry, spec: SiteAllowances, search: SearchOptions
) -> tuple[BaseGeometry, list[tuple[str, BaseGeometry, dict]], dict]:
    layers: list[tuple[str, BaseGeometry, dict]] = []
    if not spec.enabled:
        return available, layers, {}
    for role in ("battery", "inverter"):
        equipment = getattr(spec, role)
        for index in range(equipment.count):
            candidates = _house_candidates(
                available,
                reference,
                PowerHouseSpec(equipment.width_m, equipment.length_m, equipment.clearance_m),
                search,
            )
            if not candidates:
                return (
                    available,
                    layers,
                    {
                        "code": "EQUIPMENT_NOT_PLACED",
                        "message": f"No tested {role} footprint fits with its {equipment.clearance_m:g} m clearance.",
                        "equipment": role,
                        "unit_index": index,
                    },
                )
            footprint, reservation = candidates[0]
            layers.append((role, footprint, {"unit_index": index}))
            layers.append(
                (
                    role + "_reservation",
                    reservation,
                    {"unit_index": index, "clearance_m": equipment.clearance_m},
                )
            )
            available = available.difference(reservation)
    return available, layers, {}


def block_walkways(available: BaseGeometry, spec: SiteAllowances) -> BaseGeometry:
    if not spec.enabled or not spec.block_walkway_width_m or available.is_empty:
        return GeometryCollection()
    x0, y0, x1, y1 = available.bounds
    span, width = spec.block_span_m, spec.block_walkway_width_m
    strips = []
    if math.ceil((x1 - x0 + y1 - y0) / (span + width)) > 1000:
        raise SearchLimitError("Block walkway grid exceeds 1000 strips; increase block_span_m.")
    x, y = x0 + span, y0 + span
    while x < x1:
        strips.append(box(x, y0, min(x + width, x1), y1))
        x += span + width
    while y < y1:
        strips.append(box(x0, y, x1, min(y + width, y1)))
        y += span + width
    return unary_union(strips).intersection(available)
