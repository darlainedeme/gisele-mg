"""Gate, load-facing indoor power house and explicit DC collection routes."""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

import numpy as np
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, box
from shapely.ops import nearest_points, unary_union

from .geometry import EPS
from .infrastructure import shortest_path


@dataclass
class Gate:
    point: object
    anchor: object
    roadpoint: object
    geometry: object
    fence: object


def place_gate(enclosure, road, forbidden, plot, mini, rules):
    coords = np.asarray(enclosure.exterior.coords)
    half = rules.track_width_m / 2
    candidates = []
    for a, b in itertools.pairwise(coords):
        edge = LineString([a, b])
        if edge.length < mini.gate_width_m + 0.2:
            continue
        closest = nearest_points(edge, road)[0]
        margin = mini.gate_width_m / 2 + 0.1
        offsets = sorted(
            {
                margin,
                edge.length / 2,
                edge.length - margin,
                min(edge.length - margin, max(margin, edge.project(closest))),
            }
        )
        tangent = (b - a) / np.linalg.norm(b - a)
        for distance in offsets:
            point = edge.interpolate(distance)
            inward = np.asarray(enclosure.centroid.coords[0]) - np.asarray(point.coords[0])
            inward -= tangent * np.dot(inward, tangent)
            inward /= np.linalg.norm(inward)
            anchor = Point(np.asarray(point.coords[0]) + inward * (half + 0.02))
            roadpoint = nearest_points(point, road)[1]
            connector = LineString([anchor, point, roadpoint])
            corridor = connector.buffer(half, cap_style="flat", join_style="mitre")
            if connector.difference(plot).length > rules.max_offsite_track_m + EPS:
                continue
            if corridor.intersection(forbidden).area > EPS:
                continue
            outside = LineString([point, roadpoint])
            if outside.intersection(enclosure.buffer(-0.01)).length > EPS:
                continue
            endpoints = [
                np.asarray(point.coords[0]) + sign * tangent * mini.gate_width_m / 2
                for sign in (-1, 1)
            ]
            gate = LineString(endpoints)
            fence = enclosure.boundary.difference(gate.buffer(0.0001, cap_style="flat"))
            candidates.append(
                (
                    round(connector.length, 6),
                    point.distance(enclosure.centroid),
                    Gate(point, anchor, roadpoint, gate, fence),
                )
            )
    return min(candidates, key=lambda c: (c[0], c[1]))[2] if candidates else None


@dataclass
class HouseCandidate:
    footprint: object
    reservation: object
    door: object
    stage: object
    track_line: object
    track: object
    angle_deg: float
    bearing_deg: float


def house_candidates(
    enclosure, buildable, gate, load_side, spec, rules, mini, options, forbidden, preferred=None
):
    x0, y0, x1, y1 = buildable.bounds
    centers = [
        Point(x, y)
        for x in np.linspace(x0, x1, options.house_grid_samples)
        for y in np.linspace(y0, y1, options.house_grid_samples)
    ]
    for radius in (4, 6, 8, 10, 13, 16):
        for angle in np.linspace(0, 2 * math.pi, 24, endpoint=False):
            centers.append(
                Point(
                    gate.point.x + radius * math.cos(angle), gate.point.y + radius * math.sin(angle)
                )
            )
    if preferred is not None:
        centers.append(preferred)
    local = box(-spec.width_m / 2, -spec.length_m / 2, spec.width_m / 2, spec.length_m / 2)
    half = rules.track_width_m / 2
    core = enclosure.buffer(-half - 0.001, join_style="mitre")
    ranked = []
    for center in centers:
        if center.distance(gate.point) > mini.max_house_gate_distance_m:
            continue
        bearing = math.degrees(math.atan2(load_side.x - center.x, load_side.y - center.y)) % 360
        angle = 180 - bearing
        house = translate(rotate(local, angle, origin=(0, 0)), center.x, center.y)
        reservation = house.buffer(spec.clearance_m, join_style="mitre")
        if not buildable.buffer(EPS).covers(reservation):
            continue
        # The front door faces the aggregate load side, not individual homes.
        direction = np.array([math.sin(math.radians(bearing)), math.cos(math.radians(bearing))])
        door = Point(np.asarray(center.coords[0]) + direction * spec.length_m / 2)
        stage = Point(np.asarray(door.coords[0]) + direction * (half + 0.02))
        domain = core.difference(house.buffer(half + 0.01, join_style="mitre"))
        if not domain.buffer(EPS).covers(stage):
            continue
        ranked.append(
            (
                center.distance(buildable.centroid) + 0.2 * center.distance(gate.point),
                house,
                reservation,
                door,
                stage,
                angle,
                bearing,
                domain,
            )
        )
    ranked.sort(key=lambda v: v[0])
    result = []
    for _, house, reservation, door, stage, angle, bearing, domain in ranked:
        path = shortest_path(domain, stage, gate.anchor, options.max_visibility_vertices)
        if path is None:
            continue
        line = LineString([door, *path.coords, gate.point, gate.roadpoint])
        track = line.buffer(half, cap_style="flat", join_style="mitre")
        if track.intersection(forbidden).area > EPS or track.intersection(house).area > EPS:
            continue
        result.append(HouseCandidate(house, reservation, door, stage, line, track, angle, bearing))
        if len(result) >= options.cable_house_candidates:
            break
    return result


def equipment_inside(house, spec, sizing, battery_count, inverter_count):
    """Two battery banks and a separate inverter bank, all inside the same shell."""
    cx, cy = house.footprint.centroid.coords[0]
    margin = sizing.wall_margin_m
    result = []
    for index in range(battery_count):
        bank = index % 2
        x = (
            -spec.width_m / 2
            + margin
            + (index // 2) * (sizing.battery_cabinet_width_m + sizing.cabinet_gap_m)
        )
        y = (
            spec.length_m / 2
            - margin
            - sizing.battery_cabinet_depth_m
            - bank * (sizing.battery_cabinet_depth_m + sizing.service_aisle_m)
        )
        geometry = box(x, y, x + sizing.battery_cabinet_width_m, y + sizing.battery_cabinet_depth_m)
        result.append(
            (
                "battery",
                translate(rotate(geometry, house.angle_deg, origin=(0, 0)), cx, cy),
                {
                    "unit_index": index,
                    "usable_capacity_kwh": sizing.battery_cabinet_usable_kwh,
                    "inside_power_house": True,
                },
            )
        )
    for index in range(inverter_count):
        x = -spec.width_m / 2 + margin + index * (sizing.inverter_width_m + sizing.cabinet_gap_m)
        y = -spec.length_m / 2 + margin
        geometry = box(x, y, x + sizing.inverter_width_m, y + sizing.inverter_depth_m)
        result.append(
            (
                "inverter",
                translate(rotate(geometry, house.angle_deg, origin=(0, 0)), cx, cy),
                {
                    "unit_index": index,
                    "rated_ac_kw": sizing.inverter_unit_kw,
                    "inside_power_house": True,
                },
            )
        )
    return result


def cable_routes(enclosure, house, tables, mini, options):
    clearance = mini.cable_clearance_m
    forbidden = unary_union(
        [
            house.footprint.buffer(clearance, join_style="mitre"),
            *(t.buffer(clearance, join_style="mitre") for t in tables),
        ]
    )
    domain = enclosure.buffer(-0.001, join_style="mitre").difference(forbidden)
    direction = np.asarray(house.stage.coords[0]) - np.asarray(house.door.coords[0])
    direction /= np.linalg.norm(direction)
    start = Point(np.asarray(house.door.coords[0]) + direction * (clearance + 0.01))
    routes = []
    for table in tables:
        stage = nearest_points(table.buffer(clearance + 0.01, join_style="mitre"), start)[0]
        port = nearest_points(table, stage)[0]
        path = shortest_path(domain, start, stage, options.max_visibility_vertices)
        if path is None:
            return None
        routes.append(LineString([house.door, *path.coords, port]))
    return routes
