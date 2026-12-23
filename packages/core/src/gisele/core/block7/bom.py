"""Block 7 quantities: poles, spans, stays, earthing, trenches, and pruning.

The design is serialised as flat arrays (one row per feeder and tree edge, one per building) so
`prune(design, connected)` runs in milliseconds: it drops the service drops of buildings that do not
connect, then every edge of a feeder with no connected customer below it, and recounts cable, drops,
meters and poles. It does not re-route or re-size, by design, so it can only shorten a network.

Poles (overhead): a pole at every connection node (the drops hang from it), every
branch point, every end and every angle over 20 degrees, and intermediate poles
at the default span between them; stays at ends, angles and branch points,
earthing every N poles. Two feeders along the same street share the poles and
carry two circuits. Underground: trench along the network, by surface (road verge
or field). Each union edge carries its share of the poles, so the pole count after
pruning is the sum over the edges kept.

A mapped LV line the design follows (edges of kind `existing`) is bought, poled and trenched as new
by default. With the switch `block7.reuse_existing_lv` on (off by default) it is reused at no cost:
no cable bought, no pole share and no trench, and a position whose edges all run along it counts no
new pole.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.block7.graph import EXISTING, Route


@dataclass(frozen=True)
class PoleParams:
    span_m: float = 45.0
    angle_deg: float = 20.0
    earthing_every: int = 5
    switch_every_m: float = 1000.0
    # block7.reuse_existing_lv (off by default): an existing line's edges carry no pole share and a
    # position along it alone no new pole
    reuse_existing: bool = False


@dataclass
class SerialDesign:
    """What prune needs, as flat arrays."""

    fe_feeder: np.ndarray  # (M,) feeder of each feeder-edge row
    fe_child: np.ndarray  # (M,) child node of the tree edge
    fe_parent: np.ndarray  # (M,) parent node
    fe_len: np.ndarray  # (M,) metres
    fe_cond: np.ndarray  # (M,) conductor index
    fe_order: np.ndarray  # (M,) rows sorted deepest first within each feeder
    node_feeder: dict[int, int]  # load node -> its feeder
    b_node: np.ndarray  # (B,) connection node, -1 unreachable
    b_drop: np.ndarray  # (B,) drop metres
    b_meters: np.ndarray  # (B,) meters when the building connects
    b_meters_3ph: np.ndarray  # (B,) of which three-phase
    edge_poles: dict[int, float]  # union edge (child node) -> its share of the poles
    edge_kind: dict[int, str]  # union edge -> road, offroad, existing, spur
    root: int
    # set by the design step for the affordability loop: the pole classes on the whole
    # design (the bill scales them by the poles kept), and the connected sets the bill
    # is pruned to (P50) and the conductors were grown for (P90)
    classes: dict[str, int] | None = None
    design_set: np.ndarray | None = None
    check_set: np.ndarray | None = None
    # block7.reuse_existing_lv as the design was made (off by default): on, prune leaves an existing
    # line's metres out of the cable bought
    reuse_existing: bool = False
    profiles: dict[str, dict[str, np.ndarray]] | None = None


POLE_CLASSES = ("terminal", "junction", "angle", "drop", "intermediate")


def serial_to_bytes(s: SerialDesign) -> bytes:
    """The serial design as one compressed file (block 7's design.npz)."""
    import io

    n = len(s.b_node)
    ek = sorted(s.edge_kind.items())
    # The stored load cases' columns, when the switch was on
    pf: dict[str, Any] = {
        f"{PF}{case}__{col}": arr
        for case, cols in sorted((s.profiles or {}).items())
        for col, arr in sorted(cols.items())
    }
    sink = io.BytesIO()
    np.savez_compressed(
        sink,
        fe_feeder=s.fe_feeder,
        fe_child=s.fe_child,
        fe_parent=s.fe_parent,
        fe_len=s.fe_len,
        fe_cond=s.fe_cond,
        fe_order=s.fe_order,
        b_node=s.b_node,
        b_drop=s.b_drop,
        b_meters=s.b_meters,
        b_meters_3ph=s.b_meters_3ph,
        node_feeder=np.array(sorted(s.node_feeder.items()), dtype=np.int64).reshape(-1, 2),
        edge_poles=np.array(sorted(s.edge_poles.items()), dtype=np.float64).reshape(-1, 2),
        ek_child=np.array([c for c, _ in ek], dtype=np.int64),
        ek_kind=np.array([k for _, k in ek], dtype=np.str_).reshape(-1),
        root=np.array([s.root], dtype=np.int64),
        classes=np.array([int((s.classes or {}).get(k, 0)) for k in POLE_CLASSES], dtype=np.int64),
        has_classes=np.array([s.classes is not None]),
        design_set=np.zeros(n, dtype=bool) if s.design_set is None else s.design_set,
        **pf,
        check_set=np.zeros(n, dtype=bool) if s.check_set is None else s.check_set,
        reuse_existing=np.array([s.reuse_existing]),
    )
    return sink.getvalue()


def serial_from_bytes(data: bytes) -> SerialDesign:
    import io

    z = np.load(io.BytesIO(data), allow_pickle=False)
    kinds = z["ek_kind"] if len(z["ek_child"]) else np.zeros(0, dtype=np.str_)
    return SerialDesign(
        fe_feeder=z["fe_feeder"],
        fe_child=z["fe_child"],
        fe_parent=z["fe_parent"],
        fe_len=z["fe_len"],
        fe_cond=z["fe_cond"],
        fe_order=z["fe_order"],
        node_feeder={int(a): int(b) for a, b in z["node_feeder"].tolist()},
        b_node=z["b_node"],
        b_drop=z["b_drop"],
        b_meters=z["b_meters"],
        b_meters_3ph=z["b_meters_3ph"],
        edge_poles={int(a): float(b) for a, b in z["edge_poles"].tolist()},
        edge_kind={
            int(c): str(k) for c, k in zip(z["ek_child"].tolist(), kinds.tolist(), strict=True)
        },
        root=int(z["root"][0]),
        classes=dict(zip(POLE_CLASSES, (int(x) for x in z["classes"]), strict=True))
        if bool(z["has_classes"][0])
        else None,
        design_set=z["design_set"].astype(bool),
        check_set=z["check_set"].astype(bool),
        # a design written before the switch (block7/24 and earlier) reads as off
        reuse_existing=bool(z["reuse_existing"][0]) if "reuse_existing" in z.files else False,
        profiles=_profiles(z),
    )


PF = "pf__"  # the prefix of a stored load case's columns in design.npz


def _profiles(z: Any) -> dict[str, dict[str, np.ndarray]] | None:
    out: dict[str, dict[str, np.ndarray]] = {}
    for key in z.files:
        if key.startswith(PF):
            case, col = key[len(PF) :].split("__", 1)
            out.setdefault(case, {})[col] = z[key]
    return out or None


def profile_rows(data: bytes, case: str, feeder: int | None = None) -> list[dict[str, Any]]:
    """The voltage profile of one stored load case from design.npz: one row per bus, by distance
    from its source; `feeder` counts from 1 as the pages do (None: every feeder). A bus carries the
    line that feeds it: current, loading, losses. Raises KeyError when the file holds no such case
    (the run was made with the switch off)."""
    prof = serial_from_bytes(data).profiles or {}
    if case not in prof:
        raise KeyError(case)
    c = prof[case]
    src = c.get("bus_source")
    into: dict[tuple[int, int], int] = {
        (int(f), int(ch)): i
        for i, (f, ch) in enumerate(zip(c["line_feeder"], c["line_child"], strict=True))
    }
    want = None if feeder is None else int(feeder) - 1
    rows: list[dict[str, Any]] = []
    for i in range(len(c["bus_node"])):
        f = int(c["bus_feeder"][i])
        if want is not None and f not in (want, -1):
            continue
        if f == -1 and want is not None and src is not None:
            # the source busbar of the feeder asked for (MV+LV: each network has its own)
            mine = {int(src[j]) for j in range(len(src)) if int(c["bus_feeder"][j]) == want}
            if int(src[i]) not in mine:
                continue
        node = int(c["bus_node"][i])
        li = into.get((f, node))
        v = float(c["bus_vm_pu"][i])
        rows.append(
            {
                "case": case,
                "feeder": None if f == -1 else f + 1,
                "node": node,
                "node_kind": "source" if f == -1 else "pole",
                "source_node": None if src is None else int(src[i]),
                "parent_node": None if li is None else int(c["line_parent"][li]),
                "distance_m": round(float(c["bus_dist_m"][i]), 2),
                "v_pu": v,
                "drop_pct": (1.0 - v) * 100.0,
                "angle_deg": float(c["bus_va_deg"][i]),
                "line_in_conductor": None if li is None else int(c["line_conductor"][li]),
                "line_in_length_m": None if li is None else float(c["line_len_m"][li]),
                "line_in_current_a": None if li is None else float(c["line_i_ka"][li]) * 1000.0,
                "line_in_loading": None if li is None else float(c["line_loading"][li]),
                "line_in_loss_kw": None if li is None else float(c["line_loss_kw"][li]),
            }
        )
    rows.sort(key=lambda r: (r["source_node"] or 0, r["distance_m"], r["node_kind"] != "source"))
    return rows


def serialise(
    route: Route, design: Any, b_meters: np.ndarray, b_meters_3ph: np.ndarray, pp_: PoleParams
) -> SerialDesign:
    depth = np.zeros(len(route.xy), dtype=np.int64)
    for n in route.depth_order[1:]:
        depth[n] = depth[route.parent[n]] + 1
    rows = []
    for ln in design.lines:
        nodes = ln.nodes
        for a in nodes[:-1]:
            rows.append(
                (ln.feeder, a, int(route.parent[a]), float(route.parent_len[a]), ln.conductor)
            )
    arr = np.asarray(rows, dtype=np.float64).reshape(-1, 5) if rows else np.zeros((0, 5))
    fe_feeder = arr[:, 0].astype(np.int64)
    fe_child = arr[:, 1].astype(np.int64)
    order = np.lexsort((-depth[fe_child], fe_feeder)) if len(arr) else np.zeros(0, dtype=np.int64)
    node_feeder = {int(n): f.fid for f in design.feeders for n in (*f.loads, *f.ends)}
    union = sorted(set(fe_child.tolist()))
    poles, kinds = _pole_shares(route, union, set(node_feeder), pp_)
    return SerialDesign(
        fe_feeder=fe_feeder,
        fe_child=fe_child,
        fe_parent=arr[:, 2].astype(np.int64),
        fe_len=arr[:, 3],
        fe_cond=arr[:, 4].astype(np.int64),
        fe_order=order,
        node_feeder=node_feeder,
        b_node=route.building_node,
        b_drop=route.drop_m,
        b_meters=np.asarray(b_meters, dtype=np.int64),
        b_meters_3ph=np.asarray(b_meters_3ph, dtype=np.int64),
        edge_poles=poles,
        edge_kind=kinds,
        root=route.root,
        reuse_existing=pp_.reuse_existing,
    )


def _pole_shares(
    route: Route, union: list[int], conn: set[int], pp_: PoleParams
) -> tuple[dict[int, float], dict[int, str]]:
    """Each union edge's share of the poles (fixed poles at its child end, intermediate
    poles spread by length along its chain)."""
    if not union:
        return {}, {}
    edge_set = set(union)
    nbrs: dict[int, list[int]] = {}
    for c in union:
        p = int(route.parent[c])
        nbrs.setdefault(c, []).append(p)
        nbrs.setdefault(p, []).append(c)
    xy = route.xy

    def angle_at(n: int) -> float:
        a, b = nbrs[n]
        v1, v2 = xy[a] - xy[n], xy[b] - xy[n]
        cos = float(np.dot(v1, v2) / max(np.linalg.norm(v1) * np.linalg.norm(v2), 1e-9))
        return 180.0 - math.degrees(math.acos(max(-1.0, min(1.0, cos))))  # deflection

    fixed = {n for n, nb in nbrs.items() if len(nb) != 2 or n in conn or n == route.root}
    fixed |= {
        n
        for n, nb in nbrs.items()
        if len(nb) == 2 and n not in fixed and angle_at(n) > pp_.angle_deg
    }
    share = {c: (1.0 if c in fixed else 0.0) for c in union}
    # chains between fixed nodes, walking up from each fixed child
    for start in union:
        if start not in fixed:
            continue
        chain = [start]
        u = int(route.parent[start])
        while u not in fixed and u in edge_set:
            chain.append(u)
            u = int(route.parent[u])
        length = sum(float(route.parent_len[c]) for c in chain)
        inter = max(math.ceil(length / pp_.span_m) - 1, 0)
        for c in chain:
            share[c] += inter * float(route.parent_len[c]) / max(length, 1e-9)
    kinds = {c: str(route.parent_kind[c]) for c in union}
    # with the reuse switch on, an existing line's poles stand already: its edges carry no pole
    # share, new or intermediate (off by default)
    if pp_.reuse_existing:
        for c in union:
            if kinds[c] == EXISTING:
                share[c] = 0.0
    return share, kinds


def pole_classes(
    route: Route, design_nodes: list[int], conn: set[int], pp_: PoleParams
) -> dict[str, int]:
    """Poles by class on the full design (for the bill and the map)."""
    edge_set = set(design_nodes)
    nbrs: dict[int, list[int]] = {}
    for c in design_nodes:
        p = int(route.parent[c])
        nbrs.setdefault(c, []).append(p)
        nbrs.setdefault(p, []).append(c)
    xy = route.xy
    # with the reuse switch on, a position every one of whose edges runs along an existing line has
    # its pole already (off by default)
    existing_only = (
        {
            n
            for n in nbrs
            if all(
                str(route.parent_kind[c]) == EXISTING
                for c in [n, *(m for m in nbrs[n] if int(route.parent[m]) == n)]
                if c in edge_set
            )
        }
        if pp_.reuse_existing
        else set()
    )
    counts = {"terminal": 0, "junction": 0, "angle": 0, "drop": 0, "intermediate": 0}
    for n, nb in nbrs.items():
        if n == route.root or n in existing_only:
            continue
        if len(nb) == 1:
            counts["terminal"] += 1
        elif len(nb) >= 3:
            counts["junction"] += 1
        else:
            a, b = nb
            v1, v2 = xy[a] - xy[n], xy[b] - xy[n]
            cos = float(np.dot(v1, v2) / max(np.linalg.norm(v1) * np.linalg.norm(v2), 1e-9))
            deflection = 180.0 - math.degrees(math.acos(max(-1.0, min(1.0, cos))))
            if deflection > pp_.angle_deg:
                counts["angle"] += 1
            elif n in conn:
                counts["drop"] += 1
    total_fixed = sum(counts.values())
    shares, _ = _pole_shares(route, design_nodes, conn, pp_)
    counts["intermediate"] = max(round(sum(shares.values())) - total_fixed, 0)
    _ = edge_set
    return counts


@dataclass
class Pruned:
    cable_m: dict[int, float]  # conductor index -> metres (per circuit)
    feeder_m: dict[int, float]
    union_m: float  # route length (poles and trenches)
    union_by_kind: dict[str, float]
    poles: float
    drops: int
    drop_m: float
    meters_1ph: int
    meters_3ph: int
    buildings: int
    kept_edges: np.ndarray  # rows of the serial design kept


def prune(d: SerialDesign, connected: np.ndarray) -> Pruned:
    """The design cut back to the connected buildings."""
    conn = np.asarray(connected, dtype=bool) & (d.b_node >= 0)
    active_nodes = set(d.b_node[conn].tolist())
    need: dict[tuple[int, int], bool] = {}
    keep = np.zeros(len(d.fe_child), dtype=bool)
    for i in d.fe_order:
        f = int(d.fe_feeder[i])
        c = int(d.fe_child[i])
        mine = c in active_nodes and d.node_feeder.get(c) == f
        if mine or need.get((f, c), False):
            keep[i] = True
            need[(f, int(d.fe_parent[i]))] = True
    cable: dict[int, float] = {}
    feeder_m: dict[int, float] = {}
    for i in np.flatnonzero(keep):
        # with the reuse switch on, metres along an existing line are reused: in the route and the
        # feeder's length, not in the cable bought (off by default)
        if not (d.reuse_existing and d.edge_kind.get(int(d.fe_child[i]), "") == EXISTING):
            cable[int(d.fe_cond[i])] = cable.get(int(d.fe_cond[i]), 0.0) + float(d.fe_len[i])
        f = int(d.fe_feeder[i])
        feeder_m[f] = feeder_m.get(f, 0.0) + float(d.fe_len[i])
    union = sorted(set(d.fe_child[keep].tolist()))
    lens = {int(c): float(ln) for c, ln in zip(d.fe_child, d.fe_len, strict=True)}
    by_kind: dict[str, float] = {}
    for c in union:
        k = d.edge_kind.get(c, "")
        by_kind[k] = by_kind.get(k, 0.0) + lens[c]
    return Pruned(
        cable_m=cable,
        feeder_m=feeder_m,
        union_m=float(sum(lens[c] for c in union)),
        union_by_kind=by_kind,
        poles=float(sum(d.edge_poles.get(c, 0.0) for c in union)),
        drops=int(conn.sum()),
        drop_m=float(d.b_drop[conn].sum()),
        meters_1ph=int((d.b_meters - d.b_meters_3ph)[conn].sum()),
        meters_3ph=int(d.b_meters_3ph[conn].sum()),
        buildings=int(conn.sum()),
        kept_edges=np.flatnonzero(keep),
    )
