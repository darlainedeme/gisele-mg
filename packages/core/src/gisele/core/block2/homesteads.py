"""Homesteads: the buildings of one household compound, counted as one customer.

A rural Mozambican homestead is several buildings a few metres apart: the sleeping huts, the
kitchen, the store. The footprint rule gave each of them at least one household, so the twin held
15.5 million households against 7.5 million in the 2017 census grown to 2025.

1. A structure under 8 m2 (placeholder) is an outbuilding, in every settlement class. It joins
   the nearest building that isn't one, within 50 m, and never holds a household. An untagged
   8 to 15 m2 building is an outbuilding only when a larger building lies within d, else a
   home of its own.
2. Rural (GHSL SMOD 13 or below) and peri-urban (21 and 22) residential buildings chain into
   homesteads. Two within the grouping distance d of each other, edge to edge, join, and so
   does anything chained to them. A chain of more than 8 buildings splits at its longest link
   until every part fits (a width limit is supported, `cap_across_m`, and off). Splitting at
   the longest link is cutting the single-linkage tree, so a homestead is the largest subtree
   whose links are all within d and which fits the cap.
3. Urban buildings (23 and 30) don't group: each residential building is one household.

d is chosen per district and class, between 5 and 50 m, as the distance whose homestead count
comes closest to the census households grown to 2025, shrunk toward the province's
(`gisele.data.homesteads`). Chains never cross a district or a class, so each keeps its own
d. A homestead's buildings depend on its chain and nothing else, so a building's homestead
is the same whatever polygon is drawn around it.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from typing import Any

import numpy as np

RURAL, PERIURBAN, URBAN = 0, 1, 2
CLASS_NAMES = ("rural", "peri-urban", "urban")
M_PER_DEG_LAT = 110_574.0
M_PER_DEG_LON = 111_320.0


def settlement_class(smod: np.ndarray) -> np.ndarray:
    """Rural (SMOD 13 or below, water and no data with it), peri-urban (21, 22), urban (23, 30)."""
    s = np.asarray(smod)
    out = np.full(len(s), RURAL, dtype=np.int8)
    out[(s >= 21) & (s <= 22)] = PERIURBAN
    out[s >= 23] = URBAN
    return out


def nearest(
    src: np.ndarray, dst: np.ndarray, dist: np.ndarray, dst_keys: np.ndarray, n: int
) -> tuple[np.ndarray, np.ndarray]:
    """For each of `n` sources, the destination at the smallest distance among its pairs (equal
    distances to the larger key), and that distance: -1 and infinity where it has none."""
    best = np.full(n, -1, dtype=np.int64)
    gap = np.full(n, np.inf)
    if len(src) == 0:
        return best, gap
    o = np.lexsort((~dst_keys[dst], dist, src))
    s = src[o]
    first = np.r_[True, s[1:] != s[:-1]]
    best[s[first]] = dst[o][first]
    gap[s[first]] = dist[o][first]
    return best, gap


def link_weights(dist: np.ndarray, ka: np.ndarray, kb: np.ndarray) -> np.ndarray:
    """Distances made distinct and above 0: each link gets a fixed 0.1 mm and under a micrometre
    from its two keys, so the spanning tree and the order of equal links depend on the buildings
    alone, not on how
    they were read."""
    jitter = ((np.asarray(ka) ^ np.asarray(kb)) >> np.uint64(11)).astype(np.float64) * 2.0**-53
    return np.asarray(np.asarray(dist, dtype=np.float64) + 1e-4 + 1e-6 * jitter)


def spanning_links(
    n: int, a: np.ndarray, b: np.ndarray, w: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The minimum spanning forest of the links (each pair once, weights distinct and above 0).
    Single linkage only ever uses these, so a batch of buildings hands on at most n - 1."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import minimum_spanning_tree

    if n == 0 or len(a) == 0:
        return np.empty(0, np.int64), np.empty(0, np.int64), np.empty(0)
    t = minimum_spanning_tree(coo_matrix((w, (a, b)), shape=(n, n)).tocsr()).tocoo()
    return t.row.astype(np.int64), t.col.astype(np.int64), np.asarray(t.data, dtype=np.float64)


@dataclass
class Tree:
    """Single linkage over the links, in merge order: nodes 0 to n - 1 are the buildings, node
    n + k is the k-th merge. `ok` says whether a node fits the cap (a building always does)."""

    n: int
    parent: np.ndarray  # every node's parent, -1 at a root
    height: np.ndarray  # the link that made the node, 0 for a building
    ok: np.ndarray

    @property
    def nodes(self) -> int:
        return len(self.parent)


def tree(
    n: int,
    a: np.ndarray,
    b: np.ndarray,
    w: np.ndarray,
    box: np.ndarray,
    cap_buildings: int,
    cap_across_m: float,
) -> Tree:
    """Kruskal's merges over the links (any superset of the spanning forest), with each node's
    fit to the cap: at most `cap_buildings` buildings and `cap_across_m` metres across the box
    of their footprints (`box` is each building's lon/lat bounds, n x 4). A node that doesn't
    fit has no ancestor that does, so its box stops being carried."""
    order = np.argsort(w, kind="stable")
    a_, b_, w_ = a[order].tolist(), b[order].tolist(), w[order].tolist()
    uf = list(range(n))
    top = list(range(n))
    parent = array("q", [-1]) * n
    height = array("d", [0.0]) * n
    ok = array("b", [1]) * n
    size = array("q", [1]) * n
    x0, y0, x1, y1 = (array("d", box[:, k].tolist()) for k in range(4))
    cap_sq = cap_across_m * cap_across_m
    kx = M_PER_DEG_LON
    for u, v, h in zip(a_, b_, w_, strict=True):
        while uf[u] != u:
            uf[u] = uf[uf[u]]
            u = uf[u]
        while uf[v] != v:
            uf[v] = uf[uf[v]]
            v = uf[v]
        if u == v:
            continue
        p, q = top[u], top[v]
        m = len(parent)
        parent[p] = m
        parent[q] = m
        parent.append(-1)
        height.append(h)
        s = size[p] + size[q]
        size.append(s)
        fits = False
        if ok[p] and ok[q] and s <= cap_buildings:
            bx0, by0 = min(x0[p], x0[q]), min(y0[p], y0[q])
            bx1, by1 = max(x1[p], x1[q]), max(y1[p], y1[q])
            c = np.cos(np.radians(0.5 * (by0 + by1)))
            dx = (bx1 - bx0) * kx * c
            dy = (by1 - by0) * M_PER_DEG_LAT
            fits = dx * dx + dy * dy <= cap_sq
        else:
            bx0 = by0 = bx1 = by1 = 0.0
        ok.append(1 if fits else 0)
        x0.append(bx0)
        y0.append(by0)
        x1.append(bx1)
        y1.append(by1)
        if size[p] >= size[q]:
            uf[v] = u
            top[u] = m
        else:
            uf[u] = v
            top[v] = m
    return Tree(
        n=n,
        parent=np.frombuffer(parent, dtype=np.int64).copy(),
        height=np.frombuffer(height, dtype=np.float64).copy(),
        ok=np.frombuffer(ok, dtype=np.int8).astype(bool),
    )


def node_groups(t: Tree, group: np.ndarray) -> np.ndarray:
    """Each node's group: its buildings' (links never cross groups). Every merge points down to
    its first child, and pointer jumping takes it to a building in a few passes however deep
    the chain."""
    down = np.arange(t.nodes)
    child = np.flatnonzero(t.parent >= 0)
    first = np.full(t.nodes, t.nodes, dtype=np.int64)
    np.minimum.at(first, t.parent[child], child)
    down[t.n :] = first[t.n :]
    while True:
        nxt = down[down]
        if np.array_equal(nxt, down):
            break
        down = nxt
    return np.asarray(group)[down]


def counts(t: Tree, group: np.ndarray, n_groups: int, grid: np.ndarray) -> np.ndarray:
    """Homesteads per group at each distance of `grid` (ascending): a node is a homestead at d
    when it fits, its own link is within d, and its parent's isn't or doesn't fit."""
    g = node_groups(t, group)
    has_parent = t.parent >= 0
    end = np.full(t.nodes, np.inf)
    pk = t.parent[has_parent]
    end[has_parent] = np.where(t.ok[pk], t.height[pk], np.inf)
    live = t.ok
    lo = np.searchsorted(grid, t.height[live], side="left")
    hi = np.searchsorted(grid, end[live], side="left")
    diff = np.zeros((n_groups, len(grid) + 1))
    np.add.at(diff, (g[live], lo), 1.0)
    np.add.at(diff, (g[live], hi), -1.0)
    return np.cumsum(diff, axis=1)[:, : len(grid)]


def assign(t: Tree, distance: np.ndarray) -> np.ndarray:
    """Each building's homestead (the node heading it) when each node merges within its own
    group's distance (`distance`, one per node)."""
    merged = t.ok & (t.height <= distance)
    up = np.arange(t.nodes)
    has_parent = t.parent >= 0
    pk = t.parent[has_parent]
    up[has_parent] = np.where(merged[pk], pk, np.flatnonzero(has_parent))
    while True:
        nxt = up[up]
        if np.array_equal(nxt, up):
            break
        up = nxt
    return up[: t.n]


def heads(label: np.ndarray, area: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """Each building's homestead head: its largest building (equal areas to the larger key)."""
    o = np.lexsort((keys, area, label))
    lab = label[o]
    last = np.r_[lab[1:] != lab[:-1], True]
    head_of = dict(zip(lab[last].tolist(), o[last].tolist(), strict=True))
    return np.array([head_of[x] for x in label.tolist()], dtype=np.int64)


def drop_probabilities(size: np.ndarray, n_drop: float, exponent: float = 1.0) -> np.ndarray:
    """The chance each of these households is dropped when `n_drop` of them are too many,
    weighted towards the smallest: min(1, c / size**exponent), with c such that the chances add
    up to `n_drop`."""
    n = len(size)
    if n == 0 or n_drop <= 0:
        return np.zeros(n)
    if n_drop >= n:
        return np.ones(n)
    w = 1.0 / np.maximum(np.asarray(size, dtype=float), 1e-6) ** exponent
    lo, hi = 0.0, float(n_drop / w.min())
    for _ in range(100):
        c = 0.5 * (lo + hi)
        if np.minimum(1.0, c * w).sum() < n_drop:
            lo = c
        else:
            hi = c
    return np.asarray(np.minimum(1.0, hi * w), dtype=np.float64)


# ------------------------------------------------------------------ a site's homesteads


@dataclass
class SiteHomes:
    """The site's buildings in their homesteads, as the country's homestead tables give them
    (all empty where the country has none: the footprint rule then stands)."""

    found: np.ndarray  # the building's homestead is known
    id: np.ndarray  # its homestead ("" none)
    role: np.ndarray  # head, member, outbuilding, outbuilding-alone or other
    households: np.ndarray  # the table's: 1 at a kept head
    dropped: np.ndarray  # a head the calibration's draw dropped
    buildings: np.ndarray  # residential buildings in its homestead
    area: np.ndarray  # their roofed area, m2
    d_m: np.ndarray  # the distance its district and class grouped at
    # the institutional compounds carved out before the homesteads
    institution: np.ndarray | None = None  # its institution ("" none)
    institution_kind: np.ndarray | None = None  # school, health, ... ("" none)
    institution_role: np.ndarray | None = None  # "seed" (the customer) or "member"
    institution_buildings: np.ndarray | None = None  # the institution's buildings
    institution_area: np.ndarray | None = None  # and their roofed area, m2
    # "calibrated": the country's tables as read; "override": rebuilt live at the user's
    # homestead distance (`rechain`)
    source: str = "calibrated"

    @classmethod
    def none(cls, n: int) -> SiteHomes:
        """No homesteads: the country has no tables, or the user chose a building rule."""
        return cls(
            found=np.zeros(n, dtype=bool),
            id=np.full(n, "", dtype=object),
            role=np.full(n, "", dtype=object),
            households=np.zeros(n, dtype=np.int64),
            dropped=np.zeros(n, dtype=bool),
            buildings=np.zeros(n, dtype=np.int64),
            area=np.zeros(n),
            d_m=np.zeros(n),
        )

    def summary(self, hh: np.ndarray) -> str:
        home = self.found & (self.id != "")
        ids = set(self.id[home & (hh > 0)].tolist())
        dropped = int((self.dropped & self.found).sum())
        res = int((self.found & np.isin(self.role, ("head", "member"))).sum())
        d = self.d_m[self.found & np.isin(self.role, ("head", "member")) & (self.d_m > 0)]
        span = f"{float(d.min()):g} to {float(d.max()):g} m" if len(d) else "no chains here"
        if self.source == "override":
            return (
                f"{int(hh.sum())} households in {len(ids)} homesteads of {res} residential "
                "buildings: rural and peri-urban buildings chain within the user's override "
                f"distance ({span}), rebuilt live from the site's buildings and a ring around it, "
                "at most 8 to a homestead, one household each, with no calibration draw; urban "
                "buildings one each; structures under 8 m2, and small ones with a larger building "
                "within the distance, are outbuildings"
            )
        return (
            f"{int(hh.sum())} households in {len(ids)} homesteads of {res} residential "
            "buildings: rural and peri-urban buildings chain within their district's calibrated "
            f"distance ({span}), at most 8 to a homestead, one household each, calibrated to "
            f"the 2017 census grown to 2025 ({dropped} homesteads here dropped by that "
            "calibration's draw); urban buildings one each; structures under 8 m2, and small "
            "ones with a larger building within the distance, are outbuildings"
        )


def homesteads_of(b: Any) -> SiteHomes:
    n = len(b)
    if not n or "homestead_role" not in b.columns:
        return SiteHomes.none(n)
    inst = "institution" in b.columns
    return SiteHomes(
        found=b.column("homestead_found").astype(bool),
        id=b.column("homestead").astype(object),
        role=b.column("homestead_role").astype(object),
        households=b.column("homestead_households").astype(np.int64),
        dropped=b.column("homestead_dropped").astype(bool),
        buildings=b.column("homestead_buildings").astype(np.int64),
        area=b.column("homestead_area_m2").astype(float),
        d_m=b.column("homestead_d_m").astype(float),
        institution=b.column("institution").astype(object) if inst else None,
        institution_kind=b.column("institution_kind").astype(object) if inst else None,
        institution_role=b.column("institution_role").astype(object) if inst else None,
        institution_buildings=b.column("institution_buildings").astype(np.int64) if inst else None,
        institution_area=b.column("institution_area_m2").astype(float) if inst else None,
    )


def homestead_meters(
    homes: SiteHomes, klass: np.ndarray, hh: np.ndarray, hh_rule: np.ndarray, b: Any
) -> tuple[np.ndarray, np.ndarray]:
    """One meter per homestead, on its residential building nearest a road (where block 7
    puts its poles first), and the household with it. A head an official list made public
    hands its household to the homestead's house nearest a road, the larger of two as near; a
    homestead with a manual
    edit keeps the user's numbers."""
    hh = hh.copy()
    n = len(hh)
    meter = np.zeros(n, dtype=bool)
    road = (
        np.nan_to_num(b.column("dist_road_m").astype(float), nan=np.inf)
        if "dist_road_m" in b.columns
        else np.full(n, np.inf)
    )
    area = b.column("area_m2").astype(float)
    house = homes.found & (klass == "residential") & np.isin(homes.role, ("head", "member"))
    by: dict[str, list[int]] = {}
    for j in np.flatnonzero(homes.found & (homes.id != "")).tolist():
        by.setdefault(str(homes.id[j]), []).append(int(j))
    for members in by.values():
        if any(hh_rule[i] == "manual" for i in members):
            continue
        # the household the table gave the homestead: its head's, while the head is here
        owed = int(sum(homes.households[i] for i in members if homes.role[i] == "head"))
        houses = [i for i in members if house[i]]
        for i in members:
            if homes.found[i] and klass[i] == "residential" and hh_rule[i] != "manual":
                hh[i] = 0
        if not owed or not houses:
            continue
        best = min(houses, key=lambda i: (road[i], -area[i], str(homes.id[i])))
        hh[best] = owed
        meter[best] = True
    return hh, meter


def homestead_layer(homes: SiteHomes, geoms: np.ndarray, hh: np.ndarray) -> Any:
    """Each homestead of two or more buildings here, outlined together (its buildings' hull,
    2 m out), with its households."""
    import shapely

    from gisele.core.geojson import feature_collection

    by: dict[str, list[int]] = {}
    for j in np.flatnonzero(homes.found & (homes.id != "")).tolist():
        by.setdefault(str(homes.id[j]), []).append(int(j))
    outs, props_id, props_n, props_hh, props_drop = [], [], [], [], []
    pad = 2.0 / 110_574.0
    for hid, members in sorted(by.items()):
        if len(members) < 2:
            continue
        hull = shapely.buffer(shapely.convex_hull(shapely.union_all(geoms[members])), pad)
        outs.append(hull)
        props_id.append(hid)
        props_n.append(len(members))
        props_hh.append(int(sum(int(hh[i]) for i in members)))
        props_drop.append(bool(any(homes.dropped[i] for i in members)))
    return feature_collection(
        np.array(outs, dtype=object) if outs else np.empty(0, dtype=object),
        {
            "homestead": props_id,
            "buildings": props_n,
            "households": props_hh,
            "dropped": props_drop,
        },
    )


# ------------------------------------------------------------------ the homestead-distance override
# Cabo Delgado sensitivity): where a run sets `block2.homestead_distance_rural_m` or
# `block2.homestead_distance_periurban_m`, block 2 rebuilds the site's rural and peri-urban
# homesteads live at that distance from the site's buildings and a ring of buildings around it,
# by the national pass's rule (`gisele.data.homesteads.run` and `assign_all`, variant cut15),
# instead of reading the country's tables. Without either key nothing here runs, and block 2's
# keys, output and parameters are as before. A rebuilt site has no calibration draw: every
# homestead holds one household. Chains are not split at district boundaries inside the site.

OVERRIDE_RURAL = "homestead_distance_rural_m"
OVERRIDE_PERIURBAN = "homestead_distance_periurban_m"
OVERRIDE_KEYS = (OVERRIDE_RURAL, OVERRIDE_PERIURBAN)
OVERRIDE_RING_M = 400.0  # the ring read around the site: 8 buildings at 50 m links reach 350 m
# the national pass's rule (`gisele.data.homesteads`), repeated here because core cannot read the
# data package; `tests/core/test_homestead_override.py` checks the two agree
TINY_M2 = 8.0
LINK_MAX_M = 50.0
ATTACH_MAX_M = 50.0
CAP_BUILDINGS = 8
SMALL_RULE = "size:<15m2"


def override_distances(edits: Any) -> tuple[float, float] | None:
    """The user's homestead distances (rural, peri-urban), or None when neither is set. A value
    may be a number or {"value": number}. One set alone serves both classes. Each must lie
    above 0 and at most 50 m, the longest link the national pass reads."""
    got: dict[str, float] = {}
    for name in OVERRIDE_KEYS:
        raw = (edits or {}).get(f"block2.{name}")
        if isinstance(raw, dict):
            raw = raw.get("value")
        if raw is None or raw == "":
            continue
        d = float(raw)
        if not (0.0 < d <= LINK_MAX_M):
            raise ValueError(
                f"block2.{name} must lie above 0 and at most {LINK_MAX_M:g} m: {raw!r}"
            )
        got[name] = d
    if not got:
        return None
    one = next(iter(got.values()))
    return float(got.get(OVERRIDE_RURAL, one)), float(got.get(OVERRIDE_PERIURBAN, one))


def _metres(geoms: np.ndarray, lat0: float) -> np.ndarray:
    """Footprints in metres about a latitude, as the national pass's `to_metres`."""
    import shapely

    k = np.cos(np.radians(lat0))

    def f(xy: np.ndarray) -> np.ndarray:
        out = np.empty_like(xy)
        out[:, 0] = xy[:, 0] * M_PER_DEG_LON * k
        out[:, 1] = xy[:, 1] * M_PER_DEG_LAT
        return out

    return np.asarray(shapely.transform(geoms, f))


def _col(fs: Any, name: str, default: Any, dtype: Any) -> np.ndarray:
    if fs is None or not len(fs):
        return np.empty(0, dtype=dtype)
    if name in fs.columns:
        return np.asarray(fs.column(name)).astype(dtype)
    return np.full(len(fs), default, dtype=dtype)


def rechain(
    b: Any,
    homes: SiteHomes,
    ring: Any,
    d_rural: float,
    d_periurban: float,
    province: str | None = None,
    rule2: bool = False,
) -> tuple[SiteHomes, dict[str, Any]]:
    """The site's homesteads rebuilt at the user's distances (see the section's note), and how
    they compare with the country's tables for the site's buildings.

    `b` is the site's building table with its homestead columns (as block 2 reads it), `ring`
    the buildings around the site with theirs (or None). The ring's buildings chain with the
    site's, so a homestead across the outline is read whole; only the site's are returned.

    `rule2` (block 2's `homestead_override_rule2`): the chains take the size limits by the main
    building for `province` (`homestead_limits`, as the h4 and h5 tables' build) instead of at most
    8 buildings, and the households the census fill gave the site's homesteads beyond one each are
    spread again over the rebuilt homesteads (`refill`). Off: at most 8 buildings and one household
    a homestead, as before."""
    import shapely

    from gisele.core import draws as keyed

    n = len(b)
    rn = len(ring) if ring is not None else 0
    geoms = np.concatenate(
        [np.asarray(b.geometry, dtype=object)]
        + ([np.asarray(ring.geometry, dtype=object)] if rn else [])
    )
    ids = np.concatenate(
        [_col(b, "id", "", object)] + ([_col(ring, "id", "", object)] if rn else [])
    )
    found = np.concatenate(
        [homes.found.astype(bool)] + ([_col(ring, "homestead_found", False, bool)] if rn else [])
    )
    klass = np.concatenate(
        [_col(b, "class", "", object)] + ([_col(ring, "class", "", object)] if rn else [])
    )
    crule = np.concatenate(
        [_col(b, "class_rule", "", object)] + ([_col(ring, "class_rule", "", object)] if rn else [])
    )
    hh0 = np.concatenate(
        [_col(b, "households", 0, float)] + ([_col(ring, "households", 0, float)] if rn else [])
    )
    area = np.concatenate(
        [_col(b, "area_m2", 0.0, float)] + ([_col(ring, "area_m2", 0.0, float)] if rn else [])
    )
    sclass = np.concatenate(
        [_col(b, "settlement", URBAN, np.int64)]
        + ([_col(ring, "settlement", URBAN, np.int64)] if rn else [])
    )
    inst = np.concatenate(
        [_col(b, "institution", "", object)]
        + ([_col(ring, "institution", "", object)] if rn else [])
    )
    d_stored = np.concatenate(
        [homes.d_m.astype(float)] + ([_col(ring, "homestead_d_m", 0.0, float)] if rn else [])
    )
    m = len(geoms)
    keys = keyed.keys(ids) if m else np.empty(0, np.uint64)
    # the national pass's masks (`run.part`, variant cut15), the carved institutions out first;
    # a building the tables do not reach takes no part
    carved = inst.astype(str) != ""
    tiny = (area < TINY_M2) & found & ~carved
    small = (klass == "ancillary") & (crule == SMALL_RULE) & ~tiny & found & ~carved
    residential = (klass == "residential") & (hh0 > 0) & found & ~carved
    res, out = residential & ~tiny, tiny | small
    lat0 = float(np.mean(shapely.get_y(shapely.centroid(geoms)))) if m else 0.0
    gm = _metres(geoms, lat0) if m else np.empty(0, dtype=object)
    head = np.full(m, -1, dtype=np.int64)
    role = np.full(m, "other", dtype=object)
    limits_row: dict[str, Any] | None = None
    # the chains: rural and peri-urban candidates, links within 50 m in the same class
    cand = np.flatnonzero(res & (sclass <= PERIURBAN))
    if len(cand):
        tree_ = shapely.STRtree(gm[cand])
        pa, pb = tree_.query(gm[cand], predicate="dwithin", distance=LINK_MAX_M)
        keep = pa < pb
        pa, pb = pa[keep].astype(np.int64), pb[keep].astype(np.int64)
        same = sclass[cand][pa] == sclass[cand][pb]
        pa, pb = pa[same], pb[same]
        pd = np.asarray(shapely.distance(gm[cand][pa], gm[cand][pb]))
        w = link_weights(pd, keys[cand][pa], keys[cand][pb])
        sa, sb, sw = spanning_links(len(cand), pa, pb, w)
        if rule2:
            from gisele.core.block2 import homestead_limits as hl

            width, cap, src = hl.limits_for([hl.province_key(province)], 95, monotone=True)
            limits_row = {"province": hl.province_key(province), "source": src[0]}
            alon, alat, elo, ehi = hl.extents(geoms[cand])
            t = hl.tree_limited(
                len(cand),
                sa,
                sb,
                sw,
                area[cand],
                np.zeros(len(cand), dtype=np.int64),
                alon,
                alat,
                elo,
                ehi,
                width,
                cap,
            )
        else:
            t = tree(
                len(cand),
                sa,
                sb,
                sw,
                np.asarray(shapely.bounds(geoms[cand])),
                CAP_BUILDINGS,
                float("inf"),
            )
        group = sclass[cand].astype(np.int64)
        g = node_groups(t, group)
        lab = assign(t, np.array([d_rural, d_periurban])[g])
        top = heads(lab, area[cand], keys[cand])
        head[cand] = cand[top]
        role[cand] = np.where(top == np.arange(len(cand)), "head", "member")
    # urban residential buildings: each its own
    urban = np.flatnonzero(res & (sclass == URBAN))
    head[urban] = urban
    role[urban] = "head"
    # each building's distance: the override for rural and peri-urban, the table's for urban
    d_b = np.where(sclass == RURAL, d_rural, np.where(sclass == PERIURBAN, d_periurban, d_stored))
    # the outbuildings join their nearest building that is not one, within 50 m
    oi, di = np.flatnonzero(out), np.flatnonzero(~out)
    attach = np.full(m, -1, dtype=np.int64)
    gap = np.full(m, np.inf)
    if len(oi) and len(di):
        (src, dst), dd = shapely.STRtree(gm[di]).query_nearest(
            gm[oi], max_distance=ATTACH_MAX_M, return_distance=True, all_matches=True
        )
        best, gp = nearest(src.astype(np.int64), dst.astype(np.int64), dd, keys[di], len(oi))
        attach[oi] = np.where(best >= 0, di[np.maximum(best, 0)], -1)
        gap[oi] = gp
    # cut15: a small building with nothing larger within the distance is a home of its own
    own = np.flatnonzero(small & ~(gap <= d_b))
    head[own] = own
    role[own] = "head"
    out = out.copy()
    out[own] = False
    ob = np.flatnonzero(out)
    to = attach[ob]
    joined = to >= 0
    role[ob] = np.where(joined, "outbuilding", "outbuilding-alone")
    tj = to[joined]
    head[ob[joined]] = np.where(head[tj] >= 0, head[tj], tj)
    # one household per homestead, no draw
    home = (role == "head") | (role == "member")
    count = np.bincount(head[home], minlength=m) if m else np.zeros(0, np.int64)
    roof = np.bincount(head[home], weights=area[home], minlength=m) if m else np.zeros(0)
    has = head >= 0
    nb = np.zeros(m, dtype=np.int64)
    ar = np.zeros(m)
    nb[has] = count[head[has]]
    ar[has] = roof[head[has]]
    hid = np.full(m, "", dtype=object)
    hid[has] = np.array([f"h{int(k):016x}" for k in keys[head[has]].tolist()], dtype=object)
    households = (role == "head").astype(np.int64)
    site = slice(0, n)
    keep_found = homes.found.astype(bool)
    # the census fill under the size limits: the households the tables' fill gave the site's
    # homesteads beyond one each, spread again over the rebuilt homesteads headed in the site, by
    # roofed area, none past the households the rule before homesteads gave its houses (a district
    # the fill leaves alone, as Cabo Delgado, has none to spread)
    extras = placed = 0
    if rule2 and n:
        from gisele.core.block2 import homestead_limits as hl

        held = keep_found & (homes.role == "head") & ~homes.dropped.astype(bool)
        extras = int(np.maximum(homes.households[held] - 1, 0).sum())
        if extras:
            heads_in = np.flatnonzero((role[:n] == "head") & keep_found)
            ceiling = np.bincount(head[home], weights=hh0[home], minlength=m) if m else hh0
            room = np.maximum(np.rint(ceiling[heads_in]).astype(np.int64), 1) - 1
            got, _left = hl.spread(extras, ar[heads_in], room, keys[heads_in])
            households[heads_in] += got
            placed = int(got.sum())
    new = SiteHomes(
        found=keep_found,
        id=np.where(keep_found, hid[site], homes.id).astype(object),
        role=np.where(keep_found, role[site], homes.role).astype(object),
        households=np.where(keep_found, households[site], homes.households).astype(np.int64),
        dropped=np.zeros(n, dtype=bool),
        buildings=np.where(keep_found, nb[site], homes.buildings).astype(np.int64),
        area=np.where(keep_found, ar[site], homes.area).astype(float),
        d_m=np.where(keep_found, d_b[site], homes.d_m).astype(float),
        institution=homes.institution,
        institution_kind=homes.institution_kind,
        institution_role=homes.institution_role,
        institution_buildings=homes.institution_buildings,
        institution_area=homes.institution_area,
        source="override",
    )
    f = keep_found
    same_home = f & (new.id == homes.id) & (new.role == homes.role)
    check = {
        "distance_rural_m": float(d_rural),
        "distance_periurban_m": float(d_periurban),
        "ring_m": OVERRIDE_RING_M,
        "ring_buildings": int(rn),
        "site_buildings": int(n),
        "buildings_with_tables": int(f.sum()),
        "same_homestead_and_role": int(same_home.sum()),
        "changed": int((f & ~same_home).sum()),
        "households_tables": int(homes.households[f & ~homes.dropped].sum()),
        "households_tables_dropped": int((homes.dropped & f).sum()),
        "households_rebuilt": int(new.households[f].sum()),
        "distance_tables_m": sorted(
            {float(x) for x in homes.d_m[f & np.isin(homes.role, ("head", "member"))].tolist()}
        ),
        "rule": (
            "the national pass's rule (cut15), rebuilt live; no calibration draw; chains not "
            "split at district boundaries"
            + (
                "; the size limits by the main building (h5's) and the census fill's extra "
                "households spread again"
                if rule2
                else "; at most 8 buildings a homestead, one household each"
            )
        ),
        "rule2": bool(rule2),
        "limits": limits_row,
        "fill_extras_tables": int(extras),
        "fill_placed": int(placed),
    }
    return new, check
