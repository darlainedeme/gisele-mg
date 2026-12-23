"""The connection from the PV field to the network.

- The target is the load centre, as pv-siting/5 had it. The nearest point of the run's Block 7 LV
  tree, tried first, is removed: it priced every plot to the tree Block 7 designed for the
  load-centre house, and the continuations then raised the grant per connection.
- The river rule is the fallback: a straight line that crosses mapped water is replaced
  by the cheaper of an LV line routed on Block 7's graph recipe, with the water a barrier
  and mapped roads and paths the crossings (`gisele.core.block7.graph`), and an MV line on
  a long span (`gisele.core.block9.route`: "an MV line crosses a river on a long span"),
  each crossing wider than Block 7's MV span priced two long-span structures. A crossing
  line is flagged, never dropped, unless it has no LV route and the run allows no MV.

The routing reuses Block 7's own helpers and parameters: roads noded and densified every
`node_spacing_m`, road edges at `road_weight` a metre (kept across water: the mapped road
is the crossing), Delaunay off-road links up to `max_offroad_m` at `offroad_weight` (or
`pole_to_pole_weight` between two off-road poles), links crossing the barrier removed.
"""

from __future__ import annotations

import heapq
import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely
from scipy.spatial import Delaunay, QhullError
from shapely.geometry import LineString, Point

from gisele.core.block7.graph import RouteParams, _densify, _flatten
from gisele.core.block7.network import PARAMS as BLOCK7

# Block 7's routing parameters, as its graph reads them (gisele.core.block7.network.PARAMS)
ROUTE = RouteParams(
    node_spacing_m=float(BLOCK7["node_spacing_m"].value),
    road_weight=float(BLOCK7["road_weight"].value),
    offroad_weight=float(BLOCK7["offroad_weight"].value),
    pole_to_pole_weight=float(BLOCK7["pole_to_pole_weight"].value),
    max_offroad_m=float(BLOCK7["max_offroad_m"].value),
)
# A crossing wider than one MV span needs a long span: Block 7's MV span (mv_span_m, 80 m, D).
MV_SPAN_M = float(BLOCK7["mv_span_m"].value)
H_STRUCTURE = {"pole_concrete_9m": 2, "stay": 4, "pole_hardware": 2}
STRUCTURES_PER_CROSSING = 2
CROSSING_BASIS = (
    "a crossing wider than Block 7's MV span (mv_span_m) takes a long-span H structure on each "
    "bank, each 2 concrete 9 m poles, 4 stays and 2 hardware sets on catalogue rows; a D "
    "placeholder built from placeholder rows"
)
WATER_FLAG = "connection crosses mapped water"
CROSSING_STATUS = "placeholder, not yet sourced"


def crossing_premium(rows: Mapping[str, Any], crossings: int) -> tuple[float, dict[str, float]]:
    """The long-span structures of `crossings` wide crossings, and the quantities priced."""
    quantities = {k: float(n * STRUCTURES_PER_CROSSING * crossings) for k, n in H_STRUCTURE.items()}
    return float(sum(q * float(rows[k]["rate"]) for k, q in quantities.items())), quantities


def wide_crossings(line: LineString, water: Any, span_m: float = MV_SPAN_M) -> list[float]:
    """The lengths of the line's runs over water wider than one MV span."""
    over = line.intersection(water)
    parts: list[Any] = list(shapely.get_parts(over)) if not over.is_empty else []
    return [float(p.length) for p in parts if p.length > span_m + 1e-9]


def road_crossings(line: LineString, water: Any) -> list[tuple[float, Point]]:
    """Each run of a routed line over water (on a mapped road or path: its off-road links
    may not touch the water), with its length and its middle, in route order."""
    over = line.intersection(water)
    lines = [p for p in shapely.get_parts(over) if p.geom_type == "LineString" and p.length > 0]
    if not lines:
        return []
    merged = shapely.line_merge(shapely.MultiLineString(lines))
    parts = [p for p in shapely.get_parts(merged) if p.length > 0]
    parts.sort(key=lambda p: line.project(p.interpolate(0.5, normalized=True)))
    return [(float(p.length), p.interpolate(0.5, normalized=True)) for p in parts]


@dataclass
class ConnectGraph:
    """Block 7's graph recipe over the search's roads and the connection targets, with
    distances from the targets computed once; a plot's power house joins it by its own
    Delaunay links when its straight line crosses water."""

    xy: np.ndarray
    off_road: np.ndarray  # (N,) bool: an off-road pole (a target), not a road node
    adjacency: list[list[tuple[int, float, float, str]]]  # (node, length, weight, kind)
    barrier: Any
    dist: np.ndarray  # weight from the nearest target
    pred: np.ndarray  # the next node toward that target, -1 at a target
    target: np.ndarray  # (N,) bool
    stats: dict[str, Any] = field(default_factory=dict)


def build_graph(
    roads: Sequence[Any], targets: Sequence[Any], barrier: Any, p: RouteParams = ROUTE
) -> ConnectGraph:
    """Roads noded and densified, the targets densified (a point stays a point), Delaunay
    off-road links not crossing the barrier, then a multi-source Dijkstra from the targets
    by Block 7's weights."""
    key: dict[tuple[int, int], int] = {}
    xy: list[tuple[float, float]] = []
    off: list[bool] = []

    def add(x: float, y: float, off_road: bool) -> int:
        k = (round(x * 100), round(y * 100))
        i = key.get(k)
        if i is None:
            i = len(xy)
            key[k] = i
            xy.append((x, y))
            off.append(off_road)
        return i

    edges: dict[tuple[int, int], tuple[float, float, str]] = {}

    def link(a: int, b: int, length: float, weight: float, kind: str) -> None:
        if a == b:
            return
        k = (a, b) if a < b else (b, a)
        old = edges.get(k)
        if old is None or weight < old[1]:
            edges[k] = (length, weight, kind)

    piece: dict[int, int] = {}
    lines = [g for g in _flatten(list(roads)) if g.geom_type == "LineString"]
    if lines:
        noded = _flatten([shapely.node(shapely.MultiLineString(lines))])
        for ln in noded:
            ids = [add(float(x), float(y), False) for x, y in _densify(ln, p.node_spacing_m)]
            for a, b in itertools.pairwise(ids):
                d = float(np.hypot(*np.subtract(xy[a], xy[b])))
                link(a, b, d, d * p.road_weight, "road")
        # road pieces: links between two nodes of one piece are not off-road candidates
        parent = list(range(len(xy)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for a, b in edges:
            parent[find(a)] = find(b)
        piece = {i: find(i) for i in range(len(xy))}
    tgt: list[int] = []
    for g in _flatten(list(targets)):
        if g.geom_type == "Point":
            tgt.append(add(float(g.x), float(g.y), True))
        elif g.geom_type == "LineString":
            tgt.extend(add(float(x), float(y), True) for x, y in _densify(g, p.node_spacing_m))
    arr = np.asarray(xy, dtype=np.float64).reshape(-1, 2)
    if barrier is not None and not barrier.is_empty:
        shapely.prepare(barrier)  # as Block 7 prepares its barrier: one geometry, many tests
    if len(arr) >= 3:
        try:
            tri = Delaunay(arr)
        except QhullError:
            tri = None
        if tri is not None:
            s = tri.simplices
            pairs = np.unique(
                np.sort(np.vstack([s[:, [0, 1]], s[:, [1, 2]], s[:, [0, 2]]]), axis=1), axis=0
            )
            ea, eb = pairs[:, 0], pairs[:, 1]
            length = np.hypot(*(arr[ea] - arr[eb]).T)
            pid = np.full(len(arr), -1, dtype=np.int64)
            for node, root in piece.items():
                pid[node] = root
            same = (pid[ea] >= 0) & (pid[ea] == pid[eb])
            keep = ~same & (length <= p.max_offroad_m) & (length > 0)
            if barrier is not None and not barrier.is_empty and keep.any():
                wet = np.asarray(
                    shapely.intersects(
                        barrier, shapely.linestrings(np.stack([arr[ea], arr[eb]], axis=1))
                    )
                )
                keep &= ~wet
            offa = np.asarray(off, dtype=bool)
            for i, j, d in zip(ea[keep], eb[keep], length[keep], strict=True):
                w = p.pole_to_pole_weight if (offa[i] and offa[j]) else p.offroad_weight
                link(int(i), int(j), float(d), float(d) * w, "offroad")
    adjacency: list[list[tuple[int, float, float, str]]] = [[] for _ in range(len(arr))]
    for (i, j), (d, w, k) in edges.items():
        adjacency[i].append((j, d, w, k))
        adjacency[j].append((i, d, w, k))
    # multi-source Dijkstra from the targets, by weight, ties by node id
    dist = np.full(len(arr), np.inf)
    pred = np.full(len(arr), -1, dtype=np.int64)
    heap = [(0.0, t) for t in sorted(set(tgt))]
    for _, t in heap:
        dist[t] = 0.0
    heapq.heapify(heap)
    while heap:
        du, u = heapq.heappop(heap)
        if du > dist[u]:
            continue
        for v, _d, w, _k in adjacency[u]:
            nd = du + w
            if nd < dist[v] - 1e-12:
                dist[v] = nd
                pred[v] = u
                heapq.heappush(heap, (nd, v))
    target = np.zeros(len(arr), dtype=bool)
    target[sorted(set(tgt))] = True
    return ConnectGraph(
        xy=arr,
        off_road=np.asarray(off, dtype=bool),
        adjacency=adjacency,
        barrier=barrier,
        dist=dist,
        pred=pred,
        target=target,
        stats={"nodes": len(arr), "edges": len(edges), "targets": int(target.sum())},
    )


@dataclass(frozen=True)
class Routed:
    length_m: float
    road_m: float
    coords: tuple[tuple[float, float], ...]  # from the power house to the target


def route(graph: ConnectGraph, house: Point, p: RouteParams = ROUTE) -> Routed | None:
    """The power house's route to the nearest target by Block 7's weights: the house joins
    by its Delaunay links among the graph's nodes (those within `max_offroad_m` that do not
    cross the barrier), then follows the targets' shortest-path tree. None when no link
    reaches a node a target reaches."""
    if not len(graph.xy):
        return None
    pts = np.vstack([graph.xy, [[house.x, house.y]]])
    h = len(graph.xy)
    try:
        tri = Delaunay(pts)
        start, ends = tri.vertex_neighbor_vertices
        near = np.asarray(ends[start[h] : start[h + 1]], dtype=np.int64)
    except QhullError:
        near = np.arange(h, dtype=np.int64)
    if not len(near):
        return None
    d = np.hypot(*(graph.xy[near] - [house.x, house.y]).T)
    ok = (d <= p.max_offroad_m) & np.isfinite(graph.dist[near])
    if graph.barrier is not None and not graph.barrier.is_empty and ok.any():
        segs = shapely.linestrings(
            np.stack([np.repeat([[house.x, house.y]], len(near), axis=0), graph.xy[near]], axis=1)
        )
        ok &= ~np.asarray(shapely.intersects(graph.barrier, segs))
    if not ok.any():
        return None
    w = np.where(graph.off_road[near], p.pole_to_pole_weight, p.offroad_weight) * d
    total = np.where(ok, w + graph.dist[near], np.inf)
    first = int(near[int(np.argmin(total))])
    coords = [(float(house.x), float(house.y))]
    length = float(np.hypot(*(graph.xy[first] - [house.x, house.y])))
    road = 0.0
    u = first
    coords.append((float(graph.xy[u][0]), float(graph.xy[u][1])))
    while graph.pred[u] >= 0:
        v = int(graph.pred[u])
        edge = next(e for e in graph.adjacency[u] if e[0] == v)
        length += edge[1]
        if edge[3] == "road":
            road += edge[1]
        u = v
        coords.append((float(graph.xy[u][0]), float(graph.xy[u][1])))
    return Routed(length_m=length, road_m=road, coords=tuple(coords))
