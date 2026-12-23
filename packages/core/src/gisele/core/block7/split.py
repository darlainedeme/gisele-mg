"""A site cut in two by a river.

The routing graph drops every off-road link that crosses water and adds no crossing of its
own (`graph.route`), so the buildings on a far bank with no mapped road or path across are
routed nowhere: the route lists each one as unreachable, "separated from the power house by
water". This module counts them against the buildings the routing saw, and names the side
the power house is on, so the pages can say when a river splits the site.

The rule (each a D placeholder until a site the banner fires on is checked by hand):
- the buildings are the ones the routing saw, every building that could connect (block 7's
  potential customers), not the user's placed points;
- the far side is the buildings the route cut off by water; the served side is the rest;
- the site counts as split when the served side holds under 90% of the buildings and at least one
  building is cut off by water;
- the served side's direction is the bearing from the far side's centre to the served side's
  centre, on eight points of the compass, in the route's metric grid (x east, y north).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

# graph.route's reason for a building cut off by water (graph.py reads it from here)
WATER_REASON = "separated from the power house by water with no crossing in the graph"
SERVED_SHARE = 0.9
COMPASS = (
    "east",
    "north-east",
    "north",
    "north-west",
    "west",
    "south-west",
    "south",
    "south-east",
)


def bearing(dx: float, dy: float) -> str | None:
    """The eight-point compass name of a direction in a metric grid, x east and y north."""
    if not math.hypot(dx, dy) > 0:
        return None
    return COMPASS[round(math.atan2(dy, dx) / (math.pi / 4)) % 8]


def river_split(
    building_ids: Any, building_xy: Any, unreachable: list[dict[str, Any]]
) -> dict[str, Any]:
    """How a river divides the buildings the routing saw: their count, the served side's
    count and direction, the count cut off by water, and whether the site counts as split."""
    ids = [str(i) for i in building_ids]
    xy = np.asarray(building_xy, dtype=np.float64).reshape(-1, 2)[: len(ids)]
    water = {str(u["building_id"]) for u in unreachable if u.get("reason") == WATER_REASON}
    far = np.array([i in water for i in ids], dtype=bool)
    n, n_far = len(ids), int(far.sum())
    side = None
    if 0 < n_far < n:
        d = xy[~far].mean(axis=0) - xy[far].mean(axis=0)
        side = bearing(float(d[0]), float(d[1]))
    served = n - n_far
    return {
        "buildings": n,
        "served_side_buildings": served,
        "cut_by_water": n_far,
        "served_side": side,
        "split": side is not None and served < SERVED_SHARE * n,
    }
