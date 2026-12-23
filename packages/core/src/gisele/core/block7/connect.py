"""Block 7's connection cost cap.

A customer is left out of the connected set, "not connected: too costly to reach", when the extra
network cost of connecting them is above the cap (default USD 1,500, roughly AMDA's median cost per
connection). The extra cost is what the customer adds: the LV line and its poles, the service drop,
and a share of a transformer where their part of the network needs one, and a share of the MV spur
that serves only their cluster; the MV line shared by several clusters is backbone, not counted.

On the routed tree, before the design, a branch (a subtree hanging from the rest
of the network) is judged by its cost per expected connection: the LV line of the
branch with the span that joins it, its drops, and its customers' share of their
transformer, over the connections expected in it (block 3's probability times the
meters; productive users and public facilities always connect). The network is
walked from its ends inwards, so a far homestead goes before the hamlet it hangs
from, and a hamlet goes whole when its line in costs too much for what it serves.
Pinned facilities and anchors are always connected and so is the path to them.

The network judged is the one the definition presumes, with transformers:

- MV+LV, when the MV option and the LV reach limit are on (the default): the tree
  cut into the clusters of the fewest transformer sites that respect the LV reach
  (`mv.cover`, each site moved to its cluster's weighted median where the reach
  allows, as the design places them), each cluster's LV from its site, a
  transformer at every site but the power house and the cluster's own MV spur (the
  stretch toward the power house no other cluster's MV line uses, on the MV network
  as designed before anyone is left out), shared by the cluster's expected
  connections (the share rises as customers leave, so the walk repeats until
  nothing more goes). A stretch several clusters share stays backbone when one of
  them goes: found again after each cluster that went, the spurs cascaded at the
  synthetic site until no customer was left, the whole trunk from the power house
  having become the last cluster's own. Within the power house's own reach this is
  the LV network.
- LV from the power house, the whole tree one network with no transformer, when
  the MV option is off (or the network underground, or the reach off). It is also
  reported beside the MV+LV view, for information.

The estimate uses the family's smallest conductor and the smallest transformer rating that carries
the cluster; the design that follows does not re-open it. The rating is the design's own kind
(three-phase in a three-phase design) even where the design may then take a single-phase 5 to 16 kVA
unit: priced at the single-phase unit, the cap kept customers the design served with three-phase
units after all (89 more P50 meters and an MV line of 26 km against 14 km), so a customer the cap
keeps costs at most the cap, and less where the design finds a single-phase unit.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from gisele.core.block7.catalogue import smallest_rating
from gisele.core.block7.graph import Route
from gisele.core.block7.mv import adjacency, cover, nearest, sites

LABEL = "not connected: too costly to reach"


@dataclass(frozen=True)
class CapCosts:
    lv_per_m: float  # LV cable (the family's smallest) and its poles or trench, per metre
    drop_per_m: float
    drop_each: float  # fittings per drop
    tx_per_kva: float
    tx_fixed: float
    tx_each: dict[int, float] = field(default_factory=dict)  # ratings priced each
    mv_per_m: float = 0.0  # a cluster's own MV spur, per metre (0: not counted)

    def transformer(self, rating: int) -> float:
        return self.tx_each.get(rating, rating * self.tx_per_kva + self.tx_fixed)


@dataclass(frozen=True)
class Transformers:
    """How the MV+LV view sizes a cluster's transformer."""

    reach_m: float
    ratings: tuple[int, ...]
    loading_limit: float
    power_factor: float
    coincidence: Callable[[int], float]


@dataclass
class Exclusion:
    excluded: np.ndarray  # (B,) bool, the buildings left out
    rows: list[dict[str, Any]]  # one per building left out
    views: dict[str, Any]  # what each way of reaching left out


def _clusters(route: Route, reach: float, load: np.ndarray) -> tuple[list[int], dict[int, int]]:
    """The MV+LV design's clusters at the cover's count: the cover's sites moved to
    their clusters' weighted medians wherever the reach allows (`mv.sites`)."""
    adj = adjacency(route)
    w = {int(u): float(load[u]) for u in np.flatnonzero(load > 0)}
    placed = sites(route, adj, w, len(cover(route, reach)), 30, reach)
    label, _ = nearest(adj, placed)
    return placed, label


def _walk(
    route: Route,
    site: int,
    nodes: set[int],
    adj: dict[int, list[tuple[int, float]]],
    e: np.ndarray,
    drop: np.ndarray,
    anchored: np.ndarray,
    has_b: np.ndarray,
    cap: float,
    lv_per_m: float,
    tx_cost: float,
) -> tuple[set[int], dict[int, float], float]:
    """One cluster rooted at its site: the nodes whose branches go, the cost per
    expected connection that sent each branch, and the connections that stay. A part
    of the tree with no building in it (a road running on into the next cluster) is
    no customer's branch: neither counted nor left out."""
    order = [site]
    par = {site: -1}
    plen = {site: 0.0}
    q = deque([site])
    while q:
        u = q.popleft()
        for v, d in adj[u]:
            if v in nodes and v not in par:
                par[v] = u
                plen[v] = d
                order.append(v)
                q.append(v)
    kids: dict[int, list[int]] = {u: [] for u in order}
    for u in order[1:]:
        kids[par[u]].append(u)
    gone: set[int] = set()
    why: dict[int, float] = {}
    kept_conn = float(sum(e[u] for u in order))
    for _ in range(50):
        share = tx_cost / kept_conn if tx_cost > 0 and kept_conn > 0 else 0.0
        cost: dict[int, float] = {}
        conn: dict[int, float] = {}
        anch: dict[int, bool] = {}
        built: dict[int, bool] = {}
        changed = False
        for u in reversed(order):
            if u in gone:
                continue
            c_u, n_u, a_u = float(drop[u]), float(e[u]), bool(anchored[u])
            b_u = bool(has_b[u])
            for c in kids[u]:
                if c in gone or not built[c]:
                    continue
                b_u = True
                branch = cost[c] + plen[c] * lv_per_m
                if not anch[c]:
                    per = branch / conn[c] + share if conn[c] > 0 else np.inf
                    if per > cap:
                        stack = [c]
                        while stack:
                            x = stack.pop()
                            if x not in gone:
                                gone.add(x)
                                why[x] = float(per)
                                stack.extend(kids[x])
                        changed = True
                        continue
                c_u += branch
                n_u += conn[c]
                a_u = a_u or anch[c]
            cost[u], conn[u], anch[u], built[u] = c_u, n_u, a_u, b_u
        # the whole cluster, when a transformer serves it
        if tx_cost > 0 and not anch[site] and built[site]:
            per = cost[site] / conn[site] + share if conn[site] > 0 else np.inf
            if per > cap:
                for x in order:
                    if x not in gone:
                        gone.add(x)
                        why[x] = float(per)
                return gone, why, 0.0
        kept_conn = conn[site]
        if not changed:
            break
    return gone, why, kept_conn


def spurs(route: Route, active: list[int]) -> dict[int, float]:
    """Each site's own MV spur in metres: the stretch of its path toward the power
    house that no other active site's path uses (0 when another site hangs below it)."""
    count = np.zeros(len(route.xy), dtype=np.int64)
    for s in active:
        if s != route.root:
            count[s] += 1
    for u in route.depth_order[:0:-1].tolist():
        p = int(route.parent[u])
        if p >= 0:
            count[p] += count[u]
    out: dict[int, float] = {}
    for s in active:
        length, u = 0.0, int(s)
        while u != route.root and count[u] == 1:
            length += float(route.parent_len[u])
            u = int(route.parent[u])
        out[int(s)] = length
    return out


def _view(
    route: Route,
    sites: list[int],
    label: dict[int, int],
    e: np.ndarray,
    drop: np.ndarray,
    anchored: np.ndarray,
    load: np.ndarray,
    meters: np.ndarray,
    has_b: np.ndarray,
    cap: float,
    costs: CapCosts,
    tx: Transformers | None,
) -> tuple[set[int], dict[int, float], dict[str, Any]]:
    adj = adjacency(route)
    cells: list[set[int]] = [set() for _ in sites]
    for u, i in label.items():
        cells[i].add(u)
    tx_cost: dict[int, float] = {}
    for site, cell in zip(sites, cells, strict=True):
        tx_cost[site] = 0.0
        if tx is not None and site != route.root and cell:
            idx = sorted(cell)
            kw = float(load[idx].sum())
            n = float(meters[idx].sum())
            kva = kw * float(tx.coincidence(max(round(n), 1))) / tx.power_factor if kw else 0.0
            rating = smallest_rating(kva, tx.ratings, tx.loading_limit) or tx.ratings[-1]
            tx_cost[site] = costs.transformer(rating)
    # each cluster's own MV spur, on the MV network as designed (the spurs stay fixed)
    count_spur = tx is not None and costs.mv_per_m > 0
    active = [s for s, c in zip(sites, cells, strict=True) if c]
    spur = spurs(route, active) if count_spur else {}
    gone: set[int] = set()
    why: dict[int, float] = {}
    transformers = 0
    kept_spur: dict[int, float] = {}
    for site, cell in zip(sites, cells, strict=True):
        if not cell:
            continue
        shared = tx_cost[site] + spur.get(site, 0.0) * costs.mv_per_m
        g, w, kept = _walk(
            route, site, cell, adj, e, drop, anchored, has_b, cap, costs.lv_per_m, shared
        )
        gone |= g
        why.update(w)
        if kept > 0 and site != route.root:
            kept_spur[site] = spur.get(site, 0.0)
            if tx_cost[site] > 0:
                transformers += 1
    info: dict[str, Any] = {
        "clusters": len([c for c in cells if c]),
        "transformers": transformers,
    }
    if count_spur:
        info["mv_spur_m"] = round(sum(kept_spur.values()), 1)
        info["mv_spur_usd"] = round(sum(kept_spur.values()) * costs.mv_per_m, 2)
        info["mv_spur_left_out_m"] = round(
            sum(m for s_, m in spur.items() if s_ not in kept_spur), 1
        )
    return gone, why, info


def exclusion(
    route: Route,
    probability: np.ndarray,
    meters: np.ndarray,
    peak_kw: np.ndarray,
    exempt: np.ndarray,
    cap: float,
    costs: CapCosts,
    tx: Transformers | None,
) -> Exclusion:
    """The buildings left out by the cap, judged both ways (see the module)."""
    n = len(route.xy)
    b_node = route.building_node
    ok = b_node >= 0
    e = np.zeros(n)
    drop = np.zeros(n)
    anchored = np.zeros(n, dtype=bool)
    load = np.zeros(n)
    met = np.zeros(n)
    np.add.at(e, b_node[ok], (probability * meters)[ok])
    np.add.at(drop, b_node[ok], (route.drop_m * costs.drop_per_m + costs.drop_each)[ok])
    np.add.at(load, b_node[ok], (probability * peak_kw)[ok])
    np.add.at(met, b_node[ok], (probability * meters)[ok])
    anchored[b_node[ok & exempt]] = True
    anchored[route.root] = True
    has_b = np.zeros(n, dtype=bool)
    has_b[b_node[ok]] = True

    def buildings(nodes: set[int]) -> int:
        return int(np.isin(b_node[ok], sorted(nodes)).sum())

    tree = [int(u) for u in route.depth_order]
    whole = dict.fromkeys(tree, 0)
    gone_lv, why_lv, info_lv = _view(
        route, [route.root], whole, e, drop, anchored, load, met, has_b, cap, costs, None
    )
    views: dict[str, Any] = {
        "basis": "lv",
        "lv": {"buildings_left_out": buildings(gone_lv), **info_lv},
    }
    gone, why = gone_lv, dict(why_lv)
    if tx is not None and tx.reach_m > 0:
        placed, label = _clusters(route, tx.reach_m, load)
        gone_mv, why_mv, info_mv = _view(
            route, placed, label, e, drop, anchored, load, met, has_b, cap, costs, tx
        )
        views["mv_lv"] = {"buildings_left_out": buildings(gone_mv), **info_mv}
        views["basis"] = "mv_lv"
        gone, why = gone_mv, dict(why_mv)
    excluded = ok & ~exempt & np.isin(b_node, np.fromiter(gone, dtype=np.int64, count=len(gone)))
    rows = [
        {
            "index": int(i),
            "node": int(b_node[i]),
            "expected_connections": round(float(probability[i] * meters[i]), 4),
            "cost_per_connection_usd": round(why[int(b_node[i])], 2)
            if np.isfinite(why[int(b_node[i])])
            else None,
        }
        for i in np.flatnonzero(excluded)
    ]
    return Exclusion(excluded=excluded, rows=rows, views=views)
