"""Largest sampled inscribed rectangles, with exact final containment checks."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import shapely
from shapely.affinity import rotate
from shapely.geometry import box

from .geometry import EPS, edge_angles


@dataclass
class Enclosure:
    geometry: object
    angle_deg: float
    sampled_cell_m: float


def _largest_rectangle(mask):
    """Linear histogram algorithm; all constituent cells must be fully usable."""
    heights = np.zeros(mask.shape[1], dtype=int)
    best, bounds = 0, None
    for y, row in enumerate(mask):
        heights = np.where(row, heights + 1, 0)
        stack = []
        for x in range(len(heights) + 1):
            height = int(heights[x]) if x < len(heights) else 0
            left = x
            while stack and stack[-1][1] > height:
                left, h = stack.pop()
                area = (x - left) * h
                if area > best:
                    best, bounds = area, (left, y + 1 - h, x, y + 1)
            if not stack or stack[-1][1] < height:
                stack.append((left, height))
    return bounds


def enclosure_candidates(usable, options, angles_override=None):
    if usable.is_empty:
        return []
    angles = (
        angles_override
        if angles_override is not None
        else sorted(
            {float(a) for a in np.arange(0, 180, options.azimuth_step_deg)}
            | set(edge_angles(usable, 16))
        )
    )
    candidates = []
    for angle in angles:
        aligned = rotate(usable, -angle, origin=(0, 0))
        x0, y0, x1, y1 = aligned.bounds
        step = max(x1 - x0, y1 - y0) / options.enclosure_grid_cells
        nx, ny = max(1, math.ceil((x1 - x0) / step)), max(1, math.ceil((y1 - y0) / step))
        xs, ys = np.linspace(x0, x1, nx + 1), np.linspace(y0, y1, ny + 1)
        xx, yy = np.meshgrid(xs[:-1], ys[:-1])
        cells = shapely.box(xx, yy, xx + (x1 - x0) / nx, yy + (y1 - y0) / ny)
        tolerant = aligned.buffer(EPS)
        shapely.prepare(tolerant)
        bounds = _largest_rectangle(shapely.covers(tolerant, cells))
        if bounds is None:
            continue
        a, b, c, d = bounds
        rect = box(xs[a], ys[b], xs[c], ys[d])
        geometry = rotate(rect, angle, origin=(0, 0))
        if usable.buffer(EPS).covers(geometry):
            candidates.append(Enclosure(geometry, angle, step))
    candidates.sort(key=lambda c: (-c.geometry.area, c.angle_deg))
    if not candidates:
        return []
    # Rounding tolerance only: area is the first objective, not a density target.
    largest = candidates[0].geometry.area
    return [c for c in candidates if c.geometry.area >= largest - max(0.01, largest * 1e-7)]
