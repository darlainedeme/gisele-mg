"""Block 7's MV backbone option.

When the LV network from the power house fails, or passes only at a higher cost,
an MV backbone from the power house feeds pole-mounted transformers, each with its
own LV network. Everything sits on the routed tree the LV design uses (the Steiner
tree of `graph.route` on the routing graph), so both designs use the same pole
positions and differ in what hangs on them:

- m transformer sites by k-medoids along the tree, weighted by each connection
  node's P50 load: the weighted median of the whole tree, then the node farthest
  from the sites by load times distance, then Lloyd iterations (every tree node to
  its nearest site along the tree, every site to its cluster's weighted median)
  until the sites stop moving. On a tree the clusters are connected subtrees.
- With the LV reach limit (an LV feeder runs at most 1 km along the route from its transformer), the
  sites start from the fewest that put every connection node within reach (`cover`, the power house
  counted as one: its LV busbar feeds its own cluster), the extra sites are added as above, and a
  Lloyd move is taken only when the site's cluster stays within reach of it; so every count from the
  cover's up respects the limit.
- Each cluster's LV network is the LV engine's design rooted at its transformer,
  1 to `lv_feeders_max` feeders, the fewest that pass, grown on its route for
  the P90 set as the LV-only design is. The busbar is held at 1.0 pu: the
  transformer's off-load tap takes up the MV drop and its own regulation. A
  cluster whose site is the power house is fed from the power house's LV busbar,
  with no transformer.
- Each transformer is the smallest standard rating that carries its cluster's coincident P50 load at
  the loading limit, then upsized until it carries the P90 load (the LV growth rule). In a
  three-phase design, a cluster small enough for a single-phase 5, 10 or 16 kVA unit and without a
  three-phase meter also gets that option, across two phases with a 230 V LV network: the cheaper of
  the two that passes, transformer and LV cable together, is kept.
- The MV line is the tree's path from the power house to every transformer, sized
  by the same upgrade loop on the ACSR family at the MV voltage (P50, grown for
  P90), on one or two MV feeders. A single-phase or SWER line enters the balanced
  flow as its three-phase equivalent (`catalogue.mv_family`), and the LV behind a
  single-phase transformer as single-phase 230 V (`catalogue.single_phase_lv`).
- A step-up transformer at the power house for the MV feeders' coincident P90
  load, and a recloser at the head of each MV feeder.

`design_mv` designs one transformer count. `network.run_network` maps the counts
in parallel with the LV feeder counts and keeps the cheaper passing design of the
two kinds, on the cost basis of `comparison_cost` plus the present value of the losses.
"""

from __future__ import annotations

import heapq
import math
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from gisele.core.block7 import engine
from gisele.core.block7.bom import PoleParams, SerialDesign, _pole_shares, pole_classes, serialise
from gisele.core.block7.catalogue import (
    STEP_UP_1PH_KVA,
    STEP_UP_3PH_KVA,
    TX_1PH_KVA,
    TX_1PH_SMALL,
    TX_3PH_KVA,
    Conductor,
    family,
    mv_family,
    single_phase_lv,
    smallest_rating,
    tx_losses,
)
from gisele.core.block7.design_load import DayCase
from gisele.core.block7.graph import Route
from gisele.core.block7.pricing import (
    cost_of,
    design_cost,
    mv_line_cost,
    pole_unit,
    transformer_cost,
)

Adjacency = dict[int, list[tuple[int, float]]]


@dataclass(frozen=True)
class MvParams:
    system: str = "three_phase"  # three_phase, single_phase, swer
    mv_kv: float = 33.0
    swer_kv: float = 19.1
    v_min_pu: float = 0.95
    loading_limit: float = 0.8  # transformers
    lv_feeders_max: int = 3
    mv_feeders_max: int = 2
    lloyd_iterations: int = 30
    lv_reach_m: float = 0.0  # the LV reach limit along the route; 0: none
    # a transformer within this distance of the power house along the route is co-located: no MV
    # between them, its LV from the power house's busbar; 0: none
    colocation_m: float = 0.0
    # a three-phase design's small clusters may take a single-phase 5 to 16 kVA unit
    single_phase_units: bool = True

    @property
    def model_kv(self) -> float:
        """The voltage the balanced flow runs the MV line at (SWER: sqrt 3 times its
        phase-to-earth voltage, see `catalogue.mv_family`)."""
        return math.sqrt(3.0) * self.swer_kv if self.system == "swer" else self.mv_kv

    @property
    def single_phase(self) -> bool:
        return self.system in ("single_phase", "swer")


@dataclass(frozen=True)
class MvJob:
    """One transformer count to design: what a worker process or container needs
    besides the route."""

    m: int
    node_load: np.ndarray  # P50 kW at each node, before coincidence
    node_cust: np.ndarray
    load90: np.ndarray
    cust90: np.ndarray
    mode: str  # the LV mode
    lv: engine.DesignParams
    mv: MvParams
    coincidence: Callable[[int], float]
    costs: Mapping[str, float]
    poles: PoleParams
    node_3ph: np.ndarray | None = None  # three-phase meters at each node
    # the MV line rows priced as sourced packages: no conductor step
    package_rows: frozenset[str] = frozenset()
    # the daytime hour's load case; None: the design hour's alone
    day: DayCase | None = None


@dataclass
class Cell:
    """A transformer's LV cluster."""

    site: int  # the transformer's node (the power house's: fed from its busbar)
    nodes: list[int]  # the cluster's tree nodes, sorted
    plain: engine.Design | None  # LV at the P50 set
    grown: engine.Design | None  # the same route grown for the P90 set
    customers_p50: float
    customers_p90: float
    kva_p50: float
    kva_p90: float
    rating_p50: int | None
    rating: int | None  # after the P90 check; None at the power house's busbar
    lv_search: list[dict[str, Any]] = field(default_factory=list)
    reach_m: float = 0.0  # along the route from the site to its farthest connection node
    single_phase: bool = False  # a single-phase transformer with a 230 V LV network
    # the transformer and LV cost of each option tried (None: it did not pass)
    phase_costs: dict[str, float | None] = field(default_factory=dict)
    kva_day: float | None = None  # the daytime hour's kVA


@dataclass
class MvDesign:
    m: int
    system: str
    feasible: bool
    constraint: dict[str, Any] | None
    cells: list[Cell]
    mv_plain: engine.Design | None
    mv: engine.Design | None  # grown for the P90 set
    mv_route_m: float
    mv_edges: list[int]  # child nodes of the MV line's tree edges
    head_kva_p90: float
    step_up_kva: int | None
    costs: dict[str, float] = field(default_factory=dict)  # comparison_cost's parts
    # the transformer sites merged into the power house's own LV as co-located with it
    colocated: list[dict[str, Any]] = field(default_factory=list)
    # the P50 losses at the peak for the search's lifetime cost (`peak_losses`)
    losses: dict[str, float] = field(default_factory=dict)
    seconds: float = 0.0


# ------------------------------------------------------------------ the tree


def adjacency(route: Route) -> Adjacency:
    adj: Adjacency = {int(n): [] for n in route.depth_order}
    for n in route.depth_order[1:]:
        u, p, d = int(n), int(route.parent[n]), float(route.parent_len[n])
        adj[u].append((p, d))
        adj[p].append((u, d))
    for v in adj.values():
        v.sort()
    return adj


def nearest(adj: Adjacency, sources: list[int]) -> tuple[dict[int, int], dict[int, float]]:
    """Every tree node's nearest source along the tree (ties to the lower index): on a
    tree, each source's nodes form a connected subtree."""
    label: dict[int, int] = {}
    dist: dict[int, float] = {}
    heap = [(0.0, i, s) for i, s in enumerate(sources)]
    heapq.heapify(heap)
    while heap:
        d, i, u = heapq.heappop(heap)
        if u in label:
            continue
        label[u] = i
        dist[u] = d
        for v, w in adj[u]:
            if v not in label:
                heapq.heappush(heap, (d + w, i, v))
    return label, dist


def median(adj: Adjacency, nodes: set[int], start: int, w: Mapping[int, float]) -> int:
    """The weighted median of a connected set of tree nodes: the node none of whose
    hanging parts holds more than half the weight."""
    order = [start]
    par = {start: -1}
    i = 0
    while i < len(order):
        u = order[i]
        i += 1
        for v, _ in adj[u]:
            if v in nodes and v not in par:
                par[v] = u
                order.append(v)
    sub = {u: float(w.get(u, 0.0)) for u in order}
    for u in reversed(order[1:]):
        sub[par[u]] += sub[u]
    total = sub[start]
    if total <= 0:
        return start
    kids: dict[int, list[int]] = {}
    for u in order[1:]:
        kids.setdefault(par[u], []).append(u)
    u = start
    while True:
        heavy = [c for c in kids.get(u, []) if sub[c] > total / 2 + 1e-12]
        if not heavy:
            return u
        u = heavy[0]


def cover(route: Route, reach: float) -> list[int]:
    """The fewest tree nodes, the power house first, that put every connection node
    within `reach` metres along the tree of one of them. Bottom-up: a node keeps the
    farthest connection node below it that no site covers yet and the nearest site
    below it; a site goes on the node where that farthest node would otherwise pass
    out of reach at the parent. The greedy that is exact for covering on a tree; the
    power house covers what is left at the top."""
    n = len(route.xy)
    demand = np.zeros(n, dtype=bool)
    demand[route.terminals] = True
    need = np.full(n, -np.inf)  # farthest uncovered connection node below, inclusive
    have = np.full(n, np.inf)  # nearest site below, inclusive
    placed: list[int] = []
    for u in route.depth_order[:0:-1].tolist():
        nd = max(float(need[u]), 0.0 if demand[u] else -np.inf)
        hv = float(have[u])
        if nd + hv <= reach:
            nd = -np.inf
        ln = float(route.parent_len[u])
        if nd > -np.inf and nd + ln > reach:
            placed.append(u)
            nd, hv = -np.inf, 0.0
        p = int(route.parent[u])
        need[p] = max(need[p], nd + ln)
        have[p] = min(have[p], hv + ln)
    return [int(route.root), *sorted(placed)]


def _within(adj: Adjacency, cell: set[int], site: int, terms: set[int], reach: float) -> bool:
    """Every connection node of the cell within `reach` of `site` along the tree."""
    dist = {site: 0.0}
    q = deque([site])
    while q:
        u = q.popleft()
        for v, d in adj[u]:
            if v in cell and v not in dist:
                dist[v] = dist[u] + d
                if v in terms and dist[v] > reach + 1e-9:
                    return False
                q.append(v)
    return True


def _covering_sites(
    route: Route, adj: Adjacency, w: Mapping[int, float], m: int, iterations: int, reach: float
) -> list[int]:
    """k-medoids that keep every connection node within `reach` of its site: the cover
    first, the extra sites by load times distance, Lloyd moves only within reach."""
    med = cover(route, reach)
    terms = {int(t) for t in route.terminals}
    loaded = sorted(n for n, x in w.items() if x > 0)
    while len(med) < m:
        _, dist = nearest(adj, med)
        taken = set(med)
        cand = [t for t in loaded if t not in taken]
        if not cand:
            break
        best = max(cand, key=lambda t: (w[t] * dist[t], -t))
        if w[best] * dist[best] <= 0:
            break
        med.append(best)
    for _ in range(iterations):
        label, _ = nearest(adj, med)
        cells: list[set[int]] = [set() for _ in med]
        for u, i in label.items():
            cells[i].add(u)
        new = []
        for i, s in enumerate(med):
            t = median(adj, cells[i], s, w)
            new.append(t if t != s and _within(adj, cells[i], t, terms, reach) else s)
        # a site whose cluster holds no connection node has nothing to feed
        new = [s for s, c in zip(new, cells, strict=True) if c & terms]
        if new == med:
            break
        med = new
    return med


def sites(
    route: Route,
    adj: Adjacency,
    w: Mapping[int, float],
    m: int,
    iterations: int,
    reach: float = 0.0,
) -> list[int]:
    """k-medoids on the tree, weighted by load; sites whose cluster ends without load
    are dropped, so there may be fewer than m. With an LV reach, the sites respect it
    (`_covering_sites`), so there may be more than m when m is below the cover."""
    if reach > 0:
        return _covering_sites(route, adj, w, m, iterations, reach)
    loaded = sorted(n for n, x in w.items() if x > 0)
    if not loaded:
        return [route.root]
    med = [median(adj, set(adj), route.root, w)]
    while len(med) < m:
        _, dist = nearest(adj, med)
        best = max(loaded, key=lambda t: (w[t] * dist[t], -t))
        if w[best] * dist[best] <= 0:
            break
        med.append(best)
    for _ in range(iterations):
        label, _ = nearest(adj, med)
        cells: list[set[int]] = [set() for _ in med]
        for u, i in label.items():
            cells[i].add(u)
        new = [median(adj, cells[i], med[i], w) for i in range(len(med))]
        new = [s for s, c in zip(new, cells, strict=True) if sum(w.get(u, 0.0) for u in c) > 0]
        if new == med:
            break
        med = new
    return med


def colocate(
    route: Route, placed: list[int], within_m: float
) -> tuple[list[int], list[dict[str, Any]]]:
    """Transformer sites within `within_m` of the power house along the route are co-located with
    it: no MV line between them, and their clusters join the power house's own LV, fed from its
    busbar. The sites left, the power house first, and a record of each site merged."""
    if within_m <= 0:
        return placed, []
    d_root = route.dist_to_root()
    near = [s for s in placed if s != route.root and float(d_root[s]) <= within_m + 1e-9]
    if not near:
        return placed, []
    keep = [s for s in placed if s != route.root and s not in near]
    record = [{"node": int(s), "distance_m": round(float(d_root[s]), 1)} for s in near]
    return [route.root, *keep], record


def cell_route(route: Route, adj: Adjacency, nodes: set[int], root: int) -> Route:
    """The cluster's part of the tree, rooted at its transformer."""
    n = len(route.xy)
    parent = np.full(n, -1, dtype=np.int64)
    plen = np.zeros(n)
    pkind = np.full(n, "", dtype=object)
    in_tree = np.zeros(n, dtype=bool)
    order = [root]
    in_tree[root] = True
    q = deque([root])
    while q:
        u = q.popleft()
        for v, d in adj[u]:
            if v in nodes and not in_tree[v]:
                in_tree[v] = True
                parent[v] = u
                plen[v] = d
                pkind[v] = (
                    route.parent_kind[v] if int(route.parent[v]) == u else route.parent_kind[u]
                )
                order.append(v)
                q.append(v)
    terms = np.asarray([t for t in route.terminals.tolist() if t in nodes], dtype=np.int64)
    return Route(
        xy=route.xy,
        root=root,
        parent=parent,
        parent_len=plen,
        parent_kind=pkind,
        in_tree=in_tree,
        depth_order=np.asarray(order, dtype=np.int64),
        terminals=terms,
        building_ids=route.building_ids,
        building_node=route.building_node,
        drop_m=route.drop_m,
        unreachable=[],
        stats={},
    )


def mv_route(route: Route, site_nodes: list[int]) -> Route:
    """The tree's paths from the power house to the transformers."""
    n = len(route.xy)
    in_tree = np.zeros(n, dtype=bool)
    in_tree[route.root] = True
    for s in site_nodes:
        u = int(s)
        while u >= 0 and not in_tree[u]:
            in_tree[u] = True
            u = int(route.parent[u])
    parent = np.where(in_tree, route.parent, -1)
    parent[route.root] = -1
    plen = np.where(in_tree, route.parent_len, 0.0)
    pkind = np.where(in_tree, route.parent_kind, "").astype(object)
    order = [int(x) for x in route.depth_order.tolist() if in_tree[x]]
    return Route(
        xy=route.xy,
        root=route.root,
        parent=parent,
        parent_len=plen,
        parent_kind=pkind,
        in_tree=in_tree,
        depth_order=np.asarray(order, dtype=np.int64),
        terminals=np.asarray(sorted({int(s) for s in site_nodes}), dtype=np.int64),
        building_ids=route.building_ids,
        building_node=route.building_node,
        drop_m=route.drop_m,
        unreachable=[],
        stats={},
    )


def lv_family(mode: str, single_phase: bool) -> tuple[Conductor, ...]:
    """The LV conductors behind a transformer: single-phase 230 V behind a single-phase
    unit (`catalogue.single_phase_lv`), three-phase 400 V otherwise."""
    fam = family(mode)
    return single_phase_lv(fam) if single_phase else fam


# ------------------------------------------------------------------ one transformer count


def _kva(load: float, cust: float, coincidence: Callable[[int], float], pf: float) -> float:
    return load * float(coincidence(max(round(cust), 1))) / pf if load > 0 else 0.0


_LvBest = tuple[float, engine.Design, engine.Design]


def _cell_lv(
    cr: Route,
    loads: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    fam: tuple[Conductor, ...],
    job: MvJob,
    lv_dp: engine.DesignParams,
    day: DayCase | None = None,
) -> tuple[_LvBest | None, list[dict[str, Any]]]:
    """A cluster's LV network from its transformer: the fewest feeders, 1 to
    `lv_feeders_max`, that pass at P50 and grown for P90, as a transformer's LV is
    usually built; with the cable and breaker cost."""
    load, cust, l90, c90 = loads
    best: _LvBest | None = None
    search: list[dict[str, Any]] = []
    for k in range(1, max(min(job.mv.lv_feeders_max, len(cr.terminals)), 1) + 1):
        plain = engine.design(
            cr, load, cust, k, fam, job.coincidence, lv_dp, False, reach_nodes=cr.terminals
        )
        grown = None
        if plain.feasible:
            grown = engine.grow_cases(cr, plain, l90, c90, fam, job.coincidence, lv_dp, day)
        ok = grown is not None and grown.feasible
        cost = round(design_cost(grown, fam, job.costs), 2) if ok else None
        search.append(
            {
                "k": k,
                "feasible": plain.feasible,
                "feasible_p90": ok,
                "cost_usd": cost,
                "constraint": plain.constraint if not plain.feasible else None,
            }
        )
        if ok and cost is not None and grown is not None:
            best = (cost, plain, grown)
            break
    return best, search


def design_mv(route: Route, job: MvJob) -> MvDesign:
    t0 = time.perf_counter()
    mv = job.mv
    adj = adjacency(route)
    w = {int(n): float(job.node_load[n]) for n in np.flatnonzero(job.node_load > 0)}
    placed = sites(route, adj, w, job.m, mv.lloyd_iterations, mv.lv_reach_m)
    label, to_site = nearest(adj, placed)
    groups: list[list[int]] = [[] for _ in placed]
    for u, i in label.items():
        groups[i].append(u)
    placed, colocated = colocate(route, placed, mv.colocation_m)
    if colocated:
        # the clusters again around the power house and the sites left, so each stays
        # connected along the tree; the co-located clusters' LV runs from the busbar
        label, to_site = nearest(adj, placed)
        groups = [[] for _ in placed]
        for u, i in label.items():
            groups[i].append(u)
    terms = {int(t) for t in route.terminals}
    fam = lv_family(job.mode, mv.single_phase)
    ratings = TX_1PH_KVA if mv.single_phase else TX_3PH_KVA
    small = mv.single_phase_units and not mv.single_phase
    pf = job.lv.power_factor
    lv_dp = replace(job.lv, losses=False)  # the chosen design's losses come from `check`
    cells: list[Cell] = []

    def fail(kind: str, detail: str, **extra: Any) -> MvDesign:
        return MvDesign(
            m=job.m,
            system=mv.system,
            feasible=False,
            constraint={"kind": kind, "detail": detail, **extra},
            cells=cells,
            mv_plain=None,
            mv=None,
            mv_route_m=0.0,
            mv_edges=[],
            head_kva_p90=0.0,
            step_up_kva=None,
            seconds=round(time.perf_counter() - t0, 3),
        )

    if all(s == route.root for s in placed):
        return fail(
            "none",
            "every cluster is the power house's"
            + (" once the transformers next to it are co-located" if colocated else "")
            + ": that is the LV-only design",
        )
    for site, nodes in zip(placed, groups, strict=True):
        members = sorted(nodes)
        mask = np.zeros(len(route.xy), dtype=bool)
        mask[members] = True
        load = np.where(mask, job.node_load, 0.0)
        cust = np.where(mask, job.node_cust, 0.0)
        l90 = np.where(mask, job.load90, 0.0)
        c90 = np.where(mask, job.cust90, 0.0)
        cr = cell_route(route, adj, set(members), site)
        c50, c90s = float(cust.sum()), float(c90.sum())
        kva50 = _kva(float(load.sum()), c50, job.coincidence, pf)
        kva90 = _kva(float(l90.sum()), c90s, job.coincidence, pf)
        day = None if job.day is None else job.day.masked(mask)
        kva_day = 0.0 if day is None else day.kva(job.coincidence, pf)
        kva_top = max(kva50, kva90, kva_day)
        at_ph = site == route.root
        three = job.node_3ph is not None and float(np.asarray(job.node_3ph)[members].sum()) > 0
        # the design's own kind first (a failure is reported on it), then a small
        # single-phase unit where the cluster allows one
        options: list[tuple[str, bool, tuple[Conductor, ...], tuple[int, ...]]] = [
            ("single_phase" if mv.single_phase else "three_phase", mv.single_phase, fam, ratings)
        ]
        fits = smallest_rating(kva_top, TX_1PH_SMALL, mv.loading_limit)
        if small and not at_ph and not three and fits is not None:
            options.append(("single_phase", True, lv_family(job.mode, True), TX_1PH_SMALL))
        kept: tuple[float, bool, _LvBest, list[dict[str, Any]], int | None, int | None] | None
        kept = None
        first: tuple[_LvBest | None, list[dict[str, Any]], int | None] | None = None
        phase_costs: dict[str, float | None] = {}
        for name, one, fam_o, ratings_o in options:
            best, search = _cell_lv(cr, (load, cust, l90, c90), fam_o, job, lv_dp, day)
            r50 = None if at_ph else smallest_rating(kva50, ratings_o, mv.loading_limit)
            r90 = None if at_ph else smallest_rating(kva_top, ratings_o, mv.loading_limit)
            if first is None:
                first = (best, search, r90)
            ok = best is not None and (at_ph or r90 is not None)
            total = None
            if ok and best is not None:
                total = best[0] + (0.0 if r90 is None else transformer_cost(r90, job.costs, one))
            phase_costs[name] = None if total is None else round(total, 2)
            if total is not None and best is not None and (kept is None or total < kept[0]):
                kept = (total, one, best, search, r50, r90)
        assert first is not None
        best, search, r90 = (kept[2], kept[3], kept[5]) if kept else first
        r50 = kept[4] if kept else None
        cells.append(
            Cell(
                site=site,
                nodes=members,
                plain=best[1] if best else None,
                grown=best[2] if best else None,
                customers_p50=round(c50, 3),
                customers_p90=round(c90s, 3),
                kva_p50=round(kva50, 3),
                kva_p90=round(kva90, 3),
                rating_p50=r50,
                rating=r90,
                lv_search=search,
                reach_m=round(max((to_site[u] for u in members if u in terms), default=0.0), 1),
                single_phase=kept[1] if kept else mv.single_phase,
                phase_costs=phase_costs if len(options) > 1 else {},
                kva_day=None if day is None else round(kva_day, 3),
            )
        )
        if best is None:
            worst = next((s["constraint"] for s in search if s["constraint"]), None)
            return fail(
                "lv",
                f"the LV network of the transformer at node {site} passes at no feeder count "
                f"from 1 to {len(search)}",
                site=site,
                binding=worst,
            )
        if not at_ph and r90 is None:
            return fail(
                "transformer",
                f"the cluster at node {site} needs {kva_top:.0f} kVA, above the largest "
                f"pole-mounted rating ({ratings[-1]} kVA) at {mv.loading_limit:.0%}",
                site=site,
            )

    # the MV line to every transformer away from the power house
    mv_sites = [c.site for c in cells if c.site != route.root]
    mr = mv_route(route, mv_sites)
    n = len(route.xy)
    m50, n50, m90, n90 = (np.zeros(n) for _ in range(4))
    for c in cells:
        if c.site == route.root:
            continue
        idx = c.nodes
        m50[c.site] += float(job.node_load[idx].sum())
        n50[c.site] += float(job.node_cust[idx].sum())
        m90[c.site] += float(job.load90[idx].sum())
        n90[c.site] += float(job.cust90[idx].sum())
    day_mv = None
    if job.day is not None:
        # the daytime hour's case on the MV line: each cluster's load at its transformer
        ld, nd, xd = (np.zeros(n) for _ in range(3))
        for c in cells:
            if c.site != route.root:
                ld[c.site] += float(job.day.load[c.nodes].sum())
                nd[c.site] += float(job.day.cust[c.nodes].sum())
                xd[c.site] = max(xd[c.site], float(job.day.run_extra[c.nodes].max()))
        day_mv = replace(job.day, load=ld, cust=nd, run_extra=xd, tan=None)
    fam_mv = mv_family(mv.system)
    dp_mv = engine.DesignParams(
        lv_kv=mv.model_kv,
        power_factor=pf,
        v_min_pu=mv.v_min_pu,
        thermal_limit=job.lv.thermal_limit,
        breaker_floor=False,
        losses=False,
        to_the_end=job.lv.to_the_end,
    )
    reach = np.asarray(sorted(mv_sites), dtype=np.int64)
    best_mv: tuple[float, engine.Design, engine.Design] | None = None
    tried: list[dict[str, Any]] = []
    for k in range(1, min(mv.mv_feeders_max, len(mv_sites)) + 1):
        plain = engine.design(mr, m50, n50, k, fam_mv, job.coincidence, dp_mv, False, reach)
        grown = None
        if plain.feasible:
            grown = engine.grow_cases(mr, plain, m90, n90, fam_mv, job.coincidence, dp_mv, day_mv)
        ok = grown is not None and grown.feasible
        tried.append({"k": k, "feasible": ok, "constraint": (grown or plain).constraint})
        if ok and grown is not None:
            cost = mv_line_cost(grown, mv.system, mv.mv_kv, job.costs, job.package_rows) + len(
                grown.feeders
            ) * cost_of(job.costs, "mv_recloser")
            best_mv = (cost, plain, grown)
            break  # one MV feeder unless it cannot carry the load
    if best_mv is None:
        worst = next((t["constraint"] for t in tried if t["constraint"]), None)
        return fail("mv", "no MV feeder count passes the checks", binding=worst)
    head90 = _kva(float(m90.sum()), float(n90.sum()), job.coincidence, pf)
    head50 = _kva(float(m50.sum()), float(n50.sum()), job.coincidence, pf)
    ups = STEP_UP_1PH_KVA if mv.single_phase else STEP_UP_3PH_KVA
    head_day = 0.0 if day_mv is None else day_mv.kva(job.coincidence, pf)
    step_up = smallest_rating(max(head50, head90, head_day), ups, mv.loading_limit)
    if step_up is None:
        return fail(
            "step_up",
            f"the MV load, {max(head50, head90):.0f} kVA, is above the largest "
            f"{'SWER isolating or single-phase' if mv.single_phase else 'step-up'} transformer "
            f"({ups[-1]} kVA) at {mv.loading_limit:.0%}",
        )
    mv_edges = [int(x) for x in mr.depth_order[1:]]
    design = MvDesign(
        colocated=colocated,
        m=job.m,
        system=mv.system,
        feasible=True,
        constraint=None,
        cells=cells,
        mv_plain=best_mv[1],
        mv=best_mv[2],
        mv_route_m=round(float(mr.parent_len[mv_edges].sum()) if mv_edges else 0.0, 1),
        mv_edges=mv_edges,
        head_kva_p90=round(head90, 3),
        step_up_kva=step_up,
    )
    design.costs = comparison_cost(route, adj, design, job)
    design.losses = peak_losses(route, adj, design, job)
    design.seconds = round(time.perf_counter() - t0, 3)
    return design


def _busbar_kw(c: Cell, job: MvJob) -> float:
    """The coincident load of a cluster with no LV line: every customer on its transformer's
    own pole, at their customers' multiplier."""
    kw, n = float(job.node_load[c.nodes].sum()), float(job.node_cust[c.nodes].sum())
    return kw * float(job.coincidence(max(round(n), 1)))


def peak_losses(route: Route, adj: Adjacency, d: MvDesign, job: MvJob) -> dict[str, float]:
    """A finished design's losses at the P50 peak, for the search's lifetime cost: each cluster's LV
    and the MV line from one power flow each on the conductors as grown, the transformers' load
    losses at their P50 kVA and their no-load losses, from their ratings. Lighter than `electrical`:
    no P90 flow and no lower load levels, which the lifetime cost takes as the square of the
    load."""
    lines = 0.0
    at_kw = 0.0  # the clusters' coincident load, what these losses stand for
    for c in d.cells:
        if c.grown is None or not c.grown.lines:
            at_kw += _busbar_kw(c, job)
            continue
        cr = cell_route(route, adj, set(c.nodes), c.site)
        mask = np.zeros(len(route.xy), dtype=bool)
        mask[c.nodes] = True
        a = engine.check(
            cr,
            c.grown,
            np.where(mask, job.node_load, 0.0),
            np.where(mask, job.node_cust, 0.0),
            lv_family(job.mode, c.single_phase),
            job.coincidence,
            job.lv,
            peak_loss=True,
        )
        lines += float(a.get("loss_peak_kw") or 0.0)
        at_kw += float(a.get("coincident_load_kw") or 0.0)
    if d.mv is not None:
        mr = mv_route(route, [c.site for c in d.cells if c.site != route.root])
        n = len(route.xy)
        m50, n50 = np.zeros(n), np.zeros(n)
        for c in d.cells:
            if c.site != route.root:
                m50[c.site] += float(job.node_load[c.nodes].sum())
                n50[c.site] += float(job.node_cust[c.nodes].sum())
        dp_mv = engine.DesignParams(
            lv_kv=job.mv.model_kv,
            power_factor=job.lv.power_factor,
            v_min_pu=job.mv.v_min_pu,
            thermal_limit=job.lv.thermal_limit,
            breaker_floor=False,
        )
        b = engine.check(
            mr, d.mv, m50, n50, mv_family(job.mv.system), job.coincidence, dp_mv, peak_loss=True
        )
        lines += float(b.get("loss_peak_kw") or 0.0)
    no_load = load = 0.0
    for c in d.cells:
        if c.rating is not None:
            p0, pk = transformer_losses_kw(c.rating, c.kva_p50, c.single_phase)
            no_load, load = no_load + p0, load + pk
    if d.step_up_kva:
        head50 = sum(c.kva_p50 for c in d.cells if c.site != route.root)
        p0, pk = transformer_losses_kw(d.step_up_kva, head50)
        no_load, load = no_load + p0, load + pk
    return {
        "line_peak_kw": round(lines, 4),
        "transformer_peak_kw": round(load, 4),
        "no_load_kw": round(no_load, 4),
        **({"coincident_kw": round(at_kw, 4)} if job.lv.loss_reference else {}),
    }


# ------------------------------------------------------------------ the comparison


def edge_key(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def mv_keys(route: Route, d: MvDesign) -> set[tuple[int, int]]:
    return {edge_key(c, int(route.parent[c])) for c in d.mv_edges}


def lv_only_edges(cr: Route, g: engine.Design, under_mv: set[tuple[int, int]]) -> list[int]:
    """The cluster's LV edges (children in its own rooting) not under the MV line."""
    edges = {a for ln in g.lines for a in ln.nodes[:-1]}
    return sorted(c for c in edges if edge_key(c, int(cr.parent[c])) not in under_mv)


def comparison_cost(route: Route, adj: Adjacency, d: MvDesign, job: MvJob) -> dict[str, float]:
    """The MV+LV design on the LV-only design's cost basis plus what MV adds: LV
    cable and breakers, LV poles where no MV line runs (on the MV line the LV hangs
    under its poles), the MV line per km with any larger conductor, the
    transformers, the step-up and the reclosers."""
    under = mv_keys(route, d)
    lv_cable = 0.0
    poles = 0.0
    for c in d.cells:
        assert c.grown is not None
        lv_cable += design_cost(c.grown, lv_family(job.mode, c.single_phase), job.costs)
        cr = cell_route(route, adj, set(c.nodes), c.site)
        keep = lv_only_edges(cr, c.grown, under)
        conn = {int(n) for f in c.grown.feeders for n in (*f.loads, *f.ends)}
        shares, _ = _pole_shares(cr, keep, conn, job.poles)
        poles += sum(shares.values())
    assert d.mv is not None
    out = {
        "lv_cable_and_breakers": lv_cable,
        "lv_poles": poles * pole_unit(job.costs),
        "mv_line": mv_line_cost(d.mv, d.system, job.mv.mv_kv, job.costs, job.package_rows),
        "transformers": sum(
            transformer_cost(c.rating, job.costs, c.single_phase)
            for c in d.cells
            if c.rating is not None
        ),
        "step_up": float(d.step_up_kva or 0) * cost_of(job.costs, "step_up_transformer"),
        "mv_protection": len(d.mv.feeders) * cost_of(job.costs, "mv_recloser"),
    }
    out = {k: round(v, 2) for k, v in out.items()}
    out["total"] = round(sum(out.values()), 2)
    out["lv_poles_count"] = round(poles, 1)
    return out


# ------------------------------------------------------------------ the chosen design


def serialise_mv(
    route: Route,
    d: MvDesign,
    b_meters: np.ndarray,
    b_meters_3ph: np.ndarray,
    pp_: PoleParams,
) -> tuple[SerialDesign, dict[str, int]]:
    """The clusters' LV networks as one serial design for `bom.prune` (feeders numbered
    across the clusters, each edge in its cluster's rooting); LV poles only where no MV
    line runs. Also the LV pole classes on those edges."""
    adj = adjacency(route)
    under = mv_keys(route, d)
    parts: list[SerialDesign] = []
    classes = {"terminal": 0, "junction": 0, "angle": 0, "drop": 0, "intermediate": 0}
    offset = 0
    for c in d.cells:
        assert c.grown is not None
        cr = cell_route(route, adj, set(c.nodes), c.site)
        g = _renumber(c.grown, offset)
        offset += len(c.grown.feeders)
        s = serialise(cr, g, b_meters, b_meters_3ph, pp_)
        keep = set(lv_only_edges(cr, c.grown, under))
        s.edge_poles = {e: (v if e in keep else 0.0) for e, v in s.edge_poles.items()}
        conn = {int(n) for f in g.feeders for n in (*f.loads, *f.ends)}
        for k, v in pole_classes(cr, sorted(keep), conn, pp_).items():
            classes[k] += v
        parts.append(s)
    rows = np.cumsum([0] + [len(s.fe_child) for s in parts])
    first = parts[0]
    return (
        SerialDesign(
            fe_feeder=np.concatenate([s.fe_feeder for s in parts]),
            fe_child=np.concatenate([s.fe_child for s in parts]),
            fe_parent=np.concatenate([s.fe_parent for s in parts]),
            fe_len=np.concatenate([s.fe_len for s in parts]),
            fe_cond=np.concatenate([s.fe_cond for s in parts]),
            fe_order=np.concatenate([s.fe_order + rows[i] for i, s in enumerate(parts)]),
            node_feeder={k: v for s in parts for k, v in s.node_feeder.items()},
            b_node=first.b_node,
            b_drop=first.b_drop,
            b_meters=first.b_meters,
            b_meters_3ph=first.b_meters_3ph,
            edge_poles={k: v for s in parts for k, v in s.edge_poles.items()},
            edge_kind={k: v for s in parts for k, v in s.edge_kind.items()},
            root=route.root,
            reuse_existing=pp_.reuse_existing,
        ),
        classes,
    )


def _renumber(g: engine.Design, offset: int) -> engine.Design:
    """A cluster's design with its feeders numbered after the clusters before it."""
    feeders = [
        engine.Feeder(
            fid=f.fid + offset,
            loads=list(f.loads),
            edges=list(f.edges),
            customers=f.customers,
            peak_kw=f.peak_kw,
            ends=list(f.ends),
        )
        for f in g.feeders
    ]
    lines = [
        engine.Line(
            feeder=ln.feeder + offset,
            child=ln.child,
            parent=ln.parent,
            nodes=list(ln.nodes),
            length_m=ln.length_m,
            conductor=ln.conductor,
            p_kw=ln.p_kw,
            loading=ln.loading,
        )
        for ln in g.lines
    ]
    return engine.Design(
        k=g.k,
        feasible=g.feasible,
        feeders=feeders,
        lines=lines,
        v_min_pu=g.v_min_pu,
        v_min_node=g.v_min_node,
        v_min_feeder=None if g.v_min_feeder is None else g.v_min_feeder + offset,
        max_loading=g.max_loading,
        breakers_a={f + offset: a for f, a in g.breakers_a.items()},
        iterations=g.iterations,
        constraint=g.constraint,
        sc_ratio_grid=g.sc_ratio_grid,
        losses_kw=dict(g.losses_kw),
    )


def transformer_losses_kw(
    rating: int, kva: float, single_phase: bool = False
) -> tuple[float, float]:
    """(no-load kW, load-loss kW at `kva`) from the typical table of the unit's kind."""
    p0, pk = tx_losses(rating, single_phase)
    return p0 / 1000.0, pk / 1000.0 * (kva / rating) ** 2


def _shifted(part: dict[str, np.ndarray], offset: int, source: int) -> dict[str, np.ndarray]:
    """One cluster's flow results with its feeders numbered as the site's (the clusters' feeders in
    turn, as block 7's rows) and its source node."""
    out = dict(part)
    bf = part["bus_feeder"]
    out["bus_feeder"] = np.where(bf >= 0, bf + offset, -1)
    out["line_feeder"] = part["line_feeder"] + offset
    out["bus_source"] = np.full(len(bf), source, dtype=np.int64)
    return out


def _joined(parts: list[dict[str, np.ndarray]]) -> dict[str, np.ndarray]:
    if not parts:
        return {}
    return {k: np.concatenate([x[k] for x in parts]) for k in parts[0]}


def electrical(
    route: Route,
    d: MvDesign,
    job: MvJob,
    nodes: Any = (),
    profile: dict[str, dict[str, np.ndarray]] | None = None,
    tx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The chosen MV+LV design's checks: each cluster's LV at the P50 and P90 sets (with losses at
    the three load levels, by feeder too), the MV line at both, the transformers' losses; the worst
    voltages and loadings. `nodes`: the connection nodes whose voltage at P50 the motors' starting
    check reads. `profile`: a dict the flows' bus and line results are written to, by case: the
    clusters' LV at P50 and P90 on the grown designs and at P50 before growth, the MV line at the
    same three."""
    adj = adjacency(route)
    lv50: list[dict[str, Any]] = []
    lv90: list[dict[str, Any]] = []
    losses = {"peak": 0.0, "half": 0.0, "fifth": 0.0}
    parts: dict[str, list[dict[str, np.ndarray]]] = {"p50": [], "p90_horizon": [], "p50_plain": []}
    offset = 0
    for c in d.cells:
        assert c.grown is not None
        here, offset = offset, offset + len(c.grown.feeders)
        if not c.grown.lines:  # every customer on the transformer's own pole
            busbar = {"status": "passes", "v_min_pu": 1.0, "max_loading": 0.0}
            lv50.append({"site": c.site, **busbar, "detail": "no LV line: on the busbar"})
            if job.lv.loss_reference:
                lv50[-1]["busbar_load_kw"] = round(_busbar_kw(c, job), 4)
            lv90.append({"site": c.site, **busbar, "detail": "no LV line: on the busbar"})
            continue
        cr = cell_route(route, adj, set(c.nodes), c.site)
        fam = lv_family(job.mode, c.single_phase)
        mask = np.zeros(len(route.xy), dtype=bool)
        mask[c.nodes] = True
        got: dict[str, dict[str, np.ndarray]] = {k: {} for k in parts}
        keep = profile is not None
        # The cluster's LV from its transformer's busbar at its tap and load
        site_tx = ((tx or {}).get("sites") or {}).get(str(c.site)) or {}
        dp_bus50 = replace(job.lv, source_v_pu=float(site_tx.get("v_lv_p50_pu", 1.0)))
        dp_bus90 = replace(job.lv, source_v_pu=float(site_tx.get("v_lv_p90_pu", 1.0)))
        a = engine.check(
            cr,
            c.grown,
            np.where(mask, job.node_load, 0.0),
            np.where(mask, job.node_cust, 0.0),
            fam,
            job.coincidence,
            dp_bus50,
            True,
            nodes=[n for n in nodes if mask[int(n)]],
            profile=got["p50"] if keep else None,
        )
        b = engine.check(
            cr,
            c.grown,
            np.where(mask, job.load90, 0.0),
            np.where(mask, job.cust90, 0.0),
            fam,
            job.coincidence,
            dp_bus90,
            profile=got["p90_horizon"] if keep else None,
        )
        if keep and c.plain is not None and c.plain.feasible:
            engine.check(
                cr,
                c.plain,
                np.where(mask, job.node_load, 0.0),
                np.where(mask, job.node_cust, 0.0),
                fam,
                job.coincidence,
                job.lv,
                profile=got["p50_plain"],
            )
        for k, v in got.items():
            if v:
                parts[k].append(_shifted(v, here, c.site))
        lv50.append({"site": c.site, **a})
        lv90.append({"site": c.site, **b})
        for k in losses:
            losses[k] += float((a.get("losses_kw") or {}).get(k, 0.0))
    assert d.mv is not None
    mr = mv_route(route, [c.site for c in d.cells if c.site != route.root])
    n = len(route.xy)
    m50, n50, m90, n90 = (np.zeros(n) for _ in range(4))
    for c in d.cells:
        if c.site != route.root:
            m50[c.site] += float(job.node_load[c.nodes].sum())
            n50[c.site] += float(job.node_cust[c.nodes].sum())
            m90[c.site] += float(job.load90[c.nodes].sum())
            n90[c.site] += float(job.cust90[c.nodes].sum())
    fam_mv = mv_family(job.mv.system)
    dp_mv = engine.DesignParams(
        lv_kv=job.mv.model_kv,
        power_factor=job.lv.power_factor,
        v_min_pu=job.mv.v_min_pu,
        thermal_limit=job.lv.thermal_limit,
        breaker_floor=False,
    )
    keep = profile is not None
    mvp: dict[str, dict[str, np.ndarray]] = {"mv_p50": {}, "mv_p90": {}, "mv_p50_plain": {}}
    src_tx = (tx or {}).get("source") or {}
    mv50 = engine.check(
        mr,
        d.mv,
        m50,
        n50,
        fam_mv,
        job.coincidence,
        replace(dp_mv, source_v_pu=float(src_tx.get("p50", 1.0))),
        True,
        profile=mvp["mv_p50"] if keep else None,
    )
    mv90 = engine.check(
        mr,
        d.mv,
        m90,
        n90,
        fam_mv,
        job.coincidence,
        replace(dp_mv, source_v_pu=float(src_tx.get("p90", 1.0))),
        profile=mvp["mv_p90"] if keep else None,
    )
    if profile is not None:
        if d.mv_plain is not None and d.mv_plain.feasible:
            engine.check(
                mr,
                d.mv_plain,
                m50,
                n50,
                fam_mv,
                job.coincidence,
                dp_mv,
                profile=mvp["mv_p50_plain"],
            )
        profile.update({k: _joined(v) for k, v in parts.items() if v})
        profile.update({k: v for k, v in mvp.items() if v})
    for k in losses:
        losses[k] += float((mv50.get("losses_kw") or {}).get(k, 0.0))
    no_load = 0.0
    load_loss = {"peak": 0.0, "half": 0.0, "fifth": 0.0}
    tx_sites = (tx or {}).get("sites") or {}
    for c in d.cells:
        if c.rating is None:
            continue
        row = tx_sites.get(str(c.site)) or {}
        if "losses_kw" in row:
            # The unit's losses from the flow, less its no-load part counted every hour
            p0 = float(row["p0_w"]) / 1000.0
            for k in load_loss:
                load_loss[k] += max(float(row["losses_kw"][k]) - p0, 0.0)
            no_load += p0
            continue
        for k, scale in (("peak", 1.0), ("half", 0.5), ("fifth", 0.2)):
            p0, pk = transformer_losses_kw(c.rating, c.kva_p50 * scale, c.single_phase)
            load_loss[k] += pk
        no_load += p0
    if d.step_up_kva and "losses_kw" in src_tx:
        p0 = float(src_tx["p0_w"]) / 1000.0
        for k in load_loss:
            load_loss[k] += max(float(src_tx["losses_kw"][k]) - p0, 0.0)
        no_load += p0
    elif d.step_up_kva:
        head50 = sum(c.kva_p50 for c in d.cells if c.site != route.root)
        for k, scale in (("peak", 1.0), ("half", 0.5), ("fifth", 0.2)):
            p0, pk = transformer_losses_kw(d.step_up_kva, head50 * scale)
            load_loss[k] += pk
        no_load += p0
    worst50 = min((x for x in lv50 if "v_min_pu" in x), key=lambda x: x["v_min_pu"], default={})
    worst90 = min((x for x in lv90 if "v_min_pu" in x), key=lambda x: x["v_min_pu"], default={})
    return {
        "lv_p50": lv50,
        "lv_p90": lv90,
        "lv_v_min_pu": worst50.get("v_min_pu"),
        "lv_v_min_site": worst50.get("site"),
        "lv_v_min_p90_pu": worst90.get("v_min_pu"),
        "lv_max_loading": max((x.get("max_loading", 0.0) for x in lv50), default=0.0),
        "lv_p90_status": "passes" if all(x.get("status") == "passes" for x in lv90) else "fails",
        "mv_p50": mv50,
        "mv_p90": mv90,
        "line_losses_kw": {k: round(v, 4) for k, v in losses.items()},
        "transformer_load_losses_kw": {k: round(v, 4) for k, v in load_loss.items()},
        "transformer_no_load_kw": round(no_load, 4),
    }


# ------------------------------------------------------------- Transformers in the flow
# The no-load and load losses per rating (owner, 10 Dec 2026: the stated values, never a split of
# totals). No standard table with the two apart was found: the EN 50588-1 preview stops before its
# tables, IS 1180 prints totals at 50% and 100% load only, and EUR-Lex served no text of Regulation
# (EU) 548/2014 to the reader. These are a manufacturer's
# component losses: Rhino Electric, oil-immersed three-phase distribution transformers, 11/0.4 kV,
# uk 4% (rows T3_128 to T3_133). Tag: reference (manufacturer). Ratings
# it does not list keep block 7's table, flagged.
TX_COMPONENT_W: dict[int, tuple[float, float]] = {
    50: (170.0, 870.0),
    100: (290.0, 1500.0),
    160: (400.0, 2200.0),
    200: (480.0, 2600.0),
    250: (560.0, 3050.0),
    315: (670.0, 3650.0),
}
TX_COMPONENT_UK_PCT = 4.0
TX_COMPONENT_SOURCE = (
    "Rhino Electric, 11/0.4 kV three-phase oil-immersed, no-load and load losses and uk 4% "
    "(rows T3_128 to T3_133); reference (manufacturer): no standard's table with the two losses "
    "apart was found"
)
TX_I0_PCT = 1.0  # no-load current, %: not on the sheet; placeholder


def tx_components(rating: int, single_phase: bool = False) -> tuple[float, float, str]:
    """(no-load W, load-loss W at the rating, source) for the transformer in the flow."""
    if not single_phase and rating in TX_COMPONENT_W:
        p0, pk = TX_COMPONENT_W[rating]
        return p0, pk, "manufacturer"
    p0, pk = tx_losses(rating, single_phase)
    return p0, pk, "today's table (no component source found)"


TAPS = (
    -2,
    -1,
    0,
    1,
    2,
)  # off-load taps, +/-2 x 2.5% (EN 50588-1's preferred range)
TAP_STEP_PCT = 2.5
V_TAP_MAX = 1.05  # the busbar may not pass this at the P50 case


def _tx_flow(
    v_source: float,
    kv_hv: float,
    rating_kva: float,
    p0_w: float,
    pk_w: float,
    uk_pct: float,
    p_kw: float,
    q_kvar: float,
    tap: int,
    load_on_lv: bool = True,
) -> tuple[float, float]:
    """One transformer and its load: (the far terminal's voltage, pu; the unit's losses, kW).
    `load_on_lv`: a distribution unit fed from the MV at `v_source`; else the step-up, its LV at the
    power house's busbar (`v_source`) and the MV load on its HV side."""
    import warnings

    import pandapower as pp

    net = engine._empty_net()
    hv = pp.create_bus(net, vn_kv=kv_hv)
    lv = pp.create_bus(net, vn_kv=0.4)
    pp.create_ext_grid(net, hv if load_on_lv else lv, vm_pu=v_source)
    pp.create_transformer_from_parameters(
        net,
        hv,
        lv,
        sn_mva=rating_kva / 1000.0,
        vn_hv_kv=kv_hv,
        vn_lv_kv=0.4,
        vkr_percent=pk_w / (rating_kva * 10.0),
        vk_percent=max(uk_pct, pk_w / (rating_kva * 10.0) + 0.1),
        pfe_kw=p0_w / 1000.0,
        i0_percent=TX_I0_PCT,
        tap_side="hv",
        tap_neutral=0,
        tap_min=min(TAPS),
        tap_max=max(TAPS),
        tap_step_percent=TAP_STEP_PCT,
        tap_pos=tap,
        tap_changer_type="Ratio",  # pandapower 3: without it the tap is ignored
    )
    pp.create_load(net, lv if load_on_lv else hv, p_mw=p_kw / 1000.0, q_mvar=q_kvar / 1000.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        pp.runpp(net, numba=False)
    far = lv if load_on_lv else hv
    return float(net.res_bus.vm_pu.at[far]), float(net.res_trafo.pl_mw.iat[0]) * 1000.0


def _pick_tap(flow: Callable[[int], tuple[float, float]]) -> int:
    """The tap whose P50 voltage is nearest 1.0 pu without passing 1.05 (the nearest overall if
    every tap passes it)."""
    v = {t: flow(t)[0] for t in TAPS}
    ok = [t for t in TAPS if v[t] <= V_TAP_MAX + 1e-12] or list(TAPS)
    return min(ok, key=lambda t: (abs(v[t] - 1.0), abs(t)))


def transformer_flow(route: Route, d: MvDesign, job: MvJob) -> dict[str, Any]:
    """The MV flow gives each unit's HV voltage; a pandapower transformer (no-load and load losses
    and uk from `tx_components`, no-load current a placeholder) carries its cluster's load (the LV
    flow's coincident load and line losses) to its LV busbar. One off-load tap per unit, chosen at
    the P50 case (the busbar nearest 1.0 pu without passing 1.05) and held for the design horizon.
    The step-up does the same for the MV source. A cluster whose LV then fails at the design horizon
    is grown again from its busbar's voltage. Single-phase units keep their busbar at 1.0 pu: not
    implemented."""
    adj = adjacency(route)
    pf = job.lv.power_factor
    tanp = math.tan(math.acos(pf))
    kv = job.mv.model_kv
    sites: dict[int, dict[str, Any]] = {}
    loads: dict[str, dict[int, float]] = {"p50": {}, "p90": {}}
    for c in d.cells:
        assert c.grown is not None
        mask = np.zeros(len(route.xy), dtype=bool)
        mask[c.nodes] = True
        for case, ld, cu_ in (
            ("p50", job.node_load, job.node_cust),
            ("p90", job.load90, job.cust90),
        ):
            l_m, c_m = np.where(mask, ld, 0.0), np.where(mask, cu_, 0.0)
            if c.grown.lines:
                cr = cell_route(route, adj, set(c.nodes), c.site)
                fam = lv_family(job.mode, c.single_phase)
                chk = engine.check(
                    cr, c.grown, l_m, c_m, fam, job.coincidence, job.lv, peak_loss=True
                )
                p = float(chk.get("coincident_load_kw") or 0.0) + float(
                    chk.get("loss_peak_kw") or 0.0
                )
            else:
                p = float(l_m.sum()) * float(job.coincidence(max(round(float(c_m.sum())), 1)))
            loads[case][c.site] = loads[case].get(c.site, 0.0) + p
    fam_mv = mv_family(job.mv.system)
    mr = mv_route(route, [c.site for c in d.cells if c.site != route.root])
    n = len(route.xy)
    m50, n50, m90, n90 = (np.zeros(n) for _ in range(4))
    for c in d.cells:
        if c.site != route.root:
            m50[c.site] += float(job.node_load[c.nodes].sum())
            n50[c.site] += float(job.node_cust[c.nodes].sum())
            m90[c.site] += float(job.load90[c.nodes].sum())
            n90[c.site] += float(job.cust90[c.nodes].sum())
    dp_mv = engine.DesignParams(
        lv_kv=kv,
        power_factor=pf,
        v_min_pu=job.mv.v_min_pu,
        thermal_limit=job.lv.thermal_limit,
        breaker_floor=False,
    )
    assert d.mv is not None
    tx_sites = [c.site for c in d.cells if c.site != route.root and c.rating is not None]
    # the step-up: the MV source's voltage, its tap at P50 (no step-up: the source at 1.0)
    source: dict[str, Any] = {
        "p50": 1.0,
        "p90": 1.0,
        "tap": None,
        "losses_kw": {"peak": 0.0, "half": 0.0, "fifth": 0.0},
    }
    if d.step_up_kva:
        p0, pk, src = tx_components(int(d.step_up_kva))
        mv_loss = {}
        for case, mm, nn in (("p50", m50, n50), ("p90", m90, n90)):
            chk = engine.check(mr, d.mv, mm, nn, fam_mv, job.coincidence, dp_mv, peak_loss=True)
            mv_loss[case] = float(chk.get("loss_peak_kw") or 0.0)
        tot = {
            case: sum(loads[case].get(s_, 0.0) for s_ in tx_sites) + mv_loss[case]
            for case in ("p50", "p90")
        }

        def up(t: int, case: str = "p50", scale: float = 1.0) -> tuple[float, float]:
            assert d.step_up_kva is not None
            return _tx_flow(
                1.0,
                kv,
                float(d.step_up_kva),
                p0,
                pk,
                TX_COMPONENT_UK_PCT,
                tot[case] * scale,
                tot[case] * scale * tanp,
                t,
                load_on_lv=False,
            )

        tap = _pick_tap(up)
        source = {
            "p50": round(up(tap, "p50")[0], 5),
            "p90": round(up(tap, "p90")[0], 5),
            "tap": tap,
            "rating_kva": d.step_up_kva,
            "p0_w": p0,
            "losses_source": src,
            "losses_kw": {
                k: up(tap, "p50", sc)[1] for k, sc in (("peak", 1.0), ("half", 0.5), ("fifth", 0.2))
            },
        }
    v_mv: dict[str, dict[int, float]] = {}
    for case, mm, nn in (("p50", m50, n50), ("p90", m90, n90)):
        dpc = replace(dp_mv, source_v_pu=float(source[case]))
        chk = engine.check(mr, d.mv, mm, nn, fam_mv, job.coincidence, dpc, nodes=tx_sites)
        v_mv[case] = {int(k): float(v) for k, v in (chk.get("v_at_node") or {}).items()}
    regrown = []
    for c in d.cells:
        if c.site == route.root or c.rating is None:
            continue
        if c.single_phase:
            sites[c.site] = {"status": "single-phase unit: busbar at 1.0 pu (not implemented)"}
            continue
        p0, pk, src = tx_components(int(c.rating))

        def flow(
            t: int,
            case: str = "p50",
            scale: float = 1.0,
            c: Cell = c,
            p0: float = p0,
            pk: float = pk,
        ) -> tuple[float, float]:
            p_kw = loads[case][c.site] * scale
            assert c.rating is not None
            return _tx_flow(
                v_mv[case].get(c.site, 1.0),
                kv,
                float(c.rating),
                p0,
                pk,
                TX_COMPONENT_UK_PCT,
                p_kw,
                p_kw * tanp,
                t,
            )

        tap = _pick_tap(flow)
        v50, v90 = flow(tap, "p50")[0], flow(tap, "p90")[0]
        row = {
            "rating_kva": int(c.rating),
            "p0_w": p0,
            "tap": tap,
            "v_mv_p50_pu": round(v_mv["p50"].get(c.site, 1.0), 5),
            "v_lv_p50_pu": round(v50, 5),
            "v_lv_p90_pu": round(v90, 5),
            "losses_source": src,
            "losses_kw": {
                k: flow(tap, "p50", sc)[1]
                for k, sc in (("peak", 1.0), ("half", 0.5), ("fifth", 0.2))
            },
        }
        # the cluster's LV at the design horizon from its busbar: grown again where it fails
        if c.grown is not None and c.grown.lines:
            mask = np.zeros(len(route.xy), dtype=bool)
            mask[c.nodes] = True
            cr = cell_route(route, adj, set(c.nodes), c.site)
            fam = lv_family(job.mode, c.single_phase)
            l90, c90 = np.where(mask, job.load90, 0.0), np.where(mask, job.cust90, 0.0)
            dp90 = replace(job.lv, source_v_pu=v90)
            if (
                engine.check(cr, c.grown, l90, c90, fam, job.coincidence, dp90).get("status")
                != "passes"
            ):
                g = engine.grow(cr, c.grown, l90, c90, fam, job.coincidence, dp90, False)
                row["regrown"] = bool(g.feasible)
                if g.feasible:
                    c.grown = g
                    regrown.append(c.site)
        sites[c.site] = row
    return {
        "status": "computed",
        "rule": "each transformer a pandapower element between the MV flow's voltage at its node "
        "and its cluster's LV busbar; one off-load tap (+/-2 x 2.5%) chosen at P50 for the busbar "
        "nearest 1.0 pu without passing 1.05, held for the design horizon; a cluster failing at "
        "the horizon from its busbar grown again; losses from the flow",
        "uk_pct": TX_COMPONENT_UK_PCT,
        "i0_pct": TX_I0_PCT,
        "i0_tag": "placeholder",
        "losses_source_manufacturer": TX_COMPONENT_SOURCE,
        "source": source,
        "sites": {str(k): v for k, v in sorted(sites.items())},
        "regrown": regrown,
    }
