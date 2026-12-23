"""Vectorized rectangular module packing across bearings and grid phases."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import shapely
from shapely.affinity import rotate
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .geometry import EPS, edge_angles
from .models import ModuleSpec, RowSpacing, SearchLimitError, SearchOptions, SpacingRules


@dataclass
class Packing:
    angle_deg: float
    azimuth_deg: float
    row_bearing_deg: float
    xy: np.ndarray
    indices: np.ndarray
    angle_count: int
    grid_count: int
    walkways: object = None


def _facing(angle: float, latitude: float) -> tuple[float, float, float]:
    bearing = (90 - angle) % 180
    ideal = 180 if latitude >= 0 else 0
    choices = [(bearing + 90) % 360, (bearing + 270) % 360]

    def deviation(value):
        return abs((value - ideal + 180) % 360 - 180)

    azimuth = min(choices, key=lambda value: (deviation(value), value))
    return azimuth, bearing, deviation(azimuth)


def pack(
    available: BaseGeometry,
    latitude: float,
    module: ModuleSpec,
    spacing: RowSpacing,
    rules: SpacingRules,
    search: SearchOptions,
    *,
    angles_override=None,
    block_columns=0,
    block_rows=0,
    walkway_width_m=0.0,
) -> Packing:
    angles = (
        list(angles_override)
        if angles_override is not None
        else sorted(
            {round(float(a), 7) for a in np.arange(0, 180, search.azimuth_step_deg)}
            | set(edge_angles(available, 24))
        )
    )
    best = Packing(
        0,
        180 if latitude >= 0 else 0,
        90,
        np.empty((0, 2)),
        np.empty((0, 2), dtype=int),
        len(angles),
        0,
    )
    best_score = (-1, -math.inf, -math.inf)
    grids = 0
    if available.is_empty:
        return best
    pitch_x, pitch_y = module.width_m + rules.module_gap_m, spacing.row_pitch_m
    width, depth = module.width_m, spacing.module_ground_depth_m
    for angle in angles:
        aligned = rotate(available, -angle, origin=(0, 0))
        minx, miny, maxx, maxy = aligned.bounds
        if maxx - minx < width - EPS or maxy - miny < depth - EPS:
            continue
        count_x = math.floor((maxx - minx - width + EPS) / pitch_x) + 1
        count_y = math.floor((maxy - miny - depth + EPS) / pitch_y) + 1
        if count_x * count_y > search.max_cells_per_grid:
            raise SearchLimitError(
                "Module grid exceeds max_cells_per_grid; use larger modules, "
                "a smaller site, or an explicitly increased search limit."
            )
        phases_x = sorted(
            set(np.linspace(0, pitch_x, search.phase_samples, endpoint=False))
            | {max(0, (maxx - minx - width) % pitch_x)}
        )
        phases_y = sorted(
            set(np.linspace(0, pitch_y, search.phase_samples, endpoint=False))
            | {max(0, (maxy - miny - depth) % pitch_y)}
        )
        tolerant = aligned.buffer(EPS)
        shapely.prepare(tolerant)
        azimuth, bearing, deviation = _facing(angle, latitude)
        for phase_y in phases_y:
            ys = miny + phase_y + np.arange(count_y) * pitch_y
            if block_rows:
                ys += (np.arange(count_y) // block_rows) * walkway_width_m
            for phase_x in phases_x:
                xs = minx + phase_x + np.arange(count_x) * pitch_x
                if block_columns:
                    xs += (np.arange(count_x) // block_columns) * walkway_width_m
                xx, yy = np.meshgrid(xs, ys)
                rectangles = shapely.box(
                    xx.ravel(), yy.ravel(), xx.ravel() + width, yy.ravel() + depth
                )
                mask = shapely.covers(tolerant, rectangles)
                count = int(mask.sum())
                grids += 1
                score = (count, -deviation, -angle)
                if score > best_score:
                    iy, ix = np.indices(xx.shape)
                    best = Packing(
                        angle,
                        azimuth,
                        bearing,
                        np.column_stack((xx.ravel()[mask], yy.ravel()[mask])),
                        np.column_stack((iy.ravel()[mask], ix.ravel()[mask])),
                        len(angles),
                        grids,
                    )
                    strips = []
                    if walkway_width_m:
                        if block_columns:
                            strips += [
                                shapely.box(xs[i] - walkway_width_m, miny, xs[i], maxy)
                                for i in range(block_columns, len(xs), block_columns)
                                if xs[i] < maxx
                            ]
                        if block_rows:
                            strips += [
                                shapely.box(minx, ys[i] - walkway_width_m, maxx, ys[i])
                                for i in range(block_rows, len(ys), block_rows)
                                if ys[i] < maxy
                            ]
                    best.walkways = rotate(unary_union(strips), angle, origin=(0, 0)).intersection(
                        available
                    )
                    best_score = score
    best.grid_count = grids
    return best
