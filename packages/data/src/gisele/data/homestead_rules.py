"""Homestead rules beside today's: the national test of four rules, and the build of the one the
release takes. No step reads this module: runs read the tables it writes, by block 2's
`homestead_caps_by_size` (`gisele.data.homesteads.tables_for`). The callers are the
national jobs that build those tables, which are not in this repository.

The release's rule is rule 2, **b95m**: b95 below, with caps that never fall as the main building
grows (the running maximum across the bins, per province), and no road barrier. `build` writes its
tables beside today's: CAPS_VERSION (h4) as calibrated and CAPS_FILL_VERSION (h5) with the
census fill.

Today's rule (`gisele.data.homesteads`): rural and peri-urban residential buildings chain by
single linkage within their district's calibrated distance, at most 8 buildings a homestead.

The rules tested, all on the same pass, each recalibrated to the census and filled as
today:

- **b95**, width and cap by main building: a homestead may not be wider than the 95th percentile
  width for its main (largest) building's area bin, nor hold more buildings than the 95th
  percentile count (rounded up; at most 8 above 50 m2), read from the national table of isolated
  groups of 2 or more (`LIMITS`, 13 Dec 2026), the province's
  own row where its bin holds 200 groups or more, else the country's (the next bin up where even
  that holds fewer). The width is the widest distance across the chain's footprints, read from
  their extents along eight directions (at most 2% under the true width).
- **b95_roads**: b95, and no link whose shortest segment between the two outlines, less 0.5 m at
  each end (and longer than 1 m), crosses a road of Overture's transportation theme (built from
  OpenStreetMap), footpaths included.
- **b95_roads_no_footpaths**: the same without footway, path, steps, bridleway, pedestrian and
  cycleway.

The cap and width apply to the chained buildings (the households); outbuildings join as today,
and hold no household.
"""

from __future__ import annotations

import io
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import shapely

from gisele.core import draws as keyed
from gisele.core.block2 import homesteads as hs

# rule 2's limits and limited tree live in core, one rule for these tables and block 2's override
from gisele.core.block2.homestead_limits import (  # noqa: F401
    COS,
    EDGES,
    FLAT_FROM_M2,
    LIMITS,
    MIN_GROUPS,
    NDIR,
    SIN,
    _packed,
    bin_of,
    extents,
    limits_for,
    tree_limited,
)
from gisele.data import homesteads as dhs
from gisele.data import layout

Log = Callable[[str], None]

FOOTPATHS = frozenset({"footway", "path", "steps", "bridleway", "pedestrian", "cycleway"})
RULES: dict[str, dict[str, Any]] = {
    "today": {"caps": None, "barrier": None},
    # the release's rule 2: b95 with caps that never fall with size
    "b95m": {"caps": 95, "barrier": None, "monotone": True},
    "b95": {"caps": 95, "barrier": None},
    "b95_roads": {"caps": 95, "barrier": "all"},
    "b95_roads_no_footpaths": {"caps": 95, "barrier": "no footpaths"},
}


def crossing(core_a: np.ndarray, core_b: np.ndarray, roads: np.ndarray) -> np.ndarray:
    """The test for pairs of outlines in one metric frame: the shortest segment
    between them, less 0.5 m at each end (and longer than 1 m), meets a road line."""
    if not len(core_a) or not len(roads):
        return np.zeros(len(core_a), dtype=bool)
    seg = shapely.shortest_line(core_a, core_b)
    ln = np.asarray(shapely.length(seg))
    s0 = shapely.line_interpolate_point(seg, np.minimum(0.5, ln / 2))
    s1 = shapely.line_interpolate_point(seg, np.maximum(ln - 0.5, ln / 2))
    core = shapely.linestrings(
        np.stack(
            [
                np.stack([shapely.get_x(s0), shapely.get_y(s0)], 1),
                np.stack([shapely.get_x(s1), shapely.get_y(s1)], 1),
            ],
            1,
        )
    )
    si, _ = shapely.STRtree(roads).query(core, predicate="intersects")
    cut = np.zeros(len(core_a), dtype=bool)
    cut[np.unique(si)] = True
    return cut & (ln > 1.0)


@dataclass
class RulePass:
    """The pass (cut15) with what each rule needs: per candidate, its main-building inputs;
    per barrier, the links left."""

    p: dhs.Pass
    prov: np.ndarray  # per candidate: its province index
    anchor_lon: np.ndarray
    anchor_lat: np.ndarray
    lo: np.ndarray
    hi: np.ndarray
    links: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]]  # barrier name ("none", "all", ...)
    refused: dict[str, dict[str, int]] = field(default_factory=dict)


def _roads(ctx: Any, iso3: str) -> tuple[np.ndarray, np.ndarray, Any]:
    """The country's road lines (lon/lat) and their footpath flags, with a tree over them."""
    from gisele.data import adapters, geoparquet

    entry = ctx.entry(adapters.SEGMENTS.id, iso3)
    if entry is None:
        raise RuntimeError("no Overture segments extract in the catalogue")
    t = geoparquet.read_all(
        ctx.public, adapters._key_of(ctx.public, entry.uri), ("geometry", "subtype", "class")
    )
    sub = np.asarray(t.column("subtype").to_pylist(), dtype=object)
    cls = np.asarray(t.column("class").to_pylist(), dtype=object)
    keep = sub == "road"
    geoms = shapely.from_wkb(t.column("geometry").to_numpy(zero_copy_only=False))[keep]
    foot = np.isin(cls[keep], list(FOOTPATHS))
    return geoms, foot, shapely.STRtree(geoms)


def run_rules(
    ctx: Any,
    iso3: str,
    log: Log = print,
    workers: int = 8,
    limit: int | None = None,
    carved: np.ndarray | None = None,
    barriers: tuple[str, ...] = ("all", "no footpaths"),
) -> RulePass:
    """`dhs.run` for the cut15 variant (its pass unchanged, so today's tables reproduce), with each
    candidate's anchor and extents, and the links again without those a road crosses."""
    from gisele.data.precompute import PRECOMPUTE_VERSION, partition_bounds

    t0 = time.perf_counter()
    if barriers:
        roads, foot, rtree = _roads(ctx, iso3)
        log(
            f"  {len(roads):,} road lines ({int(foot.sum()):,} footpaths) "
            f"in {time.perf_counter() - t0:.0f} s"
        )
    else:  # no barrier: no road is read
        roads, foot, rtree = np.empty(0, dtype=object), np.zeros(0, dtype=bool), None
    store = ctx.public
    root = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}"
    b_keys = sorted(k for k in store.list(f"{root}/buildings/") if k.endswith(".parquet"))
    if limit is not None:
        b_keys = b_keys[:limit]
    # the pass itself, as today: dhs.run over the same partitions
    p = dhs.run(
        ctx, iso3, log=log, workers=workers, limit=limit, carved=carved, variants=("cut15",)
    )
    v = p.variants["cut15"]
    cand = v.cand
    adm = p.admin
    prov = np.asarray(adm.dist_prov)[p.dist[cand]]
    sizes = np.diff(np.r_[p.offsets, len(p.keys)])
    cidx = np.full(len(p.keys), -1, dtype=np.int64)
    cidx[cand] = np.arange(len(cand))
    anchor_lon = np.zeros(len(cand))
    anchor_lat = np.zeros(len(cand))
    lo = np.zeros((len(cand), NDIR))
    hi = np.zeros((len(cand), NDIR))
    links: dict[str, list[list[np.ndarray]]] = {b: [[], [], []] for b in barriers}
    refused = {b: {"pairs_within_50m": 0, "refused": 0} for b in barriers}
    edge_pairs = _edge_pairs(p, v)
    need = np.zeros(len(p.keys), dtype=bool)
    need[edge_pairs[3]] = True
    need[edge_pairs[4]] = True
    edge_geom = np.full(len(p.keys), None, dtype=object)

    def one(i: int) -> tuple[int, Any]:
        key = p.parts[i]
        o, n = int(p.offsets[i]), int(sizes[i])
        t = pq.read_table(io.BytesIO(store.get_bytes(key)), columns=["lon", "lat", "geometry"])
        geoms = shapely.from_wkb(t.column("geometry").to_numpy(zero_copy_only=False))
        lat = np.asarray(t.column("lat").to_numpy(zero_copy_only=False), dtype=float)
        mine = np.flatnonzero(cidx[o : o + n] >= 0)
        lon0, la0, lo_, hi_ = (
            extents(geoms[mine]) if len(mine) else (np.zeros(0),) * 2 + (np.zeros((0, NDIR)),) * 2
        )
        want = np.flatnonzero(need[o : o + n])
        out: dict[str, Any] = {
            "cand": cidx[o + mine],
            "anchor": (lon0, la0, lo_, hi_),
            "edge": (o + want, geoms[want]),
        }
        if not len(mine) or not barriers:
            return i, out
        lat_0 = float(np.mean(lat))
        gm = dhs.to_metres(geoms, lat_0)
        # the candidate pairs within the linking reach, in the same district and class, as the pass
        # reads them
        pairs = dhs.near_pairs(gm[mine], dhs.LINK_MAX_M)
        pa, pb, pd = pairs
        ga, gb = o + mine[pa], o + mine[pb]
        same = (p.dist[ga] == p.dist[gb]) & (p.sclass[ga] == p.sclass[gb])
        pa, pb, pd, ga, gb = pa[same], pb[same], pd[same], ga[same], gb[same]
        part_id = key.rsplit("/", 1)[-1].split(".")[0]
        box = partition_bounds(part_id, 0.0015)
        ri = rtree.query(shapely.box(*box))
        road_m = dhs.to_metres(roads[ri], lat_0) if len(ri) else np.empty(0, dtype=object)
        for bname in barriers:
            sel = road_m if bname == "all" else road_m[~foot[ri]] if len(ri) else road_m
            cut = crossing(gm[mine][pa], gm[mine][pb], sel) if len(pa) else np.zeros(0, bool)
            keep = ~cut
            wgt = hs.link_weights(pd[keep], p.keys[ga[keep]], p.keys[gb[keep]])
            sa, sb, sw = hs.spanning_links(len(mine), pa[keep], pb[keep], wgt)
            out[bname] = (cidx[o + mine[sa]], cidx[o + mine[sb]], sw, len(pa), int(cut.sum()))
        return i, out

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for k, (_i, out) in enumerate(pool.map(one, range(len(p.parts))), start=1):
            ei, eg = out["edge"]
            edge_geom[ei] = eg
            c = out["cand"]
            if len(c):
                anchor_lon[c], anchor_lat[c], lo[c], hi[c] = out["anchor"]
            for bname in barriers:
                if bname in out:
                    sa, sb, sw, npairs, ncut = out[bname]
                    links[bname][0].append(sa)
                    links[bname][1].append(sb)
                    links[bname][2].append(sw)
                    refused[bname]["pairs_within_50m"] += npairs
                    refused[bname]["refused"] += ncut
            if k % 250 == 0:
                log(
                    f"  barriers: {k}/{len(p.parts)} partitions in {time.perf_counter() - t0:.0f} s"
                )
    # the links across partition edges: the pass's, less those a road crosses (each pair in its own
    # frame)
    assert v.links is not None
    out_links: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {"none": v.links}
    for bname in barriers:
        ea, eb, ew, ega, egb = edge_pairs
        if len(ea):
            sel = np.flatnonzero(~foot) if bname != "all" else np.arange(len(roads))
            cut = _edge_crossing(edge_geom[ega], edge_geom[egb], roads, sel, rtree)
            refused[bname]["pairs_within_50m"] += len(ea)
            refused[bname]["refused"] += int(cut.sum())
            ea, eb, ew = ea[~cut], eb[~cut], ew[~cut]
        la, lb, lw = (np.concatenate(x) if x else np.zeros(0) for x in links[bname])
        out_links[bname] = (
            np.concatenate([la.astype(np.int64), ea]),
            np.concatenate([lb.astype(np.int64), eb]),
            np.concatenate([lw.astype(float), ew]),
        )
    log(f"  barriers done in {time.perf_counter() - t0:.0f} s: {refused}")
    return RulePass(p, prov, anchor_lon, anchor_lat, lo, hi, out_links, refused)


def _edge_pairs(
    p: dhs.Pass, v: Any
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The pass's links across partition edges: those of `v.links` whose ends lie in two
    partitions."""
    a, b, w = v.links
    part_of = np.searchsorted(p.offsets, v.cand, side="right") - 1
    across = part_of[a] != part_of[b]
    return a[across], b[across], w[across], v.cand[a[across]], v.cand[b[across]]


def _edge_crossing(
    gma: np.ndarray, gmb: np.ndarray, roads: np.ndarray, sel: np.ndarray, rtree: Any
) -> np.ndarray:
    """The crossing test for pairs across partition edges (footprints in lon/lat), each pair
    in metres about its own midpoint."""
    ca, cb = shapely.centroid(gma), shapely.centroid(gmb)
    lon0 = 0.5 * (shapely.get_x(ca) + shapely.get_x(cb))
    lat0 = 0.5 * (shapely.get_y(ca) + shapely.get_y(cb))
    la, lb = dhs.local_metres(gma, lon0, lat0), dhs.local_metres(gmb, lon0, lat0)
    seg = shapely.shortest_line(la, lb)
    ln = np.asarray(shapely.length(seg))
    s0 = shapely.line_interpolate_point(seg, np.minimum(0.5, ln / 2))
    s1 = shapely.line_interpolate_point(seg, np.maximum(ln - 0.5, ln / 2))
    core = np.asarray(
        shapely.linestrings(
            np.stack(
                [
                    np.stack([shapely.get_x(s0), shapely.get_y(s0)], 1),
                    np.stack([shapely.get_x(s1), shapely.get_y(s1)], 1),
                ],
                1,
            )
        ),
        dtype=object,
    )
    boxes = shapely.envelope(shapely.union(gma, gmb))
    qi, ri = rtree.query(boxes, predicate="intersects")
    allowed = np.zeros(len(roads), dtype=bool)
    allowed[sel] = True
    keep = allowed[ri]
    qi, ri = qi[keep], ri[keep]
    cut = np.zeros(len(gma), dtype=bool)
    if len(qi):
        rl = dhs.local_metres(roads[ri], lon0[qi], lat0[qi])
        hit = np.asarray(shapely.intersects(core[qi], rl))
        cut[np.unique(qi[hit])] = True
    return cut & (ln > 1.0)


def recalibrated(
    rp: RulePass, ctx: Any, name: str, provinces: list[str], log: Log = print
) -> dict[str, Any]:
    """One rule's homesteads, calibrated to the census and filled, as today."""
    spec = RULES[name]
    p = rp.p
    v = p.variants["cut15"]
    t0 = time.perf_counter()
    bar = spec["barrier"] or "none"
    a, b, w = rp.links[bar]
    if spec["caps"] is None and bar == "none":
        tree = v.tree
    elif spec["caps"] is None:
        assert v.box is not None
        tree = hs.tree(len(v.cand), a, b, w, v.box, dhs.CAP_BUILDINGS, dhs.CAP_ACROSS_M)
    else:
        width, cap, _ = limits_for(provinces, spec["caps"], bool(spec.get("monotone")))
        tree = tree_limited(
            len(v.cand),
            a,
            b,
            w,
            p.area[v.cand],
            rp.prov,
            rp.anchor_lon,
            rp.anchor_lat,
            rp.lo,
            rp.hi,
            width,
            cap,
        )
    nd = len(p.admin.dist_names)
    counts = hs.counts(tree, v.group, 2 * nd, dhs.GRID)
    swapped = dhs.Variant(
        v.name,
        v.res,
        v.outbuilding,
        v.cand,
        tree,
        v.group,
        v.attach,
        counts,
        links=(a, b, w),
        box=v.box,
        attach_gap=v.attach_gap,
    )
    saved = p.variants["cut15"]
    p.variants["cut15"] = swapped
    try:
        cal = dhs.calibrate(p, ctx, variant="cut15")
        asg = dhs.assign_all(p, cal, "cut15")
        filled, summary = dhs.fill(
            p.dist,
            p.sclass,
            p.keys,
            asg,
            dhs.targets_of(cal),
            dhs.flagged_of(p.admin),
            dhs.caps_of(p, asg),
        )
    finally:
        p.variants["cut15"] = saved
    log(f"  {name}: tree, calibration, drops and fill in {time.perf_counter() - t0:.0f} s")
    return {"cal": cal, "assigned": asg, "filled": filled, "fill": summary}


def district_table(rp: RulePass, got: dict[str, Any]) -> list[dict[str, Any]]:
    """Per district: the census target, the households before and after the fill, the distances."""
    p = rp.p
    nd = len(p.admin.dist_names)
    tgt = dhs.targets_of(got["cal"]).sum(axis=1)
    before = np.bincount(p.dist, weights=got["assigned"].households.astype(float), minlength=nd)
    after = np.bincount(p.dist, weights=got["filled"].households.astype(float), minlength=nd)
    flagged = dhs.flagged_of(p.admin)
    rows = []
    for k, d in enumerate(got["cal"]["districts"]):
        rows.append(
            {
                "district": p.admin.dist_names[k],
                "province": p.admin.prov_names[int(p.admin.dist_prov[k])],
                "flagged": bool(flagged[k]),
                "target": round(float(tgt[k]), 1),
                "households_before_fill": int(before[k]),
                "households": int(after[k]),
                "d_rural": d["rural"]["d_shrunk"],
                "d_periurban": d["peri-urban"]["d_shrunk"],
            }
        )
    return rows


def summary_of(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def block(rs: list[dict[str, Any]]) -> dict[str, Any]:
        t = sum(r["target"] for r in rs)
        h = sum(r["households"] for r in rs)
        hb = sum(r["households_before_fill"] for r in rs)
        ratio = [r["households"] / r["target"] for r in rs if r["target"] > 0]
        return {
            "districts": len(rs),
            "census_target": round(t),
            "households_before_fill": int(hb),
            "households": int(h),
            "ratio": round(h / t, 4) if t else None,
            "within_1pct": int(sum(abs(x - 1) <= 0.01 for x in ratio)),
            "outside_10pct": int(sum(abs(x - 1) > 0.10 for x in ratio)),
            "above_10pct": int(sum(x - 1 > 0.10 for x in ratio)),
            "below_10pct": int(sum(1 - x > 0.10 for x in ratio)),
        }

    return {
        "national": block(rows),
        "without_cabo_delgado": block([r for r in rows if not r["flagged"]]),
        "cabo_delgado": block([r for r in rows if r["flagged"]]),
    }


def households_of(rp: RulePass, got: dict[str, Any], keys: np.ndarray) -> np.ndarray:
    """The filled households of these buildings (by key), 0 where a key is not in the pass."""
    p = rp.p
    order = np.argsort(p.keys)
    sk = p.keys[order]
    pos = np.searchsorted(sk, keys)
    pos = np.minimum(pos, len(sk) - 1)
    found = sk[pos] == keys
    out = np.zeros(len(keys), dtype=np.int64)
    out[found] = got["filled"].households[order[pos[found]]]
    return out


def site_buildings(ctx: Any, iso3: str, geometry: dict[str, Any]) -> np.ndarray:
    """A site's buildings' keys, as a run reads them (the precompute's buildings for the
    outline)."""
    from shapely.geometry import shape

    from gisele.data.precompute import read_precomputed

    got = read_precomputed(ctx, iso3, shape(geometry))
    if got is None:
        return np.empty(0, np.uint64)
    ids = np.asarray(got[0].columns["id"], dtype=object)
    return keyed.keys(ids) if len(ids) else np.empty(0, np.uint64)


# ------------------------------------------------------------------ the release's rule 2
def caps_record(provinces: list[str]) -> dict[str, Any]:
    """Rule 2's limits as its tables are built, per province and bin: the width limit, the cap
    (the running maximum) and the cap before it, and where each bin's row came from."""
    width, cap, src = limits_for(provinces, 95, monotone=True)
    _, raw, _ = limits_for(provinces, 95)
    return {
        "rule": "b95m",
        "edges_m2": list(EDGES),
        "percentile": 95,
        "min_groups": MIN_GROUPS,
        "monotone": "running maximum across the bins, per province",
        "provinces": {
            name: {
                "width_m": [round(float(x), 1) for x in width[i]],
                "cap": [int(x) for x in cap[i]],
                "cap_before_running_maximum": [int(x) for x in raw[i]],
                "source": src[i],
            }
            for i, name in enumerate(provinces)
        },
    }


def build(ctx: Any, iso3: str, log: Log = print, workers: int = 8) -> dict[str, Any]:
    """Rule 2's tables: the compounds h2 carved out, the pass on what is left, today's rule checked
    building by building against h2 and h3 (stop on any difference), then rule 2 calibrated and
    dropped as today, written as CAPS_VERSION (h4), and filled, written as CAPS_FILL_VERSION
    (h5). Publishes no catalogue entry: a run reads them by block 2's `homestead_caps_by_size`.
    Returns the pass and the assignment with the record."""
    from gisele.data.precompute import PRECOMPUTE_VERSION

    t0 = time.perf_counter()
    root = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}"
    for version in (dhs.CAPS_VERSION, dhs.CAPS_FILL_VERSION):  # never over tables already there
        if any(True for _ in ctx.public.list(f"{root}/homesteads-{version}/")):
            raise RuntimeError(f"homesteads-{version} is already in the bucket: not overwritten")
    carved, institutions, totals, rule = dhs.carve_from(ctx, iso3, dhs.UNFILLED_VERSION, workers)
    log(f"carved {len(carved):,} buildings in {len(totals):,} institutions from h2")
    rp = run_rules(ctx, iso3, log=log, workers=workers, carved=carved, barriers=())
    p = rp.p
    provinces = list(p.admin.prov_names)
    today = recalibrated(rp, ctx, "today", provinces, log=log)
    same = {
        dhs.UNFILLED_VERSION: dhs.compare(ctx, iso3, p, today["assigned"], dhs.UNFILLED_VERSION),
        dhs.FILL_VERSION: dhs.compare(ctx, iso3, p, today["filled"], dhs.FILL_VERSION),
    }
    log(f"today's rule against {same}")
    if any(n for d in same.values() for n in d.values()):
        raise RuntimeError(f"the pass does not reproduce today's tables: {same}")
    del today
    got = recalibrated(rp, ctx, "b95m", provinces, log=log)
    rows = district_table(rp, got)
    record = caps_record(provinces)
    fill = got["fill"]
    for d in fill["districts"]:
        k = d.pop("k")
        d.update(district=p.admin.dist_names[k], code=p.admin.prov_codes[int(p.admin.dist_prov[k])])
    common: dict[str, Any] = {
        "log": log,
        "workers": workers,
        "institutions": institutions,
        "totals": totals,
        "rule": rule,
    }
    written = {
        dhs.CAPS_VERSION: dhs.write(
            ctx,
            iso3,
            p,
            got["assigned"],
            got["cal"],
            version=dhs.CAPS_VERSION,
            extra={"caps_rule": record, "reproduces": same},
            **common,
        ),
        dhs.CAPS_FILL_VERSION: dhs.write(
            ctx,
            iso3,
            p,
            got["filled"],
            got["cal"],
            version=dhs.CAPS_FILL_VERSION,
            extra={"caps_rule": record, "fill": fill, "reproduces": same},
            **common,
        ),
    }
    log(f"written {written} in {time.perf_counter() - t0:.0f} s")
    return {
        "rp": rp,
        "got": got,
        "districts": rows,
        "summary": summary_of(rows),
        "caps_rule": record,
        "reproduces": same,
        "written": written,
        "fill": {k: v for k, v in fill.items() if k != "districts"},
        "homesteads_before_drops": int((got["assigned"].role == "head").sum()),
        "seconds": round(time.perf_counter() - t0, 1),
    }
