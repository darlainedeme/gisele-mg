"""Public planning API. No filesystem, network, credentials or logging side effects."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict
from decimal import ROUND_CEILING, Decimal
from typing import Any, cast

import numpy as np
from shapely import set_precision
from shapely.affinity import rotate
from shapely.geometry import LineString, Polygon, box, mapping
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .geometry import EPS, geojson_winding
from .infrastructure import place_infrastructure
from .models import (
    LayoutResult,
    ModuleSpec,
    PowerHouseSpec,
    SearchOptions,
    SiteAllowances,
    SpacingRules,
    number,
    row_spacing,
)
from .packing import pack
from .projection import LocalProjection, read_geometry
from .provenance import provenance
from .site import block_walkways, place_equipment, reserve_perimeter


def plan_layout(
    plot: dict[str, Any],
    target_kwp: float,
    latitude: float,
    module: ModuleSpec | None = None,
    spacing: SpacingRules | None = None,
    *,
    profile: str = "mini_grid",
    **kwargs: Any,
) -> LayoutResult:
    """Plan a mini-grid by default; utility and legacy are explicit comparisons."""
    if profile == "legacy":
        return legacy_layout(plot, target_kwp, latitude, module, spacing, **kwargs)
    if profile not in ("mini_grid", "utility"):
        from .models import InputError

        raise InputError("profile must be mini_grid, utility or legacy.")
    from .mini import plan_tables

    return plan_tables(plot, target_kwp, latitude, module, spacing, profile=profile, **kwargs)


def legacy_layout(
    plot: dict[str, Any],
    target_kwp: float,
    latitude: float,
    module: ModuleSpec | None = None,
    spacing: SpacingRules | None = None,
    *,
    road: dict[str, Any],
    exclusions: Iterable[dict[str, Any]] = (),
    power_house: PowerHouseSpec | None = None,
    search: SearchOptions | None = None,
    site_allowances: SiteAllowances | None = None,
) -> LayoutResult:
    """Plan one-module-deep, parallel tilted rows in a flat WGS84 plot.

    The road must be a LineString; plot is a Polygon (holes are supported).
    Exclusions can be Polygon or MultiPolygon. Azimuth is module facing, degrees
    clockwise from true north. Capacity is the best found by a finite search,
    conditional on the chosen power-house/access placement.
    """
    number("target_kwp", target_kwp, strict=True)
    module = module or ModuleSpec()
    rules = spacing or SpacingRules()
    house_spec = power_house or PowerHouseSpec()
    options = search or SearchOptions()
    allowances = site_allowances or SiteAllowances()
    row_spec = row_spacing(latitude, module, rules)
    geographic_plot = read_geometry(plot, ("Polygon",), "plot")
    projection = LocalProjection.for_plot(geographic_plot)
    site = cast(Polygon, projection.project(geographic_plot))
    road_geom = cast(LineString, projection.project(read_geometry(road, ("LineString",), "road")))
    obstacles = [
        projection.project(read_geometry(g, ("Polygon", "MultiPolygon"), f"exclusion {i}"))
        for i, g in enumerate(exclusions)
    ]
    exclusion_union = unary_union(obstacles)
    expanded_exclusions = exclusion_union.buffer(rules.exclusion_setback_m, join_style="mitre")
    edge_distance = max(
        rules.edge_setback_m, allowances.fence_setback_m if allowances.enabled else 0
    )
    inset = site.buffer(-edge_distance, join_style="mitre")
    buildable = inset.difference(expanded_exclusions)
    edge_band = site.difference(inset)
    exclusion_band = inset.intersection(expanded_exclusions)
    required = int(
        (Decimal(str(target_kwp)) / Decimal(str(module.power_kwp))).to_integral_value(
            rounding=ROUND_CEILING
        )
    )
    features = []

    def feature(geometry: BaseGeometry, role: str, **properties: Any) -> None:
        # Overlay operations can create sub-micron slivers that collapse during
        # WGS84 conversion. Normalize at the stated numerical tolerance only.
        geometry = set_precision(geometry, EPS)
        if not geometry.is_empty:
            features.append(
                {
                    "type": "Feature",
                    "properties": {"role": role, **properties},
                    "geometry": mapping(geojson_winding(projection.unproject(geometry))),
                }
            )

    feature(site, "plot")
    feature(road_geom, "road")
    for index, obstacle in enumerate(obstacles):
        feature(obstacle, "exclusion", exclusion_id=index)
    feature(edge_band, "edge_setback", setback_m=edge_distance)
    feature(exclusion_band, "exclusion_setback", setback_m=rules.exclusion_setback_m)
    feature(buildable, "buildable_area")
    warnings = [
        "Finite bearing, grid-phase and infrastructure search; capacity is a found lower bound, not a global optimum.",
        "Flat ground: solar-window and profile-angle spacing are geometric criteria, not annual-energy simulation.",
        "The access entrance crosses the edge setback; PV and the power house respect it. Holes and exclusion setbacks remain protected.",
    ]
    if allowances.enabled:
        warnings += [
            "Roads, drainage and equipment are geometric reservations. Turning radii, runoff, electrical sizing and site-specific code compliance are not evaluated.",
            "Equipment reference dimensions and proxy clearances must be replaced for the selected hardware. No battery kWh is inferred from PV kWp.",
            "The access track can cross the drainage reserve; a designed culvert/bridge is required there.",
        ]
    if abs(latitude - projection.latitude) > 1:
        warnings.append(
            "Supplied solar latitude differs from the plot latitude by more than one degree."
        )
    reasons: list[dict[str, Any]] = []
    areas = {
        "plot": site.area,
        "edge_setback_loss": edge_band.area,
        "exclusion_setback_loss": exclusion_band.area,
        "buildable_before_infrastructure": buildable.area,
        "infrastructure_reservation": 0.0,
        "pv_available": 0.0,
        "pv_module_footprint": 0.0,
        "pv_row_envelopes": 0.0,
        "pv_spacing_reservation": 0.0,
        "power_house_footprint": 0.0,
        "access_track_onsite": 0.0,
        "access_track_offsite": 0.0,
        "occupied_onsite": 0.0,
        "used": 0.0,
        "legacy_used": 0.0,
        "perimeter_road": 0.0,
        "fence_setback": 0.0,
        "drainage_reservation": 0.0,
        "block_walkways": 0.0,
        "inverter_footprint": 0.0,
        "battery_footprint": 0.0,
        "equipment_reservation": 0.0,
        "module_surface": 0.0,
    }
    metadata: dict[str, Any] = {
        "method": "module-count maximization over sampled row bearings and grid phases",
        "objective": "maximum capacity; ties favor equator-facing azimuth, then smaller row angle",
        "optimality_proven": False,
        "options": asdict(options),
        "angles_tested": 0,
        "grids_tested": 0,
        "house_candidates_tested": 0,
        "access_length_m": 0.0,
        "offsite_centerline_length_m": 0.0,
    }

    def result(
        count: int = 0,
        capacity: int = 0,
        azimuth: float | None = None,
        bearing: float | None = None,
    ) -> LayoutResult:
        fitted = float(Decimal(count) * Decimal(str(module.power_kwp)))
        density = {
            "power_basis": "DC nameplate Wp",
            "used_w_m2": fitted * 1000 / areas["used"] if areas["used"] else None,
            "plot_w_m2": fitted * 1000 / site.area,
            "array_w_m2": fitted * 1000 / areas["pv_spacing_reservation"]
            if areas["pv_spacing_reservation"]
            else None,
            "nominal_collector_gcr": row_spec.nominal_collector_gcr,
            "nominal_horizontal_gcr": row_spec.nominal_horizontal_gcr,
            "developed_collector_gcr": areas["module_surface"] / areas["used"]
            if areas["used"]
            else None,
            "developed_horizontal_gcr": areas["pv_module_footprint"] / areas["used"]
            if areas["used"]
            else None,
            "plot_collector_gcr": areas["module_surface"] / site.area,
            "plot_horizontal_gcr": areas["pv_module_footprint"] / site.area,
        }
        return LayoutResult(
            "fits" if count >= required else "partial" if count else "infeasible",
            target_kwp,
            fitted,
            count,
            required,
            float(Decimal(capacity) * Decimal(str(module.power_kwp))),
            capacity,
            azimuth,
            bearing,
            asdict(row_spec),
            areas,
            reasons,
            warnings,
            metadata,
            {"type": "FeatureCollection", "features": features},
            projection.metadata(),
            density,
            provenance(module, rules, house_spec, allowances),
        )

    if buildable.is_empty or buildable.area <= EPS:
        reasons.append(
            {
                "code": "NO_BUILDABLE_AREA",
                "message": "Edge and exclusion setbacks leave no buildable area.",
            }
        )
        return result()
    zones = reserve_perimeter(site, buildable, edge_distance, allowances)
    for role, geometry in zones.layers.items():
        feature(geometry, role)
        if role in areas:
            areas[role] = geometry.area
    if zones.failure:
        reasons.append(zones.failure)
        return result()
    infrastructure, failure = place_infrastructure(
        site, zones.available, road_geom, expanded_exclusions, rules, house_spec, options
    )
    if infrastructure is None:
        reasons.append(failure)
        return result()
    infra = infrastructure
    reserved = unary_union([infra.house_reservation, infra.track_reservation])
    available, equipment_layers, equipment_failure = place_equipment(
        zones.available.difference(reserved), infra.house.centroid, allowances, options
    )
    equipment_footprints, equipment_reservations = [], []
    for role, geometry, properties in equipment_layers:
        feature(geometry, role, **properties)
        if role.endswith("_reservation"):
            equipment_reservations.append(geometry)
        else:
            equipment_footprints.append(geometry)
            areas[role + "_footprint"] += geometry.area
    walkway = block_walkways(available, allowances)
    available = available.difference(walkway)
    feature(walkway, "block_walkways")
    areas["block_walkways"] = walkway.area
    areas["equipment_reservation"] = unary_union(equipment_reservations).area
    metadata.update(
        house_candidates_tested=infra.house_candidates_tested,
        access_length_m=infra.centerline.length,
        offsite_centerline_length_m=infra.centerline.difference(site).length,
    )
    areas.update(
        infrastructure_reservation=buildable.area - available.area,
        pv_available=available.area,
        power_house_footprint=infra.house.area,
        access_track_onsite=infra.track.intersection(site).area,
        access_track_offsite=infra.track.difference(site).area,
    )
    if areas["access_track_offsite"] > 1e-5:
        warnings.append(
            "The access footprint extends outside the plot; that section needs a road connection/easement. Its area is reported separately."
        )
    feature(infra.house, "power_house")
    feature(infra.house_reservation, "power_house_reservation", clearance_m=house_spec.clearance_m)
    feature(infra.centerline, "access_centerline", length_m=infra.centerline.length)
    feature(infra.track, "access_track", width_m=rules.track_width_m)
    feature(
        infra.track_reservation.intersection(site),
        "access_reservation",
        clearance_m=rules.track_clearance_m,
    )
    feature(available, "pv_available_area")
    if equipment_failure:
        reasons.append(equipment_failure)
        return result()
    packing = pack(available, latitude, module, row_spec, rules, options)
    capacity = len(packing.xy)
    count = min(required, capacity)
    metadata.update(angles_tested=packing.angle_count, grids_tested=packing.grid_count)
    if count < required:
        reasons.append(
            {
                "code": "TARGET_EXCEEDS_SEARCHED_CAPACITY",
                "message": f"Target needs {required} whole modules; the best tested layout holds {capacity}. "
                "This is a search shortfall, not a proof that no other layout can fit.",
                "missing_modules": required - capacity,
                "shortfall_kwp": max(0.0, target_kwp - capacity * module.power_kwp),
                "row_pitch_m": row_spec.row_pitch_m,
                "pv_available_m2": available.area,
            }
        )
        minimum_module_area = required * module.width_m * row_spec.module_ground_depth_m
        if minimum_module_area > available.area + EPS:
            reasons.append(
                {
                    "code": "MODULE_FOOTPRINT_AREA_BOUND",
                    "message": "The target's module footprints alone exceed the area remaining after setbacks and chosen infrastructure, even before row gaps.",
                    "required_module_footprint_m2": minimum_module_area,
                    "available_m2": available.area,
                    "scope": "necessary area bound for this infrastructure placement",
                }
            )
        elif capacity == 0:
            reasons.append(
                {
                    "code": "NO_MODULE_POSITION_FOUND",
                    "message": "No complete module rectangle fits the tested grids; remaining strips or fragments may be too narrow. Area alone is insufficient.",
                }
            )
    if count:
        # Fill rows near the power house first, then contiguous columns from its side.
        house_center = rotate(infra.house.centroid, -packing.angle_deg, origin=(0, 0))
        y_distance = np.abs(packing.xy[:, 1] + row_spec.module_ground_depth_m / 2 - house_center.y)
        x_distance = np.abs(packing.xy[:, 0] + module.width_m / 2 - house_center.x)
        selected = np.lexsort(
            (packing.indices[:, 1], x_distance, packing.indices[:, 0], y_distance)
        )[:count]
        xy, indices = packing.xy[selected], packing.indices[selected]
    else:
        xy, indices = np.empty((0, 2)), np.empty((0, 2), dtype=int)
    modules, rows, row_reservations = [], [], []
    for module_id, ((x, y), (iy, ix)) in enumerate(zip(xy, indices, strict=False)):
        geometry = rotate(
            box(x, y, x + module.width_m, y + row_spec.module_ground_depth_m),
            packing.angle_deg,
            origin=(0, 0),
        )
        modules.append(geometry)
        feature(
            geometry,
            "pv_module",
            module_id=module_id,
            row_index=int(iy),
            column_index=int(ix),
            power_kwp=module.power_kwp,
        )
    tolerant_available = available.buffer(EPS)
    for iy in sorted(set(indices[:, 0])):
        positions = np.flatnonzero(indices[:, 0] == iy)
        positions = positions[np.argsort(indices[positions, 1])]
        breaks = []
        for i in range(1, len(positions)):
            previous, following = positions[i - 1], positions[i]
            gap = box(
                xy[previous, 0] + module.width_m,
                xy[previous, 1],
                xy[following, 0],
                xy[following, 1] + row_spec.module_ground_depth_m,
            )
            gap = rotate(gap, packing.angle_deg, origin=(0, 0))
            # Rails/row envelopes must not bridge a narrow exclusion in a module gap.
            if indices[following, 1] != indices[previous, 1] + 1 or (
                rules.module_gap_m > 0 and not tolerant_available.covers(gap)
            ):
                breaks.append(i)
        for run in np.split(positions, breaks):
            left, right = xy[run[0]], xy[run[-1]]
            row = box(
                left[0],
                left[1],
                right[0] + module.width_m,
                left[1] + row_spec.module_ground_depth_m,
            )
            reservation: BaseGeometry = box(
                left[0],
                left[1] - row_spec.row_gap_m / 2,
                right[0] + module.width_m,
                left[1] + row_spec.module_ground_depth_m + row_spec.row_gap_m / 2,
            )
            row = rotate(row, packing.angle_deg, origin=(0, 0))
            reservation = rotate(reservation, packing.angle_deg, origin=(0, 0)).intersection(
                available
            )
            rows.append(row)
            row_reservations.append(reservation)
            feature(
                row,
                "pv_row",
                row_id=len(rows) - 1,
                row_index=int(iy),
                module_count=len(run),
                power_kwp=float(Decimal(len(run)) * Decimal(str(module.power_kwp))),
                azimuth_deg=packing.azimuth_deg,
                row_bearing_deg=packing.row_bearing_deg,
                row_pitch_m=row_spec.row_pitch_m,
            )
    module_union, row_union = unary_union(modules), unary_union(rows)
    pv_reservation = unary_union(row_reservations)
    occupied = unary_union(
        [
            module_union,
            infra.house,
            infra.track,
            *equipment_footprints,
            zones.layers.get("perimeter_road", box(0, 0, 0, 0)),
        ]
    ).intersection(site)
    legacy_used = unary_union([pv_reservation, reserved]).intersection(site)
    site_reservations = [g for role, g in zones.layers.items() if role != "fence"]
    used = unary_union(
        [
            legacy_used,
            *site_reservations,
            *equipment_reservations,
            walkway,
            edge_band if allowances.enabled else box(0, 0, 0, 0),
        ]
    ).intersection(site)
    areas.update(
        pv_module_footprint=module_union.area,
        pv_row_envelopes=row_union.area,
        pv_spacing_reservation=pv_reservation.area,
        occupied_onsite=occupied.area,
        used=used.area,
        legacy_used=legacy_used.area,
        module_surface=count * module.width_m * module.length_m,
    )
    feature(pv_reservation, "pv_spacing_reservation")
    feature(used, "used_area")
    return result(
        count,
        capacity,
        packing.azimuth_deg if count else None,
        packing.row_bearing_deg if count else None,
    )
