"""The grid extension's MV route: from the power house
to the grid along the road graph, attaching anywhere on an existing line, not only at
a node (Ceccato et al. 2025).

Dijkstra on one graph:

- road spans, the Overture road segments with their vertices snapped to a metre, at
  their length;
- off-road legs at `offroad_multiplier` times their length: from the start to its
  nearest road vertices, from each road vertex to its nearest others (so the route can
  cut across a road's meander, or between two roads that do not meet), and from every
  road vertex, and from the start, straight to the nearest point of the target lines,
  which is where the route attaches.

The route minimises its priced length, the road metres plus the multiplier times the
off-road metres: a road is followed while it is less than the multiplier times longer
than the way across country. Block 9 prices that length at the MV line's per-km row
with the catalogue's terrain multiplier. Where no road helps, the route is the straight
line. Water is not an obstacle here: an MV line crosses a river on a long span.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

import numpy as np
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from shapely.ops import nearest_points

OFFROAD_BASIS = (
    "a km of MV line across country costs more than one beside a road (clearing, access, "
    "right of way); the multiplier also decides when the route leaves the road; "
    "placeholder until the cost surface has a source"
)

GRID_ROUTE_VERSION = "grid_route/4"


@dataclass(frozen=True)
class RouteParams:
    offroad_multiplier: float = 1.5
    start_neighbours: int = 8  # road vertices the start connects to
    jump_neighbours: int = 6  # off-road legs from each road vertex to its nearest others
    max_jump_m: float = 5000.0
    snap_m: float = 1.0


@dataclass
class GridRoute:
    key: str
    status: str  # routed (uses a road), straight (no road helps)
    straight_m: float  # from the start to the nearest point of the targets
    route_m: float  # the route's length
    road_m: float
    offroad_m: float
    priced_m: float  # road metres plus the multiplier times the off-road metres
    target_id: str
    attach_xy: tuple[float, float]
    path_xy: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))

    @property
    def road_share(self) -> float:
        return self.road_m / self.route_m if self.route_m > 0 else 0.0


def road_graph(
    roads: Sequence[Any], snap_m: float = 1.0
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Road vertices (N, 2), the spans between consecutive vertices (E, 2) and their
    lengths; vertices within `snap_m` of each other on the metre grid are one."""
    if not len(roads):
        return np.zeros((0, 2)), np.zeros((0, 2), dtype=np.int64), np.zeros(0)
    parts = shapely.get_parts(np.asarray(roads, dtype=object))
    coords, index = shapely.get_coordinates(parts, return_index=True)
    if not len(coords):
        return np.zeros((0, 2)), np.zeros((0, 2), dtype=np.int64), np.zeros(0)
    snapped = np.round(coords / snap_m).astype(np.int64)
    _, first, inv = np.unique(snapped, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    xy = coords[first]
    same = index[1:] == index[:-1]
    a, b = inv[:-1][same], inv[1:][same]
    keep = a != b
    pairs = np.column_stack([a[keep], b[keep]]).astype(np.int64)
    lengths = np.hypot(*(xy[pairs[:, 0]] - xy[pairs[:, 1]]).T) if len(pairs) else np.zeros(0)
    return xy, pairs, lengths


def _min_edges(
    r: np.ndarray, c: np.ndarray, w: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One edge per (from, to), the cheapest (a sparse matrix would add duplicates)."""
    order = np.lexsort((w, c, r))
    r, c, w = r[order], c[order], w[order]
    first = np.ones(len(r), dtype=bool)
    first[1:] = (r[1:] != r[:-1]) | (c[1:] != c[:-1])
    return r[first], c[first], w[first]


def route_to_grid(
    start_xy: tuple[float, float],
    roads: Sequence[Any],
    targets: Mapping[str, Sequence[tuple[str, Any]]],
    params: RouteParams | None = None,
) -> dict[str, GridRoute]:
    """The cheapest route from `start_xy` to each set of target geometries (id and
    geometry, metres), along the roads (LineStrings, metres) or across country."""
    p = params or RouteParams()
    m = float(p.offroad_multiplier)
    xy, pairs, lengths = road_graph(roads, p.snap_m)
    n = len(xy)
    keys = [k for k, v in targets.items() if len(v)]
    start = n
    sink = {k: n + 1 + i for i, k in enumerate(keys)}
    size = n + 1 + len(keys)
    rs: list[np.ndarray] = []
    cs: list[np.ndarray] = []
    ws: list[np.ndarray] = []

    def add(r: np.ndarray, c: np.ndarray, w: np.ndarray, both: bool = True) -> None:
        rs.append(r)
        cs.append(c)
        ws.append(w)
        if both:
            rs.append(c)
            cs.append(r)
            ws.append(w)

    road: dict[tuple[int, int], float] = {}
    if len(pairs):
        add(pairs[:, 0], pairs[:, 1], lengths)
        for (a, b), ln in zip(pairs.tolist(), lengths.tolist(), strict=True):
            e = (a, b) if a < b else (b, a)
            road[e] = min(road.get(e, np.inf), ln)
    sx, sy = float(start_xy[0]), float(start_xy[1])
    tree = cKDTree(xy) if n else None
    if tree is not None and n > 1:
        k = min(p.jump_neighbours + 1, n)
        d, idx = tree.query(xy, k=k, distance_upper_bound=p.max_jump_m)
        d, idx = d.reshape(n, k), idx.reshape(n, k)
        own = np.repeat(np.arange(n), k).reshape(n, k)
        ok = np.isfinite(d) & (idx < n) & (idx != own)
        add(own[ok], idx[ok], m * d[ok])
    if tree is not None:
        k = min(p.start_neighbours, n)
        d, idx = tree.query([sx, sy], k=k)
        d, idx = np.atleast_1d(d), np.atleast_1d(idx)
        add(np.full(len(idx), start), idx.astype(np.int64), m * d, both=False)
    start_pt = shapely.Point(sx, sy)
    pts = shapely.points(xy) if n else np.zeros(0, dtype=object)
    straight: dict[str, tuple[float, int]] = {}
    nearest_geom: dict[str, np.ndarray] = {}
    for key in keys:
        geoms = np.asarray([g for _, g in targets[key]], dtype=object)
        st = shapely.STRtree(geoms)
        j = int(st.nearest(start_pt))
        straight[key] = (float(shapely.distance(start_pt, geoms[j])), j)
        add(
            np.asarray([start]),
            np.asarray([sink[key]]),
            np.asarray([m * straight[key][0]]),
            both=False,
        )
        if n:
            near = np.asarray(st.nearest(pts), dtype=np.int64)
            nearest_geom[key] = near
            dnode = shapely.distance(pts, geoms[near])
            add(np.arange(n), np.full(n, sink[key]), m * dnode, both=False)
    r, c, w = _min_edges(np.concatenate(rs), np.concatenate(cs), np.concatenate(ws))
    graph = coo_matrix((w, (r, c)), shape=(size, size)).tocsr()
    dist, pred = dijkstra(graph, directed=True, indices=start, return_predecessors=True)
    out: dict[str, GridRoute] = {}
    for key in keys:
        t = sink[key]
        hops = [t]
        while hops[-1] != start:
            hops.append(int(pred[hops[-1]]))
        hops.reverse()
        path = [(sx, sy)]
        road_m = off_m = 0.0
        last = hops[-2]  # the node the route leaves for the target
        for u, v in pairwise(hops[:-1]):
            e = (u, v) if u < v else (v, u)
            ln = float(np.hypot(*(xy[v] - (np.asarray([sx, sy]) if u == start else xy[u]))))
            if u != start and e in road and abs(road[e] - ln) < 1e-6:
                road_m += ln
            else:
                off_m += ln
            path.append((float(xy[v][0]), float(xy[v][1])))
        tg = [g for _, g in targets[key]]
        if last == start:
            j = straight[key][1]
            frm = start_pt
        else:
            j = int(nearest_geom[key][last])
            frm = shapely.Point(float(xy[last][0]), float(xy[last][1]))
        attach = nearest_points(frm, tg[j])[1]
        leg = float(shapely.distance(frm, tg[j]))
        off_m += leg
        path.append((float(attach.x), float(attach.y)))
        out[key] = GridRoute(
            key=key,
            status="routed" if road_m > 0 else "straight",
            straight_m=straight[key][0],
            route_m=road_m + off_m,
            road_m=road_m,
            offroad_m=off_m,
            priced_m=float(dist[t]),
            target_id=str(targets[key][j][0]),
            attach_xy=(float(attach.x), float(attach.y)),
            path_xy=np.asarray(path, dtype=np.float64),
        )
    return out
