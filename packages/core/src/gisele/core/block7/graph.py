"""Block 7 routing: the graph, the connection nodes and the Steiner tree, independent of the loads
so it can start as soon as block 5 fixes the power house.

The graph follows the ported engine (gisele-local v0.7.2, Aleksandar Dimovski's LV
engine, `code/main.py`, commit a934759, MIT): road centrelines broken at their crossings and
densified, Delaunay links between points as off-road candidates, road edges strongly preferred
(weight 0.05 per metre), off-road links at 0.5 per metre and links between two off-road poles at 1
per metre, then a Steiner tree to the terminals. Changes from the port:

- Terminals are connection nodes, not buildings: a greedy set cover picks
  road poles that put buildings within a preferred drop length (40 m), then pole
  positions (road nodes, else a building's own position) that put every building
  left within the maximum drop length, and each building takes a service drop
  from the nearest chosen pole. The first pass keeps drops at a length a crew
  would string; without it the cover minimises poles and drops run to 100 m.
- Roads are noded with shapely and densified every 10 m (the port used
  30 m and an O(n^2) crossing search).
- Delaunay links between two road points are kept only between different road
  pieces (the port kept none, which left villages on disconnected road pieces
  unreachable); links crossing water are removed, links longer than 1 km dropped.
- Existing low-voltage lines enter as edges at 0.01 per metre, so the route follows them. Whether
  their metres are bought as new (the default) or reused at no cost is block 7's switch
  `block7.reuse_existing_lv`.
- A terminal the power house cannot reach is listed with its reason, never
  dropped silently; the port returned nothing for a disconnected graph.
"""

from __future__ import annotations

import heapq
import itertools
import time
from dataclasses import dataclass, field
from typing import Any

import networkx as nx
import numpy as np
import shapely
from networkx.algorithms.approximation import steiner_tree
from scipy.spatial import Delaunay, QhullError, cKDTree

from gisele.core.block7.split import WATER_REASON

ROAD, OFFROAD, EXISTING, SPUR = "road", "offroad", "existing", "spur"


@dataclass(frozen=True)
class RouteParams:
    node_spacing_m: float = 10.0
    max_drop_m: float = 100.0
    drop_target_m: float = 40.0
    min_drop_m: float = 10.0
    road_weight: float = 0.05
    offroad_weight: float = 0.5
    pole_to_pole_weight: float = 1.0
    existing_weight: float = 0.01
    max_offroad_m: float = 1000.0


@dataclass
class RouteInputs:
    root_xy: tuple[float, float]  # the power house, metres (UTM)
    building_ids: np.ndarray  # (B,) str, potential customers
    building_xy: np.ndarray  # (B, 2) metres
    roads: list[Any] = field(default_factory=list)  # LineStrings, metres
    water: list[Any] = field(default_factory=list)  # polygons and lines, metres
    existing_lines: list[Any] = field(default_factory=list)  # mapped LV lines, metres
    params: RouteParams = field(default_factory=RouteParams)
    exclusions: list[Any] = field(default_factory=list)  # no_go_grid polygons, metres
    # poles the user moved: each (new place, old place), metres
    moved_poles: list[tuple[tuple[float, float], tuple[float, float]]] = field(default_factory=list)
    # how near the old place the chosen connection node that leaves must be: one span, block 7's
    # pole_span_m
    move_radius_m: float = 45.0


@dataclass
class Route:
    """The routed tree. Node ids index `xy`; `parent[n]` is n's next node toward the
    root in the tree (-1 for the root and for nodes outside the tree)."""

    xy: np.ndarray  # (N, 2)
    root: int
    parent: np.ndarray  # (N,)
    parent_len: np.ndarray  # (N,) metres of the edge to the parent
    parent_kind: np.ndarray  # (N,) object: road, offroad, existing, spur
    in_tree: np.ndarray  # (N,) bool
    depth_order: np.ndarray  # tree nodes, root first, each after its parent
    terminals: np.ndarray  # connection nodes in the tree
    building_ids: np.ndarray  # (B,)
    building_node: np.ndarray  # (B,) connection node, -1 when unreachable
    drop_m: np.ndarray  # (B,) service drop length, 0 when unreachable
    unreachable: list[dict[str, Any]]
    stats: dict[str, Any]

    def dist_to_root(self) -> np.ndarray:
        d = np.zeros(len(self.xy))
        for n in self.depth_order[1:]:
            d[n] = d[self.parent[n]] + self.parent_len[n]
        return d


def _flatten(geoms: list[Any]) -> list[Any]:
    out: list[Any] = []
    for g in geoms:
        if g is None or g.is_empty:
            continue
        out.extend(getattr(g, "geoms", [g]))
    return out


def _densify(line: Any, spacing: float) -> np.ndarray:
    coords = np.asarray(line.coords, dtype=np.float64)[:, :2]
    pts = [coords[0]]
    for a, b in itertools.pairwise(coords):
        seg = float(np.hypot(*(b - a)))
        n = max(int(np.ceil(seg / spacing)), 1)
        t = np.linspace(0, 1, n + 1)[1:]
        pts.extend(a + (b - a) * t[:, None])
    return np.asarray(pts)


class _Nodes:
    """Nodes keyed by their coordinates to the centimetre, so crossings merge."""

    def __init__(self) -> None:
        self.xy: list[tuple[float, float]] = []
        self.kind: list[str] = []
        self._key: dict[tuple[int, int], int] = {}

    def add(self, x: float, y: float, kind: str) -> int:
        k = (round(x * 100), round(y * 100))
        i = self._key.get(k)
        if i is None:
            i = len(self.xy)
            self._key[k] = i
            self.xy.append((x, y))
            self.kind.append(kind)
        return i


def _crosses(barrier: Any, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Whether each straight segment a[k] to b[k] touches the (prepared) barrier, in one
    vectorised call rather than a LineString per segment."""
    if not len(a):
        return np.zeros(0, dtype=bool)
    return np.asarray(shapely.intersects(barrier, shapely.linestrings(np.stack([a, b], axis=1))))


def _cover(cand_xy: np.ndarray, b_xy: np.ndarray, radius: float, barrier: Any) -> list[Any]:
    cover: list[Any] = cKDTree(b_xy).query_ball_point(cand_xy, r=radius)
    if barrier is not None:
        # every candidate drop at once: a drop is refused when its line crosses the
        # barrier or its candidate stands inside it
        sizes = np.fromiter((len(h) for h in cover), dtype=np.int64, count=len(cover))
        ii = np.repeat(np.arange(len(cover), dtype=np.int64), sizes)
        jj = np.fromiter((j for h in cover for j in h), dtype=np.int64, count=int(sizes.sum()))
        refused = _crosses(barrier, cand_xy[ii], b_xy[jj]) | shapely.intersects_xy(
            barrier, cand_xy[ii, 0], cand_xy[ii, 1]
        )
        kept = np.split(jj[~refused], np.cumsum(np.bincount(ii[~refused], minlength=len(cover))))
        for i in range(len(cover)):
            cover[i] = kept[i].tolist()
    return cover


def _set_cover(
    cand_xy: np.ndarray,
    cand_is_road: np.ndarray,
    b_xy: np.ndarray,
    radius: float,
    barrier: Any = None,
) -> np.ndarray:
    """Greedy set cover: candidate indices chosen until every building is within
    `radius` of one; ties go to road candidates, then to the lowest index."""
    cover = _cover(cand_xy, b_xy, radius, barrier)
    covered = np.zeros(len(b_xy), dtype=bool)
    heap = [
        (-len(c), 0 if road else 1, i)
        for i, (c, road) in enumerate(zip(cover, cand_is_road, strict=True))
        if c
    ]
    heapq.heapify(heap)
    chosen: list[int] = []
    left = len(b_xy)
    while left and heap:
        neg, pref, i = heapq.heappop(heap)
        gain = int(np.count_nonzero(~covered[cover[i]]))
        if gain == 0:
            continue
        if gain < -neg:  # stale: push back with its current gain
            heapq.heappush(heap, (-gain, pref, i))
            continue
        chosen.append(i)
        idx = np.asarray(cover[i], dtype=np.int64)
        left -= int(np.count_nonzero(~covered[idx]))
        covered[idx] = True
    return np.asarray(chosen, dtype=np.int64)


def _cover_moved(
    road_xy: np.ndarray,
    b_xy: np.ndarray,
    p: RouteParams,
    barrier: Any,
    pre: np.ndarray,
    banned: np.ndarray,
) -> np.ndarray:
    """The connection nodes with the user's moved poles in place: the two passes of the cover over
    the buildings no moved pole covers (`pre`), never choosing a banned candidate (an old place's
    node). Candidates index road nodes, then buildings, as in `route`."""
    cand_xy = np.vstack([road_xy, b_xy]) if len(b_xy) else road_xy
    cand_road = np.r_[np.ones(len(road_xy), bool), np.zeros(len(b_xy), bool)]
    bidx = np.flatnonzero(~pre)
    bx = b_xy[bidx]
    chosen = np.empty(0, dtype=np.int64)
    if not len(bx):
        return chosen
    left = np.ones(len(bx), dtype=bool)
    road_ok = np.flatnonzero(~banned[: len(road_xy)])
    if len(road_ok) and 0 < p.drop_target_m < p.max_drop_m:
        local = _set_cover(
            road_xy[road_ok], np.ones(len(road_ok), bool), bx, p.drop_target_m, barrier
        )
        first = road_ok[local]
        if len(first):
            d_first, _ = cKDTree(road_xy[first]).query(bx)
            left = np.asarray(d_first) > p.drop_target_m + 1e-9
            if barrier is not None:
                left[:] = True
                for hits in _cover(road_xy[first], bx, p.drop_target_m, barrier):
                    left[hits] = False
        chosen = first
    if left.any():
        cand_ok = np.flatnonzero(~banned)
        local = _set_cover(cand_xy[cand_ok], cand_road[cand_ok], bx[left], p.max_drop_m, barrier)
        chosen = np.r_[chosen, cand_ok[local]].astype(np.int64)
    return chosen


def route(inp: RouteInputs) -> Route:
    p = inp.params
    barrier = shapely.union_all(inp.exclusions) if inp.exclusions else None
    if barrier is not None:
        # prepared once: every edge, candidate drop and node is tested against it
        shapely.prepare(barrier)
    if barrier is not None and barrier.intersects(shapely.Point(*inp.root_xy)):
        raise ValueError("power house inside no_go_grid: move the power house or the exclusion")
    t0 = time.perf_counter()
    nodes = _Nodes()
    edges: dict[tuple[int, int], tuple[float, float, str]] = {}  # (a,b) -> (length, weight, kind)

    def link(a: int, b: int, length: float, weight: float, kind: str) -> None:
        if a == b:
            return
        key = (a, b) if a < b else (b, a)
        old = edges.get(key)
        if old is None or weight < old[1]:
            edges[key] = (length, weight, kind)

    # roads, noded at their crossings, densified
    road_lines = _flatten(inp.roads)
    if road_lines:
        noded = _flatten([shapely.node(shapely.MultiLineString(road_lines))])
        for ln in noded:
            pts = _densify(ln, p.node_spacing_m)
            ids = [nodes.add(float(x), float(y), ROAD) for x, y in pts]
            for (a, b), (pa, pb) in zip(
                itertools.pairwise(ids),
                itertools.pairwise(pts),
                strict=True,
            ):
                d = float(np.hypot(*(pb - pa)))
                link(a, b, d, d * p.road_weight, ROAD)
    for ln in _flatten(inp.existing_lines):
        pts = _densify(ln, p.node_spacing_m)
        ids = [nodes.add(float(x), float(y), EXISTING) for x, y in pts]
        for (a, b), (pa, pb) in zip(itertools.pairwise(ids), itertools.pairwise(pts), strict=True):
            d = float(np.hypot(*(pb - pa)))
            link(a, b, d, d * p.existing_weight, EXISTING)
    n_road = len(nodes.xy)

    # connection nodes: the set cover over road nodes and the buildings' own positions
    b_xy = np.asarray(inp.building_xy, dtype=np.float64).reshape(-1, 2)
    road_xy = np.asarray(nodes.xy, dtype=np.float64).reshape(-1, 2)
    cand_xy = np.vstack([road_xy, b_xy]) if len(b_xy) else road_xy
    cand_road = np.r_[np.ones(len(road_xy), bool), np.zeros(len(b_xy), bool)]
    chosen = np.empty(0, dtype=np.int64)
    moves: list[dict[str, Any]] = []
    forced_xy = np.zeros((0, 2))
    if inp.moved_poles:
        forced_xy = np.asarray([to for to, _ in inp.moved_poles], dtype=np.float64)
        pre = np.zeros(len(b_xy), dtype=bool)
        if len(b_xy):
            for hits in _cover(forced_xy, b_xy, p.max_drop_m, barrier):
                pre[np.asarray(hits, dtype=np.int64)] = True
        banned = np.zeros(len(cand_xy), dtype=bool)
        # the old place is matched in the cover the user saw: the route without the moves
        first_pick = _cover_moved(
            road_xy, b_xy, p, barrier, np.zeros(len(b_xy), dtype=bool), banned
        )
        for _to, frm in inp.moved_poles:
            rec: dict[str, Any] = {"old_node": "none within one span", "old_node_m": None}
            if len(first_pick):
                gap = np.hypot(*(cand_xy[first_pick] - np.asarray(frm)).T)
                near = int(np.argmin(gap))
                if float(gap[near]) <= inp.move_radius_m + 1e-9:
                    banned[int(first_pick[near])] = True
                    rec = {"old_node": "removed", "old_node_m": round(float(gap[near]), 3)}
            moves.append(rec)
        chosen = _cover_moved(road_xy, b_xy, p, barrier, pre, banned)
    elif len(b_xy):
        left = np.ones(len(b_xy), dtype=bool)
        if len(road_xy) and 0 < p.drop_target_m < p.max_drop_m:
            first = _set_cover(road_xy, np.ones(len(road_xy), bool), b_xy, p.drop_target_m, barrier)
            if len(first):
                d_first, _ = cKDTree(road_xy[first]).query(b_xy)
                left = np.asarray(d_first) > p.drop_target_m + 1e-9
                if barrier is not None:
                    left[:] = True
                    for hits in _cover(road_xy[first], b_xy, p.drop_target_m, barrier):
                        left[hits] = False
            chosen = first
        if left.any():
            second = _set_cover(cand_xy, cand_road, b_xy[left], p.max_drop_m, barrier)
            chosen = np.r_[chosen, second].astype(np.int64)
    term_ids: list[int] = []
    for c in chosen:
        if c < len(road_xy):
            term_ids.append(int(c))
        else:
            x, y = b_xy[c - len(road_xy)]
            term_ids.append(nodes.add(float(x), float(y), SPUR))
    # the moved poles, off-road poles at the user's places
    forced_ids = [nodes.add(float(x), float(y), SPUR) for x, y in forced_xy]
    term_ids += forced_ids
    root = nodes.add(float(inp.root_xy[0]), float(inp.root_xy[1]), "root")
    xy = np.asarray(nodes.xy, dtype=np.float64)
    kind = np.asarray(nodes.kind, dtype=object)
    n_nodes = len(xy)

    # road pieces, so Delaunay links between two road points join different pieces only
    comp = np.full(n_nodes, -1, dtype=np.int64)
    if edges:
        g_road = nx.Graph()
        g_road.add_nodes_from(range(n_road))
        g_road.add_edges_from(edges.keys())
        for ci, cc in enumerate(nx.connected_components(g_road)):
            for n in cc:
                if n < n_nodes:
                    comp[n] = ci
    is_term = np.zeros(n_nodes, dtype=bool)
    is_term[term_ids] = True
    offroad_pole = (kind == SPUR) | (kind == "root")

    water = list(_flatten(inp.water))
    water_union = shapely.union_all(water) if water else None
    removed_by_water = np.zeros(n_nodes, dtype=bool)
    tri = None
    if n_nodes >= 3:
        try:
            tri = Delaunay(xy)
        except QhullError:
            # every node on one straight line (a single straight road): no triangles;
            # neighbours along the line are the off-road candidates
            tri = None
            d = xy - xy.mean(axis=0)
            axis = np.linalg.svd(d, full_matrices=False)[2][0]
            along = np.argsort(d @ axis, kind="stable")
            for i, j in itertools.pairwise(along.tolist()):
                length = float(np.hypot(*(xy[i] - xy[j])))
                if 0 < length <= p.max_offroad_m and not (comp[i] >= 0 and comp[i] == comp[j]):
                    link(int(i), int(j), length, length * p.offroad_weight, OFFROAD)
    if tri is not None:
        s = tri.simplices
        pairs = np.vstack([s[:, [0, 1]], s[:, [1, 2]], s[:, [0, 2]]])
        pairs.sort(axis=1)
        pairs = np.unique(pairs, axis=0)
        ea, eb = pairs[:, 0], pairs[:, 1]
        length = np.hypot(*(xy[ea] - xy[eb]).T)
        both_road = (comp[ea] >= 0) & (comp[eb] >= 0)
        same_piece = both_road & (comp[ea] == comp[eb])
        keep = ~same_piece & (length <= p.max_offroad_m) & (length > 0)
        if water_union is not None:
            lines = shapely.linestrings(np.stack([xy[ea], xy[eb]], axis=1))
            crosses = shapely.intersects(lines, water_union)
            removed_by_water[ea[crosses & keep]] = True
            removed_by_water[eb[crosses & keep]] = True
            keep &= ~crosses
        for i, j, d in zip(ea[keep], eb[keep], length[keep], strict=True):
            both_poles = offroad_pole[i] and offroad_pole[j]
            w = p.pole_to_pole_weight if both_poles else p.offroad_weight
            link(int(i), int(j), float(d), float(d) * w, OFFROAD)
    elif n_nodes == 2:
        d = float(np.hypot(*(xy[0] - xy[1])))
        link(0, 1, d, d * p.offroad_weight, OFFROAD)

    g = nx.Graph()
    g.add_nodes_from(range(n_nodes))
    crossing = None
    if barrier is not None and edges:
        ij = np.array(list(edges), dtype=np.int64)
        crossing = _crosses(barrier, xy[ij[:, 0]], xy[ij[:, 1]])
    for n, ((i, j), (d, w, k)) in enumerate(edges.items()):
        if crossing is not None and crossing[n]:
            continue
        g.add_edge(i, j, length=d, weight=w, kind=k)
    if barrier is not None:
        g.remove_nodes_from(np.flatnonzero(shapely.intersects_xy(barrier, xy[:, 0], xy[:, 1])))
    t_graph = time.perf_counter() - t0

    # terminals the power house cannot reach
    reach = nx.node_connected_component(g, root)
    unreachable_nodes = {n for n in term_ids if n not in reach}
    reachable_terms = sorted({n for n in term_ids if n in reach})

    t1 = time.perf_counter()
    if reachable_terms:
        # on the power house's component only: Mehlhorn's heuristic in networkx fails on
        # nodes no terminal reaches (buildings across water, a road piece far away)
        sub = g.subgraph(reach) if len(reach) < g.number_of_nodes() else g
        tree = steiner_tree(sub, [*reachable_terms, root], weight="weight", method="mehlhorn")
    else:
        tree = nx.Graph()
        tree.add_node(root)
    t_steiner = time.perf_counter() - t1

    parent = np.full(n_nodes, -1, dtype=np.int64)
    plen = np.zeros(n_nodes)
    pkind = np.full(n_nodes, "", dtype=object)
    in_tree = np.zeros(n_nodes, dtype=bool)
    order = [root]
    in_tree[root] = True
    if tree.number_of_nodes():
        for u, v in nx.bfs_edges(tree, root, sort_neighbors=sorted):
            parent[v] = u
            e = g.edges[u, v]
            plen[v] = e["length"]
            pkind[v] = e["kind"]
            in_tree[v] = True
            order.append(v)

    # service drops: each building from the nearest chosen pole within the drop length
    term_arr = np.asarray(reachable_terms, dtype=np.int64)
    b_node = np.full(len(b_xy), -1, dtype=np.int64)
    drop = np.zeros(len(b_xy))
    all_terms = np.asarray(term_ids, dtype=np.int64)
    if len(all_terms) and len(b_xy):
        kd = cKDTree(xy[all_terms])
        dist, idx = kd.query(b_xy, k=min(8, len(all_terms)))
        dist = np.atleast_2d(dist).reshape(len(b_xy), -1)
        idx = np.atleast_2d(idx).reshape(len(b_xy), -1)
        for bi in range(len(b_xy)):
            for dj, ij in zip(dist[bi], idx[bi], strict=True):
                node = int(all_terms[ij])
                if dj <= p.max_drop_m + 1e-6 and node in reach:
                    if barrier is not None and barrier.intersects(
                        shapely.LineString([xy[node], b_xy[bi]])
                    ):
                        continue
                    b_node[bi] = node
                    drop[bi] = max(float(dj), p.min_drop_m)
                    break
    unreachable = []
    lost = np.flatnonzero(b_node < 0).tolist()
    # a piece of the graph the power house cannot reach is cut off by water when any of its nodes
    # lost a link across water: every building on it shares that reason, not only the ones nearest
    # the bank
    cut_by_water = np.zeros(n_nodes, dtype=bool)
    if lost and barrier is None and removed_by_water.any():
        for piece in nx.connected_components(g):
            if root in piece:
                continue
            on = np.fromiter(piece, dtype=np.int64, count=len(piece))
            if removed_by_water[on].any():
                cut_by_water[on] = True
    for ub in lost:
        nearest = (
            int(all_terms[int(np.argmin(np.hypot(*(xy[all_terms] - b_xy[ub]).T)))])
            if len(all_terms)
            else -1
        )
        near_water = nearest >= 0 and bool(removed_by_water[nearest] or cut_by_water[nearest])
        unreachable.append(
            {
                "building_id": str(inp.building_ids[ub]),
                "reason": "no path or service drop avoiding no_go_grid"
                if barrier is not None
                else WATER_REASON
                if near_water
                else "no path from the power house in the routing graph",
            }
        )
    for rec, fid, (to, _frm) in zip(moves, forced_ids, inp.moved_poles, strict=True):
        # a moved pole that cannot be reached fails loudly with its reason
        if barrier is not None and barrier.intersects(shapely.Point(*to)):
            why: str | None = "the new place is inside no_go_grid"
        elif fid not in reach:
            why = "no path from the power house to the new place in the routing graph"
        else:
            why = None
        rec.update(
            status="connected" if why is None else "unreachable",
            reason=why,
            buildings=int(np.count_nonzero(b_node == fid)),
        )
    return Route(
        xy=xy,
        root=root,
        parent=parent,
        parent_len=plen,
        parent_kind=pkind,
        in_tree=in_tree,
        depth_order=np.asarray(order, dtype=np.int64),
        terminals=term_arr,
        building_ids=np.asarray(inp.building_ids, dtype=object),
        building_node=b_node,
        drop_m=drop,
        unreachable=unreachable,
        stats={
            "graph_nodes": int(g.number_of_nodes()),
            "graph_edges": int(g.number_of_edges()),
            "road_nodes": sum(n < n_road for n in g) if barrier is not None else int(n_road),
            "terminals": len(term_ids),
            "terminals_unreachable": len(unreachable_nodes),
            "tree_nodes": int(in_tree.sum()),
            "tree_length_m": round(float(plen[in_tree].sum()), 3),
            "graph_s": round(t_graph, 3),
            "steiner_s": round(t_steiner, 3),
            # only a run with a moved pole carries it, so every other route's bytes stay
            **({"moved_poles": moves} if moves else {}),
        },
    )


def restrict(r: Route, keep: np.ndarray) -> Route:
    """The route without the buildings `keep` leaves out (block 7's connection cost cap):
    their connection nodes and drops dropped, the tree cut back to the paths from the
    power house to the connection nodes of the buildings kept."""
    keep = np.asarray(keep, dtype=bool)
    b_node = np.where(keep, r.building_node, -1)
    terms = np.asarray(sorted({int(n) for n in b_node[b_node >= 0]}), dtype=np.int64)
    in_tree = np.zeros(len(r.xy), dtype=bool)
    in_tree[r.root] = True
    for t in terms.tolist():
        u = t
        while u >= 0 and not in_tree[u]:
            in_tree[u] = True
            u = int(r.parent[u])
    parent = np.where(in_tree, r.parent, -1)
    parent[r.root] = -1
    return Route(
        xy=r.xy,
        root=r.root,
        parent=parent,
        parent_len=np.where(in_tree, r.parent_len, 0.0),
        parent_kind=np.where(in_tree, r.parent_kind, "").astype(object),
        in_tree=in_tree,
        depth_order=np.asarray([n for n in r.depth_order.tolist() if in_tree[n]], dtype=np.int64),
        terminals=terms,
        building_ids=r.building_ids,
        building_node=b_node,
        drop_m=np.where(keep, r.drop_m, 0.0),
        unreachable=r.unreachable,
        stats=r.stats,
    )


def route_to_bytes(r: Route) -> bytes:
    """The route as one compressed file (the routing step's output for the design step)."""
    import io
    import json

    sink = io.BytesIO()
    np.savez_compressed(
        sink,
        xy=r.xy,
        root=np.array([r.root]),
        parent=r.parent,
        parent_len=r.parent_len,
        parent_kind=r.parent_kind.astype(str),
        in_tree=r.in_tree,
        depth_order=r.depth_order,
        terminals=r.terminals,
        building_ids=r.building_ids.astype(str),
        building_node=r.building_node,
        drop_m=r.drop_m,
        meta=np.array(
            [json.dumps({"unreachable": r.unreachable, "stats": r.stats}, sort_keys=True)]
        ),
    )
    return sink.getvalue()


def route_from_bytes(data: bytes) -> Route:
    import io
    import json

    z = np.load(io.BytesIO(data), allow_pickle=False)
    meta = json.loads(str(z["meta"][0]))
    return Route(
        xy=z["xy"],
        root=int(z["root"][0]),
        parent=z["parent"],
        parent_len=z["parent_len"],
        parent_kind=z["parent_kind"].astype(object),
        in_tree=z["in_tree"],
        depth_order=z["depth_order"],
        terminals=z["terminals"],
        building_ids=z["building_ids"].astype(object),
        building_node=z["building_node"],
        drop_m=z["drop_m"],
        unreachable=meta["unreachable"],
        stats=meta["stats"],
    )
