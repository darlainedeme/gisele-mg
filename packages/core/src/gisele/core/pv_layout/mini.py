"""Practical enclosed mini-grid layouts, whole tables and indoor equipment."""

from __future__ import annotations

import math
from dataclasses import asdict, replace
from decimal import ROUND_CEILING, Decimal

from shapely import set_precision
from shapely.affinity import rotate
from shapely.geometry import GeometryCollection, LineString, Polygon, box, mapping
from shapely.ops import unary_union

from .advanced import search_road_aligned
from .civil import equipment_inside
from .compact import expansion_reserve
from .flood import flood_screen
from .geometry import EPS, geojson_winding
from .models import (
    InputError,
    LayoutResult,
    ModuleSpec,
    SearchOptions,
    SpacingRules,
    number,
    row_spacing,
)
from .profiles import CompactSpec, HouseSizing, MiniGridSpec, TableSpec, profile_allowances
from .projection import LocalProjection, read_geometry
from .provenance import modern_provenance


def plan_tables(
    plot,
    target_kwp,
    latitude,
    module=None,
    spacing=None,
    *,
    road,
    exclusions=(),
    power_house=None,
    search=None,
    site_allowances=None,
    profile="mini_grid",
    battery_usable_kwh=None,
    table=None,
    mini_grid=None,
    house_sizing=None,
    load_side=None,
    preferred_house_point=None,
    compact=None,
    flood=None,
    non_buildable=(),
):
    original_inputs = {
        "plot": plot,
        "target_kwp": target_kwp,
        "latitude": latitude,
        "module": module,
        "spacing": spacing,
        "road": road,
        "exclusions": exclusions,
        "power_house": power_house,
        "search": search,
        "site_allowances": site_allowances,
        "profile": profile,
        "battery_usable_kwh": battery_usable_kwh,
        "table": table,
        "mini_grid": mini_grid,
        "house_sizing": house_sizing,
        "load_side": load_side,
        "preferred_house_point": preferred_house_point,
        "compact": compact,
        "flood": flood,
        "non_buildable": non_buildable,
    }
    number("target_kwp", target_kwp, strict=True)
    number("latitude", latitude, minimum=-90)
    if latitude > 90:
        raise InputError("latitude must be between -90 and 90.")
    if profile == "mini_grid" and target_kwp >= 1000:
        raise InputError(
            "The mini_grid profile is for targets below 1000 kWp; select utility explicitly."
        )
    module = module or ModuleSpec()
    table = table or TableSpec()
    mini = mini_grid or MiniGridSpec()
    sizing = house_sizing or HouseSizing()
    compact = compact or CompactSpec()
    options = search or SearchOptions()
    rules = spacing or SpacingRules(
        track_width_m=mini.track_width_m if profile == "mini_grid" else 4
    )
    if rules.tilt_deg is None:
        rules = replace(rules, tilt_deg=max(rules.min_tilt_deg, min(abs(latitude), 60)))
    if mini.gate_width_m < rules.track_width_m:
        raise InputError("The gate must accommodate the requested access track width.")
    battery_assumption = battery_usable_kwh is None
    battery_usable_kwh = 2 * target_kwp if battery_assumption else battery_usable_kwh
    number("battery_usable_kwh", battery_usable_kwh)
    sized_house, nbattery, ninverter = sizing.size(target_kwp, battery_usable_kwh)
    house_spec = power_house or sized_house
    if (
        house_spec.width_m + EPS < sized_house.width_m
        or house_spec.length_m + EPS < sized_house.length_m
    ):
        raise InputError(
            "The requested power house is smaller than its equipment and service-space reservation."
        )
    allowances = site_allowances or profile_allowances(profile, mini)
    civil_mini = replace(mini, walkway_width_m=allowances.block_walkway_width_m)
    table_module = table.envelope_module(module, rules.module_gap_m)
    row = row_spacing(latitude, table_module, rules)
    actual_gap = max(row.row_gap_m, civil_mini.walkway_width_m)
    row = replace(
        row,
        row_gap_m=actual_gap,
        row_pitch_m=row.module_ground_depth_m + actual_gap,
        resulting_profile_angle_deg=math.degrees(math.atan2(row.module_height_m, actual_gap)),
    )
    projection = LocalProjection.for_plot(read_geometry(plot, ("Polygon",), "plot"))
    site = projection.project(read_geometry(plot, ("Polygon",), "plot"))
    road = projection.project(read_geometry(road, ("LineString",), "road"))
    obstacles = [
        projection.project(read_geometry(g, ("Polygon", "MultiPolygon"), "exclusion"))
        for g in exclusions
    ]
    obstacles_union = unary_union(obstacles)
    expanded = obstacles_union.buffer(rules.exclusion_setback_m, join_style="mitre")
    holes = unary_union([Polygon(ring) for ring in site.interiors])
    hole_setback = holes.buffer(rules.exclusion_setback_m, join_style="mitre")
    soft = unary_union(
        [
            projection.project(read_geometry(g, ("Polygon", "MultiPolygon"), "non_buildable"))
            for g in non_buildable
        ]
    )
    soft_setback = soft.buffer(rules.exclusion_setback_m, join_style="mitre")
    forbidden = unary_union([expanded, hole_setback, soft_setback])
    usable = site.difference(unary_union([expanded, hole_setback, soft_setback]))
    fence_land = (Polygon(site.exterior) if compact.enclose_plot_holes else site).difference(
        expanded
    )
    if load_side is not None:
        read_geometry(load_side, ("Point",), "load_side")
    if preferred_house_point is not None:
        read_geometry(preferred_house_point, ("Point",), "preferred_house_point")
    required = int(
        (Decimal(str(target_kwp)) / Decimal(str(module.power_kwp))).to_integral_value(
            rounding=ROUND_CEILING
        )
    )
    required_tables = math.ceil(required / table.modules)
    features = []

    def feature(geometry, role, **properties):
        geometry = set_precision(geometry, EPS)
        if geometry.is_empty:
            return
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "role": role,
                    "layer": role,
                    "asset_id": f"{role}_{sum(f['properties']['role'] == role for f in features)}",
                    "area_m2": float(geometry.area),
                    "length_m": float(geometry.length)
                    if geometry.geom_type.endswith("LineString")
                    else None,
                    **properties,
                },
                "geometry": mapping(geojson_winding(projection.unproject(geometry))),
            }
        )

    feature(site, "plot")
    feature(usable, "usable_land")
    feature(road, "road")
    feature(
        unary_union([holes, soft]),
        "non_buildable",
        note="May be enclosed; no PV, house, track or trench may cross this land",
    )
    feature(
        unary_union([soft_setback.difference(soft), hole_setback.difference(holes)]),
        "non_buildable_setback",
        setback_m=rules.exclusion_setback_m,
    )
    for obstacle in obstacles:
        feature(obstacle, "exclusion")
    feature(
        expanded.intersection(site).difference(obstacles_union),
        "exclusion_setback",
        setback_m=rules.exclusion_setback_m,
    )
    warnings = [
        "Finite road-aligned fence and whole-table template search; no global optimum is claimed.",
        "Equipment footprints are dimensional proxies inside one building. Electrical compatibility, fire separation, ventilation, thermal design and structural sizing remain site-specific.",
        "DC route lengths are horizontal geometric circuits, not conductor quantities; slack, string wiring, vertical drops and electrical sizing are excluded.",
        "Latitude and flat-ground solstice shading do not replace terrain or annual-energy modelling.",
    ]
    if battery_assumption:
        warnings.append(
            "Battery uses an explicit planning assumption of 2 usable kWh per target kWp."
        )
    if mini.slope_pct is None:
        warnings.append(
            "Slope is unknown. No automatic drainage strip is reserved; verify terrain and runoff before using the area estimate."
        )
    if abs(latitude - projection.latitude) > 1:
        warnings.append("Solar latitude differs from the plot latitude by more than one degree.")
    design = {
        "profile": profile,
        "table": asdict(table),
        "module": asdict(module),
        "mini_grid": asdict(mini),
        "house_sizing": asdict(sizing),
        "battery_usable_kwh": battery_usable_kwh,
        "battery_basis": "2 kWh/kWp planning assumption"
        if battery_assumption
        else "explicit user input (usable kWh)",
        "battery_cabinets": nbattery,
        "battery_cabinet_capacity_kwh": nbattery * sizing.battery_cabinet_usable_kwh,
        "inverter_units": ninverter,
        "power_house_dimensions_m": [house_spec.width_m, house_spec.length_m],
        "inverter_basis": "PV inverter bank plus battery PCS bank; dimensional references, not a compatible equipment specification",
        "tilt_basis": "max(10, abs(site latitude)), capped at 60 degrees"
        if spacing is None or spacing.tilt_deg is None
        else "user override",
        "solar_latitude_deg": latitude,
        "source_plot_latitude_deg": projection.latitude,
        "enclosure_method": "road-aligned compact rectangle, orthogonal step or adjacent blocks, with installed-asset margins",
        "compact": asdict(compact),
        "load_side_basis": "aggregate load point input"
        if load_side
        else "road midpoint planning assumption",
    }
    areas = dict.fromkeys(
        (
            "enclosure",
            "area_given_up",
            "usable_given_up",
            "edge_setback_loss",
            "exclusion_setback_loss",
            "pv_available",
            "pv_module_footprint",
            "pv_row_envelopes",
            "pv_spacing_reservation",
            "power_house_footprint",
            "access_track_onsite",
            "access_track_offsite",
            "occupied_onsite",
            "used",
            "module_surface",
            "perimeter_road",
            "drainage_reservation",
            "block_walkways",
            "battery_footprint",
            "inverter_footprint",
        ),
        0.0,
    )
    areas.update(
        plot=site.area,
        usable_land=usable.area,
        exclusion_setback_loss=site.area - usable.area,
        area_given_up=site.area,
        usable_given_up=usable.area,
    )
    reasons = []
    flood_report, flood_features = flood_screen(site, projection, flood)
    design["flood_check"] = flood_report
    for geometry, role, properties in flood_features:
        feature(geometry, role, **properties)
    if flood_report["status"] in ("unknown", "flagged"):
        warnings.append("Flood screen: " + flood_report["reason"])
    meta = {
        "optimality_proven": False,
        "options": asdict(options),
        "house_candidates_tested": 0,
        "dc_circuit_length_m": 0.0,
        "dc_trench_length_m": 0.0,
        "access_length_m": 0.0,
        "objective": "serve target with whole tables; compare true-equator and capped road-aligned azimuth by yield-adjusted kWp per fence metre; minimize perimeter and trench within each orientation",
    }
    spacing_report = asdict(row)
    spacing_report.update(
        table_width_m=table_module.width_m,
        table_slope_length_m=table_module.length_m,
        table_ground_depth_m=row.module_ground_depth_m,
        table_power_kwp=table_module.power_kwp,
    )
    # GCR excludes gaps between physical modules, unlike the table envelope ratio.
    collector = (
        table.modules * module.width_m * module.length_m / (table_module.width_m * row.row_pitch_m)
    )
    spacing_report["nominal_collector_gcr"] = collector
    spacing_report["nominal_horizontal_gcr"] = collector * math.cos(math.radians(row.tilt_deg))

    mixed_modules = None

    def result(count=0, capacity=0, azimuth=None, bearing=None):
        installed_modules = mixed_modules if mixed_modules is not None else count * table.modules
        fitted = round(installed_modules * module.power_kwp, 10)
        density = {
            "power_basis": "DC nameplate Wp",
            "used_basis": "installed fenced area only; access and unfenced expansion reserve reported separately",
            "fenced_w_m2": fitted * 1000 / areas["used"] if areas["used"] else None,
            "used_w_m2": fitted * 1000 / areas["used"] if areas["used"] else None,
            "plot_w_m2": fitted * 1000 / site.area,
            "array_w_m2": fitted * 1000 / areas["pv_spacing_reservation"]
            if areas["pv_spacing_reservation"]
            else None,
            "nominal_collector_gcr": collector,
            "nominal_horizontal_gcr": spacing_report["nominal_horizontal_gcr"],
            "developed_collector_gcr": areas["module_surface"] / areas["used"]
            if areas["used"]
            else None,
            "developed_horizontal_gcr": areas["pv_module_footprint"] / areas["used"]
            if areas["used"]
            else None,
        }
        prov = modern_provenance(
            module, rules, house_spec, allowances, table, mini, sizing, battery_usable_kwh, profile
        )
        prov.update(
            code_version="pv-layout/0.6.0",
            profile=profile,
            profile_input_basis="Owner-requested mini-grid defaults, 2026-11-16; explicit numerical placeholders and hardware references in METHODS.md",
        )
        for key, value in asdict(compact).items():
            placeholder = key in (
                "house_array_gap_m",
                "expansion_gap_m",
                "placement_samples",
                "positions_per_template",
            )
            prov["parameters"]["compact." + key] = {
                "value": value,
                "tag": "D" if placeholder else "U",
                "source_id": None if placeholder else "owner",
                "unit": "m" if key.endswith("_m") else "deg" if key.endswith("_deg") else None,
                "note": "Explicit geometry/search placeholder, pending rulebook."
                if placeholder
                else "Owner-requested compact geometry, pending the separate design rulebook.",
            }
        return LayoutResult(
            "fits" if fitted >= target_kwp else "partial" if count else "infeasible",
            target_kwp,
            fitted,
            installed_modules,
            required,
            fitted if mixed_modules is not None else round(capacity * table_module.power_kwp, 10),
            installed_modules if mixed_modules is not None else capacity * table.modules,
            azimuth,
            bearing,
            spacing_report,
            areas,
            reasons,
            warnings,
            meta,
            {"type": "FeatureCollection", "features": features},
            projection.metadata(),
            density,
            prov,
            design,
        )

    if (
        mini.slope_pct is not None
        and mini.slope_pct > mini.drainage_trigger_slope_pct
        and mini.drainage_width_m
        and mini.downhill_bearing_deg is None
    ):
        raise InputError(
            "A downhill_bearing_deg is required when slope triggers a drainage reservation."
        )
    best, audit = search_road_aligned(
        fence_land,
        usable,
        site,
        road,
        forbidden,
        required_tables,
        table_module,
        row,
        house_spec,
        civil_mini,
        rules,
        options,
        compact,
        allowances,
        table.table_gap_m,
        latitude,
        table.columns,
        target_kwp,
    )
    meta.update(audit)
    if best is None:
        envelope = fence_land.minimum_rotated_rectangle
        width = (
            min(
                math.dist(a, b)
                for a, b in zip(
                    envelope.exterior.coords[:-1], envelope.exterior.coords[1:], strict=False
                )
            )
            if envelope.geom_type == "Polygon"
            else 0
        )
        width_limited = width < table_module.width_m + 2 * compact.fence_margin_m
        if (
            compact.adapt_table_width
            and width_limited
            and table.portrait_rows == 2
            and table.columns in (20, 10)
        ):
            smaller = replace(table, columns=10 if table.columns == 20 else 5)
            adapted = plan_tables(**{**original_inputs, "table": smaller})
            adapted.design.setdefault("table_adaptation", []).insert(
                0,
                {
                    "attempted": f"2 x {table.columns}",
                    "reason": f"No complete block fits and usable land's minimum bounding width is {width:.2f} m, below the {table_module.width_m + 2 * compact.fence_margin_m:.2f} m table plus margins; retry the next whole-table width",
                },
            )
            return adapted
        reasons.append(
            {
                "code": "NO_COMPACT_BLOCK",
                "message": f"No complete {table.portrait_rows} x {table.columns} table block, road-aligned fence, house and straight access fit. A table needs {table_module.width_m + 2 * compact.fence_margin_m:.2f} m along its row including margins; no partial table is installed.",
            }
        )
        return result()
    boundary, house, gate = best.enclosure, best.house, best.gate
    tables, xy, cables = best.tables, best.xy, best.cables
    table_columns = best.table_columns or [table.columns] * len(tables)
    mixed_modules = sum(table_columns) * table.portrait_rows
    perimeter, drain = best.perimeter, best.drainage
    walkways = best.walkways
    available = boundary.buffer(-compact.fence_margin_m, join_style="mitre").difference(
        unary_union([house.reservation, perimeter, drain, forbidden])
    )
    from types import SimpleNamespace

    packed = SimpleNamespace(
        angle_deg=best.panel_angle_deg,
        azimuth_deg=best.azimuth_deg,
        row_bearing_deg=(90.0 - best.panel_angle_deg) % 180,
        xy=xy,
        angle_count=len(audit["orientation_candidates"]),
        grid_count=audit["placements_tested"],
        walkways=walkways,
    )
    design.update(
        enclosure_method="road-aligned rectangle or orthogonal stepped fence up to 8 vertices; two adjacent blocks may share one house; least perimeter among maximum-capacity templates",
        enclosure_shape=best.shape,
        block_rows=best.rows,
        block_columns=best.columns,
        block_count=best.block_count,
        table_format=(
            f"{table.portrait_rows} x {table_columns[0]} portrait"
            if len(set(table_columns)) == 1
            else " + ".join(
                f"{table_columns.count(c)} tables of {table.portrait_rows} x {c}"
                for c in sorted(set(table_columns), reverse=True)
            )
        ),
        table_size_counts={
            str(c): table_columns.count(c) for c in sorted(set(table_columns), reverse=True)
        },
        fence_axis_rotation_deg=best.fence_angle_deg,
        panel_azimuth_deg=best.azimuth_deg,
        estimated_azimuth_yield_loss_pct=best.yield_loss_pct,
        yield_adjusted_kwp_per_fence_m=best.effective_kwp_per_fence_m,
        orientation_candidates=audit["orientation_candidates"],
        yield_model="Annual solar-geometry POA proxy; clear-sky attenuation 0.14, diffuse fraction 0.20 and albedo 0.20 are planning assumptions. No local weather, terrain shading or electrical losses. Conservative full-shadow pitch retained.",
        compact=asdict(compact),
        house_orientation_basis="square to the road-aligned fence, door just inside its gate",
        load_side_basis="retained aggregate input; road-aligned house faces the gate",
    )
    reserve = expansion_reserve(
        usable, boundary, compact.expansion_reserve_tables, table_module, row, compact
    )
    if compact.expansion_reserve_tables and reserve.is_empty:
        warnings.append(
            "The requested separate expansion reserve does not fit; no extra area is silently fenced."
        )
    feature(
        reserve,
        "expansion_reserve",
        tables_reserved=compact.expansion_reserve_tables,
        source="Optional unfenced future expansion; excluded from installed density",
    )
    areas["expansion_reserve"] = reserve.area
    meta["capacity_search_capped_at_target"] = True
    meta["block_rows"] = best.rows
    meta["block_columns"] = best.columns
    feature(
        best.trench,
        "dc_trench",
        length_m=best.trench.length,
        basis="unique excavated trench union, shared portions counted once",
    )
    for corridor, role in (
        (perimeter, "dc_road_crossing"),
        (drain, "dc_drainage_crossing"),
    ):
        # Include boundary-following runs despite precision changes on export.
        crossing = best.trench.intersection(corridor.buffer(1e-5, join_style="mitre"))
        if crossing.length > 1e-5:
            feature(
                crossing,
                role,
                length_m=crossing.length,
                note="Reserved corridor crossing; ducting and drainage continuity need detailed design",
            )
            meta[role + "_length_m"] = crossing.length
            warnings.append(
                f"{role.replace('_', ' ')}: {crossing.length:.2f} m intersects a civil reservation; "
                "ducting and drainage continuity are not engineered by this layout."
            )
    feature(boundary, "enclosure", angle_deg=best.fence_angle_deg, shape=best.shape)
    feature(
        forbidden.intersection(boundary),
        "enclosed_non_buildable",
        note="Inside fence but unavailable for construction or trenching",
    )
    feature(usable.difference(boundary), "land_given_up")
    feature(gate.fence, "fence")
    feature(gate.geometry, "gate", width_m=mini.gate_width_m)
    feature(
        boundary.difference(boundary.buffer(-compact.fence_margin_m, join_style="mitre")),
        "edge_setback",
    )
    feature(perimeter, "perimeter_road")
    feature(drain, "drainage_reservation")
    feature(
        house.footprint,
        "power_house",
        width_m=house_spec.width_m,
        depth_m=house_spec.length_m,
        faces_gate_bearing_deg=house.bearing_deg,
        battery_usable_kwh=battery_usable_kwh,
        inverter_ac_kw=ninverter * sizing.inverter_unit_kw,
    )
    feature(house.reservation, "power_house_reservation")
    feature(
        LineString([house.door, house.stage]), "load_facing_door", bearing_deg=house.bearing_deg
    )
    feature(house.track_line, "access_centerline")
    feature(house.track, "access_track", width_m=rules.track_width_m)
    feature(
        house.track.buffer(rules.track_clearance_m, join_style="mitre").intersection(boundary),
        "access_reservation",
    )
    equipment = equipment_inside(house, house_spec, sizing, nbattery, ninverter)
    for role, geometry, properties in equipment:
        if not house.footprint.buffer(EPS).covers(geometry):
            raise InputError("An equipment footprint does not fit inside the power house.")
        feature(geometry, role, **properties)
        areas[role + "_footprint"] += geometry.area
    walkways = packed.walkways if packed.walkways is not None else GeometryCollection()
    feature(walkways, "block_walkways", width_m=allowances.block_walkway_width_m)
    feature(available.difference(walkways), "pv_available_area")
    module_geometries = []
    reservations = []
    for index, ((x, y), geometry, cable) in enumerate(zip(xy, tables, cables, strict=False)):
        columns = table_columns[index]
        table_width = columns * module.width_m + (columns - 1) * rules.module_gap_m
        table_power = columns * table.portrait_rows * module.power_kwp
        props = {
            "table_id": index,
            "block_id": best.block_ids[index] if best.block_ids else 0,
            "module_count": columns * table.portrait_rows,
            "power_kwp": table_power,
            "portrait_rows": table.portrait_rows,
            "columns": columns,
            "azimuth_deg": packed.azimuth_deg,
            "row_pitch_m": row.row_pitch_m,
            "width_m": table_width,
            "depth_m": row.module_ground_depth_m,
        }
        feature(geometry, "pv_table", **props)
        feature(geometry, "pv_row", row_id=index, **props)
        feature(cable, "dc_cable", table_id=index, length_m=cable.length)
        reservations.append(
            rotate(
                box(
                    x,
                    y - row.row_gap_m / 2,
                    x + table_width,
                    y + row.module_ground_depth_m + row.row_gap_m / 2,
                ),
                packed.angle_deg,
                origin=(0, 0),
            ).intersection(available)
        )
        for iy in range(table.portrait_rows):
            for ix in range(columns):
                left = x + ix * (module.width_m + rules.module_gap_m)
                bottom = y + iy * (module.length_m + rules.module_gap_m) * math.cos(
                    math.radians(row.tilt_deg)
                )
                geom = rotate(
                    box(
                        left,
                        bottom,
                        left + module.width_m,
                        bottom + module.length_m * math.cos(math.radians(row.tilt_deg)),
                    ),
                    packed.angle_deg,
                    origin=(0, 0),
                )
                module_geometries.append(geom)
                feature(geom, "pv_module", table_id=index, power_kwp=module.power_kwp)
    used = boundary
    pv_reservation = unary_union(reservations)
    feature(pv_reservation, "pv_spacing_reservation")
    feature(used, "used_area")
    areas.update(
        enclosure=boundary.area,
        area_given_up=site.difference(boundary).area,
        usable_given_up=usable.difference(boundary).area,
        edge_setback_loss=boundary.area
        - boundary.buffer(-compact.fence_margin_m, join_style="mitre").area,
        pv_available=available.difference(walkways).area,
        pv_module_footprint=sum(g.area for g in module_geometries),
        pv_row_envelopes=sum(t.area for t in tables),
        pv_spacing_reservation=pv_reservation.area,
        power_house_footprint=house.footprint.area,
        access_track_onsite=house.track.intersection(site).area,
        access_track_offsite=house.track.difference(site).area,
        occupied_onsite=unary_union([*module_geometries, house.footprint, house.track, perimeter])
        .intersection(site)
        .area,
        used=used.area,
        module_surface=mixed_modules * module.width_m * module.length_m,
        perimeter_road=perimeter.area,
        drainage_reservation=drain.area,
        block_walkways=walkways.area,
        enclosed_non_buildable=forbidden.intersection(boundary).area,
    )
    meta.update(
        dc_circuit_length_m=sum(c.length for c in cables),
        dc_trench_length_m=unary_union(cables).length,
        access_length_m=house.track_line.length,
        offsite_centerline_length_m=house.track_line.difference(site).length,
        gate_to_house_m=gate.point.distance(house.footprint.centroid),
        enclosure_sample_cell_m=0.0,
        largest_sampled_enclosure_m2=audit["largest_east_west_rectangle_m2"],
        table_count=len(tables),
        searched_tables=len(packed.xy),
        required_tables=required_tables,
        angles_tested=packed.angle_count,
        fence_perimeter_m=boundary.length,
        installed_fence_length_m=gate.fence.length,
        grids_tested=packed.grid_count,
    )
    if mixed_modules * module.power_kwp < target_kwp:
        reasons.append(
            {
                "code": "TARGET_EXCEEDS_WHOLE_TABLE_CAPACITY",
                "message": "The searched fences and whole 2 x 20 / 10 / 5 row segments do not meet the target; this is a finite search, not proof of infeasibility.",
                "shortfall_kwp": max(0, target_kwp - mixed_modules * module.power_kwp),
            }
        )
    if house.track.difference(site).area > EPS:
        warnings.append(
            "Offsite access requires an easement; its area is reported separately and is not part of fenced-site density."
        )
    return result(
        len(tables),
        len(packed.xy),
        packed.azimuth_deg if tables else None,
        packed.row_bearing_deg if tables else None,
    )
