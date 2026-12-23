"""Fill leftover row segments with whole smaller tables and shorten collection."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
from shapely.affinity import rotate, translate
from shapely.geometry import Point, box
from shapely.ops import unary_union

from .civil import Gate, HouseCandidate
from .compact import _straight_access, trench_routes
from .geometry import EPS


def fill_segments(
    best,
    buildable,
    forbidden,
    module,
    row,
    mini,
    compact,
    gap,
    columns,
    target_kwp,
    module_gap=0.02,
):
    """Keep the searched fence; fill each remaining row interval independently."""
    angle = best.panel_angle_deg
    inner = best.enclosure.buffer(-compact.fence_margin_m, join_style="mitre")
    safe = rotate(
        inner.intersection(buildable).difference(best.house.reservation).difference(best.walkways),
        -angle,
        origin=(0, 0),
    )
    tables = [rotate(t, -angle, origin=(0, 0)) for t in best.tables]
    xy = list(best.xy)
    widths = [columns] * len(tables)
    powers = [module.power_kwp] * len(tables)
    if not compact.adapt_table_width or columns not in (10, 20):
        best.table_columns, best.table_powers = widths, powers
        return best
    # The gap inside the table envelope is the physical module gap, derived
    # from the standard two-row envelope passed by the planner.
    options = [c for c in (columns, 10, 5) if c <= columns]
    options = sorted(set(options), reverse=True)
    pitch = max(row.row_pitch_m, row.module_ground_depth_m + mini.walkway_width_m)
    y0 = min(y for _, y in xy)
    x0, sy0, x1, sy1 = safe.bounds
    ys = np.arange(y0 - math.ceil((y0 - sy0) / pitch) * pitch, sy1, pitch)
    for y in ys:
        if sum(powers) >= target_kwp - EPS:
            break
        x = x0
        occupied = unary_union(tables).buffer(max(0, gap - 1e-6), join_style="mitre")
        while x < x1 and sum(powers) < target_kwp - EPS:
            added = False
            for c in options:
                width = (module.width_m + module_gap) * c / columns - module_gap
                table = box(x, y, x + width, y + row.module_ground_depth_m)
                if safe.buffer(EPS).covers(table) and not occupied.intersects(table):
                    tables.append(table)
                    xy.append((x, float(y)))
                    widths.append(c)
                    powers.append(module.power_kwp * c / columns)
                    occupied = unary_union(tables).buffer(max(0, gap - 1e-6), join_style="mitre")
                    x += width + gap
                    added = True
                    break
            if not added:
                # Half metre search phase; exact geometry containment is still
                # required. The search resolution is reported with the result.
                x += 0.5
    placed = [rotate(t, angle, origin=(0, 0)) for t in tables]
    routes = trench_routes(
        best.enclosure,
        best.house,
        placed,
        sorted({y for _, y in xy}),
        mini.walkway_width_m,
        angle,
        forbidden,
    )
    if routes is not None and len(placed) > len(best.tables):
        best.tables, best.xy = placed, xy
        best.cables, best.trench, best.walkways = routes
        best.block_ids += [best.block_ids[-1] if best.block_ids else 0] * (
            len(placed) - len(best.block_ids)
        )
        best.table_columns, best.table_powers = widths, powers
        best.rows = len({round(y, 5) for _, y in xy})
    else:
        best.table_columns = [columns] * len(best.tables)
        best.table_powers = [module.power_kwp] * len(best.tables)
    return best


def move_house(best, buildable, site, road, forbidden, spec, mini, rules, compact):
    """Search fence-side house positions against shared trench plus access length."""
    from .advanced import gate_geometry

    inner = best.enclosure.buffer(-compact.fence_margin_m, join_style="mitre")
    x0, y0, x1, y1 = inner.bounds
    tables = unary_union(best.tables)
    current = best.trench.length + best.house.track_line.length
    tested = 0
    for angle in (0, 90):
        footprint = rotate(
            box(-spec.width_m / 2, -spec.length_m / 2, spec.width_m / 2, spec.length_m / 2),
            angle,
            origin=(0, 0),
        )
        w = footprint.bounds[2] - footprint.bounds[0]
        h = footprint.bounds[3] - footprint.bounds[1]
        for side, outward, bearing in (
            ("south", (0, -1), 180),
            ("north", (0, 1), 0),
            ("west", (-1, 0), 270),
            ("east", (1, 0), 90),
        ):
            outward = np.asarray(outward, dtype=float)
            for fraction in np.linspace(0, 1, 9):
                cx = x0 + w / 2 + fraction * (x1 - x0 - w)
                cy = y0 + h / 2 + fraction * (y1 - y0 - h)
                if side in ("south", "north"):
                    cy = y0 + h / 2 if side == "south" else y1 - h / 2
                else:
                    cx = x0 + w / 2 if side == "west" else x1 - w / 2
                placed = translate(footprint, cx, cy)
                reservation = placed.buffer(spec.clearance_m, join_style="mitre")
                if not inner.buffer(EPS).covers(placed) or not buildable.buffer(EPS).covers(
                    reservation
                ):
                    continue
                if reservation.intersects(tables) or reservation.intersects(forbidden):
                    continue
                door = Point(
                    np.array([cx, cy]) + outward * (h if side in ("north", "south") else w) / 2
                )
                house = HouseCandidate(
                    placed,
                    reservation,
                    door,
                    Point(np.asarray(door.coords[0]) + outward * 0.6),
                    None,
                    None,
                    angle,
                    bearing,
                )
                gate = gate_geometry(best.enclosure, house, outward, mini)
                if gate is None:
                    continue
                point, gategeom = gate
                access = _straight_access(
                    point, best.enclosure, road, forbidden, site, mini, rules, outward
                )
                if access is None:
                    continue
                roadpoint, line, track = access
                if placed.intersection(unary_union([best.perimeter, best.drainage])).area > EPS:
                    continue
                tested += 1
                routes = trench_routes(
                    best.enclosure,
                    house,
                    best.tables,
                    sorted({y for _, y in best.xy}),
                    mini.walkway_width_m,
                    best.panel_angle_deg,
                    forbidden,
                )
                if routes is None or routes[1].length + line.length >= current - EPS:
                    continue
                current = routes[1].length + line.length
                best.house = replace(house, track_line=line, track=track.difference(best.enclosure))
                best.gate = Gate(
                    point,
                    door,
                    roadpoint,
                    gategeom,
                    best.enclosure.boundary.difference(gategeom.buffer(1e-5, cap_style="flat")),
                )
                best.cables, best.trench, best.walkways = routes
    return best, tested
