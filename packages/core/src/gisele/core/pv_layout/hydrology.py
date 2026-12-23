"""Keyless D8 drainage and flow-connected HAND on a finite DEM tile.

Priority-flood depression filling follows Barnes et al. (2014), Computers &
Geosciences 62, 117-127, doi:10.1016/j.cageo.2013.04.024. D8 uses the steepest
filled-surface descent; flat ties follow the flood traversal towards an outlet.
HAND follows that drainage graph, not Euclidean distance (Nobre et al., 2011,
doi:10.1016/j.jhydrol.2011.03.051). Neither quantity is a flood return level.
"""

from __future__ import annotations

import heapq
from typing import Any

import numpy as np

from .models import InputError, number


def derive_drainage(
    elevation: np.ndarray,
    dx_m: float,
    dy_m: float,
    threshold_area_m2: float = 250_000.0,
) -> dict[str, Any]:
    """Return filled DEM, downstream indices, accumulation, drainage and HAND.

    Nodata-adjacent cells and tile edges are open outlets. Paths leaving the
    tile before reaching the accumulation threshold have unknown HAND, not 0.
    Contributing area is truncated by the input tile; callers must expose that.
    """
    number("dx_m", dx_m, strict=True)
    number("dy_m", dy_m, strict=True)
    number("threshold_area_m2", threshold_area_m2, strict=True)
    z = np.asarray(elevation, dtype=float)
    if z.ndim != 2 or min(z.shape) < 3:
        raise InputError("Hydrology requires at least a 3 x 3 DEM.")
    h, w = z.shape
    valid = np.isfinite(z)
    filled = z.copy()
    seen = ~valid.copy()
    rank = np.full(z.shape, -1, dtype=int)
    parent = np.full(z.size, -1, dtype=int)
    heap: list[tuple[float, int]] = []
    neighbors = [
        (dr, dc, float(np.hypot(dc * dx_m, dr * dy_m)))
        for dr in (-1, 0, 1)
        for dc in (-1, 0, 1)
        if dr or dc
    ]
    for r, c in zip(*np.where(valid), strict=False):
        edge = r in (0, h - 1) or c in (0, w - 1)
        if edge or any(not valid[r + dr, c + dc] for dr, dc, _ in neighbors):
            seen[r, c] = True
            heapq.heappush(heap, (float(z[r, c]), int(r * w + c)))
    order: list[int] = []
    while heap:
        level, index = heapq.heappop(heap)
        r, c = divmod(index, w)
        rank[r, c] = len(order)
        order.append(index)
        for dr, dc, _ in neighbors:
            rr, cc = r + dr, c + dc
            if 0 <= rr < h and 0 <= cc < w and not seen[rr, cc]:
                seen[rr, cc] = True
                filled[rr, cc] = max(level, z[rr, cc])
                parent[rr * w + cc] = index
                heapq.heappush(heap, (float(filled[rr, cc]), rr * w + cc))
    downstream = np.full(z.size, -1, dtype=int)
    for index in order:
        r, c = divmod(index, w)
        choices = []
        for dr, dc, distance in neighbors:
            rr, cc = r + dr, c + dc
            if 0 <= rr < h and 0 <= cc < w and 0 <= rank[rr, cc] < rank[r, c]:
                slope = (filled[r, c] - filled[rr, cc]) / distance
                if slope > 0:
                    choices.append((slope, -rank[rr, cc], rr * w + cc))
        downstream[index] = max(choices)[2] if choices else parent[index]
    accumulation = np.where(valid.ravel(), dx_m * dy_m, 0.0)
    for index in reversed(order):
        to = downstream[index]
        if to >= 0:
            accumulation[to] += accumulation[index]
    drainage = valid.ravel() & (accumulation >= threshold_area_m2)
    reference = np.full(z.size, -1, dtype=int)
    for index in order:
        if drainage[index]:
            reference[index] = index
        elif downstream[index] >= 0:
            reference[index] = reference[downstream[index]]
    hand = np.full(z.size, np.nan)
    known = reference >= 0
    hand[known] = np.maximum(0, z.ravel()[known] - z.ravel()[reference[known]])
    return {
        "filled_elevation_m": filled,
        "downstream_index": downstream.reshape(z.shape),
        "accumulation_m2": accumulation.reshape(z.shape),
        "drainage_mask": drainage.reshape(z.shape),
        "reference_index": reference.reshape(z.shape),
        "hand_m": hand.reshape(z.shape),
        "valid_mask": valid,
        "threshold_area_m2": threshold_area_m2,
        "pixel_area_m2": dx_m * dy_m,
        "depression_fill_max_m": float(np.nanmax(filled - z)) if valid.any() else None,
    }
