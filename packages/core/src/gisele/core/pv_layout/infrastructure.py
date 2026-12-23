"""Finite power-house placement search and visibility-graph access routing."""

from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass

import numpy as np
from shapely.affinity import rotate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points, unary_union

from .geometry import EPS, edge_angles, polygons
from .models import PowerHouseSpec, SearchLimitError, SearchOptions, SpacingRules


@dataclass
class Infrastructure:
    house: BaseGeometry
    house_reservation: BaseGeometry
    centerline: BaseGeometry
    track: BaseGeometry
    track_reservation: BaseGeometry
    house_candidates_tested: int


def shortest_path(
    domain: BaseGeometry, start: Point, end: Point, max_vertices: int
) -> LineString | None:
    """Shortest polygonal path within a single component, with holes respected."""
    component = next(
        (p for p in polygons(domain) if p.buffer(EPS).covers(start) and p.buffer(EPS).covers(end)),
        None,
    )
    if component is None:
        return None
    tolerance_domain = component.buffer(EPS)
    direct = LineString([start, end])
    if tolerance_domain.covers(direct):
        return direct
    vertices = [start.coords[0], end.coords[0]]
    for ring in [component.exterior, *component.interiors]:
        vertices.extend(list(ring.coords)[:-1])
    vertices = list(dict.fromkeys(vertices))
    if len(vertices) > max_vertices:
        raise SearchLimitError(
            "Access visibility graph exceeds max_visibility_vertices; "
            "simplify the input geometry or increase the search limit."
        )
    # Indices 0 and 1 remain start/end unless they coincide (handled by direct path).
    adjacency: list[list[tuple[int, float]]] = [[] for _ in vertices]
    for i, a in enumerate(vertices):
        for j in range(i + 1, len(vertices)):
            line = LineString([a, vertices[j]])
            if tolerance_domain.covers(line):
                adjacency[i].append((j, line.length))
                adjacency[j].append((i, line.length))
    distance = [math.inf] * len(vertices)
    distance[0] = 0
    previous = [-1] * len(vertices)
    queue = [(0.0, 0)]
    while queue:
        cost, node = heapq.heappop(queue)
        if cost != distance[node]:
            continue
        if node == 1:
            indices = [1]
            while indices[-1] != 0:
                indices.append(previous[indices[-1]])
            return LineString([vertices[i] for i in reversed(indices)])
        for neighbor, length in adjacency[node]:
            candidate = cost + length
            if candidate < distance[neighbor]:
                distance[neighbor] = candidate
                previous[neighbor] = node
                heapq.heappush(queue, (candidate, neighbor))
    return None


def _house_candidates(
    buildable: BaseGeometry, road: BaseGeometry, spec: PowerHouseSpec, search: SearchOptions
) -> list[tuple[Polygon, Polygon]]:
    candidates = []
    seen = set()
    # Rotate both ways so either dimension can follow a narrow parcel.
    angles = sorted(
        {
            0.0,
            90.0,
            *edge_angles(buildable, 8),
            *((a + 90) % 180 for a in edge_angles(buildable, 8)),
        }
    )
    for angle in angles:
        aligned = rotate(buildable, -angle, origin=(0, 0))
        aligned_road = rotate(road, -angle, origin=(0, 0))
        for part in polygons(aligned):
            minx, miny, maxx, maxy = part.bounds
            c = spec.clearance_m
            lowx, highx = minx + c, maxx - c - spec.width_m
            lowy, highy = miny + c, maxy - c - spec.length_m
            if highx < lowx - EPS or highy < lowy - EPS:
                continue
            closest = nearest_points(part, aligned_road)[0]
            xs = np.unique(
                np.r_[
                    np.linspace(lowx, max(lowx, highx), search.house_grid_samples),
                    np.clip(closest.x - spec.width_m / 2, lowx, max(lowx, highx)),
                ]
            )
            ys = np.unique(
                np.r_[
                    np.linspace(lowy, max(lowy, highy), search.house_grid_samples),
                    np.clip(closest.y - spec.length_m / 2, lowy, max(lowy, highy)),
                ]
            )
            for x in xs:
                for y in ys:
                    house = box(x, y, x + spec.width_m, y + spec.length_m)
                    reservation = house.buffer(c, join_style="mitre") if c else house
                    if not part.buffer(EPS).covers(reservation):
                        continue
                    house = rotate(house, angle, origin=(0, 0))
                    reservation = rotate(reservation, angle, origin=(0, 0))
                    key = tuple(np.round([house.centroid.x, house.centroid.y, angle], 5))
                    if key not in seen:
                        seen.add(key)
                        candidates.append((house, reservation))
    return sorted(
        candidates,
        key=lambda item: (item[0].distance(road), item[0].centroid.x, item[0].centroid.y),
    )[: search.max_house_candidates]


def _entrances(
    core: BaseGeometry,
    road: BaseGeometry,
    outer: Polygon,
    forbidden: BaseGeometry,
    rules: SpacingRules,
) -> list[tuple[Point, Point]]:
    result = []
    for part in polygons(core):
        # Include each road segment's endpoints and regular samples, plus the exact nearest pair.
        samples = [road.interpolate(t, normalized=True) for t in np.linspace(0, 1, 13)]
        samples += [Point(coord) for coord in list(road.coords)]
        pairs = [nearest_points(part, road)]
        pairs += [nearest_points(part, point) for point in samples]
        for anchor, roadpoint in pairs:
            connector = LineString([anchor, roadpoint])
            if connector.length <= EPS:
                result.append((anchor, roadpoint))
                continue
            outside = connector.difference(outer)
            if outside.length > rules.max_offsite_track_m + EPS:
                continue
            # An external connector must leave the parcel just once, at the road end.
            pieces = [g for g in getattr(outside, "geoms", [outside]) if g.length > EPS]
            if pieces and (len(pieces) > 1 or pieces[0].distance(roadpoint) > EPS):
                continue
            corridor = connector.buffer(
                rules.track_width_m / 2, cap_style="flat", join_style="mitre"
            )
            if not forbidden.is_empty and corridor.intersection(forbidden).area > 1e-6:
                continue
            result.append((anchor, roadpoint))
    seen = set()
    unique = []
    for pair in result:
        key = tuple(round(v, 6) for p in pair for v in p.coords[0])
        if key not in seen:
            seen.add(key)
            unique.append(pair)
    return unique


def place_infrastructure(
    plot: Polygon,
    buildable: BaseGeometry,
    road: LineString,
    exclusions_with_setbacks: BaseGeometry,
    rules: SpacingRules,
    spec: PowerHouseSpec,
    search: SearchOptions,
) -> tuple[Infrastructure | None, dict]:
    houses = _house_candidates(buildable, road, spec, search)
    if not houses:
        return None, {
            "code": "POWER_HOUSE_NOT_PLACED",
            "message": "No tested power-house footprint and clearance fits inside the buildable polygon.",
        }
    half = rules.track_width_m / 2
    holes = unary_union([Polygon(ring) for ring in plot.interiors])
    forbidden = unary_union([holes, exclusions_with_setbacks])
    core = plot.buffer(-half - EPS, join_style="mitre").difference(
        exclusions_with_setbacks.buffer(half + EPS, join_style="mitre")
    )
    if core.is_empty:
        return None, {
            "code": "ACCESS_NOT_ROUTED",
            "message": "No space for a full-width access track.",
        }
    outer = Polygon(plot.exterior)
    entrances = _entrances(core, road, outer, forbidden, rules)
    if not entrances:
        return None, {
            "code": "ACCESS_NOT_ROUTED",
            "message": "No tested road entrance satisfies track width, exclusion setbacks and the offsite length limit.",
        }
    for tested, (house, reservation) in enumerate(houses, 1):
        domain = core.difference(house.buffer(half + 0.01, join_style="mitre"))
        center = np.array(house.centroid.coords[0])
        coordinates = np.array(house.exterior.coords)
        routes: list[tuple[LineString, BaseGeometry]] = []
        for a, b in itertools.pairwise(coordinates):
            door = (a + b) / 2
            outward = door - center
            outward /= np.linalg.norm(outward)
            stage = Point(door + outward * (half + 0.02))
            if not domain.buffer(EPS).covers(stage):
                continue
            # All entrance candidates are considered, ordered to find short routes first.
            for anchor, roadpoint in sorted(
                entrances, key=lambda pair: stage.distance(pair[0]) + pair[0].distance(pair[1])
            ):
                lower_bound = stage.distance(anchor) + anchor.distance(roadpoint) + half + 0.02
                if routes and lower_bound >= min(r[0].length for r in routes):
                    continue
                path = shortest_path(domain, stage, anchor, search.max_visibility_vertices)
                if path is None:
                    continue
                coords = [tuple(door), *path.coords, roadpoint.coords[0]]
                deduped = [coords[0]]
                for coord in coords[1:]:
                    if np.linalg.norm(np.array(coord) - deduped[-1]) > EPS:
                        deduped.append(coord)
                line = LineString(deduped)
                track = line.buffer(half, cap_style="flat", join_style="mitre")
                if (
                    track.intersection(house).area > 1e-6
                    or track.intersection(forbidden).area > 1e-6
                ):
                    continue
                # Only the entrance segment may cross the outer boundary.
                interior_path = LineString([tuple(door), *path.coords])
                if not outer.buffer(EPS).covers(
                    interior_path.buffer(half, cap_style="flat", join_style="mitre")
                ):
                    continue
                if line.difference(outer).length > rules.max_offsite_track_m + EPS:
                    continue
                routes.append((line, track))
        if routes:
            route_line, route_track = min(routes, key=lambda pair: pair[0].length)
            reserved_track = route_track.buffer(rules.track_clearance_m, join_style="mitre")
            return Infrastructure(
                house, reservation, route_line, route_track, reserved_track, tested
            ), {}
    return None, {
        "code": "ACCESS_NOT_ROUTED",
        "message": f"No full-width collision-free road route was found for {len(houses)} tested power-house placements.",
    }
