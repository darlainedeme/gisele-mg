"""The distance calibrated per district, class AND density tercile, as a national test. Off: no step
reads this module and it writes nothing to the bucket: a national job calls it, and that job is not
in this repository.

The release's rule 2 (`gisele.data.homestead_rules`, b95m) calibrates one distance d per
district and class. Here each district and class is split in three by density, and each third
gets its own d against its own share of the same census target:

- **Density:** a building's density is the candidate buildings (rural and peri-urban
  residential) in the 3 x 3 block of 3 arc-second cells (about 90 m) around its own, per
  hectare of the block. A homestead's density is its buildings' mean, the homesteads being
  rule 2's at its calibrated distance, so no homestead of the release's is split by the
  terciles.
- **Terciles:** within each district and class, by buildings: a third of the candidate buildings
  in the sparsest homesteads, a third in the middle, a third in the densest (ties go up). A
  small building that is a home of its own takes the tercile of its own density. Urban
  buildings, which do not group, sit in the densest third.
- **Targets:** the district and class's census households grown to 2025, as today, split across
  its terciles (`split`) one of two ways:
  - "buildings": by its candidate buildings, so each tercile starts from the same households per
    building;
  - "persons" (the first run): by WorldPop's persons there, each precompute cell's persons (H3
    resolution 8, about 74 ha) shared equally among its candidate buildings, then scaled to the
    district and class's WorldPop total. It is the class split's own assumption (households as
    WorldPop persons within a district) taken one level down.
- **Calibration:** today's, with each district and tercile as a district and each province and
  tercile as a province, so the shrinkage pulls a tercile's d toward its province's same
  tercile. The links between homesteads of different terciles are refused; within a tercile the
  tree is rule 2's (cap and width by main building). The drops follow per district, class and
  tercile; the census fill tops up each district short of its census as today.
"""

from __future__ import annotations

import dataclasses
import io
import itertools
import math
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
import pyarrow.parquet as pq

from gisele.core.block2 import homestead_limits as hl
from gisele.core.block2 import homesteads as hs
from gisele.data import homestead_rules as hr
from gisele.data import homesteads as dhs
from gisele.data import layout

Log = Callable[[str], None]

NT = 3  # terciles
DENSE = NT - 1  # where urban buildings and every other building sit
CELL_DEG = 1.0 / 1200.0  # the density grid, 3 arc-seconds (about 90 m)
M_PER_DEG = 6371008.8 * math.pi / 180.0


def _key(i: np.ndarray, j: np.ndarray, span: int) -> np.ndarray:
    return i.astype(np.int64) * span + j.astype(np.int64)


def neighbourhood(
    lon: np.ndarray,
    lat: np.ndarray,
    at_lon: np.ndarray,
    at_lat: np.ndarray,
    lon0: float,
    lat0: float,
) -> np.ndarray:
    """Per point (at_lon, at_lat): the points (lon, lat) in the 3 x 3 block of grid cells around
    its cell, per hectare of the block; (lon0, lat0) a corner below and left of every point."""
    i = np.rint((lon - lon0) / CELL_DEG).astype(np.int64) + 2
    j = np.rint((lat - lat0) / CELL_DEG).astype(np.int64) + 2
    ai = np.rint((at_lon - lon0) / CELL_DEG).astype(np.int64) + 2
    aj = np.rint((at_lat - lat0) / CELL_DEG).astype(np.int64) + 2
    span = int(max(j.max(initial=0), aj.max(initial=0))) + 4
    occ, cnt = np.unique(_key(i, j, span), return_counts=True)
    total = np.zeros(len(ai))
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            k = _key(ai + di, aj + dj, span)
            pos = np.minimum(np.searchsorted(occ, k), len(occ) - 1)
            hit = occ[pos] == k
            total[hit] += cnt[pos[hit]]
    side = CELL_DEG * M_PER_DEG
    block_ha = 9.0 * side * side * np.cos(np.radians(at_lat)) / 1e4
    return np.asarray(total / block_ha)


def shared_by_cell(cell: np.ndarray, cell_ids: np.ndarray, cell_pop: np.ndarray) -> np.ndarray:
    """Per point: the persons of its cell (`cell`, an H3 index as an integer) shared equally among
    the points in that cell; 0 where the cell table has no such cell."""
    occ, inv, cnt = np.unique(cell, return_inverse=True, return_counts=True)
    order = np.argsort(cell_ids)
    ids = cell_ids[order]
    pos = np.minimum(np.searchsorted(ids, occ), len(ids) - 1)
    hit = ids[pos] == occ
    pop = np.zeros(len(occ))
    pop[hit] = cell_pop[order[pos[hit]]]
    return (pop / cnt)[inv]


def terciles(group: np.ndarray, value: np.ndarray, ngroups: int) -> tuple[np.ndarray, np.ndarray]:
    """Per group, the two cut-offs splitting its members in thirds by value (by count), and each
    member's tercile (0 sparsest, 2 densest; a tie goes up)."""
    cuts = np.full((ngroups, 2), np.inf)
    order = np.argsort(group, kind="stable")
    bounds = np.flatnonzero(np.r_[True, group[order][1:] != group[order][:-1], True])
    for lo, hi in itertools.pairwise(bounds):
        sel = order[lo:hi]
        cuts[int(group[sel[0]])] = np.quantile(value[sel], [1.0 / 3.0, 2.0 / 3.0])
    t = (value >= cuts[group, 0]).astype(np.int64) + (value >= cuts[group, 1])
    return cuts, t


def _h3_ints(ids: Any) -> np.ndarray:
    return np.array([int(s, 16) for s in ids.to_pylist()], dtype=np.uint64)


def _coordinates(
    ctx: Any, p: dhs.Pass, cand: np.ndarray, workers: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Every building's lon and lat, and each candidate's H3 resolution-8 cell (as an integer)."""
    store = ctx.public
    sizes = np.diff(np.r_[p.offsets, len(p.keys)])
    lon = np.zeros(len(p.keys))
    lat = np.zeros(len(p.keys))
    is_cand = np.zeros(len(p.keys), dtype=bool)
    is_cand[cand] = True
    cell = np.zeros(len(p.keys), dtype=np.uint64)

    def one(i: int) -> tuple[int, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        t = pq.read_table(io.BytesIO(store.get_bytes(p.parts[i])), columns=["lon", "lat", "h3_r8"])
        o, n = int(p.offsets[i]), int(sizes[i])
        mine = np.flatnonzero(is_cand[o : o + n])
        return (
            i,
            np.asarray(t.column("lon").to_numpy(zero_copy_only=False), float),
            np.asarray(t.column("lat").to_numpy(zero_copy_only=False), float),
            mine,
            _h3_ints(t.column("h3_r8").take(mine)) if len(mine) else np.zeros(0, np.uint64),
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, a, b, mine, c in pool.map(one, range(len(p.parts))):
            o, n = int(p.offsets[i]), int(sizes[i])
            assert len(a) == n
            lon[o : o + n], lat[o : o + n] = a, b
            cell[o + mine] = c
    return lon, lat, cell[cand]


def _cells(ctx: Any, iso3: str, workers: int) -> tuple[np.ndarray, np.ndarray]:
    """The precompute's cells (H3 resolution 8, as integers) and WorldPop's persons in each."""
    from gisele.data.precompute import PRECOMPUTE_VERSION

    store = ctx.public
    root = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}"
    keys = sorted(k for k in store.list(f"{root}/cells/") if k.endswith(".parquet"))

    def one(key: str) -> tuple[np.ndarray, np.ndarray]:
        t = pq.read_table(io.BytesIO(store.get_bytes(key)), columns=["cell_id", "population"])
        pop = np.nan_to_num(
            np.asarray(t.column("population").to_numpy(zero_copy_only=False), float)
        )
        return _h3_ints(t.column("cell_id")), pop

    with ThreadPoolExecutor(max_workers=workers) as pool:
        got = list(pool.map(one, keys))
    return np.concatenate([g[0] for g in got]), np.concatenate([g[1] for g in got])


def pseudo(p: dhs.Pass, t_all: np.ndarray, persons: np.ndarray) -> tuple[dhs.Pass, dhs.Admin]:
    """The pass with each district and tercile as a district (d * 3 + t) and each province and
    tercile as a province, with WorldPop's persons by tercile."""
    adm = p.admin
    nd, npv = len(adm.dist_names), len(adm.prov_codes)
    a2 = dhs.Admin(
        prov_codes=[adm.prov_codes[i] for i in range(npv) for _ in range(NT)],
        prov_names=[f"{adm.prov_names[i]} [t{t}]" for i in range(npv) for t in range(NT)],
        dist_names=[f"{adm.dist_names[k]} [t{t}]" for k in range(nd) for t in range(NT)],
        dist_prov=np.array(
            [int(adm.dist_prov[k]) * NT + t for k in range(nd) for t in range(NT)], dtype=np.int64
        ),
        dist_polys=[adm.dist_polys[k] for k in range(nd) for _ in range(NT)],
        dist_bounds=np.repeat(np.asarray(adm.dist_bounds), NT, axis=0),
    )
    dist2 = (p.dist.astype(np.int64) * NT + t_all).astype(
        p.dist.dtype if nd * NT < 32767 else np.int32
    )
    q = dataclasses.replace(p, admin=a2, dist=dist2, persons=persons, variants=dict(p.variants))
    return q, a2


def pseudo_census(
    census: dhs.Census, persons: np.ndarray, persons2: np.ndarray, adm: dhs.Admin
) -> dhs.Census:
    """The census by district and tercile, so that today's `targets` gives each tercile its
    district and class's target times its share of the class's WorldPop persons: a tercile's
    households are its district's times its persons-over-size over the district's."""
    nd = len(adm.dist_names)
    res_of = np.array([dhs.RURAL_RES, dhs.RURAL_RES, dhs.URBAN_RES])
    size = census.size[adm.dist_prov][:, res_of]
    w = np.divide(persons, size, out=np.zeros_like(persons), where=size > 0).sum(axis=1)
    size2 = np.repeat(size, NT, axis=0)
    w2 = np.divide(persons2, size2, out=np.zeros_like(persons2), where=size2 > 0).sum(axis=1)
    share = np.divide(
        w2, np.repeat(w, NT), out=np.full(nd * NT, 1.0 / NT), where=np.repeat(w, NT) > 0
    )
    return dhs.Census(
        households=np.repeat(census.households, NT) * share,
        persons=np.repeat(census.persons, NT) * share,
        size=np.repeat(census.size, NT, axis=0),
        growth=np.repeat(census.growth, NT, axis=0),
        sources=census.sources,
    )


SPLITS = ("persons", "buildings")


def split_shares(assigned: np.ndarray, bcount: np.ndarray, split: str) -> np.ndarray:
    """Per district, class and tercile: its share of the district and class's target. "persons" (14
    Dec 2026): WorldPop's persons there, by buildings where the class has none. "buildings": its
    candidate buildings, so each tercile holds the same households per building before the
    calibration."""
    btot = bcount.sum(axis=2, keepdims=True)
    by_buildings = np.where(btot > 0, bcount / np.where(btot > 0, btot, 1.0), 1.0 / NT)
    if split == "buildings":
        return by_buildings
    if split != "persons":
        raise ValueError(f"split is one of {SPLITS}, not {split!r}")
    tot = assigned.sum(axis=2, keepdims=True)
    return np.where(tot > 0, assigned / np.where(tot > 0, tot, 1.0), by_buildings)


def density_rule(
    rp: hr.RulePass,
    ctx: Any,
    iso3: str,
    release: dict[str, Any],
    log: Log = print,
    workers: int = 8,
    split: str = "persons",
) -> dict[str, Any]:
    """The test: terciles from rule 2's homesteads (`release`, `hr.recalibrated(rp, ..., "b95m")`),
    then the calibration, drops and fill per district, class and tercile, the targets split
    across the terciles by `split` (`split_shares`)."""
    t0 = time.perf_counter()
    p = rp.p
    v = p.variants["cut15"]
    adm = p.admin
    nd = len(adm.dist_names)
    cand = v.cand
    lon, lat, cand_cell = _coordinates(ctx, p, cand, workers)
    cell_ids, cell_pop = _cells(ctx, iso3, workers)
    lon0 = math.floor(float(lon.min()) / CELL_DEG) * CELL_DEG - 2 * CELL_DEG
    lat0 = math.floor(float(lat.min()) / CELL_DEG) * CELL_DEG - 2 * CELL_DEG
    log(f"  {len(cell_ids):,} cells and every building's place in {time.perf_counter() - t0:.0f} s")
    # density per candidate and per small building, of candidates around it
    dens_c = neighbourhood(lon[cand], lat[cand], lon[cand], lat[cand], lon0, lat0)
    small = np.flatnonzero(p.small & (p.sclass <= hs.PERIURBAN))
    dens_s = neighbourhood(lon[cand], lat[cand], lon[small], lat[small], lon0, lat0)
    # a homestead's density: its candidate buildings' mean, on rule 2's homesteads
    head = release["assigned"].head[cand]
    pos = np.full(len(p.keys), -1, dtype=np.int64)
    pos[cand] = np.arange(len(cand))
    hc = pos[head]
    assert (hc >= 0).all()
    mean = np.bincount(hc, weights=dens_c, minlength=len(cand)) / np.maximum(
        np.bincount(hc, minlength=len(cand)), 1
    )
    comp = mean[hc]
    group = p.dist[cand].astype(np.int64) * 2 + p.sclass[cand].astype(np.int64)
    cuts, t_c = terciles(group, comp, 2 * nd)
    gs = p.dist[small].astype(np.int64) * 2 + p.sclass[small].astype(np.int64)
    t_s = (dens_s >= cuts[gs, 0]).astype(np.int64) + (dens_s >= cuts[gs, 1])
    t_all = np.full(len(p.keys), DENSE, dtype=np.int64)
    t_all[cand] = t_c
    t_all[small] = t_s
    # WorldPop's persons by district, class and tercile
    pers_c = shared_by_cell(cand_cell, cell_ids, cell_pop)
    in_cells = float(pers_c.sum())
    assigned = np.zeros((nd, 2, NT))
    np.add.at(assigned, (p.dist[cand], p.sclass[cand], t_c), pers_c)
    bcount = np.zeros((nd, 2, NT))
    np.add.at(bcount, (p.dist[cand], p.sclass[cand], t_c), 1.0)
    share = split_shares(assigned, bcount, split)
    persons2 = np.zeros((nd * NT, 3))
    for c in (hs.RURAL, hs.PERIURBAN):
        persons2[:, c] = (p.persons[:, c][:, None] * share[:, c, :]).reshape(-1)
    persons2[DENSE::NT, hs.URBAN] = p.persons[:, hs.URBAN]
    del lon, lat, cell_ids, cell_pop
    log(f"  densities, terciles and persons in {time.perf_counter() - t0:.0f} s")
    # rule 2's tree within each tercile: the links between terciles refused
    a, b, w = rp.links["none"]
    same = t_c[a] == t_c[b]
    provinces = list(adm.prov_names)
    spec = hr.RULES["b95m"]
    width, cap, _ = hl.limits_for(provinces, spec["caps"], True)
    tree = hl.tree_limited(
        len(cand),
        a[same],
        b[same],
        w[same],
        p.area[cand],
        rp.prov,
        rp.anchor_lon,
        rp.anchor_lat,
        rp.lo,
        rp.hi,
        width,
        cap,
    )
    q, _ = pseudo(p, t_all, persons2)
    group2 = q.dist[cand].astype(np.int64) * 2 + p.sclass[cand].astype(np.int64)
    counts = hs.counts(tree, group2, 2 * nd * NT, dhs.GRID)
    q.variants["cut15"] = dhs.Variant(
        v.name,
        v.res,
        v.outbuilding,
        cand,
        tree,
        group2,
        v.attach,
        counts,
        links=(a[same], b[same], w[same]),
        box=v.box,
        attach_gap=v.attach_gap,
    )
    real_read = dhs.read_census
    census = real_read(ctx, adm)
    census2 = pseudo_census(census, p.persons, persons2, adm)
    dhs.read_census = lambda _ctx, _adm: census2  # type: ignore[assignment]
    try:
        cal = dhs.calibrate(q, ctx, variant="cut15")
    finally:
        dhs.read_census = real_read
    asg = dhs.assign_all(q, cal, "cut15")
    tgt2 = dhs.targets_of(cal)
    tgt = tgt2.reshape(nd, NT, 3).sum(axis=1)
    filled, fill = dhs.fill(
        p.dist, p.sclass, p.keys, asg, tgt, dhs.flagged_of(adm), dhs.caps_of(p, asg)
    )
    log(f"  tree, calibration, drops and fill per tercile in {time.perf_counter() - t0:.0f} s")
    # per district: the households and each tercile's distances
    before = np.bincount(p.dist, weights=asg.households.astype(float), minlength=nd)
    after = np.bincount(p.dist, weights=filled.households.astype(float), minlength=nd)
    flagged = dhs.flagged_of(adm)
    rows = []
    for k in range(nd):
        r = {
            "district": adm.dist_names[k],
            "province": adm.prov_names[int(adm.dist_prov[k])],
            "flagged": bool(flagged[k]),
            "target": round(float(tgt[k].sum()), 1),
            "households_before_fill": int(before[k]),
            "households": int(after[k]),
        }
        for t in range(NT):
            d = cal["districts"][k * NT + t]
            r[f"d_rural_t{t}"] = d["rural"]["d_shrunk"]
            r[f"d_periurban_t{t}"] = d["peri-urban"]["d_shrunk"]
            r[f"target_rural_t{t}"] = round(float(tgt2[k * NT + t, hs.RURAL]), 1)
            r[f"target_periurban_t{t}"] = round(float(tgt2[k * NT + t, hs.PERIURBAN]), 1)
        r["cuts_rural"] = [round(float(x), 3) for x in cuts[k * 2 + hs.RURAL]]
        r["cuts_periurban"] = [round(float(x), 3) for x in cuts[k * 2 + hs.PERIURBAN]]
        rows.append(r)
    shares = np.bincount(t_c, minlength=NT) / max(len(t_c), 1)
    return {
        "split": split,
        "assigned": asg,
        "filled": filled,
        "cal": cal,
        "fill": {k: v for k, v in fill.items() if k != "districts"},
        "districts": rows,
        "summary": hr.summary_of(rows),
        "tercile_shares": [round(float(x), 4) for x in shares],
        "links_refused_between_terciles": int((~same).sum()),
        "links": len(same),
        "persons_on_candidates": round(in_cells),
        "persons_worldpop_rural_periurban": round(float(p.persons[:, :2].sum())),
        "density_median": [round(float(np.median(comp[t_c == t])), 3) for t in range(NT)],
        "homesteads_before_drops": int((asg.role == "head").sum()),
        "seconds": round(time.perf_counter() - t0, 1),
    }
