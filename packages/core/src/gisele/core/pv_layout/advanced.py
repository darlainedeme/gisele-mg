"""Road-aligned fences, whole-table blocks and limited orthogonal shape search."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import shapely
from shapely.affinity import rotate, translate
from shapely.geometry import GeometryCollection, LineString, Point, Polygon, box
from shapely.ops import unary_union

from .civil import Gate, HouseCandidate
from .compact import (
    CompactLayout,
    _positions,
    _straight_access,
    access_obstacle_index,
    trench_routes,
)
from .geometry import EPS
from .orientation import road_axis, yield_ratio


def merge_walkways(walkways, aisle):
    try:
        return unary_union([walkways, aisle])
    except shapely.errors.GEOSException:
        # Nearly coincident rotated aisle edges can defeat floating overlay.
        # Match the micrometre precision already used for trench noding.
        return shapely.union_all(
            [shapely.make_valid(walkways), shapely.make_valid(aisle)], grid_size=1e-6
        )


def orthogonal_fence(tables, house, margin, stepped=False, table_angle=0.0):
    """A tight rectangle, or a union of row envelopes with <=8 right-angle vertices."""
    if not stepped:
        return box(*unary_union([*tables, house]).bounds).buffer(margin, join_style="mitre")
    # Group rows by equal northing; each band encloses its complete tables.
    rows = {}
    for t in tables:
        rows.setdefault(round(rotate(t.centroid, -table_angle, origin=(0, 0)).y, 5), []).append(t)
    bands = [
        box(*unary_union(row).bounds).buffer(margin, join_style="mitre") for row in rows.values()
    ]
    boundary = unary_union([*bands, box(*house.bounds).buffer(margin, join_style="mitre")])
    if boundary.geom_type != "Polygon":
        return None
    boundary = Polygon(boundary.exterior).simplify(1e-7)
    vertices = np.asarray(boundary.exterior.coords[:-1])
    if len(vertices) > 8:
        return None
    edges = np.roll(vertices, -1, axis=0) - vertices
    if not np.all(np.minimum(abs(edges[:, 0]), abs(edges[:, 1])) < 1e-6):
        return None
    return boundary


def patterns(count, columns, extended):
    rows = math.ceil(count / columns)
    per_row, rem = divmod(count, rows)
    balanced = tuple(per_row + (i < rem) for i in range(rows))
    seen = {balanced}
    if max(balanced) == columns:
        yield balanced, "rectangle", None
    if not extended or count < 3:
        return
    # Two rectangular groups, possibly offset, create an L or a single step.
    for r1 in range(1, rows + 1):
        remaining = count - r1 * columns
        for c2 in range(1, columns + 1):
            if remaining <= 0 or remaining % c2:
                continue
            r2 = remaining // c2
            if r1 + r2 > rows + 3:
                continue
            pattern = (columns,) * r1 + (c2,) * r2
            if pattern not in seen:
                seen.add(pattern)
                yield pattern, "stepped", r1
            # Adjacent subarrays can be offset by one row around a narrowing.
            # Both share the gate-side house and the collection trench.
            if r1 <= r2 + 2:
                yield pattern, "two_blocks", r1
                yield pattern, "two_blocks_aligned", r1


def array_geometry(counts, module, row, mini, gap, angle, split, mode):
    xs = [
        j * (module.width_m + gap)
        + (j // mini.tables_per_block) * max(0, mini.walkway_width_m - gap)
        for j in range(max(counts))
    ]
    pitch = max(row.row_pitch_m, row.module_ground_depth_m + mini.walkway_width_m)
    if mode.startswith("two_blocks"):
        ys = [
            i * pitch if i < split else (i - split + (mode == "two_blocks")) * pitch
            for i in range(len(counts))
        ]
        shift = xs[counts[0] - 1] + module.width_m + mini.walkway_width_m
        xy = [
            (x + (shift if i >= split else 0), y) for i, y in enumerate(ys) for x in xs[: counts[i]]
        ]
    else:
        ys = [i * pitch for i in range(len(counts))]
        xy = [(x, y) for i, y in enumerate(ys) for x in xs[: counts[i]]]
    tables = [
        rotate(box(x, y, x + module.width_m, y + row.module_ground_depth_m), angle, origin=(0, 0))
        for x, y in xy
    ]
    return tables, xy, ys


def houses(tables, spec, compact):
    x0, y0, x1, y1 = unary_union(tables).bounds
    for side in ("south", "north", "west", "east"):
        # Gate is on the outside edge of the house, never across the array.
        angle, bearing, outward = {
            "south": (0, 180, np.array([0.0, -1.0])),
            "north": (180, 0, np.array([0.0, 1.0])),
            "west": (-90, 270, np.array([-1.0, 0.0])),
            "east": (90, 90, np.array([1.0, 0.0])),
        }[side]
        for quarter_turn in (0, 90):
            house_angle = angle + quarter_turn
            shape = rotate(
                box(-spec.width_m / 2, -spec.length_m / 2, spec.width_m / 2, spec.length_m / 2),
                house_angle,
                origin=(0, 0),
            )
            width, depth = shape.bounds[2] - shape.bounds[0], shape.bounds[3] - shape.bounds[1]
            for align in (0.0, 0.5, 1.0):
                if side in ("south", "north"):
                    cx = x0 + width / 2 + align * (x1 - x0 - width)
                    cy = (
                        y0 - max(spec.clearance_m, compact.house_array_gap_m) - depth / 2
                        if side == "south"
                        else y1 + max(spec.clearance_m, compact.house_array_gap_m) + depth / 2
                    )
                    half_depth = depth / 2
                else:
                    cy = y0 + depth / 2 + align * (y1 - y0 - depth)
                    cx = (
                        x0 - max(spec.clearance_m, compact.house_array_gap_m) - width / 2
                        if side == "west"
                        else x1 + max(spec.clearance_m, compact.house_array_gap_m) + width / 2
                    )
                    half_depth = width / 2
                footprint = translate(shape, cx, cy)
                door = Point(np.array([cx, cy]) + outward * half_depth)
                yield (
                    HouseCandidate(
                        footprint,
                        footprint.buffer(spec.clearance_m, join_style="mitre"),
                        door,
                        Point(np.asarray(door.coords[0]) + outward * 0.6),
                        None,
                        None,
                        house_angle,
                        bearing,
                    ),
                    outward,
                )


def gate_geometry(boundary, house, outward, mini):
    ray = LineString(
        [
            house.door,
            Point(np.asarray(house.door.coords[0]) + outward * mini.max_house_gate_distance_m),
        ]
    )
    point = ray.intersection(boundary.boundary)
    if (
        point.geom_type != "Point"
        or point.distance(house.footprint.centroid) > mini.max_house_gate_distance_m + EPS
    ):
        return None
    tangent = np.array([-outward[1], outward[0]])
    gate = LineString(
        [np.asarray(point.coords[0]) + tangent * sign * mini.gate_width_m / 2 for sign in (-1, 1)]
    )
    if boundary.boundary.buffer(1e-5).intersection(gate).length < mini.gate_width_m - 1e-4:
        return None
    return point, gate


def search_frame(
    land,
    buildable,
    site,
    road,
    forbidden,
    target,
    module,
    row,
    house_spec,
    mini,
    rules,
    options,
    compact,
    allowances,
    gap,
    angle,
):
    """Finite template/translation search. Rectangles plus <=8-corner stepped fences."""
    margin = (
        max(
            compact.fence_margin_m,
            rules.edge_setback_m,
            allowances.fence_setback_m,
            house_spec.clearance_m,
        )
        + allowances.perimeter_road_width_m
        + (allowances.drainage_width_m if allowances.perimeter_road_width_m else 0)
    )
    tolerant = land.buffer(EPS)
    shapely.prepare(tolerant)
    safe = buildable.buffer(EPS)
    shapely.prepare(safe)
    shapely.prepare(forbidden)
    access_obstacles = access_obstacle_index(forbidden)
    cable_inset = None
    if (
        not allowances.perimeter_road_width_m
        and mini.slope_pct is not None
        and mini.slope_pct > mini.drainage_trigger_slope_pct
        and mini.drainage_width_m
    ):
        # Keep the full maintenance path beside the downhill drain, not on its bank.
        cable_inset = max(
            min(1.0, mini.walkway_width_m),
            mini.drainage_width_m + mini.walkway_width_m / 2,
        )
    best = None
    access_cache = {}
    audit = {
        "templates_tested": 0,
        "placements_tested": 0,
        "rectangular_table_capacity": 0,
        "adaptive_triggered": False,
        "largest_east_west_rectangle_m2": 0.0,
        "rectangle_usable_land_waste_fraction": None,
    }
    if land.is_empty or buildable.is_empty:
        return None, audit
    # Minimum target is rounded up to a whole table. Extra installed power is never
    # added solely to improve the fence ratio.
    maximum = min(target, int(land.area / (module.width_m * row.module_ground_depth_m)))
    width = land.bounds[2] - land.bounds[0] - 2 * margin
    projected_width = module.width_m * abs(
        math.cos(math.radians(angle))
    ) + row.module_ground_depth_m * abs(math.sin(math.radians(angle)))
    max_columns = max(0, min(maximum, int((width + gap) / (projected_width + gap)) + 1))
    for count in range(maximum, 0, -1):
        if best is not None and count < len(best.tables):
            break
        for columns in range(1, min(count, max_columns) + 1):
            for counts, mode, split in patterns(count, columns, compact.allow_stepped):
                family = "two_blocks" if mode.startswith("two_blocks") else mode
                if compact.shape_mode not in ("auto", family):
                    continue
                base_tables, base_xy, _ys = array_geometry(
                    counts, module, row, mini, gap, angle, split, mode
                )
                for house, outward in houses(base_tables, house_spec, compact):
                    boundary = orthogonal_fence(
                        base_tables, house.footprint, margin, mode != "rectangle", angle
                    )
                    if boundary is None:
                        continue
                    audit["templates_tested"] += 1
                    if (
                        best is not None
                        and count == len(best.tables)
                        and boundary.length
                        > best.enclosure.length + best.house.track_line.length + 1e-4
                        and forbidden.intersection(boundary).is_empty
                    ):
                        continue
                    proposal_gate = gate_geometry(boundary, house, outward, mini)
                    if proposal_gate is None:
                        continue
                    positions = _positions(
                        boundary, land, compact.placement_samples, options.max_cells_per_grid
                    )
                    if not len(positions):
                        continue
                    coordinates = np.asarray(boundary.exterior.coords)
                    candidates = shapely.polygons(coordinates[None, :, :] + positions[:, None, :])
                    valid = shapely.covers(tolerant, candidates)
                    positions = positions[valid]
                    if not len(positions):
                        continue
                    gates = shapely.points(positions + np.asarray(proposal_gate[0].coords[0]))
                    order = np.argsort(shapely.distance(gates, road), kind="stable")
                    # Keep the translation search bounded and reproducible. A
                    # second spatial sample avoids checking only the road edge.
                    order = np.unique(
                        np.r_[
                            order[: compact.positions_per_template],
                            order[np.linspace(0, len(order) - 1, min(12, len(order))).astype(int)],
                        ]
                    )
                    order = sorted(order, key=lambda i: gates[i].distance(road))
                    template_routes = False
                    for idx in order:
                        dx, dy = positions[idx]
                        audit["placements_tested"] += 1

                        def move(g, dx=dx, dy=dy):
                            return translate(g, dx, dy)

                        placed_house = replace(
                            house,
                            footprint=move(house.footprint),
                            reservation=move(house.reservation),
                            door=move(house.door),
                            stage=move(house.stage),
                        )
                        if not safe.covers(placed_house.reservation):
                            continue
                        moved = [move(t) for t in base_tables]
                        selected = [i for i, t in enumerate(moved) if safe.covers(t)]
                        if not selected or (best is not None and len(selected) < len(best.tables)):
                            continue
                        tables = [moved[i] for i in selected]
                        fitted_boundary = orthogonal_fence(
                            tables, placed_house.footprint, margin, mode != "rectangle", angle
                        )
                        if fitted_boundary is None or not tolerant.covers(fitted_boundary):
                            continue
                        if (
                            best is not None
                            and len(selected) == len(best.tables)
                            and fitted_boundary.length
                            > best.enclosure.length + best.house.track_line.length + 1e-4
                        ):
                            continue
                        if fitted_boundary.boundary.intersection(forbidden).length > EPS:
                            continue
                        gate_result = gate_geometry(fitted_boundary, placed_house, outward, mini)
                        if gate_result is None:
                            continue
                        point, gategeom = gate_result
                        access_key = (round(point.x, 7), round(point.y, 7), *outward)
                        if access_key not in access_cache:
                            access_cache[access_key] = _straight_access(
                                point,
                                GeometryCollection(),
                                road,
                                forbidden,
                                site,
                                mini,
                                rules,
                                outward,
                                obstacle_index=access_obstacles,
                            )
                        access = access_cache[access_key]
                        if access is None:
                            continue
                        roadpoint, line, track = access
                        if line.intersection(fitted_boundary.buffer(-0.0001)).length > EPS:
                            access = _straight_access(
                                point,
                                fitted_boundary,
                                road,
                                forbidden,
                                site,
                                mini,
                                rules,
                                outward,
                                obstacle_index=access_obstacles,
                            )
                            if access is None:
                                continue
                            roadpoint, line, track = access
                        local_shift = rotate(Point(dx, dy), -angle, origin=(0, 0))
                        xy = [
                            (base_xy[i][0] + local_shift.x, base_xy[i][1] + local_shift.y)
                            for i in selected
                        ]
                        row_ys = sorted({y for _, y in xy})
                        local_obstacles = forbidden.intersection(
                            fitted_boundary.buffer(mini.walkway_width_m)
                        )
                        if len(selected) == len(base_tables) and local_obstacles.is_empty:
                            if template_routes is False:
                                template_routes = trench_routes(
                                    boundary,
                                    house,
                                    base_tables,
                                    _ys,
                                    mini.walkway_width_m,
                                    angle,
                                    fence_inset_m=cable_inset,
                                )
                            if template_routes is None:
                                break
                            routes = (
                                [move(c) for c in template_routes[0]],
                                move(template_routes[1]),
                                move(template_routes[2]),
                            )
                        else:
                            routes = trench_routes(
                                fitted_boundary,
                                placed_house,
                                tables,
                                row_ys,
                                mini.walkway_width_m,
                                angle,
                                local_obstacles,
                                fence_inset_m=cable_inset,
                            )
                        if routes is None:
                            continue
                        cables, trench, walkways = routes
                        if mode.startswith("two_blocks"):
                            split_index = sum(counts[:split])
                            left = [
                                rotate(moved[i], -angle, origin=(0, 0))
                                for i in selected
                                if i < split_index
                            ]
                            right = [
                                rotate(moved[i], -angle, origin=(0, 0))
                                for i in selected
                                if i >= split_index
                            ]
                            if left and right:
                                lb, rb = unary_union(left).bounds, unary_union(right).bounds
                                aisle = box(lb[2], min(lb[1], rb[1]), rb[0], max(lb[3], rb[3]))
                                aisle = (
                                    rotate(aisle, angle, origin=(0, 0))
                                    .intersection(fitted_boundary)
                                    .difference(
                                        unary_union(
                                            [placed_house.footprint, local_obstacles, *tables]
                                        )
                                    )
                                )
                                walkways = merge_walkways(walkways, aisle)
                        score = (
                            -len(tables),
                            round(fitted_boundary.length + line.length, 4),
                            round(trench.length, 4),
                            round(fitted_boundary.area, 4),
                            round(line.length, 4),
                        )
                        if mode == "rectangle":
                            audit["rectangular_table_capacity"] = max(
                                audit["rectangular_table_capacity"], len(tables)
                            )
                        if best is not None and score >= best.score:
                            if len(selected) == len(base_tables) and local_obstacles.is_empty:
                                break
                            continue
                        placed_house = replace(
                            placed_house, track_line=line, track=track.difference(fitted_boundary)
                        )
                        fence = fitted_boundary.boundary.difference(
                            gategeom.buffer(1e-5, cap_style="flat")
                        )
                        gate = Gate(point, placed_house.door, roadpoint, gategeom, fence)
                        inner = fitted_boundary.buffer(-compact.fence_margin_m, join_style="mitre")
                        perimeter = (
                            inner.difference(
                                inner.buffer(-allowances.perimeter_road_width_m, join_style="mitre")
                            )
                            if allowances.perimeter_road_width_m
                            else GeometryCollection()
                        )
                        drainage = GeometryCollection()
                        if allowances.perimeter_road_width_m and allowances.drainage_width_m:
                            core = inner.buffer(
                                -allowances.perimeter_road_width_m, join_style="mitre"
                            )
                            drainage = core.difference(
                                core.buffer(-allowances.drainage_width_m, join_style="mitre")
                            )
                        elif (
                            mini.slope_pct is not None
                            and mini.slope_pct > mini.drainage_trigger_slope_pct
                            and mini.drainage_width_m
                        ):
                            direction = np.array(
                                [
                                    math.sin(math.radians(mini.downhill_bearing_deg)),
                                    math.cos(math.radians(mini.downhill_bearing_deg)),
                                ]
                            )
                            edges = [
                                LineString([a, b])
                                for a, b in zip(
                                    fitted_boundary.exterior.coords[:-1],
                                    fitted_boundary.exterior.coords[1:],
                                    strict=False,
                                )
                            ]
                            edge = max(
                                edges,
                                key=lambda e: np.dot(np.asarray(e.centroid.coords[0]), direction),
                            )
                            drainage = edge.buffer(
                                mini.drainage_width_m, cap_style="flat"
                            ).intersection(fitted_boundary)
                        if (
                            unary_union([*tables, placed_house.footprint])
                            .intersection(unary_union([drainage, perimeter]))
                            .area
                            > EPS
                            or unary_union([drainage, perimeter]).intersection(forbidden).area > EPS
                        ):
                            continue
                        best = CompactLayout(
                            fitted_boundary,
                            placed_house,
                            gate,
                            tables,
                            xy,
                            cables,
                            trench,
                            walkways.difference(perimeter).difference(drainage),
                            perimeter,
                            drainage,
                            len(row_ys),
                            len({round(x, 4) for x, _ in xy}),
                            mode,
                            score,
                        )
                        best.block_ids = [
                            int(mode.startswith("two_blocks") and i >= sum(counts[:split]))
                            for i in selected
                        ]
                        best.block_count = len(set(best.block_ids))
                        best.panel_angle_deg = angle
                        # Translation-independent optimum for an uncut pattern;
                        # following positions cannot improve its fence/trench.
                        if len(selected) == len(base_tables):
                            break
    audit["adaptive_triggered"] = bool(best and best.shape != "rectangle")
    return best, audit


def search_road_aligned(
    land,
    buildable,
    site,
    road,
    forbidden,
    target,
    module,
    row,
    house_spec,
    mini,
    rules,
    options,
    compact,
    allowances,
    gap,
    latitude,
    columns=20,
    target_kwp=None,
):
    from .contour import search_contours
    from .refinement import fill_segments, move_house

    road_theta = road_axis(road, site)
    equator = 0.0 if latitude < 0 else 180.0
    orientations = [
        ("north", 0.0, 0.0),
        ("road_north", road_theta, 0.0),
        (
            "road_rotated",
            road_theta,
            float(
                np.clip(
                    road_theta,
                    -compact.max_azimuth_deviation_deg,
                    compact.max_azimuth_deviation_deg,
                )
            ),
        ),
    ]
    if compact.orientation_mode != "auto":
        orientations = [o for o in orientations if o[0] == compact.orientation_mode]
    choices, reports, seen = [], [], set()
    for mode, theta, alpha in orientations:
        if abs(alpha) > compact.max_azimuth_deviation_deg + EPS or (theta, alpha) in seen:
            continue
        seen.add((theta, alpha))
        args = [rotate(g, -theta, origin=(0, 0)) for g in (land, buildable, site, road, forbidden)]
        local_mini = (
            replace(mini, downhill_bearing_deg=(mini.downhill_bearing_deg + theta) % 360)
            if mini.downhill_bearing_deg is not None
            else mini
        )
        found, audit = search_frame(
            *args,
            target,
            module,
            row,
            house_spec,
            local_mini,
            rules,
            options,
            compact,
            allowances,
            gap,
            alpha - theta,
        )
        if found:
            # The same row rules are used for every orientation and shape.
            found = fill_segments(
                found,
                args[1],
                args[4],
                module,
                row,
                local_mini,
                compact,
                gap,
                columns,
                target_kwp or target * module.power_kwp,
                rules.module_gap_m,
            )
        # When uniform templates fall short, search the actual land contour with
        # independent row segments, including the inward corner of an L fence.
        if (
            compact.adapt_table_width
            and target >= 8
            and (
                found is None or sum(found.table_powers) < (target_kwp or target * module.power_kwp)
            )
            and not allowances.perimeter_road_width_m
            and (mini.slope_pct is None or mini.slope_pct <= mini.drainage_trigger_slope_pct)
        ):
            alternative, tested = search_contours(
                *args,
                module,
                row,
                house_spec,
                local_mini,
                rules,
                compact,
                alpha - theta,
                columns,
                target_kwp or target * module.power_kwp,
                gap,
            )
            audit["contour_row_phases_tested"] = tested
            if alternative and (
                found is None or sum(alternative.table_powers) > sum(found.table_powers) + EPS
            ):
                found = alternative
        if found:
            found, tested = move_house(
                found, args[1], args[2], args[3], args[4], house_spec, local_mini, rules, compact
            )
            audit["house_positions_tested"] = tested
        azimuth = (equator - alpha) % 360
        ratio = yield_ratio(latitude, row.tilt_deg, azimuth)
        power = sum(found.table_powers) if found else 0
        perimeter = found.enclosure.length if found else 0
        report = {
            "mode": mode,
            "fence_angle_deg": theta,
            "azimuth_deg": azimuth,
            "row_angle_deg": alpha,
            "yield_loss_pct": 100 * (1 - ratio),
            "fitted_kwp": power,
            "fence_perimeter_m": perimeter,
            "fenced_area_m2": found.enclosure.area if found else 0,
            "density_w_m2": power * 1000 / found.enclosure.area if found else 0,
            "access_track_length_m": found.house.track_line.length if found else None,
            "trench_length_m": found.trench.length if found else None,
            "effective_kwp_per_fence_m": power * ratio / perimeter if perimeter else 0,
            "shape": found.shape if found else None,
            "search": audit,
        }
        reports.append(report)
        if found:
            # Rotation must earn its yield loss back in kWp per fence metre.
            score = (
                power >= (target_kwp or target * module.power_kwp) - EPS,
                power * ratio / perimeter,
                -found.house.track_line.length,
                -found.trench.length,
            )
            choices.append((score, found, theta, alpha, report))
    meta = {
        "orientation_candidates": reports,
        "placements_tested": sum(r["search"]["placements_tested"] for r in reports),
        "templates_tested": sum(r["search"]["templates_tested"] for r in reports),
        "rectangular_table_capacity": max(
            (r["search"]["rectangular_table_capacity"] for r in reports), default=0
        ),
        "largest_east_west_rectangle_m2": 0.0,
        "adaptive_triggered": False,
        "row_fill_phase_m": 0.5,
    }
    if not choices:
        return None, meta
    _, best, theta, alpha, selected = max(choices, key=lambda c: c[0])

    def to_world(g):
        return rotate(g, theta, origin=(0, 0))

    house = best.house
    best.house = replace(
        house,
        footprint=to_world(house.footprint),
        reservation=to_world(house.reservation),
        door=to_world(house.door),
        stage=to_world(house.stage),
        track_line=to_world(house.track_line),
        track=to_world(house.track),
        angle_deg=house.angle_deg + theta,
        bearing_deg=(house.bearing_deg - theta) % 360,
    )
    gate = best.gate
    best.gate = Gate(
        *(to_world(g) for g in (gate.point, gate.anchor, gate.roadpoint, gate.geometry, gate.fence))
    )
    for attr in ("enclosure", "trench", "walkways", "perimeter", "drainage"):
        setattr(best, attr, to_world(getattr(best, attr)))
    best.tables = [to_world(t) for t in best.tables]
    best.cables = [to_world(c) for c in best.cables]
    best.panel_angle_deg, best.fence_angle_deg = alpha, theta
    best.azimuth_deg, best.yield_loss_pct = selected["azimuth_deg"], selected["yield_loss_pct"]
    best.effective_kwp_per_fence_m = selected["effective_kwp_per_fence_m"]
    meta.update(
        adaptive_triggered=best.shape != "rectangle",
        selected_orientation=selected,
        fence_axis_rotation_deg=theta,
        azimuth_selection_basis="Meet target first, then greatest yield-adjusted kWp per closed fence metre; north baseline always compared in auto mode",
    )
    return best, meta
