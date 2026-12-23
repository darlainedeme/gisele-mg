"""Rule 2's limits on a homestead by its main building: the cap on its buildings and the limit on
its width, per province and main-building area bin, from the national homestead-size pass's isolated
groups of 2 or more; the merge order that keeps a homestead
within them (`tree_limited`). Core holds them so block 2's homestead-distance override
(`homesteads.rechain`) and the national tables' build (`gisele.data.homestead_rules`) use one rule.
"""

from __future__ import annotations

import math
from array import array

import numpy as np
import shapely

from gisele.core.block2 import homesteads as hs

EDGES = (15.0, 25.0, 35.0, 50.0, 75.0, 100.0, 150.0)  # the main building's area bins, m2
FLAT_FROM_M2 = 50.0  # at most 8 buildings above this
MIN_GROUPS = 200
NDIR = 8
_ANG = [k * math.pi / NDIR for k in range(NDIR)]
COS = [math.cos(a) for a in _ANG]
SIN = [math.sin(a) for a in _ANG]
# per scope and bin: groups of 2 or more isolated at 100 m, the 95th percentile width (m), the 90th
# and
# 95th percentile counts (the national pass of 13 Dec 2026, hsize_modal.py / hsize_analyse.py)
LIMITS: dict[str, list[list[float | None]]] = {
    "Mozambique": [
        [62, 37.9, 4.0, 5.0],
        [63039, 44.6, 5.0, 6.0],
        [70366, 55.1, 7.0, 9.0],
        [74575, 62.2, 8.0, 10.0],
        [52479, 67.4, 8.0, 10.0],
        [14181, 73.4, 8.0, 11.0],
        [6228, 82.5, 9.0, 12.0],
        [3092, 112.1, 10.0, 13.45],
    ],
    "Niassa": [
        [0, None, None, None],
        [3771, 33.5, 4.0, 4.0],
        [4740, 44.7, 5.0, 6.0],
        [4767, 56.2, 6.0, 8.0],
        [3156, 68.7, 7.0, 10.0],
        [1014, 74.8, 7.0, 10.0],
        [801, 81.7, 8.0, 11.0],
        [495, 97.6, 7.6, 12.0],
    ],
    "Inhambane": [
        [6, 35.6, 3.0, 3.0],
        [17127, 44.3, 5.0, 6.0],
        [9716, 52.9, 7.0, 8.0],
        [6678, 57.4, 8.0, 9.0],
        [4543, 61.0, 8.0, 10.0],
        [1732, 65.9, 9.0, 10.0],
        [1064, 71.1, 10.0, 12.0],
        [257, 91.1, 11.0, 14.0],
    ],
    "Zambézia": [
        [4, 37.9, 15.2, 17.6],
        [5738, 34.9, 4.0, 4.0],
        [11486, 45.5, 5.0, 6.0],
        [19172, 52.9, 5.0, 7.0],
        [18300, 57.9, 5.0, 7.0],
        [4980, 63.2, 5.0, 7.0],
        [1065, 68.2, 6.0, 7.0],
        [243, 89.6, 6.8, 8.0],
    ],
    "Sofala": [
        [23, 39.7, 5.0, 5.0],
        [10983, 50.2, 7.0, 8.0],
        [13673, 61.1, 9.0, 11.0],
        [12086, 67.0, 10.0, 13.0],
        [4681, 76.1, 11.0, 14.0],
        [633, 79.6, 11.0, 13.4],
        [205, 80.1, 10.0, 12.0],
        [89, 115.9, 11.2, 13.0],
    ],
    "Manica": [
        [17, 27.8, 3.4, 4.0],
        [13482, 44.6, 5.0, 7.0],
        [18678, 56.6, 7.0, 9.0],
        [18778, 66.2, 9.0, 11.0],
        [9526, 75.5, 11.0, 14.0],
        [1766, 88.2, 13.0, 15.0],
        [636, 84.7, 12.0, 14.0],
        [256, 112.8, 14.0, 18.0],
    ],
    "Tete": [
        [0, None, None, None],
        [3644, 42.5, 4.0, 5.0],
        [3445, 58.3, 6.0, 8.0],
        [3346, 76.2, 9.0, 12.0],
        [2415, 97.8, 11.0, 15.0],
        [1066, 90.6, 11.0, 15.0],
        [1150, 114.4, 13.0, 20.55],
        [1135, 127.2, 11.0, 16.0],
    ],
    "Gaza": [
        [1, 17.4, 2.0, 2.0],
        [4277, 46.0, 5.0, 6.0],
        [3264, 55.7, 7.0, 8.0],
        [1832, 63.1, 8.0, 9.0],
        [1339, 65.2, 8.0, 10.0],
        [577, 73.5, 8.0, 10.0],
        [373, 75.7, 9.0, 11.0],
        [137, 92.7, 9.4, 12.0],
    ],
    "Nampula": [
        [0, None, None, None],
        [1331, 32.4, 3.0, 4.0],
        [2764, 37.2, 3.0, 4.0],
        [5948, 46.3, 4.0, 5.0],
        [7165, 53.7, 4.0, 6.0],
        [1902, 59.8, 5.0, 6.0],
        [578, 63.5, 5.0, 6.0],
        [220, 89.3, 6.0, 7.0],
    ],
    "Cabo Delgado": [
        [11, 25.2, 3.0, 3.0],
        [806, 29.9, 3.0, 3.0],
        [1071, 37.0, 3.0, 4.0],
        [893, 44.2, 4.0, 4.0],
        [533, 56.2, 4.0, 6.0],
        [137, 65.6, 5.0, 7.2],
        [61, 94.5, 7.0, 9.0],
        [44, 100.3, 6.7, 8.0],
    ],
    "Cidade de Maputo": [
        [0, None, None, None],
        [11, 33.5, 3.0, 3.5],
        [6, 45.2, 5.0, 5.5],
        [9, 48.5, 4.2, 4.6],
        [2, 25.4, 2.0, 2.0],
        [2, 26.4, 2.0, 2.0],
        [5, 51.1, 4.6, 4.8],
        [4, 47.0, 3.7, 3.85],
    ],
    "Maputo": [
        [0, None, None, None],
        [1869, 40.2, 4.0, 5.0],
        [1523, 50.8, 5.0, 6.0],
        [1066, 60.7, 6.0, 8.0],
        [819, 59.8, 6.0, 8.0],
        [372, 70.6, 7.0, 9.0],
        [290, 77.4, 7.0, 8.55],
        [212, 117.3, 7.0, 9.0],
    ],
}


def bin_of(area: float) -> int:
    k = 0
    while k < len(EDGES) and area >= EDGES[k]:
        k += 1
    return k


def limits_for(
    provinces: list[str], pct: int, monotone: bool = False
) -> tuple[np.ndarray, np.ndarray, list[list[str]]]:
    """Per province and bin: the width limit (m) and the building cap, and where each came from.
    `monotone`: a larger main building never gets a lower cap than a smaller one, the running
    maximum across the bins in the province's row (it lifts "at most 8 above 50 m2" where a smaller
    bin's cap is above 8)."""
    col = {90: 2, 95: 3}[pct]
    nb = len(EDGES) + 1
    width = np.zeros((len(provinces), nb))
    cap = np.zeros((len(provinces), nb), dtype=np.int64)
    src: list[list[str]] = []
    nat = LIMITS["Mozambique"]
    for i, name in enumerate(provinces):
        own = LIMITS.get(name)
        row = []
        for k in range(nb):
            r, where = None, ""
            for kk in range(k, nb):  # this bin, else the next one up
                if own is not None and (own[kk][0] or 0) >= MIN_GROUPS:
                    r, where = own[kk], name
                elif (nat[kk][0] or 0) >= MIN_GROUPS:
                    r, where = nat[kk], "Mozambique"
                if r is not None:
                    where += "" if kk == k else " (next bin)"
                    break
            assert r is not None
            width[i, k] = float(r[1])  # type: ignore[arg-type]
            c = math.ceil(float(r[col]) - 1e-9)  # type: ignore[arg-type]
            lower = 0.0 if k == 0 else EDGES[k - 1]
            cap[i, k] = min(c, 8) if lower >= FLAT_FROM_M2 else c
            row.append(where)
        src.append(row)
        if monotone:
            cap[i] = np.maximum.accumulate(cap[i])
    return width, cap, src


def extents(geoms_lonlat: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Each footprint's anchor (its centroid, lon and lat) and its extents along the eight
    directions in metres about the anchor (min and max, n x 8)."""
    n = len(geoms_lonlat)
    cen = shapely.centroid(geoms_lonlat)
    lon0, lat0 = shapely.get_x(cen), shapely.get_y(cen)
    xy, idx = shapely.get_coordinates(geoms_lonlat, return_index=True)
    k = np.cos(np.radians(lat0))[idx]
    x = (xy[:, 0] - lon0[idx]) * hs.M_PER_DEG_LON * k
    y = (xy[:, 1] - lat0[idx]) * hs.M_PER_DEG_LAT
    lo = np.full((n, NDIR), np.inf)
    hi = np.full((n, NDIR), -np.inf)
    for d in range(NDIR):
        p = x * COS[d] + y * SIN[d]
        np.minimum.at(lo[:, d], idx, p)
        np.maximum.at(hi[:, d], idx, p)
    return lon0, lat0, lo, hi


def _packed(x: np.ndarray) -> array:
    """An array of doubles straight from numpy's bytes (no list of Python floats on the way)."""
    out = array("d")
    out.frombytes(np.ascontiguousarray(x, dtype=np.float64).reshape(-1).tobytes())
    return out


def tree_limited(
    n: int,
    a: np.ndarray,
    b: np.ndarray,
    w: np.ndarray,
    area: np.ndarray,
    prov: np.ndarray,
    anchor_lon: np.ndarray,
    anchor_lat: np.ndarray,
    lo: np.ndarray,
    hi: np.ndarray,
    width: np.ndarray,
    cap: np.ndarray,
) -> hs.Tree:
    """`hs.tree`'s Kruskal merges, with each node's cap and width set by its main building's
    area bin and its province: a node fits when both children fit, its buildings are within the
    cap and its width within the limit. Each current root's state is kept by its building."""
    order = np.argsort(w, kind="stable")
    a_, b_, w_ = a[order].tolist(), b[order].tolist(), w[order].tolist()
    uf = list(range(n))
    top = list(range(n))
    parent = array("q", [-1]) * n
    height = array("d", [0.0]) * n
    ok = array("b", [1]) * n
    size = array("q", [1]) * n
    main = _packed(area)
    pv = np.asarray(prov, dtype=np.int64).tolist()
    alon = _packed(anchor_lon)
    alat = _packed(anchor_lat)
    elo = _packed(lo)
    ehi = _packed(hi)
    wt = np.asarray(width, dtype=float).tolist()
    ct = np.asarray(cap, dtype=np.int64).tolist()
    edges = EDGES
    mlon, mlat = hs.M_PER_DEG_LON, hs.M_PER_DEG_LAT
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
        keep, other = (u, v) if size[p] >= size[q] else (v, u)
        fits = False
        if ok[p] and ok[q]:
            mn = main[u] if main[u] >= main[v] else main[v]
            k = 0
            while k < 7 and mn >= edges[k]:
                k += 1
            pr = pv[keep]
            if s <= ct[pr][k]:
                # the other root's extents in the kept root's frame
                c = math.cos(math.radians(alat[keep]))
                dx = (alon[other] - alon[keep]) * mlon * c
                dy = (alat[other] - alat[keep]) * mlat
                lim = wt[pr][k]
                ko, kt = keep * NDIR, other * NDIR
                wide = 0.0
                for d in range(NDIR):
                    sh = dx * COS[d] + dy * SIN[d]
                    lo_ = elo[ko + d]
                    t = elo[kt + d] + sh
                    if t < lo_:
                        lo_ = t
                    hi_ = ehi[ko + d]
                    t = ehi[kt + d] + sh
                    if t > hi_:
                        hi_ = t
                    elo[ko + d] = lo_
                    ehi[ko + d] = hi_
                    if hi_ - lo_ > wide:
                        wide = hi_ - lo_
                fits = wide <= lim
            main[keep] = mn
        ok.append(1 if fits else 0)
        uf[other] = keep
        top[keep] = m
    return hs.Tree(
        n=n,
        parent=np.frombuffer(parent, dtype=np.int64).copy(),
        height=np.frombuffer(height, dtype=np.float64).copy(),
        ok=np.frombuffer(ok, dtype=np.int8).astype(bool),
    )


def province_key(name: str | None) -> str:
    """The `LIMITS` row for a province's name as the site card gives it, matched without case or
    accents ("Zambezia" is "Zambézia"); the country's ("Mozambique") where none matches."""
    import unicodedata

    def bare(s: str) -> str:
        s = unicodedata.normalize("NFKD", s)
        return "".join(c for c in s if not unicodedata.combining(c)).casefold().strip()

    if name:
        want = bare(str(name))
        for key in LIMITS:
            if bare(key) == want:
                return key
    return "Mozambique"


def spread(
    total: int, weights: np.ndarray, room: np.ndarray, ties: np.ndarray
) -> tuple[np.ndarray, int]:
    """`total` whole units over places in proportion to `weights` (largest remainder, ties to
    the smaller tie key), none past its `room`: what a full place cannot take goes to the
    others with room. Returns each place's units and what none could take."""
    n = len(weights)
    out = np.zeros(n, dtype=np.int64)
    room = np.asarray(room, dtype=np.int64)
    left = int(total)
    while left > 0:
        active = (room - out) > 0
        if not active.any():
            break
        w = np.where(active, np.asarray(weights, dtype=float), 0.0)
        if w.sum() <= 0:
            w = active.astype(float)
        share = left * w / w.sum()
        give = np.floor(share + 1e-9).astype(np.int64)
        rem = left - int(give.sum())
        if rem > 0:
            order = np.lexsort((np.asarray(ties), -(share - give)))
            order = order[active[order]]
            give[order[:rem]] += 1
        give = np.minimum(give, room - out)
        if int(give.sum()) == 0:
            break
        out += give
        left = int(total) - int(out.sum())
    return out, left
