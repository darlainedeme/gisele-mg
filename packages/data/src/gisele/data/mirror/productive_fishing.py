"""The national ranking of fishing settlements (productive use v2).

The fishing archetype fires on 85% of Mozambique's DRE Atlas settlements within 1 km of
fishable water, so the page ranks a site by the archetype's strength against the
settlements the trigger fires on. This job computes, for every DRE Atlas settlement
within 2 km of fishable water (the high trigger), the strength terms the site reads
(`archetype.fishing` in the criteria table), with the same definitions
(`gisele.core.block4.v2.fishing`):

- `fishable_water_km`: the settlement polygon's edge to the sea or a permanent lake,
  reservoir or river of 1 km2 or more (Overture water). The site also counts 100 ha of
  WorldCover permanent water within 1, 2 or 5 km; the national job does not read
  WorldCover, so a settlement by WorldCover-only water ranks by Overture's.
- `shore_building_share`: the share of its buildings (the precompute's building
  centroids; the site measures from the footprint) within 300 m of fishable water.
- `landing_tag`: a pier, quay, slipway, marina, harbour, breakwater or ferry terminal
  (Overture infrastructure), a fish, seafood or boat place (Overture places) or an
  AfTS-Db port within 1 km.
- `tt_50k_h`: the precompute cells' travel time to a town of 50,000, the best of the
  centroid's cell and its ring.
- `fishing_vessels`: the boats the settlement supports, its households (the homestead
  rule's, as a run counts them) x persons per household over people a boat.

It writes `fishing.parquet` (one row per settlement, the features, the trigger at low,
central and high, the settlement class and the strength) and `norms.json` (the strengths
of the rural settlements, more than 30 minutes from a town of 50,000 and outside the city
districts, that the central trigger fires on: GHSL SMOD as the homestead method reads it;
the tool is for off-grid rural sites, so city edges rank no village), published as
`productive-fishing-rank` in v2's catalogue namespace, which no default run reads.

    uv run python -m gisele.data.mirror.productive_fishing MOZ [--publish]
"""

from __future__ import annotations

import argparse
import io
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import h3
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from gisele.core import cells as cellmod
from gisele.core.block2.homesteads import PERIURBAN, RURAL, URBAN, settlement_class
from gisele.core.block4.v2 import fishing
from gisele.core.block4.v2.archetypes import strength_of
from gisele.core.block4.v2.scoring import Feature
from gisele.core.block4.v2.tables import Catalogue, Criteria, load_catalogue, load_criteria
from gisele.core.geometry import project
from gisele.core.types import Tag

VERSION = "v1-2026-09-23.0"
REMOTE_H = 0.5  # the reference set leaves out settlements within 30 minutes of a 50,000 town
# The reference set also leaves out settlements in a city district ("Cidade de ...", the DRE Atlas's
# CGAZ level 2). A settlement that is remote although its district is a city's is kept by its DRE
# Atlas id here. The published ranking kept one fishing settlement this way.
KEEP_IN_CITY: tuple[str, ...] = ()
REACH_KM = 2.0  # the high trigger's distance: every settlement that could trigger
UTM_ZONES = (("EPSG:32736", -180.0, 36.0), ("EPSG:32737", 36.0, 180.0))


def peak_mb() -> float:
    try:
        import resource
    except ImportError:  # Windows has no `resource`
        return 0.0
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def package_catalogue() -> Catalogue:
    from gisele.data import adapters

    return load_catalogue(
        adapters.PRODUCTIVE_V2_ACTIVITIES.package_text(),
        adapters.PRODUCTIVE_V2_CATALOGUE.package_text(),
        adapters.PRODUCTIVE_V2_SHAPES.package_text(),
        version=adapters.PRODUCTIVE_V2_CATALOGUE.version,
    )


def package_criteria() -> Criteria:
    from gisele.data import adapters

    return load_criteria(
        adapters.PRODUCTIVE_V2_CRITERIA.package_text(),
        adapters.PRODUCTIVE_V2_WEIGHTS.package_text(),
        adapters.PRODUCTIVE_V2_PLACEMENT.package_text(),
        adapters.PRODUCTIVE_V2_ARCHETYPES.package_text(),
        version=adapters.PRODUCTIVE_V2_CRITERIA.version,
    )


def _strs(t: pa.Table, col: str) -> np.ndarray:
    return np.array(["" if x is None else str(x) for x in t.column(col).to_pylist()], dtype=object)


def fishable_geoms(water: pa.Table) -> np.ndarray:
    sub = _strs(water, "subtype")
    cls = _strs(water, "class")
    inter = np.array(
        [bool(x) if x is not None else False for x in water.column("is_intermittent").to_pylist()],
        dtype=bool,
    )
    g = shapely.from_wkb(water.column("geometry").to_pylist())
    out = np.zeros(len(g), dtype=bool)
    for crs, lo, hi in UTM_ZONES:
        x = shapely.get_x(shapely.centroid(g))
        m = (x >= lo) & (x < hi)
        gm = project(g[m], "EPSG:4326", crs)
        poly = np.isin(shapely.get_type_id(gm), [3, 6])
        area = np.where(poly, shapely.area(gm) / 1e6, 0.0)
        out[np.flatnonzero(m)] = fishing.fishable_mask(sub[m], cls[m], area, inter[m], poly)
    return np.asarray(g[out])


def landing_points(infra: pa.Table, places: pa.Table, ports: pa.Table | None) -> np.ndarray:
    pts: list[Any] = []
    icl = _strs(infra, "class")
    ig = shapely.from_wkb(infra.column("geometry").to_pylist())
    pts += list(ig[np.isin(icl, fishing.LANDING_INFRA_CLASSES)])
    text = np.char.lower(
        np.char.add(
            _strs(places, "basic_category").astype(str), _strs(places, "category").astype(str)
        )
    )
    pg = shapely.from_wkb(places.column("geometry").to_pylist())
    pts += list(pg[fishing.fishy_place(text)])
    if ports is not None and ports.num_rows:
        pp: np.ndarray = np.asarray(
            shapely.points(
                np.asarray(ports.column("lon").to_pylist()),
                np.asarray(ports.column("lat").to_pylist()),
            )
        )
        pts += list(pp)
    return np.asarray(pts, dtype=object)


def buildings_near(
    store: Any, iso3: str, version: str, polys: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The precompute's building centroids in the partitions under these polygons, and each
    building's households by the homestead rule (the `homesteads-h1` side tables, joined by
    building id; a run's default household rule), so a settlement counts the households a
    run on its outline would."""
    from concurrent.futures import ThreadPoolExecutor

    from gisele.data import geoparquet, layout
    from gisele.data.precompute import PARTITION_RES

    parts: set[str] = set()
    for p in polys:
        for c in cellmod.cells_covering(p, cellmod.RESOLUTION):
            parts.add(h3.cell_to_parent(c, PARTITION_RES))

    def read(part: str) -> pa.Table | None:
        key = layout.precompute(iso3, version, "buildings", part)
        try:
            b = pq.read_table(io.BytesIO(store.get_bytes(key)), columns=["id", "lon", "lat"])
        except Exception:
            return None
        hkey = layout.precompute(iso3, version, "homesteads-h1", part)
        try:
            h = pq.read_table(io.BytesIO(store.get_bytes(hkey)), columns=["id", "households"])
            hh = dict(
                zip(h.column("id").to_pylist(), h.column("households").to_pylist(), strict=True)
            )
        except Exception:
            hh = {}
        ids = b.column("id").to_pylist()
        return pa.table(
            {
                "lon": b.column("lon"),
                "lat": b.column("lat"),
                "households": pa.array([int(hh.get(i, 0) or 0) for i in ids], pa.int32()),
            }
        )

    with ThreadPoolExecutor(16) as ex:
        tabs = [t for t in ex.map(read, sorted(parts)) if t is not None]
    _ = geoparquet
    if not tabs:
        return np.zeros(0), np.zeros(0), np.zeros(0)
    t = pa.concat_tables(tabs)
    hh = np.asarray(t.column("households").to_pylist(), dtype=float)
    print(
        f"  {len(parts)} partitions, {t.num_rows:,} buildings, {hh.sum():,.0f} households",
        flush=True,
    )
    return (
        np.asarray(t.column("lon").to_pylist(), dtype=float),
        np.asarray(t.column("lat").to_pylist(), dtype=float),
        hh,
    )


def city_district(settlements: pa.Table, candidates: np.ndarray) -> np.ndarray:
    """Whether each candidate lies in a city district ("Cidade ..." in the DRE Atlas's
    CGAZ level 2). A settlement with no district takes the nearest settlement's that has
    one (29 of the reference set had none); Overture's county names drop the "Cidade"
    prefix, so they can't say it. A settlement named "Cidade ..." counts as well."""
    import unicodedata

    def plain(x: Any) -> str:
        t = unicodedata.normalize("NFKD", str(x or ""))
        return "".join(c for c in t if not unicodedata.combining(c)).strip().lower()

    names = np.array([plain(x) for x in settlements.column("admin_cgaz_2").to_pylist()])
    lon = np.asarray(settlements.column("lon").to_pylist(), dtype=float)
    lat = np.asarray(settlements.column("lat").to_pylist(), dtype=float)
    known = np.flatnonzero(names != "")
    pts_known: np.ndarray = np.asarray(shapely.points(lon[known], lat[known]))
    tree = shapely.STRtree(pts_known)
    district = names[candidates].copy()
    miss = np.flatnonzero(district == "")
    if len(miss):
        idx = tree.nearest(shapely.points(lon[candidates[miss]], lat[candidates[miss]]))
        district[miss] = names[known[idx]]
    own = np.array([plain(x) for x in settlements.column("village_name").to_pylist()])
    # a settlement the DRE Atlas names a city ("Cidade de Nacala", whose district is
    # missing and whose nearest named neighbour lies in a rural district) counts too
    return np.char.startswith(district.astype(str), "cidade") | np.char.startswith(
        own[candidates].astype(str), "cidade"
    )


def build(
    iso3: str,
    settlements: pa.Table,
    water: pa.Table,
    infra: pa.Table,
    places: pa.Table,
    ports: pa.Table | None,
    cells: pa.Table,
    bld_lon: np.ndarray,
    bld_lat: np.ndarray,
    criteria: Criteria,
    candidates: np.ndarray,
    smod: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None,
    bld_households: np.ndarray | None = None,
    persons_per_household: float = 4.4,
    people_per_vessel: float = 42.0,
) -> tuple[pa.Table, dict[str, Any]]:
    """One row per candidate settlement; `candidates` are row indices into `settlements`.

    `smod` samples GHSL SMOD at points. A settlement's class is the one most of its buildings fall
    in, each building classed at its centroid as the homestead method does
    (`gisele.core.block2.homesteads.settlement_class`: rural 13 or below, with 10, water and no
    data; peri-urban 21 and 22; urban 23 and 30); a settlement with no building takes its
    centroid's. The ranking's reference set is the rural settlements the central trigger fires
    on."""
    t0 = time.time()
    dg = shapely.from_wkb(settlements.column("geometry").to_pylist())[candidates]
    lon = np.asarray(settlements.column("lon").to_pylist(), dtype=float)[candidates]
    lat = np.asarray(settlements.column("lat").to_pylist(), dtype=float)[candidates]
    fish = fishable_geoms(water)
    land = landing_points(infra, places, ports)
    n = len(dg)
    d_fish = np.full(n, np.inf)
    shore = np.zeros(n)
    n_bld = np.zeros(n, dtype=np.int64)
    tag = np.zeros(n, dtype=bool)
    b_cls = settlement_class(smod(bld_lon, bld_lat)) if smod is not None and len(bld_lon) else None
    votes = np.zeros((n, 3), dtype=np.int64)  # rural, peri-urban, urban buildings
    households = np.zeros(n)
    b_hh = bld_households if bld_households is not None else np.ones(len(bld_lon))
    bpts: np.ndarray = np.asarray(shapely.points(bld_lon, bld_lat))
    btree = shapely.STRtree(bpts)
    for crs, lo, hi in UTM_ZONES:
        m = (lon >= lo) & (lon < hi)
        if not m.any():
            continue
        idx = np.flatnonzero(m)
        fm = project(fish, "EPSG:4326", crs)
        ftree = shapely.STRtree(fm)
        pm = project(dg[m], "EPSG:4326", crs)
        i_, d_ = ftree.query_nearest(pm, return_distance=True, all_matches=False)
        d_fish[idx[i_[0]]] = d_ / 1000.0
        lm = project(land, "EPSG:4326", crs) if len(land) else np.zeros(0, dtype=object)
        if len(lm):
            ltree = shapely.STRtree(lm)
            j_, dl = ltree.query_nearest(pm, return_distance=True, all_matches=False)
            tag[idx[j_[0]]] = dl <= fishing.LANDING_TAG_M
        # buildings inside each settlement, and their distance to fishable water
        pairs = btree.query(dg[m], predicate="contains")
        if pairs.shape[1]:
            bm = project(bpts[pairs[1]], "EPSG:4326", crs)
            _, db = ftree.query_nearest(bm, return_distance=True, all_matches=False)
            on_shore = db <= fishing.SHORE_M
            cnt = np.bincount(pairs[0], minlength=len(idx))
            hit = np.bincount(pairs[0], weights=on_shore.astype(float), minlength=len(idx))
            n_bld[idx] = cnt
            shore[idx] = np.where(cnt > 0, hit / np.maximum(cnt, 1), 0.0)
            households[idx] = np.bincount(pairs[0], weights=b_hh[pairs[1]], minlength=len(idx))
            if b_cls is not None:
                for k_, code in enumerate((RURAL, PERIURBAN, URBAN)):
                    votes[idx, k_] = np.bincount(
                        pairs[0],
                        weights=(b_cls[pairs[1]] == code).astype(float),
                        minlength=len(idx),
                    ).astype(np.int64)
    ids_c = cells.column("h3").to_pylist()
    index = {h: i for i, h in enumerate(ids_c)}
    tt_col = np.asarray(cells.column("tt_50k_h").to_pylist(), dtype=float)
    tt50 = np.full(n, np.inf)
    for k in range(n):
        ring = h3.grid_disk(h3.latlng_to_cell(lat[k], lon[k], 7), 1)
        near = [index[c] for c in ring if c in index]
        vals = tt_col[near] if near else np.zeros(0)
        vals = vals[np.isfinite(vals)]
        if len(vals):
            tt50[k] = float(vals.min())
    # the trigger at each level, and the strength on the table's terms
    clauses = [c for c in criteria.archetypes if c.archetype_id == "fishing"]
    trig = {}
    for level in ("low", "central", "high"):
        ok = np.ones(n, dtype=bool)
        for c in clauses:
            thr = c.at(level)
            x = d_fish if c.feature == "fishable_water_km" else tt50
            ok &= x <= (thr if thr is not None else np.inf)
        trig[level] = ok
    boats = np.array(
        [fishing.vessels(h, persons_per_household, people_per_vessel) for h in households]
    )
    strength = np.zeros(n)
    for k in range(n):
        feats = {
            "fishable_water_km": Feature(value=float(d_fish[k]), unit="km", tag=Tag.PROXY),
            "shore_building_share": Feature(value=float(shore[k]), unit="share", tag=Tag.PROXY),
            "landing_tag": Feature(value=bool(tag[k]), unit=None, tag=Tag.PROXY),
            "tt_50k_h": Feature(
                value=float(tt50[k]) if np.isfinite(tt50[k]) else None, unit="h", tag=Tag.PROXY
            ),
            "fishing_vessels": Feature(value=float(boats[k]), unit="boats", tag=Tag.DEFAULT),
        }
        s, _ = strength_of(criteria, "fishing", feats)
        strength[k] = s if s is not None else 0.0

    def col(name: str) -> list[Any]:
        if name not in settlements.column_names:
            return [None] * n
        return [settlements.column(name)[int(i)].as_py() for i in candidates]

    out = pa.table(
        {
            "geohash": col("geohash"),
            "village_name": col("village_name"),
            "admin_1": col("admin_cgaz_1"),
            "admin_2": col("admin_cgaz_2"),
            "population": col("population"),
            "lon": lon,
            "lat": lat,
            "fishable_water_km": np.round(d_fish, 4),
            "shore_building_share": np.round(shore, 4),
            "buildings": n_bld,
            "households": households.astype(np.int64),
            "fishing_vessels": np.round(boats, 3),
            "landing_tag": tag,
            "tt_50k_h": np.round(np.where(np.isfinite(tt50), tt50, np.nan), 4),
            "triggers_low": trig["low"],
            "triggers_central": trig["central"],
            "triggers_high": trig["high"],
            "strength": np.round(strength, 4),
        }
    )
    names = np.array(["rural", "peri-urban", "urban"], dtype=object)
    if smod is not None:
        centre = settlement_class(smod(lon, lat))
        by_centre = np.select([centre == RURAL, centre == PERIURBAN], [0, 1], 2)
        cls_i = np.where(votes.sum(axis=1) > 0, votes.argmax(axis=1), by_centre)
        cls = names[cls_i]
    else:
        cls = np.full(n, "rural", dtype=object)
    out = out.append_column("settlement_class", pa.array(list(cls), pa.string()))
    trig_all = trig["central"]
    # the reference set: rural, and more than REMOTE_H from a town of 50,000 (the tool is for
    # off-grid rural sites, so city edges don't belong in the comparison)
    city = city_district(settlements, candidates) & ~np.isin(
        np.asarray(col("geohash"), dtype=object), KEEP_IN_CITY
    )
    out = out.append_column("city_district", pa.array(city))
    fired = trig_all & (cls == "rural") & (np.nan_to_num(tt50, nan=np.inf) > REMOTE_H) & ~city
    ranked = np.sort(strength[fired])
    norms = {
        "fishing": {
            "strengths": [round(float(v), 4) for v in ranked],
            "n": int(fired.sum()),
            "criteria_version": criteria.version,
            "source": f"productive-fishing-rank@{VERSION}: the {int(fired.sum()):,} rural DRE "
            f"Atlas settlements of {iso3} (GHSL SMOD, as the homestead method classes them) "
            "more than 30 minutes from a town of 50,000 and outside the city districts, that "
            "the central trigger fires on, strength on the criteria table's archetype.fishing "
            "terms",
        }
    }
    stats = {
        "candidates": n,
        "triggering_central": int(trig_all.sum()),
        "triggering_by_class": {
            str(c): int((trig_all & (cls == c)).sum()) for c in ("rural", "peri-urban", "urban")
        },
        "reference_set": int(fired.sum()),
        "strength_terciles": [
            round(float(ranked[int(len(ranked) / 3)]), 4),
            round(float(ranked[int(2 * len(ranked) / 3)]), 4),
        ]
        if len(ranked)
        else [],
        "landing_tag_share": round(float(tag[fired].mean()), 4) if fired.any() else None,
        "seconds": round(time.time() - t0, 1),
        "peak_mb": round(peak_mb()),
    }
    norms["fishing"]["stats"] = stats
    return out, norms


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - a batch job
    from gisele.data import layout
    from gisele.data.adapters import _key_of
    from gisele.data.catalogue import Catalogue
    from gisele.data.mirror.common import entry_for, upload
    from gisele.data.precompute import PRECOMPUTE_VERSION
    from gisele.data.storage import public_store

    ap = argparse.ArgumentParser()
    ap.add_argument("iso3")
    ap.add_argument("--work", default="/tmp/gisele-productive-v2/fishing")
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args(argv)
    store = public_store()
    if store is None:
        print("no public bucket configured")
        return 1
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    cat = Catalogue.load(store)  # the shared catalogue, read only
    v2cat = Catalogue.load(store, prefix=layout.PRODUCTIVE_V2_CATALOGUE)

    def fetch(c: Catalogue, ds: str, fname: str | None = None) -> pa.Table:
        e = c.current(ds, args.iso3)
        assert e is not None, ds
        key = _key_of(store, e.uri)
        if fname:
            key = key.rsplit("/", 1)[0] + "/" + fname
        p = work / f"{ds}-{e.version}-{key.rsplit('/', 1)[1]}"
        if not p.exists():
            p.write_bytes(store.get_bytes(key))
        return pq.read_table(p)

    t0 = time.time()
    settlements = fetch(cat, "dre-atlas-settlements")
    water = fetch(cat, "overture-water")
    infra = fetch(cat, "overture-infrastructure")
    places = fetch(cat, "overture-places")
    cells = fetch(v2cat, "productive-cells", "cells.parquet")
    ports = fetch(v2cat, "productive-cells", "ports.parquet")
    print(f"inputs read in {time.time() - t0:.0f} s, peak {peak_mb():.0f} MB", flush=True)
    # every settlement within REACH_KM of fishable water
    fish = fishable_geoms(water)
    dg = shapely.from_wkb(settlements.column("geometry").to_pylist())
    lon = np.asarray(settlements.column("lon").to_pylist(), dtype=float)
    dist = np.full(len(dg), np.inf)
    for crs, lo, hi in UTM_ZONES:
        m = (lon >= lo) & (lon < hi)
        ftree = shapely.STRtree(project(fish, "EPSG:4326", crs))
        i_, d_ = ftree.query_nearest(
            project(dg[m], "EPSG:4326", crs), return_distance=True, all_matches=False
        )
        dist[np.flatnonzero(m)[i_[0]]] = d_ / 1000.0
    cand = np.flatnonzero(dist <= REACH_KM)
    print(f"{len(cand):,} of {len(dg):,} settlements within {REACH_KM:g} km", flush=True)
    bl, bt, bh = buildings_near(store, args.iso3, PRECOMPUTE_VERSION, dg[cand])
    pcat = package_catalogue()
    from gisele.data.adapters import DataContext
    from gisele.data.homesteads import smod_sampler

    smod = smod_sampler(DataContext.from_env(), args.iso3)
    out, norms = build(
        args.iso3,
        settlements,
        water,
        infra,
        places,
        ports,
        cells,
        bl,
        bt,
        package_criteria(),
        cand,
        smod,
        bh,
        pcat.f("_common", "persons_per_household", "central", 4.4),
        pcat.f("_fish", "people_per_vessel", "central", 42.0),
    )
    odir = work / "out"
    odir.mkdir(exist_ok=True)
    pq.write_table(out, odir / "fishing.parquet")
    (odir / "norms.json").write_text(json.dumps(norms))
    print(json.dumps(norms["fishing"]["stats"], indent=1))
    print(f"total {time.time() - t0:.0f} s, peak {peak_mb():.0f} MB")
    if args.publish:
        border = shapely.box(*shapely.total_bounds(dg))
        for fname, ctype in (
            ("fishing.parquet", "application/octet-stream"),
            ("norms.json", "application/json"),
        ):
            key = layout.extract(args.iso3, "productive-fishing-rank", VERSION, fname)
            upload(store, key, odir / fname, ctype)
            print("uploaded", key)
        key = layout.extract(args.iso3, "productive-fishing-rank", VERSION, "fishing.parquet")
        entry = entry_for(
            "productive-fishing-rank",
            VERSION,
            args.iso3,
            store,
            key,
            odir / "fishing.parquet",
            "parquet",
            "EPSG:4326",
            border.bounds,
            notes="with norms.json beside it",
            extra={"criteria_version": package_criteria().version},
        )
        v2cat.add(entry)
        v2cat.publish(store, [entry], prefix=layout.PRODUCTIVE_V2_CATALOGUE)
        print("published", entry.dataset_id, entry.version)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
