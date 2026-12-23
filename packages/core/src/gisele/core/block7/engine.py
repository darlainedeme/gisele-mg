"""Block 7 design for a feeder count: partition, feeders, conductor sizing.

Ported from gisele-local v0.7.2 (`code/algorithms.py` and `code/main.py`, commit a934759, MIT
licence, (c) 2026 Darlain Edeme and contributors). The LV engine is Aleksandar Dimovski's (ICCEP
2025; `algorithms.py` header "@author: aleksandar"), kept as the core of the block:

- `partition` is his `recursive_partition_alek`: cut the tree at the edge whose
  two sides differ in load momentum (load times distance to the power house) by
  closest to the total times (k-2)/k, keep the lighter side as a feeder, repeat
  on the heavier side with k-1. The port copied the graph once per edge to find
  each cut; here each cut reads subtree sums from one pass over the tree, with
  the same rule and a fixed edge order.
- Feeders are the tree's paths from the power house to their loads, merged into
  lines between branch points and loads (`feeder_to_lines`).
- Conductor sizing is the port's: each feeder starts on the conductor its head
  breaker needs (current x 1.09 to the next breaker, breaker / 0.91 to the next
  conductor), then the power flow finds the lowest voltage and one line on the
  path to it is upgraded one step (the first line, or a line thinner than the one
  before it, whichever has least headroom), until the voltage limit holds.

Changes, each from the spec: buses are per feeder, so two feeders along the same street stay two
circuits (the port shared buses across feeders, which paralleled them); lines are also held to the
thermal planning limit; when no breaker or conductor is large enough, or no line on the path can be
upgraded, the design returns a structured infeasibility naming the constraint, the feeder and the
node (the port's `find_smallest_conductor` returned None and the pipeline died with an index error);
and the low-load fallback, the port's retry of a failed power flow at 10% of the load without the
short-circuit check, does not exist.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from gisele.core.block7.catalogue import Conductor, smallest_breaker, smallest_conductor
from gisele.core.block7.design_load import DayCase
from gisele.core.block7.graph import Route


@dataclass(frozen=True)
class DesignParams:
    lv_kv: float = 0.4
    power_factor: float = 0.9
    v_min_pu: float = 0.95
    thermal_limit: float = 0.8
    breaker_margin: float = 1.09  # the port's CF1
    conductor_margin: float = 0.91  # the port's breaker / conductor ratio
    max_iterations: int = 400
    # Past `max_iterations`, decide the search instead of giving it up (block7.upgrades_to_the_end)
    to_the_end: bool = False
    sc_grid_mva: float = 5.36  # the port's external grid, for the reference ratio
    sc_rx: float = 0.1
    # LV: the head breaker sets each feeder's starting conductor (the port's rule);
    # MV (the backbone option) starts on the smallest conductor rated for the head
    # current, the recloser at the head being sized by the utility, not from this list
    breaker_floor: bool = True
    # the three-level losses at the end of a design; the searches skip them (the
    # chosen design's are computed by `check`)
    losses: bool = True
    # each route node's reactive over active load (tan phi) from its potential customers'
    # load classes (block 7's power factor per class); None: every load at `power_factor`
    node_tan: np.ndarray | None = None
    datasheet: bool = False
    source_v_pu: float = 1.0
    loss_reference: bool = False

    def tan_at(self, node: int) -> float:
        if self.node_tan is None:
            return math.tan(math.acos(self.power_factor))
        return float(self.node_tan[node])


@dataclass
class Feeder:
    fid: int
    loads: list[int]  # connection nodes with load
    edges: list[int]  # child nodes whose edge to the parent belongs to the feeder
    customers: float
    peak_kw: float  # coincident, at the head
    ends: list[int] = field(default_factory=list)  # connection nodes reached without load


@dataclass
class Line:
    feeder: int
    child: int  # key node at the far end
    parent: int  # key node toward the power house
    nodes: list[int]  # graph nodes from child up to parent
    length_m: float
    conductor: int  # index into the family
    p_kw: float = 0.0
    loading: float = 0.0


@dataclass
class Design:
    k: int
    feasible: bool
    feeders: list[Feeder]
    lines: list[Line]
    v_min_pu: float
    v_min_node: int | None
    v_min_feeder: int | None
    max_loading: float
    breakers_a: dict[int, float]
    iterations: int
    constraint: dict[str, Any] | None
    sc_ratio_grid: float | None
    losses_kw: dict[str, float] = field(default_factory=dict)
    # the same three load levels by feeder
    losses_by_feeder_kw: dict[int, dict[str, float]] = field(default_factory=dict)

    def cable_m(self) -> dict[int, float]:
        out: dict[int, float] = {}
        for ln in self.lines:
            out[ln.conductor] = out.get(ln.conductor, 0.0) + ln.length_m
        return out


# ------------------------------------------------------------------ partition


def momentum(route: Route, node_load: np.ndarray) -> np.ndarray:
    """Load times distance to the power house along the tree, per node."""
    out: np.ndarray = node_load * route.dist_to_root()
    return out


def partition(route: Route, node_mom: np.ndarray, k: int) -> list[set[int]]:
    """Aleksandar Dimovski's recursive partition, on subtree sums."""
    nodes = [int(n) for n in route.depth_order]
    parent = {n: int(route.parent[n]) for n in nodes}
    parent[route.root] = -1
    children: dict[int, list[int]] = {n: [] for n in nodes}
    for n in nodes[1:]:
        children[parent[n]].append(n)
    clusters: list[set[int]] = []
    current = set(nodes)
    for kk in range(k, 1, -1):
        if len(current) < 2:
            break
        # root the current tree at any node of it (the power house when present)
        top = route.root if route.root in current else min(current)
        order, par = _order(top, current, children, parent)
        sub = {n: float(node_mom[n]) for n in order}
        for n in reversed(order[1:]):
            sub[par[n]] += sub[n]
        total = sub[top]
        expected = total * (kk - 2) / kk
        best, best_net = None, math.inf
        for n in order[1:]:  # cutting the edge between n and par[n]
            m_below, m_rest = sub[n], total - sub[n]
            net = abs(abs(m_below - m_rest) - expected)
            if net < best_net - 1e-12:
                best_net, best = net, n
        if best is None:
            break
        below = _subtree(best, par)
        rest = current - below
        m_below = sub[best]
        if total - m_below >= m_below:
            clusters.append(below)
            current = rest
        else:
            clusters.append(rest)
            current = below
    clusters.append(current)
    return clusters


def _order(
    top: int, current: set[int], children: dict[int, list[int]], parent: dict[int, int]
) -> tuple[list[int], dict[int, int]]:
    """Nodes of the current tree from `top`, each after its neighbour toward `top`."""
    order = [top]
    par = {top: -1}
    stack = [top]
    while stack:
        n = stack.pop()
        nbrs = [c for c in children[n] if c in current]
        if parent[n] in current and parent[n] != -1:
            nbrs.append(parent[n])
        for m in sorted(nbrs):
            if m not in par:
                par[m] = n
                order.append(m)
                stack.append(m)
    return order, par


def _subtree(n: int, par: dict[int, int]) -> set[int]:
    """The side of the cut holding n: n and everything below it in the current rooting."""
    kids: dict[int, list[int]] = {}
    for v, pv in par.items():
        kids.setdefault(pv, []).append(v)
    out = {n}
    stack = [n]
    while stack:
        u = stack.pop()
        for v in kids.get(u, ()):
            if v not in out:
                out.add(v)
                stack.append(v)
    return out


# ------------------------------------------------------------------ feeders and lines


def feeders(
    route: Route,
    clusters: list[set[int]],
    node_load: np.ndarray,
    node_cust: np.ndarray,
    coincidence: Any,
) -> list[Feeder]:
    out: list[Feeder] = []
    for cl in clusters:
        loads = sorted(n for n in cl if node_load[n] > 0 and n != route.root)
        if not loads:
            continue
        edge_set: set[int] = set()
        for n in loads:
            u = n
            while u != route.root and u not in edge_set and u >= 0:
                edge_set.add(u)
                u = int(route.parent[u])
        cust = float(node_cust[loads].sum())
        peak = float(node_load[loads].sum()) * float(coincidence(max(round(cust), 1)))
        out.append(
            Feeder(fid=len(out), loads=loads, edges=sorted(edge_set), customers=cust, peak_kw=peak)
        )
    return out


def reach(route: Route, fdrs: list[Feeder], nodes: np.ndarray) -> None:
    """Extend the feeders to connection nodes that carry no load in the sizing case, so the design
    covers every potential customer and pruning can serve any connected set: a node already on a
    feeder's path joins that feeder; any other walks up the tree to the first node on a feeder and
    joins it; a branch that meets none before the power house joins the least-loaded feeder. The
    added lines carry no load and keep their feeder's starting conductor. With no load at all (a
    transformer's cluster whose customers are all outside the sizing case), one feeder without load
    reaches them."""
    if not fdrs:
        if not any(int(x) != route.root for x in nodes):
            return
        fdrs.append(Feeder(fid=0, loads=[], edges=[], customers=0.0, peak_kw=0.0))
    owner: dict[int, int] = {}
    for fi, f in enumerate(fdrs):
        for c in f.edges:
            owner.setdefault(c, fi)
    loaded = {n for f in fdrs for n in f.loads}
    lightest = min(range(len(fdrs)), key=lambda i: (fdrs[i].peak_kw, i))
    for n in sorted({int(x) for x in nodes}):
        if n == route.root or n in loaded:
            continue
        if n in owner:
            fdrs[owner[n]].ends.append(n)
            continue
        path = []
        u = n
        while u != route.root and u not in owner and u >= 0:
            path.append(u)
            u = int(route.parent[u])
        fi = owner.get(u, lightest)
        for c in path:
            owner[c] = fi
            fdrs[fi].edges.append(c)
        fdrs[fi].ends.append(n)
    for f in fdrs:
        f.edges.sort()
        f.ends.sort()


def lines_of(route: Route, f: Feeder) -> list[Line]:
    """The feeder's tree merged into lines between key nodes (the power house, loads,
    branch points), the port's `feeder_to_lines`."""
    in_f = set(f.edges)
    n_child: dict[int, int] = {}
    for c in in_f:
        p = int(route.parent[c])
        n_child[p] = n_child.get(p, 0) + 1
    loads = set(f.loads)
    key = {route.root} | loads | set(f.ends) | {n for n, c in n_child.items() if c != 1}
    out = []
    for start in sorted(key - {route.root}):
        if start not in in_f:
            continue
        nodes = [start]
        length = 0.0
        u = start
        while True:
            length += float(route.parent_len[u])
            u = int(route.parent[u])
            nodes.append(u)
            if u in key:
                break
        out.append(
            Line(feeder=f.fid, child=start, parent=u, nodes=nodes, length_m=length, conductor=0)
        )
    return out


# ------------------------------------------------------------------ electrical design


def design(
    route: Route,
    node_load: np.ndarray,
    node_cust: np.ndarray,
    k: int,
    fam: tuple[Conductor, ...],
    coincidence: Any,
    dp: DesignParams | None = None,
    reference_sc: bool = True,
    reach_nodes: np.ndarray | None = None,
) -> Design:
    """The network for k feeders: partition, lines, conductors sized to the voltage and
    thermal limits, or a structured infeasibility. `reach_nodes`, when given, are the
    connection nodes the design must reach whether or not they carry load."""
    dp = dp or DesignParams()
    mom = momentum(route, node_load)
    clusters = partition(route, mom, k)
    fdrs = feeders(route, clusters, node_load, node_cust, coincidence)
    if reach_nodes is not None:
        reach(route, fdrs, reach_nodes)
    lines = [ln for f in fdrs for ln in lines_of(route, f)]
    load_at = _load_at(fdrs, node_load, coincidence)
    breakers = _breakers(route, fdrs, lines, load_at, fam, dp, k, keep=False)
    if isinstance(breakers, Design):
        return breakers
    return _upgrade(route, fdrs, lines, load_at, fam, dp, k, breakers, reference_sc)


def grow(
    route: Route,
    d: Design,
    node_load: np.ndarray,
    node_cust: np.ndarray,
    fam: tuple[Conductor, ...],
    coincidence: Any,
    dp: DesignParams | None = None,
    reference_sc: bool = True,
) -> Design:
    """The growth rule: the design's route and feeders kept, its conductors upsized until a larger
    connected set (the P90 set) passes the voltage and loading limits, never re-routed; the head
    breakers follow the larger load. When the largest conductor cannot carry it, the structured
    infeasibility."""
    dp = dp or DesignParams()
    fdrs = []
    for f in d.feeders:
        nodes = sorted({*f.loads, *f.ends})
        loads = [n for n in nodes if node_load[n] > 0]
        cust = float(node_cust[nodes].sum()) if nodes else 0.0
        peak = float(node_load[loads].sum()) * float(coincidence(max(round(cust), 1)))
        fdrs.append(
            Feeder(
                fid=f.fid,
                loads=loads,
                edges=list(f.edges),
                customers=cust,
                peak_kw=peak,
                ends=[n for n in nodes if n not in set(loads)],
            )
        )
    lines = [
        Line(ln.feeder, ln.child, ln.parent, list(ln.nodes), ln.length_m, ln.conductor)
        for ln in d.lines
    ]
    load_at = _load_at(fdrs, node_load, coincidence)
    breakers = _breakers(route, fdrs, lines, load_at, fam, dp, d.k, keep=True)
    if isinstance(breakers, Design):
        return breakers
    return _upgrade(route, fdrs, lines, load_at, fam, dp, d.k, breakers, reference_sc)


def grow_cases(
    route: Route,
    d: Design,
    node_load: np.ndarray,
    node_cust: np.ndarray,
    fam: tuple[Conductor, ...],
    coincidence: Any,
    dp: DesignParams,
    day: DayCase | None = None,
) -> Design:
    """`grow`, for the daytime hour's case first where there is one, then for the larger connected
    set; each head breaker the larger of the two."""
    if day is None:
        return grow(route, d, node_load, node_cust, fam, coincidence, dp, False)
    dp_day = dp if day.tan is None or dp.node_tan is None else replace(dp, node_tan=day.tan)
    first = grow(route, d, day.load, day.cust, fam, coincidence, dp_day, False)
    if not first.feasible:
        return first
    out = grow(route, first, node_load, node_cust, fam, coincidence, dp, False)
    return replace(
        out,
        breakers_a={f: max(a, first.breakers_a.get(f, a)) for f, a in out.breakers_a.items()},
    )


def _load_at(
    fdrs: list[Feeder], node_load: np.ndarray, coincidence: Any
) -> dict[tuple[int, int], float]:
    """Each feeder's loads at the feeder's coincidence factor (by its customers)."""
    coinc = {f.fid: float(coincidence(max(round(f.customers), 1))) for f in fdrs}
    return {(f.fid, n): float(node_load[n]) * coinc[f.fid] for f in fdrs for n in f.loads}


def _breakers(
    route: Route,
    fdrs: list[Feeder],
    lines: list[Line],
    load_at: dict[tuple[int, int], float],
    fam: tuple[Conductor, ...],
    dp: DesignParams,
    k: int,
    keep: bool,
) -> dict[int, float] | Design:
    """Each feeder's head breaker for its coincident head current (x 1.09 to the next
    rating) and its lines on the conductor the breaker needs (breaker / 0.91 to the
    next conductor): from scratch for a design, as a floor under the conductors a
    growth keeps (`keep`)."""
    v = dp.lv_kv
    down = _downstream(lines, load_at)
    down_q = (
        None
        if dp.node_tan is None
        else _downstream(lines, {k: p * dp.tan_at(k[1]) for k, p in load_at.items()})
    )
    breakers: dict[int, float] = {}
    for f in fdrs:
        heads = [ln for ln in lines if ln.feeder == f.fid and ln.parent == route.root]
        head = max((down[id(ln)] for ln in heads), default=0.0)
        if down_q is None:
            i_head = head / (math.sqrt(3) * v * dp.power_factor)
        else:
            # the head line's apparent power, its loads at their classes' power factors
            s_kva = max((math.hypot(down[id(ln)], down_q[id(ln)]) for ln in heads), default=0.0)
            i_head = s_kva / (math.sqrt(3) * v)
        if not dp.breaker_floor:
            breakers[f.fid] = round(i_head, 3)  # the head current, for the record
            ci0 = smallest_conductor(fam, i_head / dp.thermal_limit)
            if ci0 is None:
                return _infeasible(
                    k,
                    fdrs,
                    lines,
                    "thermal",
                    f.fid,
                    route.root,
                    f"feeder head current {i_head:.1f} A is above the largest conductor",
                    0,
                )
            for ln in lines:
                if ln.feeder == f.fid:
                    ln.conductor = max(ln.conductor, ci0) if keep else ci0
            continue
        brk = smallest_breaker(i_head * dp.breaker_margin)
        if brk is None:
            return _infeasible(
                k,
                fdrs,
                lines,
                "thermal",
                f.fid,
                route.root,
                f"feeder head current {i_head:.0f} A is above the largest breaker",
                0,
            )
        breakers[f.fid] = brk
        ci = smallest_conductor(fam, brk / dp.conductor_margin)
        if ci is None:
            return _infeasible(
                k,
                fdrs,
                lines,
                "thermal",
                f.fid,
                route.root,
                f"no conductor carries the {brk:.0f} A breaker",
                0,
            )
        for ln in lines:
            if ln.feeder == f.fid:
                ln.conductor = max(ln.conductor, ci) if keep else ci
    return breakers


def _upgrade(
    route: Route,
    fdrs: list[Feeder],
    lines: list[Line],
    load_at: dict[tuple[int, int], float],
    fam: tuple[Conductor, ...],
    dp: DesignParams,
    k: int,
    breakers: dict[int, float],
    reference_sc: bool,
) -> Design:
    """The port's upgrade loop: the power flow finds the worst line or bus and one
    line goes up one step (the most loaded line over the thermal limit, else on the
    path to the lowest voltage the first line or one thinner than the one before it,
    whichever has least headroom), until every check passes; then the reference
    short-circuit ratio and the losses at three load levels."""
    import pandapower as pp

    v = dp.lv_kv
    pn = _PowerNet(route, lines, load_at, fam, dp)
    net, bus = pn.net, pn.bus
    line_idx = list(range(len(lines)))  # line i is row i of net.line

    def set_conductor(ln: Line, li: int) -> None:
        pn.set_conductor(li, ln.conductor)

    by_bus: dict[int, tuple[int | None, int]] = {b: key for key, b in bus.items()}
    iterations = 0
    first = True
    vmin, vbus = 1.0, None
    while True:
        iterations += 1
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                pp.runpp(
                    net,
                    init="flat" if first else "results",
                    numba=False,
                    check_connectivity=False,
                )
                pn.thermal()  # Resistance at conductor temperature (switch off: no-op)
            except Exception as exc:
                # a flow that does not converge means conductors far too thin for the
                # load (voltage collapse): every line goes up one step and the flow is
                # run again from flat; there is no retry at a lower load (the port's
                # low-load fallback)
                movable = [i for i, ln in enumerate(lines) if ln.conductor + 1 < len(fam)]
                if not movable or (iterations >= dp.max_iterations and not dp.to_the_end):
                    return _infeasible(
                        k,
                        fdrs,
                        lines,
                        "voltage",
                        None,
                        None,
                        "the power flow does not converge with the largest conductor "
                        f"({type(exc).__name__})",
                        iterations,
                    )
                for i in movable:
                    lines[i].conductor += 1
                    set_conductor(lines[i], line_idx[i])
                first = True
                continue
        first = False
        res_bus = net.res_bus.vm_pu
        vbus = int(res_bus.idxmin())
        vmin = float(res_bus.min())
        loading = net.res_line.loading_percent.to_numpy() / 100.0
        p_from = np.abs(net.res_line.p_from_mw.to_numpy()) * 1000.0
        for ln, li in zip(lines, line_idx, strict=True):
            ln.p_kw = float(p_from[li])
            ln.loading = float(loading[li])
        over = [i for i, ln in enumerate(lines) if ln.loading > dp.thermal_limit + 1e-9]
        if over:
            i = max(over, key=lambda j: lines[j].loading)
            ln = lines[i]
            if ln.conductor + 1 >= len(fam):
                node = ln.child
                return _infeasible(
                    k,
                    fdrs,
                    lines,
                    "thermal",
                    ln.feeder,
                    node,
                    f"line to node {node} at {ln.loading:.0%} of the largest conductor's rating",
                    iterations,
                )
            ln.conductor += 1
            set_conductor(ln, line_idx[i])
        elif vmin < dp.v_min_pu - 1e-9:
            vfid, vnode = by_bus.get(vbus, (None, route.root))
            path = _path_lines(lines, vfid, vnode, route.root)
            orders = [lines[i].conductor for i in path]
            cand = [j for j in range(1, len(orders)) if orders[j] < orders[j - 1]]
            if orders and orders[0] < len(fam) - 1:
                cand.insert(0, 0)
            if not cand:
                return _infeasible(
                    k,
                    fdrs,
                    lines,
                    "voltage",
                    vfid,
                    vnode,
                    f"{vmin:.3f} pu at node {vnode} with the largest conductor on the path",
                    iterations,
                    vmin,
                )
            margins = [
                fam[lines[path[j]].conductor].i_max_a * math.sqrt(3) * v - lines[path[j]].p_kw
                for j in cand
            ]
            pick = path[cand[int(np.argmin(margins))]]
            lines[pick].conductor += 1
            set_conductor(lines[pick], line_idx[pick])
        else:
            break
        if iterations >= dp.max_iterations and dp.to_the_end:
            if iterations == dp.max_iterations:
                # every line at its largest size: where that fails nothing can pass, and where
                # it passes the upgrades go on, at most one a step left on a line, to an end
                best_v, best_bus, best_load = pn.at_largest(len(fam) - 1)
                if best_v is None or best_v < dp.v_min_pu - 1e-9 or best_load > dp.thermal_limit:
                    cfid, cnode = by_bus.get(
                        -1 if best_bus is None else best_bus, (None, route.root)
                    )
                    return _infeasible(
                        k,
                        fdrs,
                        lines,
                        "voltage" if best_v is None or best_v < dp.v_min_pu - 1e-9 else "thermal",
                        cfid,
                        cnode,
                        (
                            "the power flow does not converge"
                            if best_v is None
                            else f"{best_v:.3f} pu at node {cnode}, "
                            f"the most loaded line at {best_load:.0%},"
                        )
                        + " with the largest conductor on every line",
                        iterations,
                        best_v,
                    )
                first = True
        elif iterations >= dp.max_iterations:
            cfid, cnode = by_bus.get(vbus, (None, route.root))
            return _infeasible(
                k,
                fdrs,
                lines,
                "voltage",
                cfid,
                cnode,
                f"no convergence in {dp.max_iterations} upgrades",
                iterations,
                vmin,
            )

    fid_min, node_min = by_bus.get(vbus, (None, route.root)) if vbus is not None else (None, None)
    sc_ratio = _sc_ratio(net, bus, breakers) if reference_sc else None
    losses: dict[str, float] = {}
    by_feeder: dict[int, dict[str, float]] = {}
    for label, scale in (("peak", 1.0), ("half", 0.5), ("fifth", 0.2)) if dp.losses else ():
        net.load["scaling"] = scale
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            pp.runpp(net, init="results", numba=False, check_connectivity=False)
            pn.thermal()  # each load level at its own conductor temperature
        losses[label] = float(net.res_line.pl_mw.sum()) * 1000.0
        _feeder_losses(by_feeder, label, lines, net.res_line.pl_mw.to_numpy())
    net.load["scaling"] = 1.0
    return Design(
        k=k,
        feasible=True,
        feeders=fdrs,
        lines=lines,
        v_min_pu=vmin,
        v_min_node=node_min,
        v_min_feeder=fid_min,
        max_loading=max((ln.loading for ln in lines), default=0.0),
        breakers_a=breakers,
        iterations=iterations,
        constraint=None,
        sc_ratio_grid=sc_ratio,
        losses_kw=losses,
        losses_by_feeder_kw=by_feeder,
    )


def _feeder_losses(
    out: dict[int, dict[str, float]], label: str, lines: list[Line], pl_mw: np.ndarray
) -> None:
    """Add one load level's line losses to each feeder's (kW)."""
    for ln, x in zip(lines, pl_mw, strict=True):
        row = out.setdefault(ln.feeder, {})
        row[label] = row.get(label, 0.0) + float(x) * 1000.0


# Nexans Olex, Aerial Bundled Cables, LV ABC 0.6/1 kV four-core (rows T1_001 to T1_005, printed page
# 12): reactance by size, and the current rating in still air at 40 C ambient with the conductor at
# 80 C, the conditions the temperature rule takes. Tag: reference.
DATASHEET_X: dict[str, float] = {
    "ABC 4x16": 0.100,
    "ABC 4x35": 0.094,
    "ABC 4x50": 0.093,
    "ABC 4x70": 0.088,
    "ABC 4x95": 0.087,
}
DATASHEET_RATED_A: dict[str, float] = {
    "ABC 4x16": 44.0,
    "ABC 4x35": 72.0,
    "ABC 4x50": 88.0,
    "ABC 4x70": 110.0,
    "ABC 4x95": 135.0,
}
T_AMB_C = 40.0  # the Olex ratings' ambient
T_MAX_C = 80.0  # the Olex ratings' conductor temperature
ALPHA_AL = 0.00403  # aluminium, per C (Olex's own coefficient)

_EMPTY: list[Any] = []


def _empty_net() -> Any:
    """A fresh empty pandapower network: a copy of one made once per process, about ten
    times faster than `create_empty_network`, which builds every element table anew."""
    import copy

    import pandapower as pp

    if not _EMPTY:
        _EMPTY.append(pp.create_empty_network(sn_mva=1.0))
    return copy.deepcopy(_EMPTY[0])


class _PowerNet:
    """The pandapower model of a set of lines: buses per feeder and node (the power
    house shared), elements created in bulk, conductor changes written as whole
    columns."""

    def __init__(
        self,
        route: Route,
        lines: list[Line],
        load_at: dict[tuple[int, int], float],
        fam: tuple[Conductor, ...],
        dp: DesignParams,
    ) -> None:
        import pandapower as pp

        v = dp.lv_kv
        net = _empty_net()
        keys: list[tuple[int, int]] = []
        seen: set[tuple[int, int]] = set()
        for ln in lines:
            for node in (ln.parent, ln.child):
                if node != route.root and (ln.feeder, node) not in seen:
                    seen.add((ln.feeder, node))
                    keys.append((ln.feeder, node))
        made = pp.create_buses(
            net, nr_buses=1 + len(keys), vn_kv=v, name=["root", *(f"{f}:{n}" for f, n in keys)]
        )
        self.root_bus = int(made[0])
        self.bus: dict[tuple[int, int], int] = {
            k: int(b) for k, b in zip(keys, made[1:], strict=True)
        }
        self.r_of = np.array([c.r_ohm_km for c in fam])
        self.x_of = np.array(
            [DATASHEET_X.get(c.name, c.x_ohm_km) if dp.datasheet else c.x_ohm_km for c in fam]
        )
        self.thermal_on = bool(dp.datasheet)
        self.rated_ka = np.array([DATASHEET_RATED_A.get(c.name, np.nan) / 1000.0 for c in fam])
        self.temp_c: np.ndarray | None = None
        self.c_of = np.array([c.c_nf_km for c in fam])
        self.i_of = np.array([c.i_max_a / 1000.0 for c in fam])
        self.cond = np.array([ln.conductor for ln in lines], dtype=np.int64)
        root = route.root

        def bus_of(fid: int, node: int) -> int:
            return self.root_bus if node == root else self.bus[(fid, node)]

        if lines:
            pp.create_lines_from_parameters(
                net,
                from_buses=[bus_of(ln.feeder, ln.parent) for ln in lines],
                to_buses=[bus_of(ln.feeder, ln.child) for ln in lines],
                length_km=[max(ln.length_m, 0.1) / 1000.0 for ln in lines],
                r_ohm_per_km=self.r_of[self.cond],
                x_ohm_per_km=self.x_of[self.cond],
                c_nf_per_km=self.c_of[self.cond],
                max_i_ka=self.i_of[self.cond],
            )
        loads = sorted(load_at.items())
        if loads:
            pp.create_loads(
                net,
                buses=[bus_of(fid, n) for (fid, n), _ in loads],
                p_mw=[p_kw / 1000.0 for _, p_kw in loads],
                q_mvar=[p_kw * dp.tan_at(n) / 1000.0 for (_fid, n), p_kw in loads],
            )
        pp.create_ext_grid(
            net,
            bus=self.root_bus,
            vm_pu=dp.source_v_pu,
            s_sc_max_mva=dp.sc_grid_mva,
            rx_max=dp.sc_rx,
        )
        self.net = net

    def thermal(self) -> None:
        """T_amb 40 C, T_max 80 C and I_rated are the conditions of the manufacturer's ratings; R20
        is the catalogue's, the same sheet's DC resistance at 20 C. Other families keep their 20 C
        resistance."""
        import pandapower as pp

        if not self.thermal_on or not len(self.cond):
            return
        rated = self.rated_ka[self.cond]
        on = np.isfinite(rated)
        if not on.any():
            return
        i_ka = self.net.res_line.i_ka.to_numpy(dtype=np.float64)
        temp = np.full(len(self.cond), 20.0)
        temp[on] = T_AMB_C + (T_MAX_C - T_AMB_C) * (i_ka[on] / rated[on]) ** 2
        r20 = self.r_of[self.cond]
        self.net.line["r_ohm_per_km"] = np.where(on, r20 * (1.0 + ALPHA_AL * (temp - 20.0)), r20)
        self.temp_c = np.where(on, temp, np.nan)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            pp.runpp(self.net, init="results", numba=False, check_connectivity=False)

    def at_largest(self, largest: int) -> tuple[float | None, int | None, float]:
        """One flow with every line at the family's largest conductor, the sizes then put back:
        the lowest voltage, its bus and the highest loading; no voltage where the flow does not
        converge."""
        import pandapower as pp

        kept = self.cond.copy()
        out: tuple[float | None, int | None, float] = (None, None, 0.0)
        if len(kept):
            self.cond[:] = largest
            self.set_conductor(0, largest)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                try:
                    pp.runpp(self.net, init="flat", numba=False, check_connectivity=False)
                    self.thermal()
                    vm = self.net.res_bus.vm_pu
                    loading = float(self.net.res_line.loading_percent.max()) / 100.0
                    out = float(vm.min()), int(vm.idxmin()), loading
                except Exception:
                    out = (None, None, 0.0)
            self.cond[:] = kept
            self.set_conductor(0, int(kept[0]))
        return out

    def set_conductor(self, li: int, conductor: int) -> None:
        self.cond[li] = conductor
        self.net.line["r_ohm_per_km"] = self.r_of[self.cond]
        self.net.line["x_ohm_per_km"] = self.x_of[self.cond]
        self.net.line["c_nf_per_km"] = self.c_of[self.cond]
        self.net.line["max_i_ka"] = self.i_of[self.cond]


def check(
    route: Route,
    d: Design,
    node_load: np.ndarray,
    node_cust: np.ndarray,
    fam: tuple[Conductor, ...],
    coincidence: Any,
    dp: DesignParams | None = None,
    with_losses: bool = False,
    peak_loss: bool = False,
    nodes: Any = (),
    profile: dict[str, np.ndarray] | None = None,
) -> dict[str, Any]:
    """One power flow of a finished design at another load case (the P90 connected set, or the P50
    set on a grown design), with the conductors as designed; nothing is re-sized. `with_losses` adds
    the three load levels, by feeder too, and the reference short-circuit ratio; `peak_loss` the
    lines' losses of this flow alone, with no further flow; `nodes` the voltage at those connection
    nodes (a motor's, for its starting check); `profile`, a dict this flow's bus and line results
    are written to (`bus_profile`)."""
    import pandapower as pp

    dp = dp or DesignParams()
    where = {n: f.fid for f in d.feeders for n in (*f.loads, *f.ends)}
    cust: dict[int, float] = {}
    for n, fid in where.items():
        cust[fid] = cust.get(fid, 0.0) + float(node_cust[n])
    coinc = {fid: float(coincidence(max(round(c), 1))) for fid, c in cust.items()}
    load_at = {
        (fid, n): float(node_load[n]) * coinc[fid] for n, fid in where.items() if node_load[n] > 0
    }
    outside = float(
        sum(
            node_load[n]
            for n in np.flatnonzero(node_load > 0)
            if int(n) not in where and int(n) != route.root
        )
    )
    if not d.feasible or not d.lines:
        return {"status": "not run", "detail": "the design did not pass"}
    pn = _PowerNet(route, d.lines, load_at, fam, dp)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            pp.runpp(pn.net, init="flat", numba=False, check_connectivity=False)
            pn.thermal()  # Resistance at conductor temperature (switch off: no-op)
        except Exception as exc:
            return {"status": "does not converge", "detail": type(exc).__name__}
    vmin = float(pn.net.res_bus.vm_pu.min())
    loading = float(pn.net.res_line.loading_percent.max()) / 100.0
    ok = vmin >= dp.v_min_pu - 1e-9 and loading <= dp.thermal_limit + 1e-9
    if profile is not None:
        profile.update(bus_profile(route, pn, d.lines))
    if pn.temp_c is not None and np.isfinite(pn.temp_c).any():
        t = pn.temp_c[np.isfinite(pn.temp_c)]
        conductor_temperature = {
            "max_c": round(float(t.max()), 2),
            "lines_above_t_max": int((t > T_MAX_C + 1e-9).sum()),
            "lines": len(t),
        }
    else:
        conductor_temperature = None
    # each feeder's lowest voltage, for the LV runs flagged past the reach
    by_feeder: dict[int, float] = {}
    for (fid, _n), b in pn.bus.items():
        v = float(pn.net.res_bus.vm_pu.at[b])
        by_feeder[int(fid)] = min(v, by_feeder.get(int(fid), 1.0))
    out: dict[str, Any] = {
        "status": "passes" if ok else "fails",
        "v_min_pu": round(vmin, 5),
        "max_loading": round(loading, 5),
        "coincident_load_kw": round(sum(load_at.values()), 4),
        "load_outside_design_kw": round(outside, 4),
        "v_min_by_feeder": {str(k): round(v, 5) for k, v in sorted(by_feeder.items())},
        **({"conductor_temperature": conductor_temperature} if conductor_temperature else {}),
    }
    want = {int(n) for n in nodes}
    if want:
        out["v_at_node"] = {
            str(n): round(float(pn.net.res_bus.vm_pu.at[b]), 5)
            for (_fid, n), b in sorted(pn.bus.items())
            if n in want
        }
    if peak_loss:
        out["loss_peak_kw"] = float(pn.net.res_line.pl_mw.sum()) * 1000.0
    if with_losses:
        by_bus = {b: key for key, b in pn.bus.items()}
        out["v_min_feeder"] = by_bus.get(int(pn.net.res_bus.vm_pu.idxmin()), (None, 0))[0]
        losses = {}
        by_fdr: dict[int, dict[str, float]] = {}
        for label, scale in (("peak", 1.0), ("half", 0.5), ("fifth", 0.2)):
            pn.net.load["scaling"] = scale
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                pp.runpp(pn.net, init="results", numba=False, check_connectivity=False)
                pn.thermal()  # each load level at its own conductor temperature
            losses[label] = float(pn.net.res_line.pl_mw.sum()) * 1000.0
            _feeder_losses(by_fdr, label, d.lines, pn.net.res_line.pl_mw.to_numpy())
        pn.net.load["scaling"] = 1.0
        if pn.thermal_on:  # the short-circuit reference at 20 C, as before
            pn.net.line["r_ohm_per_km"] = pn.r_of[pn.cond]
        out["losses_kw"] = losses
        out["losses_by_feeder_kw"] = {str(k): v for k, v in sorted(by_fdr.items())}
        out["sc_ratio_grid"] = _sc_ratio(pn.net, pn.bus, d.breakers_a)
    return out


def bus_profile(route: Route, pn: _PowerNet, lines: list[Line]) -> dict[str, np.ndarray]:
    """One flow's results as columns (action plan of 9 Dec 2026): per bus its feeder (-1 for the
    source busbar), route node, distance along the route from the source, |V| in pu and angle; per
    line its feeder, ends, length, conductor (index in the family), current, loading (share of the
    rating) and losses. Read straight from the flow, so the lowest bus voltage is the check's
    `v_min_pu` before rounding."""
    dist = route.dist_to_root()
    keys = sorted(pn.bus.items(), key=lambda kv: kv[1])
    buses = [pn.root_bus, *(b for _k, b in keys)]
    node = np.array([route.root, *(n for (_f, n), _b in keys)], dtype=np.int64)
    res = pn.net.res_bus
    rl = pn.net.res_line
    return {
        "bus_feeder": np.array([-1, *(f for (f, _n), _b in keys)], dtype=np.int64),
        "bus_node": node,
        "bus_dist_m": dist[node].astype(np.float64),
        "bus_vm_pu": res.vm_pu.loc[buses].to_numpy(dtype=np.float64),
        "bus_va_deg": res.va_degree.loc[buses].to_numpy(dtype=np.float64),
        "line_feeder": np.array([ln.feeder for ln in lines], dtype=np.int64),
        "line_parent": np.array([ln.parent for ln in lines], dtype=np.int64),
        "line_child": np.array([ln.child for ln in lines], dtype=np.int64),
        "line_len_m": np.array([ln.length_m for ln in lines], dtype=np.float64),
        "line_conductor": pn.cond.astype(np.int64).copy(),
        "line_i_ka": rl.i_ka.to_numpy(dtype=np.float64),
        "line_loading": rl.loading_percent.to_numpy(dtype=np.float64) / 100.0,
        "line_loss_kw": rl.pl_mw.to_numpy(dtype=np.float64) * 1000.0,
    }


def _downstream(lines: list[Line], load_at: dict[tuple[int, int], float]) -> dict[int, float]:
    """Coincident load below each line (radial): its far node's load plus the lines below."""
    below: dict[int, float] = {}
    by_parent: dict[tuple[int, int], list[Line]] = {}
    for ln in lines:
        by_parent.setdefault((ln.feeder, ln.parent), []).append(ln)

    def total(ln: Line) -> float:
        if id(ln) in below:
            return below[id(ln)]
        s = load_at.get((ln.feeder, ln.child), 0.0)
        for c in by_parent.get((ln.feeder, ln.child), []):
            s += total(c)
        below[id(ln)] = s
        return s

    for ln in lines:
        total(ln)
    return below


def _path_lines(lines: list[Line], fid: int | None, node: int, root: int) -> list[int]:
    """Indices of the feeder's lines from the power house down to `node`."""
    if fid is None:
        return []
    by_child = {ln.child: i for i, ln in enumerate(lines) if ln.feeder == fid}
    path = []
    u = node
    while u != root and u in by_child:
        i = by_child[u]
        path.append(i)
        u = lines[i].parent
    return path[::-1]


def _sc_ratio(
    net: Any, bus: dict[tuple[int, int], int], breakers: dict[int, float]
) -> float | None:
    """The lowest ratio of three-phase fault current to the feeder breaker's rating, with a
    grid source at the power house (the port's check, for reference)."""
    import pandapower.shortcircuit as sc

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            sc.calc_sc(net, fault="3ph", case="max")
        except Exception:
            return None
    ik = net.res_bus_sc.ikss_ka
    ratios = [
        float(ik.at[b]) * 1000.0 / breakers[fid] for (fid, _n), b in bus.items() if fid in breakers
    ]
    return min(ratios) if ratios else None


def _infeasible(
    k: int,
    fdrs: list[Feeder],
    lines: list[Line],
    kind: str,
    feeder: int | None,
    node: int | None,
    detail: str,
    iterations: int,
    vmin: float | None = None,
) -> Design:
    return Design(
        k=k,
        feasible=False,
        feeders=fdrs,
        lines=lines,
        v_min_pu=vmin if vmin is not None else float("nan"),
        v_min_node=node,
        v_min_feeder=feeder,
        max_loading=max((ln.loading for ln in lines), default=0.0),
        breakers_a={},
        iterations=iterations,
        constraint={"kind": kind, "feeder": feeder, "node": node, "detail": detail},
        sc_ratio_grid=None,
    )


def economic_pass(
    route: Route,
    d: Design,
    node_load: np.ndarray,
    node_cust: np.ndarray,
    fam: tuple[Conductor, ...],
    coincidence: Any,
    dp: DesignParams,
    unit_cost: Any,
    usd_per_peak_kw: float,
) -> tuple[Design, dict[str, Any]]:
    """Each segment's saving is its loss at the P50 peak (its own I^2 R in the flow) times the share
    one size up removes, 1 - R(next) / R(now), valued at `usd_per_peak_kw` (the present value of one
    kW of peak load loss: the load shape squared, the view's rate, the project's years and the
    generation cost, block 7's `Lifetime`, formula F9). The best upgrade with a positive net goes
    first; no segment becomes larger than the one upstream (the taper rule); the flow is run again
    every 10 upgrades and at the end; the pass stops when no upgrade pays. `unit_cost(ci)`: USD per
    metre of size ci."""
    from dataclasses import replace as _replace

    import pandapower as pp

    stats: dict[str, Any] = {"upgrades": 0}
    if not d.feasible or not d.lines or usd_per_peak_kw <= 0:
        return d, {**stats, "note": "nothing to value" if usd_per_peak_kw <= 0 else "no design"}
    where = {n: f.fid for f in d.feeders for n in (*f.loads, *f.ends)}
    cust: dict[int, float] = {}
    for n, fid in where.items():
        cust[fid] = cust.get(fid, 0.0) + float(node_cust[n])
    coinc = {fid: float(coincidence(max(round(c), 1))) for fid, c in cust.items()}
    load_at = {
        (fid, n): float(node_load[n]) * coinc[fid] for n, fid in where.items() if node_load[n] > 0
    }
    lines = [_replace(ln) for ln in d.lines]
    pn = _PowerNet(route, lines, load_at, fam, dp)
    up_of: list[int | None] = []
    by_child = {(ln.feeder, ln.child): i for i, ln in enumerate(lines)}
    for ln in lines:
        up_of.append(by_child.get((ln.feeder, ln.parent)))

    def flow(first: bool = False) -> np.ndarray:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            pp.runpp(
                pn.net, init="flat" if first else "results", numba=False, check_connectivity=False
            )
            pn.thermal()
        return np.asarray(pn.net.res_line.pl_mw.to_numpy(dtype=np.float64)) * 1000.0

    pl = flow(True)
    before = float(pl.sum())
    extra_usd = saved_usd = 0.0
    since = 0
    while True:
        best, best_net, best_gain, best_cost = -1, 0.0, 0.0, 0.0
        for i, ln in enumerate(lines):
            c = int(pn.cond[i])
            if c + 1 >= len(fam):
                continue
            up = up_of[i]
            if up is not None and int(pn.cond[up]) < c + 1:
                continue  # the taper rule: never larger than the section upstream
            gain = pl[i] * (1.0 - fam[c + 1].r_ohm_km / fam[c].r_ohm_km) * usd_per_peak_kw
            cost = (unit_cost(c + 1) - unit_cost(c)) * max(ln.length_m, 0.0)
            if gain - cost > best_net + 1e-9:
                best, best_net, best_gain, best_cost = i, gain - cost, gain, cost
        if best < 0:
            if since:
                pl = flow()
                since = 0
                continue
            break
        pn.set_conductor(best, int(pn.cond[best]) + 1)
        lines[best].conductor = int(pn.cond[best])
        stats["upgrades"] += 1
        extra_usd += best_cost
        saved_usd += best_gain
        since += 1
        if since >= 10:
            pl = flow()
            since = 0
    pl = flow()
    after = float(pl.sum())
    out = _replace(d, lines=lines, iterations=d.iterations + int(stats["upgrades"]))
    return out, {
        **stats,
        "loss_peak_kw_before": round(before, 4),
        "loss_peak_kw_after": round(after, 4),
        "extra_cable_usd": round(extra_usd, 2),
        "loss_pv_saved_usd_estimate": round(saved_usd, 2),
        "usd_per_peak_kw": round(usd_per_peak_kw, 2),
    }
