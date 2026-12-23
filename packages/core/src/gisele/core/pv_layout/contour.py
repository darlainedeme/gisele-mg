"""Pack variable whole-table widths into independently searched orthogonal fences."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import shapely
from shapely.affinity import rotate, translate
from shapely.geometry import GeometryCollection, LineString, Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from .civil import Gate, HouseCandidate
from .compact import CompactLayout, _lines, _straight_access, trench_routes
from .enclosure import _largest_rectangle
from .geometry import EPS


def anchored_rectangle(mask):
    """Largest all-true rectangle whose upper edge touches the last raster row."""
    heights = np.zeros(mask.shape[1], dtype=int)
    for row in mask:
        heights = np.where(row, heights + 1, 0)
    best, bounds, stack = 0, None, []
    for x in range(len(heights) + 1):
        h = int(heights[x]) if x < len(heights) else 0
        left = x
        while stack and stack[-1][1] > h:
            left, height = stack.pop()
            if (x - left) * height > best:
                best = (x - left) * height
                bounds = (left, mask.shape[0] - height, x, mask.shape[0])
        if not stack or stack[-1][1] < h:
            stack.append((left, h))
    return bounds


def contour_envelopes(land, mode, cells=80):
    """Largest sampled rectangle plus horizontal/vertical two-band L and steps."""
    proposals = []
    for turn in (0, 90):
        local = rotate(land, turn, origin=(0, 0))
        x0, y0, x1, y1 = local.bounds
        step = max(x1 - x0, y1 - y0) / cells
        nx, ny = math.ceil((x1 - x0) / step), math.ceil((y1 - y0) / step)
        xs, ys = np.linspace(x0, x1, nx + 1), np.linspace(y0, y1, ny + 1)
        xx, yy = np.meshgrid(xs[:-1], ys[:-1])
        mask = shapely.covers(
            local.buffer(EPS), shapely.box(xx, yy, xx + (x1 - x0) / nx, yy + (y1 - y0) / ny)
        )

        def rect(bounds, xs=xs, ys=ys):
            a, b, c, d = bounds
            return box(xs[a], ys[b], xs[c], ys[d])

        rectangle = _largest_rectangle(mask)
        if rectangle is not None and mode != "stepped":
            proposals.append(rotate(rect(rectangle), -turn, origin=(0, 0)))
        if mode == "rectangle":
            continue
        for seam in range(4, ny - 3, 2):
            lower = anchored_rectangle(mask[:seam])
            upper = anchored_rectangle(mask[seam:][::-1])
            if lower is None or upper is None:
                continue
            a, b, c, d = upper
            upper = (a, ny - d, c, ny - b)
            boundary = unary_union([rect(lower), rect(upper)])
            if boundary.geom_type != "Polygon":
                continue
            boundary = Polygon(boundary.exterior).simplify(1e-6)
            if not 6 <= len(boundary.exterior.coords) - 1 <= 8:
                continue
            boundary = rotate(boundary, -turn, origin=(0, 0))
            if land.buffer(EPS).covers(boundary):
                proposals.append(boundary)
    unique = {g.normalize().wkb: g for g in proposals}
    return sorted(unique.values(), key=lambda g: (-g.area, g.length))[:16]


def fence_houses(boundary, spec, margin):
    """House candidates on each external edge, including the return of an L."""
    ring = orient(boundary, 1).exterior
    for a, b in zip(ring.coords[:-1], ring.coords[1:], strict=True):
        edge = LineString([a, b])
        tangent = (np.asarray(b) - a) / edge.length
        outward = np.array([tangent[1], -tangent[0]])
        bearing = math.degrees(math.atan2(outward[0], outward[1])) % 360
        for angle in (0, 90):
            base = rotate(
                box(-spec.width_m / 2, -spec.length_m / 2, spec.width_m / 2, spec.length_m / 2),
                angle,
                origin=(0, 0),
            )
            w, h = base.bounds[2] - base.bounds[0], base.bounds[3] - base.bounds[1]
            depth = h if abs(outward[1]) > 0.5 else w
            along = w if abs(outward[1]) > 0.5 else h
            if edge.length < along + 2 * margin:
                continue
            for distance in np.linspace(margin + along / 2, edge.length - margin - along / 2, 5):
                gatepoint = edge.interpolate(distance)
                center = np.asarray(gatepoint.coords[0]) - outward * (margin + depth / 2)
                footprint = translate(base, *center)
                door = Point(center + outward * depth / 2)
                yield (
                    HouseCandidate(
                        footprint,
                        footprint.buffer(spec.clearance_m, join_style="mitre"),
                        door,
                        Point(np.asarray(door.coords[0]) + outward * 0.6),
                        None,
                        None,
                        angle,
                        bearing,
                    ),
                    outward,
                )


def pack_intervals(
    safe,
    module,
    row,
    gap,
    columns,
    module_gap,
    target_kwp,
    phase,
    split=None,
    tables_per_block=2,
    walkway_width=1.0,
):
    """Greedy complete 2 x 20, 2 x 10, 2 x 5 packing in each exact row segment."""
    tables, xy, widths, powers, block_ids = [], [], [], [], []
    x0, y0, x1, y1 = safe.bounds
    regions = (
        [safe]
        if split is None
        else [
            safe.intersection(box(x0 - 1, y0 - 1, split - 0.5, y1 + 1)),
            safe.intersection(box(split + 0.5, y0 - 1, x1 + 1, y1 + 1)),
        ]
    )
    for block, region in enumerate(regions):
        if region.is_empty:
            continue
        tolerant = region.buffer(EPS)
        shapely.prepare(tolerant)
        for y in np.arange(y0 + phase, y1 - row.module_ground_depth_m + EPS, row.row_pitch_m):
            middle = LineString(
                [
                    (x0 - 1, y + row.module_ground_depth_m / 2),
                    (x1 + 1, y + row.module_ground_depth_m / 2),
                ]
            )
            for segment in sorted(_lines(middle.intersection(region)), key=lambda g: g.bounds[0]):
                x, _, end, _ = segment.bounds
                row_table_count = 0
                while x < end - 1 and sum(powers) < target_kwp - EPS:
                    added = False
                    for c in sorted({c for c in (columns, 10, 5) if c <= columns}, reverse=True):
                        power = module.power_kwp * c / columns
                        # Use the smallest whole table needed at the final tail.
                        if (
                            c > 5
                            and sum(powers) + power > target_kwp + module.power_kwp * 5 / columns
                        ):
                            continue
                        w = (module.width_m + module_gap) * c / columns - module_gap
                        candidate = box(x, y, x + w, y + row.module_ground_depth_m)
                        if tolerant.covers(candidate):
                            tables.append(candidate)
                            xy.append((x, float(y)))
                            widths.append(c)
                            powers.append(power)
                            block_ids.append(block)
                            row_table_count += 1
                            x += w + (
                                max(gap, walkway_width)
                                if row_table_count % tables_per_block == 0
                                else gap
                            )
                            added = True
                            break
                    if not added:
                        x += 0.5
    return tables, xy, widths, powers, block_ids


def search_contours(
    land,
    buildable,
    site,
    road,
    forbidden,
    module,
    row,
    house_spec,
    mini,
    rules,
    compact,
    angle,
    columns,
    target_kwp,
    gap=0.4,
):
    """Independent envelope, house and row-phase search; exact final containment."""
    from .advanced import gate_geometry

    modes = (
        ("rectangle", "stepped", "two_blocks")
        if compact.shape_mode == "auto"
        else (compact.shape_mode,)
    )
    shortlist, tested = [], 0
    for mode in modes:
        for boundary in contour_envelopes(land, mode):
            inner = boundary.buffer(-compact.fence_margin_m, join_style="mitre")
            if inner.is_empty or boundary.boundary.intersection(forbidden).length > EPS:
                continue
            for house, outward in fence_houses(boundary, house_spec, compact.fence_margin_m):
                if not inner.buffer(EPS).covers(house.footprint) or not buildable.buffer(
                    EPS
                ).covers(house.reservation):
                    continue
                gate = gate_geometry(boundary, house, outward, mini)
                if gate is None:
                    continue
                point, gategeom = gate
                access = _straight_access(
                    point, boundary, road, forbidden, site, mini, rules, outward
                )
                if access is None:
                    continue
                safe = rotate(
                    inner.intersection(buildable).difference(house.reservation),
                    -angle,
                    origin=(0, 0),
                )
                if safe.is_empty:
                    continue
                split = (safe.bounds[0] + safe.bounds[2]) / 2 if mode == "two_blocks" else None
                for phase in np.linspace(0, row.row_pitch_m, 3, endpoint=False):
                    tested += 1
                    packed = pack_intervals(
                        safe,
                        module,
                        row,
                        gap,
                        columns,
                        rules.module_gap_m,
                        target_kwp,
                        phase,
                        split,
                        mini.tables_per_block,
                        mini.walkway_width_m,
                    )
                    tables, xy, widths, powers, blocks = packed
                    if not tables or (mode == "two_blocks" and len(set(blocks)) != 2):
                        continue
                    power = sum(powers)
                    score = (
                        -min(power, target_kwp),
                        boundary.length + access[1].length,
                        boundary.area,
                    )
                    shortlist.append((score, boundary, house, gate, access, packed, mode))
            # Retain the best alternatives before expensive routing, including
            # different house positions with the same installed capacity.
            shortlist.sort(key=lambda v: v[0])
            shortlist = shortlist[:48]
    best = None
    for _, boundary, house, gate, access, packed, mode in shortlist:
        tables, xy, widths, powers, blocks = packed
        placed = [rotate(t, angle, origin=(0, 0)) for t in tables]
        routes = trench_routes(
            boundary,
            house,
            placed,
            sorted({y for _, y in xy}),
            mini.walkway_width_m,
            angle,
            forbidden,
        )
        if routes is None:
            continue
        roadpoint, line, track = access
        score = (
            -min(sum(powers), target_kwp),
            boundary.length + line.length,
            routes[1].length,
            boundary.area,
        )
        if best is not None and score >= best.score:
            continue
        point, gategeom = gate
        house = replace(house, track_line=line, track=track.difference(boundary))
        best = CompactLayout(
            boundary,
            house,
            Gate(
                point,
                house.door,
                roadpoint,
                gategeom,
                boundary.boundary.difference(gategeom.buffer(1e-5, cap_style="flat")),
            ),
            placed,
            xy,
            *routes,
            GeometryCollection(),
            GeometryCollection(),
            len({round(y, 5) for _, y in xy}),
            len({round(x, 5) for x, _ in xy}),
            mode,
            score,
        )
        best.panel_angle_deg = angle
        best.table_columns, best.table_powers, best.block_ids = widths, powers, blocks
        best.block_count = len(set(blocks))
    return best, tested
