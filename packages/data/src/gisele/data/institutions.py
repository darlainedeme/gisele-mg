"""The institutional compounds across a country: the seeds, the campus polygons and the growth of
`gisele.core.block2.institutions`, run over the precompute and the homestead tables before the
homesteads are grouped again on what is left.

Seeds come from four places, as block 2 reads them for a site:

- the precompute's classes (the tag rules): schools, health units, religious buildings,
  government offices, and industrial buildings of at least 200 m2;
- the official lists (INGD's schools, MISAU's health units), placed on footprints exactly as
  block 2 places them (`gisele.core.block2.official.place`);
- Overture places: a fuel station (category gas_station) or a storage facility (a
  warehouse) seeds the footprint that contains it, else the nearest within `POINT_MATCH_M`;
- Overture land use: an education, medical or religious polygon is a campus, and every
  building inside it one institution (industrial land is zoning, not a compound).

The country is walked in windows of `WINDOW_DEG` around the seeds, each read with a margin of
`MARGIN_M` so a compound near a window's edge sees its neighbours; windows go in a fixed order and a
building claimed by one stays claimed, so the result is the same on every run. The growth distance
is the one input that varies: every distance asked for is grown from the same windows.
"""

from __future__ import annotations

import io
import math
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import shapely

from gisele.core.block2 import institutions as inst
from gisele.core.block2.official import OfficialList, place
from gisele.core.geometry import WGS84, project, utm_epsg
from gisele.core.types import Artefact, FeatureSet
from gisele.data import adapters, homesteads, layout
from gisele.data.adapters import DataContext, OvertureAdapter
from gisele.data.overture import COUNTRY_BOUNDS

Log = Callable[[str], None]

WINDOW_DEG = 0.05  # about 5 km: the seeds a window grows
MARGIN_M = 400.0  # buildings read around a window, so a compound near its edge is whole
POINT_MATCH_M = 30.0  # placeholder: a fuel station or warehouse point's footprint
OFFICIAL_MATCH_M = 100.0  # block 2's `official_match_m`
# the homesteads the institutions start from: the ones before them
START_VERSION = "h1"
FUEL = ("gas_station",)
STORAGE = ("storage_facility",)


@dataclass
class Result:
    """Per growth distance, the buildings in institutions (by building id), and the counts."""

    grow_m: tuple[float, ...]
    # distance -> building id -> (institution id, kind, role, by, its homestead today, the
    # households the homestead tables give it today, the cap that stopped a seed's growth)
    members: dict[float, dict[str, tuple[str, str, str, str, str, int, str]]] = field(
        default_factory=dict
    )
    seeds: dict[str, int] = field(default_factory=dict)  # seeds found, by source
    windows: int = 0
    seconds: float = 0.0


def _metres(lat: float) -> tuple[float, float]:
    return 110_574.0, 111_320.0 * math.cos(math.radians(lat))


def _tagged_seeds(ctx: DataContext, iso3: str, log: Log, workers: int) -> list[tuple[float, float]]:
    """Every building the precompute's classes make a seed, as (lon, lat)."""
    from concurrent.futures import ThreadPoolExecutor

    from gisele.data.precompute import PRECOMPUTE_VERSION

    store = ctx.public
    if store is None:
        raise RuntimeError("no public bucket")
    root = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}"
    keys = sorted(k for k in store.list(f"{root}/buildings/") if k.endswith(".parquet"))

    def one(key: str) -> list[tuple[float, float]]:
        t = pq.read_table(
            io.BytesIO(store.get_bytes(key)),
            columns=["lon", "lat", "class", "subtype", "area_m2"],
        )
        klass = np.asarray(t.column("class").to_pylist(), dtype=object)
        sub = np.asarray(t.column("subtype").to_pylist(), dtype=object)
        area = np.asarray(t.column("area_m2").to_numpy(zero_copy_only=False), dtype=float)
        hit = inst.seed_kind(klass, sub, area) != ""
        lon = np.asarray(t.column("lon").to_numpy(zero_copy_only=False), dtype=float)[hit]
        lat = np.asarray(t.column("lat").to_numpy(zero_copy_only=False), dtype=float)[hit]
        return list(zip(lon.tolist(), lat.tolist(), strict=True))

    out: list[tuple[float, float]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for got in pool.map(one, keys):
            out.extend(got)
    log(f"{len(out):,} tagged seeds in {len(keys):,} partitions")
    return out


def _points(ctx: DataContext, iso3: str, bbox: tuple[float, float, float, float]) -> dict[str, Any]:
    """The national points and polygons the windows use."""
    import shapely.geometry

    from gisele.core.types import AOI

    # the hash names the box, so a smaller box (a test's window) never shares the country's
    # cache entry
    country = AOI(
        geometry=shapely.geometry.mapping(shapely.box(*bbox)),
        buffer_m=0.0,
        crs="EPSG:4326",
        iso3=iso3.upper(),
        hash=f"box-{iso3.upper()}-" + "-".join(f"{v:.5f}" for v in bbox),
    )
    schools = adapters.SCHOOLS.fetch(ctx, country)
    health = adapters.HEALTH_FACILITIES.fetch(ctx, country)
    places = OvertureAdapter("places").read(ctx, bbox, iso3).payload
    cat = (
        np.asarray(places.column("category"), dtype=object)
        if len(places)
        else np.empty(0, dtype=object)
    )
    land = OvertureAdapter("land_use").read(ctx, bbox, iso3).payload
    kinds = (
        inst.campus_kind(
            np.asarray(land.column("subtype"), dtype=object),
            np.asarray(land.column("class"), dtype=object),
        )
        if len(land)
        else np.empty(0, dtype=object)
    )
    campus = np.flatnonzero(kinds != "")
    return {
        "schools": schools,
        "health": health,
        "fuel": places.geometry[np.isin(cat, FUEL)] if len(places) else np.empty(0, object),
        "storage": places.geometry[np.isin(cat, STORAGE)] if len(places) else np.empty(0, object),
        "campus": land.geometry[campus] if len(land) else np.empty(0, object),
        "campus_kinds": kinds[campus],
    }


def _windows(points: Sequence[tuple[float, float]]) -> list[tuple[int, int]]:
    """The window cells that hold a seed, in a fixed order."""
    cells = {(math.floor(x / WINDOW_DEG), math.floor(y / WINDOW_DEG)) for x, y in points}
    return sorted(cells)


def _ahead(pool: Any, fn: Callable[[Any], Any], items: Sequence[Any], depth: int) -> Iterator[Any]:
    """`fn` over `items`, in order, with at most `depth` of them read ahead of the consumer.
    `Executor.map` submits every item at once, and the windows read ahead of the growth piled up in
    memory (9 GB after 500 of 8,466 windows)."""
    pending: deque[Any] = deque()
    for x in items:
        pending.append(pool.submit(fn, x))
        if len(pending) > depth:
            yield pending.popleft().result()
    while pending:
        yield pending.popleft().result()


def _near(geoms: np.ndarray, box: Any) -> np.ndarray:
    if not len(geoms):
        return np.empty(0, dtype=np.int64)
    return np.flatnonzero(shapely.intersects(geoms, box))


def _subset(a: Artefact[FeatureSet], box: Any) -> Artefact[FeatureSet]:
    fs = a.payload
    if not a.available or not len(fs):
        return a
    keep = _near(fs.geometry, box)
    return Artefact(payload=fs.take(keep), provenance=a.provenance, status=a.status, note=a.note)


def _lists(pts: dict[str, Any]) -> list[OfficialList]:
    return [
        OfficialList("health", "official:misau", "MISAU", "2017", pts["health"]),
        OfficialList("school", "official:ingd", "INGD", "2022", pts["schools"]),
    ]


def _read_window(
    ctx: DataContext, iso3: str, cell: tuple[int, int]
) -> tuple[FeatureSet, Any] | None:
    """A window's buildings with the homesteads they start from, read with the margin, and
    the box they were read in."""
    from gisele.data.precompute import read_precomputed

    x0, y0 = cell[0] * WINDOW_DEG, cell[1] * WINDOW_DEG
    my, mx = _metres(y0 + WINDOW_DEG / 2)
    pad_y, pad_x = MARGIN_M / my, MARGIN_M / mx
    outer = shapely.box(x0 - pad_x, y0 - pad_y, x0 + WINDOW_DEG + pad_x, y0 + WINDOW_DEG + pad_y)
    got = read_precomputed(ctx, iso3, outer)
    if got is None:
        return None
    return homesteads.site_columns(ctx, iso3, got[0], rule_version=START_VERSION), outer


def one_window(
    ctx: DataContext, iso3: str, lon: float, lat: float, grow_m: Sequence[float] = (inst.GROW_M,)
) -> Result:
    """The institutions the window holding (lon, lat) grows on its own, as the country's walk
    grows it when no earlier window has claimed its margin: the check on one place."""
    cell = (math.floor(lon / WINDOW_DEG), math.floor(lat / WINDOW_DEG))
    res = Result(grow_m=tuple(float(d) for d in grow_m))
    for d in res.grow_m:
        res.members[d] = {}
    got = _read_window(ctx, iso3, cell)
    if got is not None and len(got[0]):
        pts = _points(ctx, iso3, got[1].bounds)
        claimed: dict[float, set[str]] = {d: set() for d in res.grow_m}
        _grow_window(cell, got[0], got[1], pts, _lists(pts), res, claimed)
    res.windows = 1
    return res


def run(
    ctx: DataContext,
    iso3: str,
    grow_m: Sequence[float] = (inst.GROW_M,),
    log: Log = print,
    workers: int = 8,
    limit: int | None = None,
) -> Result:
    """The institutions across the country at each growth distance (see the module)."""
    from concurrent.futures import ThreadPoolExecutor

    t0 = time.perf_counter()
    bbox = COUNTRY_BOUNDS[iso3.upper()]
    tagged = _tagged_seeds(ctx, iso3, log, workers)
    pts = _points(ctx, iso3, bbox)
    lists = _lists(pts)
    where: list[tuple[float, float]] = list(tagged)
    for a in (pts["schools"], pts["health"]):
        if a.available and len(a.payload):
            c = a.payload.geometry
            where += list(zip(shapely.get_x(c).tolist(), shapely.get_y(c).tolist(), strict=True))
    for g in (*pts["fuel"], *pts["storage"]):
        where.append((float(shapely.get_x(g)), float(shapely.get_y(g))))
    for g in pts["campus"]:
        c = shapely.centroid(g)
        where.append((float(shapely.get_x(c)), float(shapely.get_y(c))))
    cells = _windows(where)
    if limit is not None:
        cells = cells[:limit]
    res = Result(grow_m=tuple(float(d) for d in grow_m))
    res.seeds = {
        "tagged": len(tagged),
        "ingd": len(pts["schools"].payload) if pts["schools"].available else 0,
        "misau": len(pts["health"].payload) if pts["health"].available else 0,
        "fuel": len(pts["fuel"]),
        "storage": len(pts["storage"]),
        "campus": len(pts["campus"]),
    }
    log(f"seeds: {res.seeds}; {len(cells):,} windows")
    claimed: dict[float, set[str]] = {d: set() for d in res.grow_m}
    for d in res.grow_m:
        res.members[d] = {}

    def read(cell: tuple[int, int]) -> tuple[tuple[int, int], Any]:
        return cell, _read_window(ctx, iso3, cell)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for k, (cell, got) in enumerate(_ahead(pool, read, cells, 2 * workers), start=1):
            if got is not None and len(got[0]):
                _grow_window(cell, got[0], got[1], pts, lists, res, claimed)
            res.windows = k
            if k % 250 == 0:
                adapters.MEMO.clear()
                log(
                    f"  {k:,}/{len(cells):,} windows, "
                    + ", ".join(f"{d:g} m {len(res.members[d]):,}" for d in res.grow_m)
                    + f" buildings, {time.perf_counter() - t0:.0f} s"
                )
    res.seconds = round(time.perf_counter() - t0, 1)
    return res


def _grow_window(
    cell: tuple[int, int],
    b: FeatureSet,
    outer: Any,
    pts: dict[str, Any],
    lists: list[OfficialList],
    res: Result,
    claimed: dict[float, set[str]],
) -> None:
    """One window: its seeds placed and grown at every distance, its buildings claimed."""
    x0, y0 = cell[0] * WINDOW_DEG, cell[1] * WINDOW_DEG
    inner = shapely.box(x0, y0, x0 + WINDOW_DEG, y0 + WINDOW_DEG)
    ids = np.asarray(b.column("id"), dtype=object).astype(str)
    klass = np.asarray(b.column("class"), dtype=object).astype(str)
    sub = np.asarray(b.column("subtype"), dtype=object).astype(str)
    area = np.asarray(b.column("area_m2"), dtype=float)
    size = (
        np.asarray(b.column("size_class"), dtype=object).astype(str)
        if "size_class" in b.columns
        else np.full(len(b), "medium", dtype=object)
    )
    lon = np.asarray(b.column("lon"), dtype=float)
    lat = np.asarray(b.column("lat"), dtype=float)
    crs = f"EPSG:{utm_epsg(float(lon.mean()), float(lat.mean()))}"
    geoms_m = project(b.geometry, WGS84, crs)
    seeds = inst.seed_kind(klass, sub, area)
    # the official lists, placed as block 2 places them: a listed facility seeds, its other
    # buildings (parts) join it whatever the distance
    placed = place(
        [
            OfficialList(x.kind, x.rule, x.title, x.vintage, _subset(x.artefact, outer))
            for x in lists
        ],
        b,
        klass,
        sub,
        area,
        size,
        outer,
        crs,
        OFFICIAL_MATCH_M,
    )
    listed = np.array([f is not None for f in placed.facility_id]) & ~placed.part
    seeds[listed] = np.asarray(placed.kind, dtype=object)[listed]
    seeds[placed.part] = ""
    # fuel stations and warehouses from places
    for kind, geoms in (("fuel", pts["fuel"]), ("warehouse", pts["storage"])):
        near = geoms[_near(geoms, outer)] if len(geoms) else geoms
        if not len(near):
            continue
        pm = project(np.asarray(near, dtype=object), WGS84, crs)
        (_, bi), _ = shapely.STRtree(geoms_m).query_nearest(
            pm, max_distance=POINT_MATCH_M, return_distance=True
        )
        for j in np.unique(bi):
            if not seeds[j]:
                seeds[j] = kind
    # only the seeds inside the window grow here; the margin's buildings can be taken
    in_cell = shapely.contains_xy(inner, lon, lat)
    grow_seeds = np.where(in_cell, seeds, "")
    cmask = _near(pts["campus"], inner)
    campus_m = (
        project(np.asarray(pts["campus"][cmask], dtype=object), WGS84, crs) if len(cmask) else None
    )
    campus_kinds = pts["campus_kinds"][cmask] if len(cmask) else None
    home = (
        np.asarray(b.column("homestead"), dtype=object).astype(str)
        if "homestead" in b.columns
        else np.full(len(b), "", dtype=object)
    )
    settle = (
        np.asarray(b.column("settlement"), dtype=np.int64)
        if "settlement" in b.columns
        else np.zeros(len(b), dtype=np.int64)
    )
    hh = (
        np.asarray(b.column("homestead_households"), dtype=np.int64)
        if "homestead_households" in b.columns
        else np.zeros(len(b), dtype=np.int64)
    )
    keys = np.array([int(i.replace("-", "")[:15], 16) for i in ids], dtype=np.int64)
    for d in res.grow_m:
        # a set lookup per building: the claimed set grows to the country's institutions
        free = np.fromiter((i not in claimed[d] for i in ids.tolist()), dtype=bool, count=len(ids))
        c = inst.compounds(
            geoms_m,
            grow_seeds,
            home,
            klass,
            settle,
            keys,
            campus_m=campus_m,
            campus_kinds=campus_kinds,
            grow_m=d,
            claimable=free,
        )
        # the listed facilities' parts join their facility's institution
        fac = np.asarray(placed.facility_id, dtype=object)
        for j in np.flatnonzero(placed.part & free & (c.institution < 0)):
            owner = np.flatnonzero(listed & (fac == fac[j]) & (c.institution >= 0))
            if len(owner):
                s = int(c.institution[owner[0]])
                c.institution[j], c.kind[j], c.role[j], c.by[j] = s, c.kind[s], "member", "part"
                c.capped[j] = ""
        for j in np.flatnonzero(c.institution >= 0):
            s = int(c.institution[j])
            res.members[d][ids[j]] = (
                f"i{ids[s]}",
                str(c.kind[j]),
                str(c.role[j]),
                str(c.by[j]),
                str(home[j]),
                int(hh[j]),
                str(c.capped[j]),
            )
            claimed[d].add(ids[j])


def summary(res: Result) -> dict[str, Any]:
    """Per growth distance: the institutions by kind and by how they formed, the buildings in
    them, and the households and homesteads the homestead tables gave those buildings today."""
    out: dict[str, Any] = {"seeds": res.seeds, "windows": res.windows, "seconds": res.seconds}
    for d, m in res.members.items():
        by_inst: dict[str, tuple[str, str]] = {}
        capped: dict[str, dict[str, int]] = {}
        for inst_id, kind, role, by, _, _, cap in m.values():
            if role == "seed":
                by_inst[inst_id] = (kind, by)
                if cap:
                    capped.setdefault(kind, {})[cap] = capped.get(kind, {}).get(cap, 0) + 1
        kinds: dict[str, int] = {}
        hows: dict[str, int] = {}
        for kind, by in by_inst.values():
            kinds[kind] = kinds.get(kind, 0) + 1
            hows[by] = hows.get(by, 0) + 1
        homes = {x[4] for x in m.values() if x[4]}
        out[f"{d:g} m"] = {
            "institutions": len(by_inst),
            "by_kind": dict(sorted(kinds.items())),
            "by_how": dict(sorted(hows.items())),
            "buildings": len(m),
            "households_today": int(sum(x[5] for x in m.values())),
            "homesteads_touched": len(homes),
            "capped": sum(sum(v.values()) for v in capped.values()),
            "capped_by_kind": {k: dict(sorted(v.items())) for k, v in sorted(capped.items())},
        }
    return out
