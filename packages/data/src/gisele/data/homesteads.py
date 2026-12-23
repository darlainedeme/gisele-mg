"""The national homestead pass: every building of the precompute sorted with
`gisele.core.block2.homesteads`, the homesteads each grouping distance gives per district and
settlement class, and the calibration against the households each place should hold.

Per partition, the pass reads the buildings, their district (Overture's county divisions) and
their settlement class (GHSL SMOD at the centroid), marks the outbuildings (under 8 m2) and
joins each to its nearest building that isn't one, and links the rural and peri-urban
residential buildings within 50 m of each other in the same district and class. It keeps only
each partition's spanning forest of those links (single linkage uses nothing else), and the
buildings within 80 m of the partition's edge. A second step links those edge buildings across
partitions, so a chain that crosses a partition's edge is read whole. One national tree then
gives the homesteads at every distance from 5 to 50 m at once.

The households each place should hold: the 2017 census's households by district (INE), split over
the district by WorldPop's shares over INE's provincial household size and grown by INE's
projections (this said WorldPop's population over the DHS's household size, which is not what the
code does).
"""

from __future__ import annotations

import io
import itertools
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import shapely

from gisele.core import cells as cellmod
from gisele.core import draws as keyed
from gisele.core.block2 import homesteads as hs
from gisele.data import adapters, layout
from gisele.data.adapters import DataContext

M_PER_DEG_LAT = hs.M_PER_DEG_LAT
M_PER_DEG_LON = hs.M_PER_DEG_LON
GRID = np.round(np.arange(5.0, 50.0 + 1e-9, 0.5), 1)  # the distances tried, metres
LINK_MAX_M = 50.0
TINY_M2 = 8.0  # placeholder: under this a structure is an outbuilding
ATTACH_MAX_M = 50.0  # an outbuilding with no other building within this stays on its own
CAP_BUILDINGS = 8  # placeholder: a homestead holds at most 8 buildings ...
# ... and no width limit: 50 m stopped the chains short of the census in 9 provinces of 11, where no
# limit calibrates more districts inside 5 to 30 m
CAP_ACROSS_M = float("inf")
RIM_M = 80.0  # a building this close to its partition's edge is linked across it
RIM_QUERY_DEG = 0.0006  # 50 m at any latitude of the country, and a margin
Log = Callable[[str], None]


def to_metres(geoms: np.ndarray, lat0: float) -> np.ndarray:
    """Footprints in metres about a latitude (equirectangular; over a partition the error on a
    50 m distance is a few centimetres)."""
    k = np.cos(np.radians(lat0))

    def f(xy: np.ndarray) -> np.ndarray:
        out = np.empty_like(xy)
        out[:, 0] = xy[:, 0] * M_PER_DEG_LON * k
        out[:, 1] = xy[:, 1] * M_PER_DEG_LAT
        return out

    return np.asarray(shapely.transform(geoms, f))


def local_metres(geoms: np.ndarray, lon0: np.ndarray, lat0: np.ndarray) -> np.ndarray:
    """Each footprint in metres about its own origin (a pair shares one, so its distance is
    right wherever it lies)."""
    xy, idx = shapely.get_coordinates(geoms, return_index=True)
    k = np.cos(np.radians(lat0))[idx]
    out = np.empty_like(xy)
    out[:, 0] = (xy[:, 0] - lon0[idx]) * M_PER_DEG_LON * k
    out[:, 1] = (xy[:, 1] - lat0[idx]) * M_PER_DEG_LAT
    return np.asarray(shapely.set_coordinates(shapely.from_wkb(shapely.to_wkb(geoms)), out))


def near_pairs(geoms_m: np.ndarray, distance: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Index pairs (a < b) of footprints within `distance` metres of each other, edge to edge,
    and their distances."""
    if len(geoms_m) == 0:
        return np.empty(0, np.int64), np.empty(0, np.int64), np.empty(0)
    tree = shapely.STRtree(geoms_m)
    a, b = tree.query(geoms_m, predicate="dwithin", distance=distance)
    keep = a < b
    a, b = a[keep].astype(np.int64), b[keep].astype(np.int64)
    return a, b, np.asarray(shapely.distance(geoms_m[a], geoms_m[b]))


def smod_sampler(ctx: DataContext, iso3: str) -> Callable[[np.ndarray, np.ndarray], np.ndarray]:
    """GHSL SMOD at points over the whole country, read once (outside the window: 11, very
    low density rural)."""
    from gisele.data.overture import COUNTRY_BOUNDS

    x0, y0, x1, y1 = COUNTRY_BOUNDS[iso3]
    win = adapters.GHSL.fetch_bounds(ctx, (x0 - 0.1, y0 - 0.1, x1 + 0.1, y1 + 0.1), iso3).payload
    a, _b, c, _d, e, f = win.transform[:6]
    data = win.data

    def sample(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        col = np.floor((lon - c) / a).astype(np.int64)
        row = np.floor((lat - f) / e).astype(np.int64)
        ok = (row >= 0) & (row < data.shape[0]) & (col >= 0) & (col < data.shape[1])
        out = np.full(len(lon), 11, dtype=np.int64)
        out[ok] = data[row[ok], col[ok]]
        return out

    return sample


@dataclass
class Admin:
    """Provinces (Overture's regions) and districts (its counties) of a country."""

    prov_codes: list[str]
    prov_names: list[str]
    dist_names: list[str]
    dist_prov: np.ndarray
    dist_polys: list[Any]
    dist_bounds: np.ndarray


def admin_index(ctx: DataContext, iso3: str) -> Admin:
    div = adapters.DIVISIONS.fetch_national(ctx, iso3).payload
    sub = div.column("subtype")
    regions = np.flatnonzero(sub == "region")
    counties = np.flatnonzero(sub == "county")
    codes = [str(div.column("region")[i]) for i in regions]
    names = [str(div.column("name")[i]) for i in regions]
    polys = [div.geometry[i] for i in counties]
    return Admin(
        prov_codes=codes,
        prov_names=names,
        dist_names=[str(div.column("name")[i]) for i in counties],
        dist_prov=np.array([codes.index(str(div.column("region")[i])) for i in counties]),
        dist_polys=polys,
        dist_bounds=np.asarray(shapely.bounds(np.array(polys, dtype=object))),
    )


_LOCAL = threading.local()


def _prepared(polys: list[Any]) -> list[Any]:
    """This thread's own prepared copies of the polygons: GEOS's prepared geometries are not
    safe to share between threads (a shared one crashed the survey's pool)."""
    cache: dict[int, tuple[list[Any], list[Any]]] = getattr(_LOCAL, "polys", {})
    key = id(polys)  # the entry holds `polys` itself, so the id can't be reused meanwhile
    if key not in cache:
        copies = [shapely.from_wkb(shapely.to_wkb(g)) for g in polys]
        for g in copies:
            shapely.prepare(g)
        cache[key] = (polys, copies)
        _LOCAL.polys = cache
    return cache[key][1]


def which_district(adm: Admin, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """The district holding each point, or the nearest one for a point outside them all (the
    coast and the islands the divisions' outlines miss)."""
    out = np.full(len(lon), -1, dtype=np.int64)
    if len(lon) == 0:
        return out
    polys = _prepared(adm.dist_polys)
    x0, y0, x1, y1 = lon.min(), lat.min(), lon.max(), lat.max()
    b = adm.dist_bounds
    near = np.flatnonzero((b[:, 0] <= x1) & (b[:, 2] >= x0) & (b[:, 1] <= y1) & (b[:, 3] >= y0))
    for k in near:
        todo = np.flatnonzero(out < 0)
        if not len(todo):
            break
        inside = shapely.contains_xy(polys[k], lon[todo], lat[todo])
        out[todo[inside]] = k
    rest = np.flatnonzero(out < 0)
    if len(rest):
        pts = shapely.points(lon[rest], lat[rest])
        pad = 0.5
        cand = np.flatnonzero(
            (b[:, 0] <= x1 + pad)
            & (b[:, 2] >= x0 - pad)
            & (b[:, 1] <= y1 + pad)
            & (b[:, 3] >= y0 - pad)
        )
        if not len(cand):
            cand = np.arange(len(polys))
        d = np.stack([shapely.distance(adm.dist_polys[k], pts) for k in cand], axis=1)
        out[rest] = cand[np.argmin(d, axis=1)]
    return out


# Which buildings can hold a household. "cut15" keeps block 2 as built, where every untagged
# footprint under 15 m2 is ancillary (the DRE Atlas size classes start at 15 m2), and treats those
# as outbuildings too.
VARIANTS = ("cut8", "cut15")
SIZE_RULE = "size:<15m2"


@dataclass
class _Links:
    cand: np.ndarray  # local indices of the grouping candidates
    box: np.ndarray  # their lon/lat bounds
    links: tuple[np.ndarray, np.ndarray, np.ndarray]  # spanning links, candidate positions
    attach: np.ndarray  # per outbuilding (local order), the local index it joins, or -1
    attach_gap: np.ndarray


@dataclass
class _Part:
    n: int
    keys: np.ndarray
    dist: np.ndarray
    sclass: np.ndarray
    area: np.ndarray
    households: np.ndarray  # as built: the footprint rule's households
    residential: np.ndarray  # as built
    small: np.ndarray  # untagged 8 to 15 m2, ancillary by block 2's size rule
    tiny: np.ndarray  # under 8 m2
    variants: dict[str, _Links]
    rim: np.ndarray  # local indices within RIM_M of the partition's edge
    rim_wkb: np.ndarray
    rim_lon: np.ndarray
    rim_lat: np.ndarray


@dataclass
class Variant:
    """One reading of which buildings can hold a household, grouped."""

    name: str
    res: np.ndarray  # per building: can hold a household
    outbuilding: np.ndarray
    cand: np.ndarray  # national indices of the grouping candidates (rural and peri-urban)
    tree: hs.Tree
    group: np.ndarray  # per candidate: district * 2 + class
    attach: np.ndarray  # per building: the building an outbuilding joins, or -1
    counts: np.ndarray  # homesteads per group at each distance of GRID
    # the links and footprint boxes the tree was built from: another cap needs only a new tree
    links: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None
    box: np.ndarray | None = None
    # per building: how far the building an outbuilding joins lies (infinity where none within
    # ATTACH_MAX_M); a small building farther than d from any larger one is a home on its own
    attach_gap: np.ndarray | None = None


@dataclass
class Pass:
    """What the national pass holds for the calibration and for writing the homesteads."""

    admin: Admin
    parts: list[str]
    offsets: np.ndarray  # each partition's first building in the national order
    keys: np.ndarray
    dist: np.ndarray
    sclass: np.ndarray
    area: np.ndarray
    households: np.ndarray  # as built (the footprint rule, block 2's 15 m2 size rule)
    residential: np.ndarray  # as built
    small: np.ndarray
    tiny: np.ndarray
    persons: np.ndarray  # WorldPop per district and class
    variants: dict[str, Variant]
    seconds: dict[str, float] = field(default_factory=dict)


def _partition_edge(part: str) -> Any:
    """The edge of a partition: the outline of its resolution-8 cells, which is where its
    buildings stop (a building belongs to the partition of its cell)."""
    import h3

    children = h3.cell_to_children(part, cellmod.RESOLUTION)
    region = shapely.union_all(np.array([cellmod.cell_polygon(c) for c in children], dtype=object))
    return shapely.boundary(region)


def _masks(
    residential: np.ndarray, small: np.ndarray, tiny: np.ndarray, name: str
) -> tuple[np.ndarray, np.ndarray]:
    """A variant's buildings that can hold a household, and its outbuildings."""
    if name == "cut8":
        return (residential & ~tiny) | small, tiny
    return residential & ~tiny, tiny | small


def run(
    ctx: DataContext,
    iso3: str,
    log: Log = print,
    workers: int = 4,
    limit: int | None = None,
    carved: np.ndarray | None = None,
    variants: tuple[str, ...] = VARIANTS,
) -> Pass:
    """The national pass (no calibration yet): see the module's docstring. `limit` reads only
    that many partitions, for a quick check. `carved` holds the keys of the buildings the
    institutional compounds take (`gisele.data.institutions`): they are carved out first, so
    they neither group nor attach, and the homesteads are grouped on what is left."""
    from gisele.data.precompute import PRECOMPUTE_VERSION

    store = ctx.public
    if store is None:
        raise RuntimeError("no public bucket")
    t0 = time.perf_counter()
    root = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}"
    b_keys = sorted(k for k in store.list(f"{root}/buildings/") if k.endswith(".parquet"))
    c_keys = sorted(k for k in store.list(f"{root}/cells/") if k.endswith(".parquet"))
    if limit is not None:
        b_keys, c_keys = b_keys[:limit], c_keys[:limit]
    adm = admin_index(ctx, iso3)
    smod = smod_sampler(ctx, iso3)
    nd = len(adm.dist_names)
    seconds: dict[str, float] = {}

    def cells(key: str) -> np.ndarray:
        t = pq.read_table(io.BytesIO(store.get_bytes(key)), columns=["lon", "lat", "population"])
        lon = np.asarray(t.column("lon").to_numpy(zero_copy_only=False), dtype=float)
        lat = np.asarray(t.column("lat").to_numpy(zero_copy_only=False), dtype=float)
        pop = np.nan_to_num(
            np.asarray(t.column("population").to_numpy(zero_copy_only=False), float)
        )
        out = np.zeros((nd, 3))
        np.add.at(out, (which_district(adm, lon, lat), hs.settlement_class(smod(lon, lat))), pop)
        return out

    def links(
        gm: np.ndarray,
        k: np.ndarray,
        dist: np.ndarray,
        sclass: np.ndarray,
        geoms: np.ndarray,
        res: np.ndarray,
        out: np.ndarray,
        pairs: tuple[np.ndarray, np.ndarray, np.ndarray],
        pool_idx: np.ndarray,
    ) -> _Links:
        cand = np.flatnonzero(res & (sclass <= hs.PERIURBAN))
        # the pairs were read among a superset of the candidates (pool_idx): keep this one's
        pos = np.full(len(k), -1, dtype=np.int64)
        pos[cand] = np.arange(len(cand))
        pa, pb, pd = pairs
        ga, gb = pool_idx[pa], pool_idx[pb]
        keep = (pos[ga] >= 0) & (pos[gb] >= 0)
        ga, gb, d = ga[keep], gb[keep], pd[keep]
        same = (dist[ga] == dist[gb]) & (sclass[ga] == sclass[gb])
        ga, gb, d = ga[same], gb[same], d[same]
        w = hs.link_weights(d, k[ga], k[gb])
        sa, sb, sw = hs.spanning_links(len(cand), pos[ga], pos[gb], w)
        oi, di = np.flatnonzero(out), np.flatnonzero(~out)
        attach = np.full(len(oi), -1, dtype=np.int64)
        gap = np.full(len(oi), np.inf)
        if len(oi) and len(di):
            (src, dst), dd = shapely.STRtree(gm[di]).query_nearest(
                gm[oi], max_distance=ATTACH_MAX_M, return_distance=True, all_matches=True
            )
            best, gap = hs.nearest(src.astype(np.int64), dst.astype(np.int64), dd, k[di], len(oi))
            attach = np.where(best >= 0, di[np.maximum(best, 0)], -1)
        return _Links(
            cand=cand,
            box=np.asarray(shapely.bounds(geoms[cand])) if len(cand) else np.empty((0, 4)),
            links=(sa, sb, sw),
            attach=attach,
            attach_gap=gap,
        )

    def part(key: str) -> _Part:
        t = pq.read_table(
            io.BytesIO(store.get_bytes(key)),
            columns=[
                "id",
                "lon",
                "lat",
                "class",
                "class_rule",
                "households",
                "area_m2",
                "geometry",
            ],
        )
        n = t.num_rows
        ids = np.asarray(t.column("id").to_pylist(), dtype=object)
        k = keyed.keys(ids) if n else np.empty(0, np.uint64)
        lon = np.asarray(t.column("lon").to_numpy(zero_copy_only=False), dtype=float)
        lat = np.asarray(t.column("lat").to_numpy(zero_copy_only=False), dtype=float)
        klass = np.asarray(t.column("class").to_pylist(), dtype=object)
        rule = np.asarray(t.column("class_rule").to_pylist(), dtype=object)
        hh = np.asarray(t.column("households").to_numpy(zero_copy_only=False), dtype=float)
        area = np.asarray(t.column("area_m2").to_numpy(zero_copy_only=False), dtype=float)
        geoms = shapely.from_wkb(t.column("geometry").to_numpy(zero_copy_only=False))
        dist = which_district(adm, lon, lat)
        sclass = hs.settlement_class(smod(lon, lat))
        tiny = area < TINY_M2
        small = (klass == "ancillary") & (rule == SIZE_RULE) & ~tiny
        residential = (klass == "residential") & (hh > 0)
        if carved is not None and len(carved) and n:
            cut = np.isin(k, carved)
            residential &= ~cut
            small &= ~cut
            tiny &= ~cut
        lat0 = float(np.mean(lat)) if n else 0.0
        gm = to_metres(geoms, lat0)
        # pairs once, among every building either variant can group
        pool = np.flatnonzero(((residential & ~tiny) | small) & (sclass <= hs.PERIURBAN))
        pairs = near_pairs(gm[pool], LINK_MAX_M)
        view = _Part(
            n=n,
            keys=k,
            dist=dist.astype(np.int16),
            sclass=sclass,
            area=area.astype(np.float32),
            households=hh.astype(np.int16),
            residential=residential,
            small=small,
            tiny=tiny,
            variants={},
            rim=np.empty(0, np.int64),
            rim_wkb=np.empty(0, dtype=object),
            rim_lon=np.empty(0),
            rim_lat=np.empty(0),
        )
        for name in variants:
            res, out = _masks(residential, small, tiny, name)
            view.variants[name] = links(gm, k, dist, sclass, geoms, res, out, pairs, pool)
        # the buildings near the partition's edge, linked across it in the second step
        part_id = key.rsplit("/", 1)[-1].split(".")[0]
        edge = to_metres(np.array([_partition_edge(part_id)], dtype=object), lat0)[0]
        rim = np.flatnonzero(shapely.distance(gm, edge) <= RIM_M) if n else np.empty(0, np.int64)
        view.rim = rim
        view.rim_wkb = shapely.to_wkb(geoms[rim]) if len(rim) else np.empty(0, dtype=object)
        view.rim_lon, view.rim_lat = lon[rim], lat[rim]
        return view

    persons = np.zeros((nd, 3))
    parts: list[_Part] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for got in pool.map(cells, c_keys):
            persons += got
        seconds["cells"] = round(time.perf_counter() - t0, 1)
        log(f"  WorldPop by district and class in {seconds['cells']:.0f} s")
        for i, p in enumerate(pool.map(part, b_keys), start=1):
            parts.append(p)
            if i % 250 == 0:
                log(f"  {i}/{len(b_keys)} partitions in {time.perf_counter() - t0:.0f} s")
    seconds["partitions"] = round(time.perf_counter() - t0, 1)

    sizes = np.array([p.n for p in parts])
    offsets = np.r_[0, np.cumsum(sizes)[:-1]].astype(np.int64)
    cat = np.concatenate
    keys = cat([p.keys for p in parts])
    dist = cat([p.dist for p in parts]).astype(np.int64)
    sclass = cat([p.sclass for p in parts])
    area = cat([p.area for p in parts]).astype(np.float64)
    households = cat([p.households for p in parts]).astype(np.int64)
    residential = cat([p.residential for p in parts])
    small = cat([p.small for p in parts])
    tiny = cat([p.tiny for p in parts])
    n_all = len(keys)

    # the edge buildings, each pair measured about its own origin
    rim = cat([o + p.rim for o, p in zip(offsets, parts, strict=True)])
    rim_part = cat([np.full(len(p.rim), i) for i, p in enumerate(parts)])
    rim_geoms = shapely.from_wkb(cat([p.rim_wkb for p in parts]))
    rim_lon = cat([p.rim_lon for p in parts])
    rim_lat = cat([p.rim_lat for p in parts])
    ra, rb = shapely.STRtree(rim_geoms).query(
        rim_geoms, predicate="dwithin", distance=RIM_QUERY_DEG
    )
    keep = (ra < rb) & (rim_part[ra] != rim_part[rb])
    ra, rb = ra[keep], rb[keep]
    lon0 = 0.5 * (rim_lon[ra] + rim_lon[rb])
    lat0 = 0.5 * (rim_lat[ra] + rim_lat[rb])
    rd = np.asarray(
        shapely.distance(
            local_metres(rim_geoms[ra], lon0, lat0), local_metres(rim_geoms[rb], lon0, lat0)
        )
    )
    ga, gb = rim[ra], rim[rb]
    seconds["edges"] = round(time.perf_counter() - t0, 1)
    log(f"  {len(rim):,} buildings near a partition's edge, {len(ga):,} pairs across")

    grouped: dict[str, Variant] = {}
    for name in variants:
        res, out = _masks(residential, small, tiny, name)
        cand = cat([o + p.variants[name].cand for o, p in zip(offsets, parts, strict=True)])
        box = cat([p.variants[name].box for p in parts])
        cidx = np.full(n_all, -1, dtype=np.int64)
        cidx[cand] = np.arange(len(cand))
        la, lb, lw = [], [], []
        for o, p in zip(offsets, parts, strict=True):
            v = p.variants[name]
            a, b, w = v.links
            la.append(cidx[o + v.cand[a]])
            lb.append(cidx[o + v.cand[b]])
            lw.append(w)
        both = (
            (rd <= LINK_MAX_M)
            & (cidx[ga] >= 0)
            & (cidx[gb] >= 0)
            & (dist[ga] == dist[gb])
            & (sclass[ga] == sclass[gb])
        )
        la.append(cidx[ga[both]])
        lb.append(cidx[gb[both]])
        lw.append(hs.link_weights(rd[both], keys[ga[both]], keys[gb[both]]))
        attach = np.full(n_all, -1, dtype=np.int64)
        attach_gap = np.full(n_all, np.inf)
        for o, p in zip(offsets, parts, strict=True):
            v = p.variants[name]
            oi = o + np.flatnonzero(out[o : o + p.n])
            attach[oi] = np.where(v.attach >= 0, o + v.attach, -1)
            attach_gap[oi] = v.attach_gap
        # an outbuilding whose nearest larger building lies across the edge
        for s, t_ in ((ga, gb), (gb, ga)):
            ok = out[s] & ~out[t_] & (rd <= ATTACH_MAX_M)
            s2, t2, d2 = s[ok], t_[ok], rd[ok]
            o_ = np.lexsort((~keys[t2], d2, s2))
            s2, t2, d2 = s2[o_], t2[o_], d2[o_]
            first = np.r_[True, s2[1:] != s2[:-1]] if len(s2) else np.empty(0, bool)
            s2, t2, d2 = s2[first], t2[first], d2[first]
            better = d2 < attach_gap[s2]
            attach[s2[better]] = t2[better]
            attach_gap[s2[better]] = d2[better]
        a, b, w = cat(la), cat(lb), cat(lw)
        tree = hs.tree(len(cand), a, b, w, box, CAP_BUILDINGS, CAP_ACROSS_M)
        group = dist[cand] * 2 + sclass[cand].astype(np.int64)
        counts = hs.counts(tree, group, 2 * nd, GRID)
        grouped[name] = Variant(
            name,
            res,
            out,
            cand,
            tree,
            group,
            attach,
            counts,
            links=(a, b, w),
            box=box,
            attach_gap=attach_gap,
        )
        seconds[f"tree_{name}"] = round(time.perf_counter() - t0, 1)
        log(
            f"  {name}: tree over {len(cand):,} buildings and {len(a):,} links, "
            f"{int(both.sum()):,} across edges, at {seconds[f'tree_{name}']:.0f} s"
        )
    return Pass(
        admin=adm,
        parts=b_keys,
        offsets=offsets,
        keys=keys,
        dist=dist,
        sclass=sclass,
        area=area,
        households=households,
        residential=residential,
        small=small,
        tiny=tiny,
        persons=persons,
        variants=grouped,
        seconds=seconds,
    )


# ------------------------------------------------------------------ the calibration


CENSUS_YEAR = 2017
TARGET_YEAR = 2025
CABO_DELGADO = "MZ-P"
# placeholder: a district with this many candidate buildings in a class gets half its own
# distance and factor and half its province's (weight n / (n + SHRINK_BUILDINGS))
SHRINK_BUILDINGS = 5_000
URBAN_RES, RURAL_RES = 0, 1  # INE's residence: urban, rural


@dataclass
class Census:
    """The 2017 census by district, and by province and residence, with INE's projections."""

    households: np.ndarray  # per district, 2017
    persons: np.ndarray  # per district, 2017, private dwellings
    size: np.ndarray  # per province x residence (urban, rural): persons per household, 2017
    growth: np.ndarray  # per province x residence: projected persons TARGET_YEAR over 2017
    sources: tuple[str, ...]


def read_census(ctx: DataContext, adm: Admin) -> Census:
    import csv

    def rows(t: adapters.TableAdapter) -> list[dict[str, str]]:
        return list(csv.DictReader(io.StringIO(t.text(ctx)[0])))

    nd, npv = len(adm.dist_names), len(adm.prov_codes)
    at = {
        (adm.prov_codes[int(pi)], n): k
        for k, (n, pi) in enumerate(zip(adm.dist_names, adm.dist_prov, strict=True))
    }
    hh, pp = np.zeros(nd), np.zeros(nd)
    for r in rows(adapters.INE_DISTRICTS):
        k = at.get((r["province_code"], r["district"]))
        if k is not None:
            hh[k] = float(r["households_2017"])
            pp[k] = float(r["persons_private_2017"])
    size = np.full((npv, 2), np.nan)
    pv = {c: i for i, c in enumerate(adm.prov_codes)}
    for r in rows(adapters.INE_PROVINCES):
        i = pv.get(r["province_code"])
        res = {"urban": URBAN_RES, "rural": RURAL_RES}.get(r["residence"])
        if i is None or res is None or not r["households_2017"] or not float(r["households_2017"]):
            continue
        size[i, res] = float(r["persons_private_2017"]) / float(r["households_2017"])
    proj: dict[tuple[str, str, int], float] = {}
    for r in rows(adapters.INE_PROJECTIONS):
        proj[(r["province_code"], r["residence"], int(r["year"]))] = float(r["persons"])
    growth = np.full((npv, 2), np.nan)
    for i, code in enumerate(adm.prov_codes):
        for label, j in (("urban", URBAN_RES), ("rural", RURAL_RES)):
            a, b = proj.get((code, label, CENSUS_YEAR)), proj.get((code, label, TARGET_YEAR))
            if a and b:
                growth[i, j] = b / a
    # a residence a province hasn't (the capital's rural): the other one's
    for arr in (size, growth):
        for j, other in ((URBAN_RES, RURAL_RES), (RURAL_RES, URBAN_RES)):
            gap = np.isnan(arr[:, j])
            arr[gap, j] = arr[gap, other]
    return Census(
        hh,
        pp,
        size,
        growth,
        (adapters.INE_DISTRICTS.id, adapters.INE_PROVINCES.id, adapters.INE_PROJECTIONS.id),
    )


def targets(
    census: Census, adm: Admin, persons: np.ndarray, periurban_as: str = "rural"
) -> tuple[np.ndarray, np.ndarray]:
    """Households each district should hold in TARGET_YEAR, by class, and the census-grown
    persons per district (to set against WorldPop). The census gives each district's households
    but not their residence, so a district's households split by class as its own WorldPop
    population by class over the province's household size for that class's residence, and
    each class grows with INE's projection for that residence in the province."""
    res_of = np.array([RURAL_RES, URBAN_RES if periurban_as == "urban" else RURAL_RES, URBAN_RES])
    p = adm.dist_prov
    size = census.size[p][:, res_of]  # district x class
    grow = census.growth[p][:, res_of]
    w = np.divide(persons, size, out=np.zeros_like(persons), where=size > 0)
    tot = w.sum(axis=1, keepdims=True)
    share = np.divide(w, tot, out=np.full_like(w, 1.0 / 3.0), where=tot > 0)
    t = census.households[:, None] * share * grow
    grown_persons = census.persons * (share * grow).sum(axis=1)
    return t, grown_persons


def _blend(own: float, province: float, w: float) -> float:
    """A district's households between its own calibration's and its province's, weighted in
    log space (w on its own)."""
    if own <= 0 or province <= 0:
        return own if w >= 0.5 else province
    return float(np.exp(w * np.log(own) + (1.0 - w) * np.log(province)))


def _pick(counts: np.ndarray, target: float) -> int:
    """The distance's index whose homesteads come closest to the target (ties to the shorter)."""
    return int(np.argmin(np.abs(counts - target)))


def alone_counts(p: Pass, variant: str) -> np.ndarray:
    """Per district, class and distance of GRID: the small buildings (8 to 15 m2) that are homes on
    their own because no larger building lies within that distance. Zero for the 8 m2 cut, where
    small buildings group like any other."""
    nd = len(p.admin.dist_names)
    v = p.variants[variant]
    if variant != "cut15" or v.attach_gap is None:
        return np.zeros((nd, 3, len(GRID)))
    sm = np.flatnonzero(p.small)
    idx = np.searchsorted(GRID, v.attach_gap[sm], side="left")  # a home at d while d < gap
    diff = np.zeros((nd, 3, len(GRID) + 1))
    where = (p.dist[sm], p.sclass[sm].astype(np.int64))
    np.add.at(diff, (*where, np.zeros(len(sm), dtype=np.int64)), 1.0)
    np.add.at(diff, (*where, idx.astype(np.int64)), -1.0)
    return np.cumsum(diff, axis=2)[:, :, : len(GRID)]


def calibrate(
    p: Pass, ctx: DataContext, variant: str = "cut15", periurban_as: str = "rural"
) -> dict[str, Any]:
    """The per-province and per-district tables for one variant: households each should hold,
    the candidate buildings, the chosen distance, the homesteads there and the factor left.

    With the 15 m2 cut, a small building with no larger building within the distance is a
    homestead of its own and counts with the chains. Urban buildings don't group: each
    residential building is a household, and so is a small one with nothing larger within the
    district's peri-urban distance.

    A district's own calibration gives min(target, homesteads at its distance); its province's
    calibration applied to it gives its homesteads at the province's distance times the
    province's factor (capped at 1). Its households are the two blended in log space with
    weight w = n / (n + SHRINK_BUILDINGS) on its own, n its candidate buildings in the class,
    and its distance moves to w times its own plus (1 - w) times the province's; the factor
    left is what takes the homesteads at that distance to those households. A flagged district
    (Cabo Delgado) takes its province's outright (w = 0)."""
    adm = p.admin
    v = p.variants[variant]
    nd, npv = len(adm.dist_names), len(adm.prov_codes)
    census = read_census(ctx, adm)
    tgt, grown = targets(census, adm, p.persons, periurban_as)
    cand_n = np.zeros((nd, 2))
    np.add.at(cand_n, (p.dist[v.cand], p.sclass[v.cand]), 1.0)
    urban_res = v.res & (p.sclass == hs.URBAN)
    urban_n = np.bincount(p.dist[urban_res], minlength=nd).astype(float)
    before = np.zeros((nd, 3))
    asbuilt = p.residential
    np.add.at(before, (p.dist[asbuilt], p.sclass[asbuilt]), p.households[asbuilt].astype(float))
    alone = alone_counts(p, variant)
    counts = v.counts.reshape(nd, 2, len(GRID)) + alone[:, :2]
    # the chains without the cap, to show how much of the count the cap holds up
    loose = hs.Tree(v.tree.n, v.tree.parent, v.tree.height, np.ones_like(v.tree.ok))
    uncapped = hs.counts(loose, v.group, 2 * nd, GRID).reshape(nd, 2, len(GRID)) + alone[:, :2]
    flagged = np.array([adm.prov_codes[int(i)] == CABO_DELGADO for i in adm.dist_prov])

    def grouped(t: float, cnt: np.ndarray, n: float) -> dict[str, Any]:
        j = _pick(cnt, t)
        got = float(cnt[j])
        return {
            "target": t,
            "buildings": n,
            "d": float(GRID[j]),
            "homesteads": got,
            "factor": t / got if got else None,
            "at_5m": float(cnt[0]),
            "at_50m": float(cnt[-1]),
        }

    provinces = []
    for i in range(npv):
        m = adm.dist_prov == i
        r: dict[str, Any] = {
            "code": adm.prov_codes[i],
            "province": adm.prov_names[i],
            "persons_worldpop": p.persons[m].sum(axis=0).tolist(),
            "persons_census_grown": float(grown[m].sum()),
            "households_census_2017": float(census.households[m].sum()),
            "households_before": float(before[m].sum()),
        }
        for c in (hs.RURAL, hs.PERIURBAN):
            r[hs.CLASS_NAMES[c]] = grouped(
                float(tgt[m, c].sum()), counts[m, c].sum(axis=0), float(cand_n[m, c].sum())
            )
            free = uncapped[m, c].sum(axis=0)
            j = _pick(free, float(tgt[m, c].sum()))
            r[hs.CLASS_NAMES[c]].update(
                d_without_cap=float(GRID[j]), homesteads_without_cap=float(free[j])
            )
        provinces.append(r)

    districts = []
    for k in range(nd):
        i = int(adm.dist_prov[k])
        pv = provinces[i]
        r = {
            "district": adm.dist_names[k],
            "code": adm.prov_codes[i],
            "province": adm.prov_names[i],
            "persons_worldpop": float(p.persons[k].sum()),
            "persons_census_grown": float(grown[k]),
            "households_census_2017": float(census.households[k]),
            "households_before": float(before[k].sum()),
            "flag": (
                "Cabo Delgado: conflict and displacement since 2017, so the census grown to "
                f"{TARGET_YEAR} is not trusted here; the province's distance and factor are "
                "used (IOM DTM's displacement counts are the source to check)"
                if flagged[k]
                else None
            ),
        }
        for c in (hs.RURAL, hs.PERIURBAN):
            me = grouped(float(tgt[k, c]), counts[k, c], float(cand_n[k, c]))
            pr = pv[hs.CLASS_NAMES[c]]
            n = me["buildings"]
            w = 0.0 if flagged[k] else n / (n + SHRINK_BUILDINGS)
            j = int(np.argmin(np.abs(GRID - (w * me["d"] + (1.0 - w) * pr["d"]))))
            jp = int(np.argmin(np.abs(GRID - pr["d"])))
            own = min(me["target"], me["homesteads"])
            under_province = float(counts[k, c, jp]) * min(1.0, pr["factor"] or 1.0)
            h = _blend(own, under_province, w)
            got = float(counts[k, c, j])
            me.update(
                weight=w,
                d_shrunk=float(GRID[j]),
                homesteads_shrunk=got,
                alone_small=float(alone[k, c, j]),
                households_under_province=under_province,
                factor_shrunk=h / got if got else 1.0,
                households=min(h, got),
            )
            r[hs.CLASS_NAMES[c]] = me
        # urban: one household per residential building, and per small building alone within
        # the district's peri-urban distance
        ju = int(np.argmin(np.abs(GRID - r["peri-urban"]["d_shrunk"])))
        r["urban"] = {
            "target": float(tgt[k, hs.URBAN]),
            "buildings": float(urban_n[k] + alone[k, hs.URBAN, ju]),
            "alone_small": float(alone[k, hs.URBAN, ju]),
            "d_small": float(GRID[ju]),
        }
        districts.append(r)
    # urban, the province first (its districts' buildings), then each district shrunk to it
    for i in range(npv):
        ds = [districts[k] for k in np.flatnonzero(adm.dist_prov == i)]
        t = sum(d["urban"]["target"] for d in ds)
        n = sum(d["urban"]["buildings"] for d in ds)
        provinces[i]["urban"] = {"target": t, "buildings": n, "factor": t / n if n else None}
    for k, r in enumerate(districts):
        u = r["urban"]
        n, t = u["buildings"], u["target"]
        w = 0.0 if flagged[k] else n / (n + SHRINK_BUILDINGS)
        f_pv = provinces[int(adm.dist_prov[k])]["urban"]["factor"]
        own = min(t, n)
        under_province = n * min(1.0, f_pv or 1.0)
        h = _blend(own, under_province, w)
        u.update(
            factor=t / n if n else None,
            weight=w,
            households_under_province=under_province,
            factor_shrunk=h / n if n else 1.0,
            households=min(h, n),
        )
    return {
        "variant": variant,
        "periurban_size_as": periurban_as,
        "census_year": CENSUS_YEAR,
        "target_year": TARGET_YEAR,
        "grid_m": GRID.tolist(),
        "cap_buildings": CAP_BUILDINGS,
        "cap_across_m": CAP_ACROSS_M,
        "shrink_buildings": SHRINK_BUILDINGS,
        "sources": list(census.sources),
        "provinces": provinces,
        "districts": districts,
    }


# ------------------------------------------------------------------ the homesteads


DROP_SEED = 20260929  # placeholder: the one fixed realisation of the drops' keyed draw
DROP_EXPONENT = 1.0  # placeholder: a homestead's chance of being dropped goes as 1 / its area
# Bump when the rule or the calibration changes
HOMESTEADS_VERSION = "h2"
ROLES = ("head", "member", "outbuilding", "outbuilding-alone", "other")


@dataclass
class Assignment:
    """Every building's place in the homesteads, national order."""

    head: np.ndarray  # the building heading its homestead (-1: none)
    role: np.ndarray  # one of ROLES
    households: np.ndarray  # 1 at a kept head, else 0
    dropped: np.ndarray  # a head the calibration's draw dropped (not a household)
    d_m: np.ndarray  # the distance its district and class grouped at
    buildings: np.ndarray  # residential buildings in its homestead (head and members)
    area_m2: np.ndarray  # their roofed area


def assign_all(p: Pass, cal: dict[str, Any], variant: str, seed: int = DROP_SEED) -> Assignment:
    """The homesteads at each district's calibrated distance, then the drops.

    Chains give the rural and peri-urban homesteads; an urban residential building is its own;
    with the 15 m2 cut a small building with nothing larger within the distance is its own
    too, and one with something larger within it is that building's outbuilding. Every
    outbuilding joins the homestead of the building it attaches to. A homestead holds one
    household. Where its district and class hold more homesteads than households, the extra
    are dropped by a keyed draw per homestead (its head's key) with chance
    min(1, c / area**DROP_EXPONENT), c such that the chances add up to the extra."""
    v = p.variants[variant]
    n_all = len(p.keys)
    nd = len(p.admin.dist_names)
    d_of = np.zeros((nd, 3))
    kept = np.ones((nd, 3))
    for k, r in enumerate(cal["districts"]):
        for c, name in ((hs.RURAL, "rural"), (hs.PERIURBAN, "peri-urban")):
            d_of[k, c] = r[name]["d_shrunk"]
            got = r[name]["homesteads_shrunk"]
            kept[k, c] = min(1.0, r[name]["households"] / got) if got else 1.0
        d_of[k, hs.URBAN] = r["urban"]["d_small"]
        n = r["urban"]["buildings"]
        kept[k, hs.URBAN] = min(1.0, r["urban"]["households"] / n) if n else 1.0
    sclass = p.sclass.astype(np.int64)
    d_b = d_of[p.dist, sclass]
    head = np.full(n_all, -1, dtype=np.int64)
    role = np.full(n_all, "other", dtype=object)
    # the chains, each group at its own distance
    g = hs.node_groups(v.tree, v.group)
    lab = hs.assign(v.tree, d_of[:, :2].reshape(-1)[g])
    cand = v.cand
    top = hs.heads(lab, p.area[cand], p.keys[cand])
    head[cand] = cand[top]
    role[cand] = np.where(top == np.arange(len(cand)), "head", "member")
    # urban residential buildings: each its own
    urban = np.flatnonzero(v.res & (sclass == hs.URBAN))
    head[urban] = urban
    role[urban] = "head"
    out = v.outbuilding.copy()
    gap = v.attach_gap if v.attach_gap is not None else np.full(n_all, np.inf)
    if variant == "cut15":  # a small building alone within the distance is a home
        own = np.flatnonzero(p.small & ~(gap <= d_b))
        head[own] = own
        role[own] = "head"
        out[own] = False
    ob = np.flatnonzero(out)
    to = v.attach[ob]
    joined = to >= 0
    role[ob] = np.where(joined, "outbuilding", "outbuilding-alone")
    t = to[joined]
    head[ob[joined]] = np.where(head[t] >= 0, head[t], t)
    # one household per homestead, less the drops
    home = (role == "head") | (role == "member")
    count = np.bincount(head[home], minlength=n_all)
    area = np.bincount(head[home], weights=p.area[home], minlength=n_all)
    buildings = np.zeros(n_all, dtype=np.int64)
    area_m2 = np.zeros(n_all)
    has = head >= 0
    buildings[has] = count[head[has]]
    area_m2[has] = area[head[has]]
    hi = np.flatnonzero(role == "head")
    households = np.zeros(n_all, dtype=np.int8)
    households[hi] = 1
    dropped = np.zeros(n_all, dtype=bool)
    grp = p.dist[hi] * 3 + sclass[hi]
    u = keyed.KeyedDraws(seed, 2, "homestead_drop", p.keys[hi]).random((1, len(hi)))[0]
    order = np.argsort(grp, kind="stable")
    bounds = np.flatnonzero(np.r_[True, grp[order][1:] != grp[order][:-1], True])
    for lo_, hi_ in itertools.pairwise(bounds):
        sel = order[lo_:hi_]
        gid = int(grp[sel[0]])
        n_drop = (1.0 - kept.reshape(-1)[gid]) * len(sel)
        if n_drop <= 0:
            continue
        chance = hs.drop_probabilities(area[hi[sel]], n_drop, DROP_EXPONENT)
        dropped[hi[sel[u[sel] < chance]]] = True
    households[dropped] = 0
    return Assignment(head, role, households, dropped, d_b.astype(np.float32), buildings, area_m2)


# ------------------------------------------------------------------ the fill
# meets the census within 1%. h3 is h2's tables with the fill; the pass, the calibration and the
# drops are h2's unchanged, so every district at or above its census keeps h2's households.
FILL_VERSION = "h3"
UNFILLED_VERSION = "h2"
FILL_COUNTRIES = ("MOZ",)  # the countries whose filled tables are built
# rule 2: the homesteads grouped with a building cap and a width limit by the main building's area
# (`gisele.data.homestead_rules`), recalibrated, before and after the fill
CAPS_VERSION = "h4"
CAPS_FILL_VERSION = "h5"
FILLED_VERSIONS = (FILL_VERSION, CAPS_FILL_VERSION)  # households 16-bit


def _apportion(total: int, weights: np.ndarray, ties: np.ndarray | None = None) -> np.ndarray:
    """`total` whole units shared by `weights`, largest remainder (Hamilton): each gets the
    floor of its share, the units left go to the largest remainders, ties to the smaller tie
    key (by default the earlier position)."""
    n = len(weights)
    out = np.zeros(n, dtype=np.int64)
    w = np.maximum(np.asarray(weights, dtype=float), 0.0)
    if total <= 0 or n == 0:
        return out
    if w.sum() <= 0:
        w = np.ones(n)
    share = total * w / w.sum()
    out = np.floor(share + 1e-9).astype(np.int64)
    left = int(total - out.sum())
    if left > 0:
        tie = np.arange(n) if ties is None else np.asarray(ties)
        order = np.lexsort((tie, -(share - out)))
        out[order[:left]] += 1
    return out  # type: ignore[no-any-return]


def fill(
    dist: np.ndarray,
    sclass: np.ndarray,
    keys: np.ndarray,
    a: Assignment,
    target: np.ndarray,
    flagged: np.ndarray,
    cap: np.ndarray | None = None,
) -> tuple[Assignment, dict[str, Any]]:
    """The districts short of the census filled.

    A district whose homesteads hold fewer households than its census grown to the target year
    (`target`, households per district and class, rounded to whole households over the
    district) gets the difference. It goes to the district's classes that hold homesteads, in
    proportion to what each class lacks against its own target (by the number of homesteads
    where none lacks). Within a class, a homestead the calibration's draw dropped is a household
    again first, the largest first; what is left goes to the class's homesteads as households
    beyond the first, in proportion to each homestead's roofed area, never past its `cap` (per
    building, read at a head: the households the rule before homesteads gave the homestead's
    buildings, one per 120 m2 of residential footprint, at least 1 and at most 4 a building);
    what a capped homestead cannot take goes to the others with room, and what no homestead
    has room for is left unplaced and reported. Every share is whole households by largest
    remainder, ties to the smaller key: no draw. A flagged district (Cabo Delgado, whose census
    is not trusted) is not filled. A district at or above its census is unchanged, so is every
    district's grouping."""
    nd = target.shape[0]
    hh = a.households.astype(np.int64)
    dropped = a.dropped.copy()
    room_of = np.full(len(hh), np.iinfo(np.int64).max // 4) if cap is None else np.maximum(cap, 1)
    head = np.flatnonzero(a.role == "head")
    d_h = dist[head].astype(np.int64)
    c_h = sclass[head].astype(np.int64)
    have = np.zeros((nd, 3))
    np.add.at(have, (d_h, c_h), hh[head].astype(float))
    want = np.rint(target.sum(axis=1)).astype(np.int64)
    before = have.sum(axis=1).astype(np.int64)
    need = np.where(flagged, 0, np.maximum(want - before, 0))
    restored = np.zeros(nd, dtype=np.int64)
    added = np.zeros(nd, dtype=np.int64)
    unplaced = np.zeros(nd, dtype=np.int64)
    order = np.argsort(d_h, kind="stable")
    bounds = np.searchsorted(d_h[order], np.arange(nd + 1))
    for k in np.flatnonzero(need > 0).tolist():
        mine = head[order[bounds[k] : bounds[k + 1]]]
        cls = sclass[mine].astype(np.int64)
        holds = np.array([np.any(cls == c) for c in range(3)])
        if not holds.any():
            unplaced[k] = need[k]
            continue
        lack = np.where(holds, np.maximum(target[k] - have[k], 0.0), 0.0)
        if lack.sum() <= 0:
            lack = np.array([float(np.sum(cls == c)) for c in range(3)])
        for c, n in enumerate(_apportion(int(need[k]), lack).tolist()):
            if n <= 0:
                continue
            sel = mine[cls == c]
            back = sel[dropped[sel]]
            if len(back):
                take = back[np.lexsort((keys[back], -a.area_m2[back]))[:n]]
                hh[take] = 1
                dropped[take] = False
                restored[k] += len(take)
                n -= len(take)
            if n <= 0:
                continue
            kept = sel[hh[sel] > 0]
            room = np.maximum(room_of[kept] - hh[kept], 0)
            more = np.zeros(len(kept), dtype=np.int64)
            while n > 0 and np.any(room > more):
                open_ = room > more
                share = _apportion(n, a.area_m2[kept] * open_, keys[kept])
                share = np.minimum(share, room - more)
                if not share.sum():
                    break
                more += share
                n -= int(share.sum())
            hh[kept] += more
            added[k] += int(more.sum())
            unplaced[k] += n
    after = before + restored + added
    out = Assignment(a.head, a.role, hh.astype(np.int16), dropped, a.d_m, a.buildings, a.area_m2)
    per = hh[head]
    summary = {
        "rule": "a district short of its census gets the difference, dropped homesteads "
        "back first (the largest first), then households beyond the first by roofed area, no "
        "homestead past the households the rule before homesteads gave its buildings; Cabo "
        "Delgado not filled",
        "census": float(target.sum()),
        "before": int(before.sum()),
        "after": int(after.sum()),
        "ratio_before": float(before.sum() / target.sum()) if target.sum() else None,
        "ratio_after": float(after.sum() / target.sum()) if target.sum() else None,
        "districts_filled": int(np.sum(need > 0)),
        "restored": int(restored.sum()),
        "added": int(added.sum()),
        "unplaced": int(unplaced.sum()),
        "homesteads_with": {str(m): int(np.sum(per >= m)) for m in (2, 3, 5, 10, 20)},
        "max_households": int(per.max()) if len(per) else 0,
        "districts": [
            {
                "k": k,
                "census": float(target[k].sum()),
                "before": int(before[k]),
                "after": int(after[k]),
                "restored": int(restored[k]),
                "added": int(added[k]),
                "unplaced": int(unplaced[k]),
                "flagged": bool(flagged[k]),
            }
            for k in range(nd)
        ],
    }
    return out, summary


def caps_of(p: Pass, a: Assignment) -> np.ndarray:
    """Per building, at a homestead's head: the households the rule before homesteads gave the
    homestead's houses (the precompute's footprint households, one per 120 m2 of residential
    footprint, at least 1 and at most 4 a building), at least 1. The fill's ceiling."""
    home = (a.role == "head") | (a.role == "member")
    got = np.bincount(a.head[home], weights=p.households[home], minlength=len(a.head))
    return np.maximum(np.rint(got).astype(np.int64), 1)


def targets_of(cal: dict[str, Any]) -> np.ndarray:
    """The calibration's census households grown to the target year, per district and class."""
    return np.array(
        [
            [float(d[c]["target"]) for c in ("rural", "peri-urban", "urban")]
            for d in cal["districts"]
        ]
    )


def flagged_of(adm: Admin) -> np.ndarray:
    """The districts whose census the calibration does not trust (Cabo Delgado)."""
    return np.array([adm.prov_codes[int(i)] == CABO_DELGADO for i in adm.dist_prov])


def carve_from(
    ctx: DataContext, iso3: str, version: str = UNFILLED_VERSION, workers: int = 8
) -> tuple[np.ndarray, dict[str, tuple[str, str, str]], dict[str, tuple[int, float]], Any]:
    """The institutional compounds a version's tables carved out, read back from them: the
    keys of their buildings (`run`'s `carved`), each building's institution, kind and role and
    each institution's buildings and roofed area (`write`'s), and the institutions' rule from
    the version's calibration. The driver h2 was built with, from what h2 holds (12 Dec
    2026): the compounds are not grown again."""
    import json

    from gisele.data.precompute import PRECOMPUTE_VERSION

    store = ctx.public
    if store is None:
        raise RuntimeError("no public bucket")
    root = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}"
    side_root = f"{root}/homesteads-{version}"
    cal = json.loads(store.get_bytes(f"{side_root}/calibration.json"))
    keys = sorted(k for k in store.list(f"{root}/buildings/") if k.endswith(".parquet"))
    cols = [
        "id",
        "institution",
        "institution_kind",
        "institution_role",
        "institution_buildings",
        "institution_area_m2",
    ]

    def one(key: str) -> list[tuple[Any, ...]]:
        part = key.rsplit("/", 1)[-1]
        t = pq.read_table(io.BytesIO(store.get_bytes(f"{side_root}/{part}")), columns=cols)
        inst = np.asarray(t.column("institution").to_pylist(), dtype=object)
        at = np.flatnonzero(inst != "")
        if not len(at):
            return []
        got = {c: t.column(c).take(at).to_pylist() for c in cols}
        return list(zip(*(got[c] for c in cols), strict=True))

    rows: list[tuple[Any, ...]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for r in pool.map(one, keys):
            rows.extend(r)
    ids = np.array([r[0] for r in rows], dtype=object)
    carved = keyed.keys(ids) if len(ids) else np.empty(0, np.uint64)
    institutions = {str(r[0]): (str(r[1]), str(r[2]), str(r[3])) for r in rows}
    totals = {str(r[1]): (int(r[4]), float(r[5])) for r in rows}
    return carved, institutions, totals, cal.get("institutions")


def compare(
    ctx: DataContext, iso3: str, p: Pass, a: Assignment, version: str, workers: int = 8
) -> dict[str, int]:
    """An assignment against a version's side tables, building by building: the rows whose
    homestead, role, households or drop differ (0 everywhere: the version reproduced)."""
    from gisele.data.precompute import PRECOMPUTE_VERSION

    store = ctx.public
    if store is None:
        raise RuntimeError("no public bucket")
    side_root = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}/homesteads-{version}"
    sizes = np.diff(np.r_[p.offsets, len(p.keys)])

    def one(i: int) -> tuple[int, int, int, int, int]:
        o, n = int(p.offsets[i]), int(sizes[i])
        part = p.parts[i].rsplit("/", 1)[-1]
        t = pq.read_table(
            io.BytesIO(store.get_bytes(f"{side_root}/{part}")),
            columns=["homestead", "role", "households", "dropped"],
        )
        sl = slice(o, o + n)
        head = a.head[sl]
        hid = np.full(n, "", dtype=object)
        has = head >= 0
        hid[has] = homestead_id(p.keys[head[has]])
        old_h = np.asarray(t.column("homestead").to_pylist(), dtype=object)
        old_r = np.asarray(t.column("role").to_pylist(), dtype=object)
        old_n = np.asarray(t.column("households").to_numpy(zero_copy_only=False), dtype=np.int64)
        old_d = np.asarray(t.column("dropped").to_numpy(zero_copy_only=False), dtype=bool)
        return (
            int(t.num_rows != n),
            int(np.sum(old_h != hid)) if t.num_rows == n else n,
            int(np.sum(old_r != a.role[sl])) if t.num_rows == n else n,
            int(np.sum(old_n != a.households[sl])) if t.num_rows == n else n,
            int(np.sum(old_d != a.dropped[sl])) if t.num_rows == n else n,
        )

    tot = np.zeros(5, dtype=np.int64)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for r in pool.map(one, range(len(p.parts))):
            tot += np.array(r)
    names = ("partitions_of_another_length", "homestead", "role", "households", "dropped")
    return {k: int(v) for k, v in zip(names, tot, strict=True)}


def rebuild(
    ctx: DataContext,
    iso3: str,
    log: Log = print,
    variant: str = "cut15",
    carve: str = UNFILLED_VERSION,
    workers: int = 8,
) -> dict[str, Any]:
    """The filled tables, from the start: the compounds `carve` carved out, the pass on
    what is left, the calibration and the drops, checked building by building against
    `carve`'s tables (which they must reproduce), then the fill, written as FILL_VERSION's side
    tables and calibration beside them. Publishes no catalogue entry: no run reads the tables
    unless it asks for them (block 2's `households_fill_census`)."""
    t0 = time.perf_counter()
    carved, institutions, totals, rule = carve_from(ctx, iso3, carve, workers)
    log(f"carved {len(carved):,} buildings in {len(totals):,} institutions from {carve}")
    p = run(ctx, iso3, log=log, workers=workers, carved=carved)
    cal = calibrate(p, ctx, variant=variant)
    a = assign_all(p, cal, variant)
    same = compare(ctx, iso3, p, a, carve, workers)
    log(f"against {carve}: {same}")
    if any(same.values()):
        raise RuntimeError(f"the pass does not reproduce {carve}: {same}")
    filled, summary = fill(
        p.dist, p.sclass, p.keys, a, targets_of(cal), flagged_of(p.admin), caps_of(p, a)
    )
    for d in summary["districts"]:
        k = d.pop("k")
        d.update(district=p.admin.dist_names[k], code=p.admin.prov_codes[int(p.admin.dist_prov[k])])
    out = write(
        ctx,
        iso3,
        p,
        filled,
        cal,
        log=log,
        workers=workers,
        institutions=institutions,
        totals=totals,
        rule=rule,
        version=FILL_VERSION,
        extra={"fill": summary, "reproduces": {carve: same}},
    )
    return {
        **out,
        "reproduces": {carve: same},
        "fill": {k: v for k, v in summary.items() if k != "districts"},
        "seconds": round(time.perf_counter() - t0, 1),
    }


def site_households(
    ctx: DataContext, iso3: str, geometry: dict[str, Any], versions: tuple[str, ...]
) -> dict[str, Any]:
    """A site's households in each version's tables, as a run reads them (the precompute's
    buildings whose centres lie in the outline, joined to the side tables): the households, the
    homesteads holding them, those holding more than one, and the dropped homesteads."""
    from shapely.geometry import shape

    from gisele.data.precompute import read_precomputed

    got = read_precomputed(ctx, iso3, shape(geometry))
    if got is None:
        return {"error": "the precompute does not cover the site"}
    b = got[0]
    out: dict[str, Any] = {"buildings": len(b)}
    for v in versions:
        j = site_columns(ctx, iso3, b, rule_version=v)
        if "homestead_households" not in j.columns:
            out[v] = None
            continue
        hh = j.column("homestead_households").astype(np.int64)
        found = j.column("homestead_found").astype(bool)
        role = j.column("homestead_role").astype(object)
        head = found & (role == "head")
        out[v] = {
            "households": int(hh[found].sum()),
            "homesteads_holding": int(np.sum(head & (hh > 0))),
            "holding_more_than_one": int(np.sum(head & (hh > 1))),
            "dropped": int(np.sum(head & j.column("homestead_dropped").astype(bool))),
        }
    return out


def homestead_id(key: np.ndarray) -> np.ndarray:
    """A homestead's name: its head building's key in hex (the key is the id's BLAKE2b)."""
    return np.array([f"h{int(k):016x}" for k in key.tolist()], dtype=object)


def write(
    ctx: DataContext,
    iso3: str,
    p: Pass,
    a: Assignment,
    cal: dict[str, Any],
    log: Log = print,
    workers: int = 8,
    institutions: dict[str, tuple[str, str, str]] | None = None,
    totals: dict[str, tuple[int, float]] | None = None,
    rule: dict[str, Any] | None = None,
    version: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One side table per partition beside the building table, the calibration beside them,
    and the catalogue entry that switches the homesteads on for the country. `version` names
    the tables (HOMESTEADS_VERSION by default; the filled ones, FILL_VERSION and
    CAPS_FILL_VERSION, hold 16-bit households), and `extra` goes into the calibration's record.
    `institutions` maps a building id to its institution, kind and role, and `totals` an
    institution to its buildings and roofed area (`gisele.data.institutions`); `rule` records
    the institutions' rule beside the homesteads'."""
    import json

    import pyarrow as pa

    from gisele.data.precompute import PRECOMPUTE_VERSION

    store = ctx.public
    if store is None:
        raise RuntimeError("no public bucket")
    version = version or HOMESTEADS_VERSION
    table = f"homesteads-{version}"
    sizes = np.diff(np.r_[p.offsets, len(p.keys)])
    hh_type = pa.int16() if version in FILLED_VERSIONS else pa.int8()

    def one(i: int) -> int:
        key = p.parts[i]
        o, n = int(p.offsets[i]), int(sizes[i])
        ids = pq.read_table(io.BytesIO(store.get_bytes(key)), columns=["id"]).column("id")
        sl = slice(o, o + n)
        # the names a partition at a time: 17.7 million strings at once cost gigabytes
        head = a.head[sl]
        hid = np.full(n, "", dtype=object)
        has = head >= 0
        hid[has] = homestead_id(p.keys[head[has]])
        inst = np.full(n, "", dtype=object)
        kind = np.full(n, "", dtype=object)
        role = np.full(n, "", dtype=object)
        nb = np.zeros(n, dtype=np.int16)
        ar = np.zeros(n, dtype=np.float32)
        if institutions:
            for j, bid in enumerate(ids.to_pylist()):
                got = institutions.get(bid)
                if got is None:
                    continue
                inst[j], kind[j], role[j] = got
                tot = (totals or {}).get(got[0])
                if tot is not None:
                    nb[j], ar[j] = tot
        t = pa.table(
            {
                "id": ids,
                "homestead": pa.array(hid.tolist(), pa.string()),
                "role": pa.array(a.role[sl].tolist(), pa.string()),
                "households": pa.array(a.households[sl], hh_type),
                "dropped": pa.array(a.dropped[sl], pa.bool_()),
                "settlement": pa.array(p.sclass[sl].astype(np.int8), pa.int8()),
                "d_m": pa.array(a.d_m[sl], pa.float32()),
                "homestead_buildings": pa.array(a.buildings[sl].astype(np.int16), pa.int16()),
                "homestead_area_m2": pa.array(a.area_m2[sl].astype(np.float32), pa.float32()),
                "institution": pa.array(inst.tolist(), pa.string()),
                "institution_kind": pa.array(kind.tolist(), pa.string()),
                "institution_role": pa.array(role.tolist(), pa.string()),
                "institution_buildings": pa.array(nb, pa.int16()),
                "institution_area_m2": pa.array(ar, pa.float32()),
            }
        )
        buf = io.BytesIO()
        pq.write_table(t, buf, compression="zstd")
        part = key.rsplit("/", 1)[-1].split(".")[0]
        store.put_bytes(layout.precompute(iso3, PRECOMPUTE_VERSION, table, part), buf.getvalue())
        return n

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for k, _ in enumerate(pool.map(one, range(len(p.parts))), start=1):
            if k % 500 == 0:
                log(f"  {k}/{len(p.parts)} side tables in {time.perf_counter() - started:.0f} s")
    root = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}/{table}"
    summary = {
        "version": version,
        "precompute": PRECOMPUTE_VERSION,
        "rule": {
            "tiny_m2": TINY_M2,
            "small_rule": "block 2's size rule (under 15 m2 untagged): an outbuilding when a "
            "larger building lies within the distance, else a home of its own",
            "cap_buildings": CAP_BUILDINGS,
            "cap_across_m": None if not np.isfinite(CAP_ACROSS_M) else CAP_ACROSS_M,
            "grid_m": [float(GRID[0]), float(GRID[-1]), float(GRID[1] - GRID[0])],
            "shrink_buildings": SHRINK_BUILDINGS,
            "drop_seed": DROP_SEED,
            "drop_exponent": DROP_EXPONENT,
        },
        "households": int(a.households.sum()),
        "dropped": int(a.dropped.sum()),
        "institutions": rule,
        "calibration": cal,
        **(extra or {}),
    }
    store.put_bytes(f"{root}/calibration.json", json.dumps(summary).encode())
    return {"root": root, "households": summary["households"], "dropped": summary["dropped"]}


HOMESTEADS_ID = "gisele-homesteads"
SITE_COLUMNS = {
    "homestead": "homestead",
    "role": "homestead_role",
    "households": "homestead_households",
    "dropped": "homestead_dropped",
    "settlement": "settlement",
    "d_m": "homestead_d_m",
    "homestead_buildings": "homestead_buildings",
    "homestead_area_m2": "homestead_area_m2",
    # the institutional compounds (h2): the institution, its kind, the building's role in it,
    # and the institution's buildings and roofed area
    "institution": "institution",
    "institution_kind": "institution_kind",
    "institution_role": "institution_role",
    "institution_buildings": "institution_buildings",
    "institution_area_m2": "institution_area_m2",
}
TEXT_COLUMNS = ("homestead", "role", "institution", "institution_kind", "institution_role")


def version() -> str:
    from gisele.data.precompute import PRECOMPUTE_VERSION

    return f"{HOMESTEADS_VERSION}-{PRECOMPUTE_VERSION}"


def register(ctx: DataContext, iso3: str, root: str, households: int, dropped: int) -> Any:
    """The catalogue entry that switches the homesteads on for a country: every run there
    reads the side tables, and the entry's version keys the runs."""
    from gisele.core.types import Mode
    from gisele.data.catalogue import CatalogueEntry, now_iso
    from gisele.data.overture import COUNTRY_BOUNDS
    from gisele.data.sources import source

    store = ctx.public
    if store is None:
        raise RuntimeError("no public bucket")
    body = store.get_bytes(f"{root}/calibration.json")
    import hashlib

    src = source(HOMESTEADS_ID)
    return CatalogueEntry(
        dataset_id=HOMESTEADS_ID,
        version=version(),
        iso3=iso3.upper(),
        released=version(),
        retrieved=now_iso(),
        mode=Mode.PRECOMPUTE,
        uri=store.uri(f"{root}/calibration.json"),
        format="parquet",
        crs="EPSG:4326",
        bbox=COUNTRY_BOUNDS[iso3.upper()],
        licence=src.licence,
        attribution=src.attribution,
        checksum="sha256:" + hashlib.sha256(body).hexdigest(),
        size_bytes=len(body),
        notes=f"{households:,} households in homesteads, {dropped:,} homesteads dropped by the "
        "calibration's draw; one side table per partition beside the buildings",
    )


def current_version(ctx: DataContext | None, iso3: str) -> str | None:
    """The homestead tables the catalogue lists for the country on this precompute ("h1-v3- ...",
    "h2-v3-..."), None where it lists none. The entry, not the code, switches a country's runs to
    new tables: code that writes a new version changes no run until its entry is published."""
    from gisele.data.precompute import PRECOMPUTE_VERSION

    if ctx is None or ctx.public is None:
        return None
    entry = ctx.catalogue.current(HOMESTEADS_ID, iso3)
    if entry is None or not entry.version.endswith(f"-{PRECOMPUTE_VERSION}"):
        return None
    return str(entry.version)


def asked(filled: bool, caps: bool = False) -> str | None:
    """The tables block 2's two switches ask for, wherever they are built: rule 2's
    (`homestead_caps_by_size`) filled or not (`households_fill_census`), today's filled, or None
    (the catalogue's). The steps that count households are keyed on it."""
    if caps:
        return CAPS_FILL_VERSION if filled else CAPS_VERSION
    return FILL_VERSION if filled else None


def tables_for(ctx: DataContext | None, iso3: str, filled: bool, caps: bool = False) -> str | None:
    """The tables a run reads by block 2's `households_fill_census` and
    `homestead_caps_by_size` (rule 2): the version `asked` names where the country's are built
    and the catalogue lists the unfilled tables of today's rule they start from; else None, the
    catalogue's (as before the census fill)."""
    want = asked(filled, caps)
    if want is None or iso3.upper() not in FILL_COUNTRIES:
        return None
    current = current_version(ctx, iso3)
    if current is None or current.split("-", 1)[0] != UNFILLED_VERSION:
        return None
    return want


def site_columns(
    ctx: DataContext, iso3: str, buildings: Any, rule_version: str | None = None
) -> Any:
    """A site's buildings with their homestead columns, from the tables the catalogue lists
    for the country on this precompute (else the buildings as they came). `rule_version`
    ("h1") reads that version's tables whatever the catalogue lists: the institutional
    compounds start from the homesteads before them."""
    from gisele.core.types import FeatureSet

    if rule_version is None:
        current = current_version(ctx, iso3)
        if current is None:
            return buildings
        rule_version = current.split("-", 1)[0]
    if not len(buildings):
        return buildings
    if "h3_r5" not in buildings.columns:
        return buildings
    from gisele.data.precompute import PRECOMPUTE_VERSION

    store = ctx.public
    if store is None:
        return buildings
    table = f"homesteads-{rule_version}"
    parts = sorted({str(x) for x in buildings.column("h3_r5")})

    def read(part: str) -> Any:
        key = layout.precompute(iso3, PRECOMPUTE_VERSION, table, part)
        return adapters.MEMO.get(
            ("homesteads", key), lambda: pq.read_table(io.BytesIO(store.get_bytes(key)))
        )

    import pyarrow as pa

    tables = [t for t in map(read, parts) if t is not None]
    if not tables:
        return buildings
    side = pa.concat_tables(tables)
    ids = np.asarray(side.column("id").to_pylist(), dtype=object)
    at = {str(i): k for k, i in enumerate(ids)}
    want = [at.get(str(i), -1) for i in buildings.column("id")]
    rows = np.asarray(want, dtype=np.int64)
    found = rows >= 0
    cols = dict(buildings.columns)
    for src_name, name in SITE_COLUMNS.items():
        if src_name not in side.column_names:  # a version's table from before the column
            text = src_name in TEXT_COLUMNS
            cols[name] = np.full(len(rows), "", dtype=object) if text else np.zeros(len(rows))
            continue
        raw = side.column(src_name).to_numpy(zero_copy_only=False)
        vals = np.asarray(raw)[np.maximum(rows, 0)]
        cols[name] = np.where(found, vals, "" if vals.dtype == object else 0)
    cols["homestead_found"] = found
    return FeatureSet(geometry=buildings.geometry, columns=cols)


# ------------------------------------------------------------------ the national check
# What each household rule gives across the country against the census grown to the target
# year: the pages show it beside the two building rules, so a user sees what
# choosing one means. One pass over the precompute and the side tables writes a small table
# into the data package (`gisele homesteads check`), which every run reads with the rest.
CHECK_TABLE = "household_check_v1.csv"
CHECK_AREAS = np.r_[np.arange(0.0, 100.0, 0.5), np.arange(100.0, 505.0, 5.0)]
CHECK_COLUMNS = (
    "iso3",
    "country",
    "rule",
    "min_area_m2",
    "households",
    "census_households",
    "ratio",
    "census_basis",
    "precompute_version",
    "homesteads_version",
    "source",
)


def check(
    ctx: DataContext, iso3: str, log: Log = print, workers: int = 8, version: str | None = None
) -> list[dict[str, Any]]:
    """The national check's rows: the households of the homesteads as calibrated, of the rule
    before them (the precompute's footprint rule, one per 120 m2 of residential footprint
    and at most 4 a building), and of one household per building at or above each area of
    `CHECK_AREAS` (the buildings the area rule can count), against the census households
    the calibration grew to its target year."""
    import json

    from gisele.core.block2 import household_rule as hr
    from gisele.data.precompute import PRECOMPUTE_VERSION

    store = ctx.public
    if store is None:
        raise RuntimeError("no public bucket")
    root = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}"
    version = version or HOMESTEADS_VERSION
    side_root = f"{root}/homesteads-{version}"
    cal = json.loads(store.get_bytes(f"{side_root}/calibration.json"))
    census = sum(
        float(d[c]["target"])
        for d in cal["calibration"]["districts"]
        for c in ("rural", "peri-urban", "urban")
    )
    target_year = cal["calibration"].get("target_year", TARGET_YEAR)
    census_year = cal["calibration"].get("census_year", CENSUS_YEAR)
    keys = sorted(k for k in store.list(f"{root}/buildings/") if k.endswith(".parquet"))

    def one(key: str) -> tuple[np.ndarray, float, float, int]:
        t = pq.read_table(
            io.BytesIO(store.get_bytes(key)),
            columns=["class", "class_rule", "area_m2", "households"],
        )
        klass = np.asarray(t.column("class").to_pylist(), dtype=object)
        crule = np.asarray(t.column("class_rule").to_pylist(), dtype=object)
        area = np.asarray(t.column("area_m2").to_numpy(zero_copy_only=False), dtype=float)
        hh = np.asarray(t.column("households").to_numpy(zero_copy_only=False), dtype=float)
        _, could = hr.counted(klass, crule, area, 0.0)
        a = np.sort(area[could])
        at_or_above = np.asarray(len(a) - np.searchsorted(a, CHECK_AREAS, side="left"))
        before = float(hh[klass == "residential"].sum())
        part = key.rsplit("/", 1)[-1]
        side = pq.read_table(
            io.BytesIO(store.get_bytes(f"{side_root}/{part}")), columns=["households"]
        )
        kept = float(np.asarray(side.column("households").to_numpy(zero_copy_only=False)).sum())
        return at_or_above.astype(np.int64), before, kept, len(t)

    started = time.perf_counter()
    counts = np.zeros(len(CHECK_AREAS), dtype=np.int64)
    before = kept = 0.0
    buildings = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for k, (c, b_, k_, n_) in enumerate(pool.map(one, keys), start=1):
            counts += c
            before += b_
            kept += k_
            buildings += n_
            if k % 500 == 0:
                log(f"  {k}/{len(keys)} partitions in {time.perf_counter() - started:.0f} s")
    log(f"  {buildings:,} buildings in {time.perf_counter() - started:.0f} s")
    basis = f"the {census_year} census grown to {target_year} (INE, by district)"
    common = {
        "iso3": iso3.upper(),
        "census_households": round(census),
        "census_basis": basis,
        "precompute_version": PRECOMPUTE_VERSION,
        "homesteads_version": f"{version}-{PRECOMPUTE_VERSION}",
    }
    src = (
        "gisele homesteads check: the precompute's buildings and the homestead side tables, "
        "against INE's 2017 census households by district grown to 2025"
    )

    def row(rule: str, households: float, area: float | None = None) -> dict[str, Any]:
        return {
            **common,
            "rule": rule,
            "min_area_m2": "" if area is None else f"{area:g}",
            "households": round(households),
            "ratio": round(households / census, 4),
            "source": src,
        }

    rows = [row(hr.HOMESTEADS, kept), row(hr.BUILDINGS, before)]
    rows += [
        row(hr.BUILDINGS_MIN_AREA, float(c), float(a))
        for a, c in zip(CHECK_AREAS, counts, strict=True)
    ]
    return rows


def write_check(rows: list[dict[str, Any]], country: str, path: Any) -> None:
    """The national check's rows for one country and homestead version into the package
    table, keeping the other countries' rows and the country's other versions' (a run shows
    the rows of the tables it reads)."""
    import csv
    from pathlib import Path

    path = Path(path)
    keep: list[dict[str, Any]] = []
    iso3 = rows[0]["iso3"] if rows else ""
    ver = rows[0]["homesteads_version"] if rows else ""
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            keep = [
                r
                for r in csv.DictReader(f)
                if r.get("iso3") != iso3 or r.get("homesteads_version") != ver
            ]
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(CHECK_COLUMNS))
        w.writeheader()
        for r in [*keep, *({**r, "country": country} for r in rows)]:
            w.writerow({k: r.get(k, "") for k in CHECK_COLUMNS})


def check_rows(
    ctx: DataContext | None, iso3: str, tables: str | None = None
) -> tuple[list[dict[str, Any]], Any]:
    """The country's national check rows for the homestead tables its runs read (`tables`, the
    filled ones where a run asks for them; else the catalogue's version; the latest in the
    table where no catalogue says), none where it has no homestead tables, with the table's
    provenance."""
    import csv

    text, prov = adapters.HOUSEHOLD_CHECK.text(ctx)
    rows = [r for r in csv.DictReader(io.StringIO(text)) if r.get("iso3") == (iso3 or "").upper()]
    versions = sorted({str(r.get("homesteads_version") or "") for r in rows})
    from gisele.data.precompute import PRECOMPUTE_VERSION

    want = (
        f"{tables}-{PRECOMPUTE_VERSION}"
        if tables
        else current_version(ctx, iso3) or (versions[-1] if versions else None)
    )
    return [r for r in rows if str(r.get("homesteads_version") or "") == want], prov
