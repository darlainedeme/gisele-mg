"""Compact east-west blocks, fitted fences and walkway/fence-line DC trenches."""

from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely.affinity import rotate, translate
from shapely.geometry import GeometryCollection, LineString, Point, box
from shapely.ops import nearest_points, unary_union

from .civil import Gate, HouseCandidate
from .enclosure import enclosure_candidates
from .geometry import EPS, polygons
from .models import SearchLimitError


@dataclass
class CompactLayout:
    enclosure: object
    house: object
    gate: object
    tables: list
    xy: list
    cables: list
    trench: object
    walkways: object
    perimeter: object
    drainage: object
    rows: int
    columns: int
    shape: str
    score: tuple
    block_count: int = 1
    panel_angle_deg: float = 0.0
    fence_angle_deg: float = 0.0
    azimuth_deg: float = 0.0
    yield_loss_pct: float = 0.0
    effective_kwp_per_fence_m: float = 0.0
    block_ids: list = field(default_factory=list)
    table_columns: list = field(default_factory=list)
    table_powers: list = field(default_factory=list)


def corner_angles(polygon):
    vertices = np.asarray(polygon.exterior.coords[:-1])
    angles = []
    for i, vertex in enumerate(vertices):
        a, b = vertices[i - 1] - vertex, vertices[(i + 1) % len(vertices)] - vertex
        angles.append(
            math.degrees(
                math.acos(np.clip(np.dot(a, b) / np.linalg.norm(a) / np.linalg.norm(b), -1, 1))
            )
        )
    return angles


def _lines(geometry):
    if geometry.geom_type == "LineString":
        return [geometry]
    return [line for part in getattr(geometry, "geoms", []) for line in _lines(part)]


def trench_routes(
    enclosure,
    house,
    tables,
    row_ys,
    walkway_width,
    table_angle=0.0,
    obstacles=None,
    fence_inset_m=None,
):
    """Fence ring, row aisles, clear cross aisles and short table-edge leads.

    Dijkstra operates on the noded corridor centre-lines, never in free space.
    Each route ends at a table edge. The union is the excavated trench length.
    """
    distance_from_fence = min(1.0, walkway_width) if fence_inset_m is None else fence_inset_m
    inset = enclosure.buffer(-distance_from_fence, join_style="mitre")
    if inset.is_empty or inset.geom_type != "Polygon":
        return None
    ring = inset.boundary
    panel_frame = rotate(enclosure, -table_angle, origin=(0, 0))
    x0, y0, x1, y1 = panel_frame.bounds
    local_tables = [rotate(t, -table_angle, origin=(0, 0)) for t in tables]
    aisles = [
        rotate(
            LineString([(x0, y - walkway_width / 2), (x1, y - walkway_width / 2)]),
            table_angle,
            origin=(0, 0),
        ).intersection(inset)
        for y in row_ys
    ]
    assets = unary_union([house.footprint, *tables])
    obstacles = GeometryCollection() if obstacles is None else obstacles
    spine_xs = sorted(
        {
            round(x + sign * walkway_width / 2, 6)
            for t in local_tables
            for x, sign in ((t.bounds[0], -1), (t.bounds[2], 1))
        }
    )
    spine_clearance = unary_union([assets, obstacles]).buffer(
        walkway_width / 2 - 1e-5, join_style="mitre"
    )
    spines = [
        rotate(LineString([(x, y0), (x, y1)]), table_angle, origin=(0, 0))
        .intersection(inset)
        .difference(spine_clearance)
        for x in spine_xs
    ]
    detours = obstacles.buffer(walkway_width / 2, join_style="mitre").boundary.intersection(inset)
    corridors = unary_union([ring, *aisles, *spines, detours]).difference(
        unary_union([assets, obstacles]).buffer(0.00001, join_style="mitre")
    )
    # Connect to the closest clear maintenance corridor, which may be a row
    # aisle beside the house rather than a detour out to the fence ring.
    services = []
    blocked = unary_union([*tables, obstacles]).buffer(-0.00001)
    for corridor in _lines(corridors):
        hp, cp = nearest_points(house.footprint, corridor)
        lead = LineString([hp, cp])
        if inset.buffer(EPS).covers(lead) and lead.intersection(blocked).length < EPS:
            services.append((lead.length, hp, lead))
    if not services:
        return None
    _, house_port, service = min(services, key=lambda item: item[0])
    # A table can terminate at either end or the centre of its lower edge.
    # String wiring along the rack is not excavated trench. The selected endpoint
    # and every routed circuit are exported, rather than charging half a table
    # width of unnecessary excavation to a fixed centre terminal.
    local_port_groups = [
        [Point(x, t.bounds[1]) for x in (t.bounds[0], (t.bounds[0] + t.bounds[2]) / 2, t.bounds[2])]
        for t in local_tables
    ]
    local_ports = [p for group in local_port_groups for p in group]
    ports = [rotate(p, table_angle, origin=(0, 0)) for p in local_ports]
    leads = [
        rotate(
            LineString([port, Point(port.x, port.y - walkway_width / 2)]),
            table_angle,
            origin=(0, 0),
        )
        for port in local_ports
    ]
    network = shapely.union_all([corridors, service, *leads], grid_size=0.000001)
    graph = {}

    def key(c):
        return tuple(round(v, 6) for v in c)

    for line in _lines(network):
        for a, b in itertools.pairwise(line.coords):
            ka, kb = key(a), key(b)
            distance = math.dist(ka, kb)
            if distance:
                graph.setdefault(ka, {})[kb] = distance
                graph.setdefault(kb, {})[ka] = distance
    start = key(house_port.coords[0])
    if start not in graph:
        return None
    # Grow one shared collection tree. Each next terminal attaches to the
    # existing trench by its shortest corridor path (deterministic Steiner proxy).
    groups = [{key(p.coords[0]) for p in ports[i : i + 3]} for i in range(0, len(ports), 3)]
    selected_ports = {}
    tree_nodes = {start}
    tree_edges = []
    while len(selected_ports) < len(groups):
        for i, group in enumerate(groups):
            if i not in selected_ports and group & tree_nodes:
                selected_ports[i] = min(group & tree_nodes)
        if len(selected_ports) == len(groups):
            break
        terminals = {
            node: i for i, group in enumerate(groups) if i not in selected_ports for node in group
        }
        distance = dict.fromkeys(tree_nodes, 0.0)
        parent = {}
        queue = [(0.0, node) for node in sorted(tree_nodes)]
        heapq.heapify(queue)
        end = None
        while queue:
            current, node = heapq.heappop(queue)
            if current > distance[node]:
                continue
            if node in terminals:
                end = node
                selected_ports[terminals[node]] = node
                break
            for neighbor, length in graph[node].items():
                candidate = current + length
                if candidate < distance.get(neighbor, math.inf):
                    distance[neighbor], parent[neighbor] = candidate, node
                    heapq.heappush(queue, (candidate, neighbor))
        if end is None:
            return None
        while end not in tree_nodes:
            previous = parent[end]
            tree_edges.append((previous, end))
            tree_nodes.add(end)
            end = previous
    tree_graph = {}
    for a, b in tree_edges:
        tree_graph.setdefault(a, {})[b] = math.dist(a, b)
        tree_graph.setdefault(b, {})[a] = math.dist(a, b)
    graph = tree_graph
    distance, parent, queue = {start: 0.0}, {}, [(0.0, start)]
    while queue:
        current, node = heapq.heappop(queue)
        if current > distance[node]:
            continue
        for neighbor, length in graph.get(node, {}).items():
            candidate = current + length
            if candidate < distance.get(neighbor, math.inf):
                distance[neighbor], parent[neighbor] = candidate, node
                heapq.heappush(queue, (candidate, neighbor))
    routes = []
    blocked_interiors = unary_union([assets, obstacles]).buffer(-0.00001)
    for index in range(len(groups)):
        end = selected_ports[index]
        if end not in distance:
            return None
        points = [end]
        while points[-1] != start:
            points.append(parent[points[-1]])
        route = LineString(points[::-1])
        if route.intersection(blocked_interiors).length > 0.0001:
            return None
        routes.append(route)
    trench = unary_union(routes)
    walkways = (
        unary_union(
            [
                corridors.buffer(walkway_width / 2, cap_style="flat", join_style="mitre"),
                service.buffer(walkway_width / 2, cap_style="flat"),
                *[lead.buffer(walkway_width / 2, cap_style="flat") for lead in leads],
            ]
        )
        .intersection(enclosure)
        .difference(unary_union([assets, obstacles]))
    )
    return routes, trench, walkways


def _templates(count, columns, table_module, row, spec, mini, compact, margin, convex):
    rows = math.ceil(count / columns)
    per_row, remainder = divmod(count, rows)
    row_counts = [per_row + (index < remainder) for index in range(rows)]
    if max(row_counts) != columns:
        return
    # Balanced, left-aligned rows differ by at most one complete table. No internal holes.
    gap = getattr(table_module, "layout_table_gap_m", 0.4)
    xs = [
        j * (table_module.width_m + gap)
        + (j // mini.tables_per_block) * max(0, mini.walkway_width_m - gap)
        for j in range(columns)
    ]
    pitch = max(row.row_pitch_m, row.module_ground_depth_m + mini.walkway_width_m)
    ys = [i * pitch for i in range(rows)]
    xy = [(x, y) for index, y in enumerate(ys) for x in xs[: row_counts[index]]]
    tables = [box(x, y, x + table_module.width_m, y + row.module_ground_depth_m) for x, y in xy]
    array = unary_union(tables)
    x0, y0, x1, y1 = array.bounds
    directions = [
        ("south", 0, 180, np.array([0.0, -1.0])),
        ("north", 180, 0, np.array([0.0, 1.0])),
        ("west", -90, 270, np.array([-1.0, 0.0])),
        ("east", 90, 90, np.array([1.0, 0.0])),
    ]
    for side, *_ in directions:
        for _, angle, bearing, outward in directions:
            local_house = rotate(
                box(-spec.width_m / 2, -spec.length_m / 2, spec.width_m / 2, spec.length_m / 2),
                angle,
                origin=(0, 0),
            )
            hx0, hy0, hx1, hy1 = local_house.bounds
            width, height = hx1 - hx0, hy1 - hy0
            for align in (0.0, 0.5, 1.0):
                if side in ("north", "south"):
                    cx = x0 + width / 2 + align * (x1 - x0 - width)
                    cy = (
                        y0 - max(compact.house_array_gap_m, spec.clearance_m) - height / 2
                        if side == "south"
                        else y1 + max(compact.house_array_gap_m, spec.clearance_m) + height / 2
                    )
                else:
                    cy = y0 + height / 2 + align * (y1 - y0 - height)
                    cx = (
                        x0 - max(compact.house_array_gap_m, spec.clearance_m) - width / 2
                        if side == "west"
                        else x1 + max(compact.house_array_gap_m, spec.clearance_m) + width / 2
                    )
                footprint = translate(local_house, cx, cy)
                assets = unary_union([array, footprint])
                boundary = (
                    assets.convex_hull.buffer(margin, join_style="mitre")
                    if convex
                    else box(*assets.bounds).buffer(margin, join_style="mitre")
                )
                if (
                    len(boundary.exterior.coords) > 7
                    or min(corner_angles(boundary)) < compact.minimum_corner_angle_deg - 0.00001
                ):
                    continue
                door = Point(np.array([cx, cy]) + outward * spec.length_m / 2)
                ray = LineString([door, Point(np.asarray(door.coords[0]) + outward * (margin + 1))])
                intersection = ray.intersection(boundary.boundary)
                if intersection.geom_type != "Point":
                    continue
                gatepoint = intersection
                if footprint.centroid.distance(gatepoint) > mini.max_house_gate_distance_m + EPS:
                    continue
                tangent = np.array([-outward[1], outward[0]])
                gategeom = LineString(
                    [
                        np.asarray(gatepoint.coords[0]) + tangent * sign * mini.gate_width_m / 2
                        for sign in (-1, 1)
                    ]
                )
                if (
                    boundary.boundary.buffer(0.00001).intersection(gategeom).length
                    < mini.gate_width_m - 0.0001
                ):
                    continue
                house = HouseCandidate(
                    footprint,
                    footprint.buffer(spec.clearance_m, join_style="mitre"),
                    door,
                    Point(np.asarray(door.coords[0]) + outward * 0.6),
                    None,
                    None,
                    angle,
                    bearing,
                )
                yield boundary, house, gatepoint, gategeom, outward, tables, xy, ys, rows, columns


def _positions(boundary, usable, samples, max_cells=250_000):
    ux0, uy0, ux1, uy1 = usable.bounds
    x0, y0, x1, y1 = boundary.bounds
    if x1 - x0 > ux1 - ux0 + EPS or y1 - y0 > uy1 - uy0 + EPS:
        return np.empty((0, 2))
    coordinates = shapely.get_coordinates(usable)
    # Pixel polygons can have thousands of vertices. Sample their edge anchors
    # deterministically rather than taking the unbounded Cartesian product.
    if len(coordinates) > samples * 4:
        coordinates = coordinates[np.linspace(0, len(coordinates) - 1, samples * 4).astype(int)]
    xs = np.unique(
        np.r_[
            np.linspace(ux0 - x0, ux1 - x1, samples), coordinates[:, 0] - x0, coordinates[:, 0] - x1
        ]
    )
    ys = np.unique(
        np.r_[
            np.linspace(uy0 - y0, uy1 - y1, samples), coordinates[:, 1] - y0, coordinates[:, 1] - y1
        ]
    )
    xs = xs[(xs >= ux0 - x0 - EPS) & (xs <= ux1 - x1 + EPS)]
    ys = ys[(ys >= uy0 - y0 - EPS) & (ys <= uy1 - y1 + EPS)]
    if len(xs) * len(ys) > max_cells:
        raise SearchLimitError("Compact placement grid exceeds max_cells_per_grid.")
    xx, yy = np.meshgrid(xs, ys)
    return np.column_stack([xx.ravel(), yy.ravel()])


def access_obstacle_index(forbidden, cell_size=40):
    """Index exact disjoint pieces, including large connected canopy polygons.

    Pixel masks often join many crowns into one enormous polygon. Cutting that
    polygon into metric cells bounds intersection work without simplifying it.
    """
    pieces = []
    for part in polygons(forbidden):
        x0, y0, x1, y1 = part.bounds
        if max(x1 - x0, y1 - y0) <= cell_size:
            pieces.append(part)
            continue
        cells = [
            box(x, y, x + cell_size, y + cell_size)
            for x in np.arange(x0, x1, cell_size)
            for y in np.arange(y0, y1, cell_size)
        ]
        for cell in shapely.intersection(cells, part):
            pieces.extend(polygons(cell))
    return shapely.STRtree(pieces)


def _straight_access(
    point, boundary, road, forbidden, site, mini, rules, outward, obstacle_index=None
):
    """Try the nearest point and straight approaches inside the gate opening cone."""

    def check(roadpoint):
        vector = np.asarray(roadpoint.coords[0]) - np.asarray(point.coords[0])
        if (
            np.linalg.norm(vector) < EPS
            or np.dot(vector / np.linalg.norm(vector), outward)
            < rules.track_width_m / mini.gate_width_m - EPS
        ):
            return None
        line = LineString([roadpoint, point])
        track = line.buffer(rules.track_width_m / 2, cap_style="flat", join_style="mitre")
        if line.difference(site).length > rules.max_offsite_track_m + EPS:
            return None
        if obstacle_index is None:
            overlap = track.intersection(forbidden).area if forbidden.intersects(track) else 0
        else:
            # The index contains disjoint parts of the same union. Their summed
            # overlap is identical, without intersecting every distant crown.
            hits = obstacle_index.query(track, predicate="intersects")
            overlap = float(
                shapely.area(
                    shapely.intersection(obstacle_index.geometries.take(hits), track)
                ).sum()
            )
        if overlap > EPS:
            return None
        if line.intersection(boundary.buffer(-0.0001)).length > EPS:
            return None
        return roadpoint, line, track

    nearest = check(nearest_points(point, road)[1])
    if nearest is not None:
        return nearest
    choices = []
    x0, y0, x1, y1 = road.bounds
    reach = (
        max(
            math.hypot(x - point.x, y - point.y)
            for x, y in ((x0, y0), (x0, y1), (x1, y0), (x1, y1))
        )
        + road.length
        + 1
    )
    half_angle = math.acos(min(1.0, rules.track_width_m / mini.gate_width_m))
    for angle in np.linspace(-half_angle, half_angle, 7):
        direction = np.array(
            [
                outward[0] * math.cos(angle) - outward[1] * math.sin(angle),
                outward[0] * math.sin(angle) + outward[1] * math.cos(angle),
            ]
        )
        hit = LineString(
            [point, Point(np.asarray(point.coords[0]) + direction * reach)]
        ).intersection(road)
        choices.extend(
            [hit]
            if hit.geom_type == "Point"
            else [g for g in getattr(hit, "geoms", []) if g.geom_type == "Point"]
        )
    for roadpoint in sorted(choices, key=lambda p: p.distance(point)):
        found = check(roadpoint)
        if found is not None:
            return found
    return None


def search_compact(
    usable,
    site,
    road,
    forbidden,
    target_tables,
    table_module,
    row,
    house_spec,
    mini,
    rules,
    options,
    compact,
    allowances,
    table_gap_m,
):
    """Rectangle first; when capacity is insufficient and land waste >20%, try convex."""
    rectangles = enclosure_candidates(usable, options, angles_override=[0.0])
    rectangle_area = rectangles[0].geometry.area if rectangles else 0.0
    waste = 1 - rectangle_area / usable.area if usable.area else 1.0
    audit = {
        "largest_east_west_rectangle_m2": rectangle_area,
        "rectangle_usable_land_waste_fraction": waste,
        "adaptive_triggered": False,
        "placements_tested": 0,
        "templates_tested": 0,
        "rectangular_table_capacity": 0,
    }
    if not usable.area:
        return None, audit
    max_count = min(
        target_tables, int(usable.area / (table_module.width_m * row.module_ground_depth_m))
    )
    if max_count > 4000:
        raise SearchLimitError(
            "Compact block search exceeds 4000 tables; split the study or reduce the target."
        )
    tolerant = usable.buffer(EPS)
    shapely.prepare(tolerant)
    best = None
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
    # A simple envelope object carries the gap without changing the public ModuleSpec.
    from types import SimpleNamespace

    envelope = SimpleNamespace(width_m=table_module.width_m, layout_table_gap_m=table_gap_m)
    for convex in (False, True):
        if convex:
            if best is not None and len(best.tables) >= target_tables:
                break
            if waste <= compact.adaptive_waste_fraction:
                break
            audit["adaptive_triggered"] = True
        lower = len(best.tables) if best else 1
        for count in range(max_count, lower - 1, -1):
            found_count = False
            max_columns = min(
                count,
                int(
                    (usable.bounds[2] - usable.bounds[0] - 2 * margin + table_gap_m)
                    / (table_module.width_m + table_gap_m)
                ),
            )
            for columns in range(1, max_columns + 1):
                for (
                    boundary,
                    house,
                    gatepoint,
                    gategeom,
                    outward,
                    tables,
                    xy,
                    ys,
                    rows,
                    cols,
                ) in _templates(
                    count, columns, envelope, row, house_spec, mini, compact, margin, convex
                ):
                    audit["templates_tested"] += 1
                    if (
                        best is not None
                        and count == len(best.tables)
                        and boundary.area > best.enclosure.area + 0.001
                    ):
                        continue
                    positions = _positions(boundary, usable, compact.placement_samples)
                    if len(positions) > options.max_cells_per_grid:
                        raise SearchLimitError("Compact placement grid exceeds max_cells_per_grid.")
                    if not len(positions):
                        continue
                    coordinates = np.asarray(boundary.exterior.coords)
                    candidates = shapely.polygons(coordinates[None, :, :] + positions[:, None, :])
                    valid = shapely.covers(tolerant, candidates)
                    positions = positions[valid]
                    if not len(positions):
                        continue
                    gates = shapely.points(positions + np.asarray(gatepoint.coords[0]))
                    order = np.argsort(shapely.distance(gates, road), kind="stable")
                    local_routes = None
                    for idx in order:
                        dx, dy = positions[idx]
                        audit["placements_tested"] += 1
                        point = translate(gatepoint, dx, dy)
                        world_boundary = translate(boundary, dx, dy)
                        access = _straight_access(
                            point, world_boundary, road, forbidden, site, mini, rules, outward
                        )
                        if access is None:
                            continue
                        roadpoint, line, track = access
                        if local_routes is None:
                            local_routes = trench_routes(
                                boundary, house, tables, ys, mini.walkway_width_m
                            )
                        if local_routes is None:
                            break
                        cables, trench, walkways = local_routes
                        shape = "convex" if convex else "rectangle"
                        score = (
                            -count,
                            round(boundary.area, 4),
                            round(trench.length, 4),
                            round(line.length, 4),
                        )
                        found_count = True
                        if best is not None and score >= best.score:
                            break

                        def move(g, dx=dx, dy=dy):
                            return translate(g, dx, dy)

                        world_house = HouseCandidate(
                            move(house.footprint),
                            move(house.reservation),
                            move(house.door),
                            move(house.stage),
                            line,
                            track.difference(world_boundary),
                            house.angle_deg,
                            house.bearing_deg,
                        )
                        world_gate_geom = move(gategeom)
                        fence = world_boundary.boundary.difference(
                            world_gate_geom.buffer(0.00001, cap_style="flat")
                        )
                        gate = Gate(point, world_house.door, roadpoint, world_gate_geom, fence)
                        inner = world_boundary.buffer(-compact.fence_margin_m, join_style="mitre")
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
                                for a, b in itertools.pairwise(world_boundary.exterior.coords)
                            ]
                            edge = max(
                                edges,
                                key=lambda e: np.dot(np.asarray(e.centroid.coords[0]), direction),
                            )
                            drainage = edge.buffer(
                                mini.drainage_width_m, cap_style="flat"
                            ).intersection(world_boundary)
                        best = CompactLayout(
                            world_boundary,
                            world_house,
                            gate,
                            [move(t) for t in tables],
                            [(x + dx, y + dy) for x, y in xy],
                            [move(c) for c in cables],
                            move(trench),
                            move(walkways).difference(perimeter).difference(drainage),
                            perimeter,
                            drainage,
                            rows,
                            cols,
                            shape,
                            score,
                        )
                        break
            if found_count:
                break
        if not convex:
            audit["rectangular_table_capacity"] = len(best.tables) if best else 0
    return best, audit


def expansion_reserve(usable, enclosure, count, table_module, row, compact):
    if count <= 0:
        return GeometryCollection()
    available = usable.difference(enclosure.buffer(compact.expansion_gap_m, join_style="mitre"))
    candidates = []
    for columns in range(1, count + 1):
        rows = math.ceil(count / columns)
        width = columns * table_module.width_m + (columns - 1) + 2 * compact.fence_margin_m
        height = (
            (rows - 1) * row.row_pitch_m + row.module_ground_depth_m + 2 * compact.fence_margin_m
        )
        boundary = box(0, 0, width, height)
        for dx, dy in _positions(boundary, available, compact.placement_samples):
            proposal = translate(boundary, dx, dy)
            if available.buffer(EPS).covers(proposal):
                candidates.append((proposal.area, proposal.distance(enclosure), proposal))
    return min(candidates, key=lambda c: c[:2])[2] if candidates else GeometryCollection()
