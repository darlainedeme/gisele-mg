"""Bill-constrained pole drawing, in site UTM metres."""

from __future__ import annotations

import heapq
import math
from collections import defaultdict
from typing import Any

from shapely import STRtree
from shapely.geometry import LineString, Point

from gisele.core.block7.bom import POLE_CLASSES
from gisele.core.params import param

PARAMS = {
    "angle_deg": param(20.0, "degrees", "placeholder: block 7 angle convention"),
    "node_tolerance_m": param(1.0, "m", "placeholder: drawing node/drop match tolerance"),
}


def place_poles(
    bill: dict[str, float],
    backbone: list[tuple[int, LineString]],
    drops: list[LineString],
    mv: LineString | None,
    angle_deg: float,
    mode: str = "overhead",
    root: Point | None = None,
) -> dict[str, Any]:
    """Prefer classified nodes, distribute remaining positions by largest remainder.

    A shortfall uses intermediate positions but retains the bill's class label.
    Coordinates and the line directions are canonicalised before allocating ties.
    """
    if mode == "underground":
        return {
            "available": True,
            "note": "an underground network has no poles",
            "count": 0,
            "by_class": {},
            "points": [],
        }
    edges = []
    for feeder, line in backbone:
        for a, b in zip(line.coords, list(line.coords)[1:], strict=False):
            if a != b:
                edges.append((feeder, LineString([list(p) for p in sorted([a, b])])))
    edges.sort(key=lambda e: (e[0], tuple(e[1].coords)))
    if not edges:
        return {"available": False, "note": "not stored"}
    neighbours: dict[tuple[float, float], set[tuple[float, float]]] = defaultdict(set)
    order: dict[tuple[float, float], tuple[int, float, str]] = {}
    # The stored line direction starts at the house. Dijkstra gives actual distance
    # along the graph, independent of the order in which its edge rows were stored.
    feeder_nodes: dict[int, set[tuple[float, float]]] = defaultdict(set)
    for feeder, edge in edges:
        first, last = edge.coords[0], edge.coords[-1]
        a, b = (first[0], first[1]), (last[0], last[1])
        neighbours[a].add(b)
        neighbours[b].add(a)
        feeder_nodes[feeder].update((a, b))
    for feeder, nodes in sorted(feeder_nodes.items()):
        source = min(
            (line for f, line in backbone if f == feeder), key=lambda line: tuple(line.coords)
        ).coords[0]
        start = (
            min(nodes, key=lambda xy: math.dist(xy, (root.x, root.y)))
            if root is not None
            else (source[0], source[1])
        )
        distances = {start: 0.0}
        queue = [(0.0, start)]
        while queue:
            distance, xy = heapq.heappop(queue)
            if distance > distances[xy]:
                continue
            for other in sorted(neighbours[xy] & nodes):
                proposed = distance + math.dist(xy, other)
                if proposed < distances.get(other, math.inf):
                    distances[other] = proposed
                    heapq.heappush(queue, (proposed, other))
        for xy in nodes:
            key = (feeder, distances.get(xy, math.inf), str(xy))
            order[xy] = min(order.get(xy, key), key)
    endpoints = [Point(xy) for drop in drops for xy in (drop.coords[0], drop.coords[-1])]
    drop_tree = STRtree(endpoints) if endpoints else None
    candidates: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for xy in sorted(neighbours, key=lambda p: order[p]):
        ns = sorted(neighbours[xy])
        cls = None
        if len(ns) == 1:
            cls = "terminal"
        elif len(ns) >= 3:
            cls = "junction"
        elif len(ns) == 2:
            u = (ns[0][0] - xy[0], ns[0][1] - xy[1])
            v = (ns[1][0] - xy[0], ns[1][1] - xy[1])
            cosine = (u[0] * v[0] + u[1] * v[1]) / (math.hypot(*u) * math.hypot(*v))
            if 180 - math.degrees(math.acos(max(-1, min(1, cosine)))) > angle_deg:
                cls = "angle"
        if cls:
            candidates[cls].append(xy)
        if (
            drop_tree is not None
            and Point(xy).distance(endpoints[int(drop_tree.nearest(Point(xy)))])
            < PARAMS["node_tolerance_m"].value
        ):
            candidates["drop"].append(xy)
    counts = {k: round(bill.get(f"poles_{k}", 0)) for k in POLE_CLASSES}
    if sum(counts.values()) != round(bill.get("poles_total", 0)):
        return {"available": False, "note": "stored pole classes do not sum to poles_total"}
    points: list[list[Any]] = []
    pending: list[str] = []
    used: set[tuple[float, float]] = set()
    for cls, n in counts.items():
        chosen = [p for p in candidates[cls] if p not in used][:n]
        used.update(chosen)
        points.extend([[x, y, cls] for x, y in chosen])
        pending.extend([cls] * (n - len(chosen)))
    length = sum(e.length for _, e in edges)
    shares = [len(pending) * e.length / length for _, e in edges]
    allocation = [math.floor(s) for s in shares]
    for i in sorted(range(len(edges)), key=lambda i: (-(shares[i] - allocation[i]), i))[
        : len(pending) - sum(allocation)
    ]:
        allocation[i] += 1
    pos = 0
    for (_, edge), n in zip(edges, allocation, strict=False):
        for j in range(n):
            p = edge.interpolate((j + 1) / (n + 1), normalized=True)
            points.append([p.x, p.y, pending[pos]])
            pos += 1
    if mv is not None:
        n = round(bill.get("mv_poles", 0))
        for j in range(n):
            p = mv.interpolate((j + 1) / (n + 1), normalized=True)
            points.append([p.x, p.y, "mv"])
    return {
        "available": True,
        "note": None,
        "label": "Pole positions drawn at the bill's count, not surveyed",
        "count": sum(counts.values()),
        "by_class": counts,
        "points": points,
    }
