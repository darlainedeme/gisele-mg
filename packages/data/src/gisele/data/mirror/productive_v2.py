"""Builds the productive-use tables a country's runs read.

uv run python -m gisele.data.mirror.productive_v2 MOZ [--publish]

One extract, `extracts/<ISO3>/productive-cells/<version>/`, holds:

- `towns.parquet`, the towns of 10,000 people or more: the DRE Atlas settlements (the
  only keyless source with a population for every settlement; Overture places carry no
  population and Overture divisions give one for 61 Mozambican localities, some of them
  district totals), each at its settlement's centre.
- `cells.parquet`, per H3 resolution-7 cell over the country: travel time in hours to
  the nearest town of 10,000, 20,000, 50,000 and 100,000 over the Overture road network
  (Dijkstra from every town at once, speeds by road class and surface, below), plus the
  walk from the cell's centre to the nearest reachable road node; and the CCG economic
  mass by sector group within 10, 25 and 50 km.
- `ports.parquet`, AfTS-Db maritime ports and inland ports and docking sites.
- `norms.json`, national references the criteria read: the median and 95th percentile of
  each economic mass over the DRE settlements, and the percentiles of building density
  over rural settlements.

The speeds are a declared table, tagged ASSUMPTION and listed in docs/parameters.md. The
AfTS-Db road layer (1.6 GB for Africa) is not read: its roads are OpenStreetMap's main
network, which Overture carries with the tracks the last mile needs.

Never Overpass. Runs on one machine; peak memory is logged and goes into perf-notes.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sqlite3
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

import h3
import httpx
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

VERSION = "v1-2026-09-23.0"
H3_RES = 7
THRESHOLDS = (10_000, 20_000, 50_000, 100_000)
WALK_KMH = 5.0
KNN = 16
MASS_RADII_KM = (10, 25, 50)
GROUPS = ("CDEF", "GHIJKLM", "NOPQRS")
CCG_RECORD = 19354168
AFTS_RECORD = 17861120

# km/h by Overture road class, ASSUMPTION (a declared table; docs/parameters.md). Unpaved
# surfaces on the main classes run at 70%.
SPEED_KMH = {
    "motorway": 80.0,
    "trunk": 70.0,
    "primary": 60.0,
    "secondary": 50.0,
    "tertiary": 40.0,
    "unclassified": 30.0,
    "residential": 20.0,
    "living_street": 15.0,
    "service": 15.0,
    "track": 15.0,
    "unknown": 20.0,
    "path": 5.0,
    "footway": 5.0,
    "pedestrian": 5.0,
    "bridleway": 5.0,
    "steps": 3.0,
}
UNPAVED = {"unpaved", "dirt", "gravel", "sand", "ground", "earth", "compacted"}
UNPAVED_FACTOR = 0.7
MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary"}


def peak_mb() -> float:
    try:
        import resource
    except ImportError:  # Windows has no `resource`
        return 0.0
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def _km_xy(lon: np.ndarray, lat: np.ndarray, lat0: float) -> np.ndarray:
    return np.column_stack([lon * 111.32 * math.cos(math.radians(lat0)), lat * 110.57])


def road_graph(
    segments: pa.Table,
) -> tuple[tuple[np.ndarray, np.ndarray, np.ndarray, int], np.ndarray, np.ndarray, dict[str, Any]]:
    """The road network as undirected edges in hours: nodes are vertices rounded to 1e-5
    degrees, edges the consecutive vertices of each road segment, the fastest kept where
    two segments share a pair."""
    klass = np.asarray(segments.column("class").to_pylist(), dtype=object)
    sub = np.asarray(segments.column("subtype").to_pylist(), dtype=object)
    surf = np.asarray(segments.column("surface").to_pylist(), dtype=object)
    keep = sub == "road"
    geoms = shapely.from_wkb(
        np.asarray(segments.column("geometry").to_pylist(), dtype=object)[keep]
    )
    klass, surf = klass[keep], surf[keep]
    speed = np.array([SPEED_KMH.get(str(k), 20.0) for k in klass])
    slow = np.array(
        [(str(k) in MAIN) and (str(s) in UNPAVED) for k, s in zip(klass, surf, strict=True)]
    )
    speed = np.where(slow, speed * UNPAVED_FACTOR, speed)
    coords, idx = shapely.get_coordinates(geoms, return_index=True)
    key = np.round(coords * 1e5).astype(np.int64)
    _, node = np.unique(key[:, 0] * 10**9 + key[:, 1], return_inverse=True)
    n = int(node.max()) + 1
    same = idx[1:] == idx[:-1]
    a, b = node[:-1][same], node[1:][same]
    lat_mid = (coords[:-1, 1][same] + coords[1:, 1][same]) / 2
    dx = (coords[1:, 0][same] - coords[:-1, 0][same]) * 111.32 * np.cos(np.radians(lat_mid))
    dy = (coords[1:, 1][same] - coords[:-1, 1][same]) * 110.57
    hours = np.hypot(dx, dy) / speed[idx[1:][same]] + 1e-9  # a zero would drop the edge
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    ok = lo != hi
    lo, hi, hours = lo[ok], hi[ok], hours[ok]
    order = np.lexsort((hours, hi, lo))
    lo, hi, hours = lo[order], hi[order], hours[order]
    first = np.ones(len(lo), dtype=bool)
    first[1:] = (lo[1:] != lo[:-1]) | (hi[1:] != hi[:-1])
    lo, hi, hours = lo[first], hi[first], hours[first]
    pos = np.zeros(n, dtype=np.int64)
    pos[node[::-1]] = np.arange(len(node))[::-1]
    lon, lat = coords[pos, 0], coords[pos, 1]
    info = {"segments": int(keep.sum()), "nodes": n, "edges": len(lo)}
    return (lo, hi, hours, n), lon, lat, info


def travel_times(
    g: tuple[np.ndarray, np.ndarray, np.ndarray, int],
    lon: np.ndarray,
    lat: np.ndarray,
    towns: pa.Table,
    cells_lon: np.ndarray,
    cells_lat: np.ndarray,
    lat0: float,
) -> dict[str, np.ndarray]:
    lo, hi, hours, n = g
    xy = _km_xy(lon, lat, lat0)
    tree = cKDTree(xy)
    tlon = np.asarray(towns.column("lon").to_pylist(), dtype=float)
    tlat = np.asarray(towns.column("lat").to_pylist(), dtype=float)
    tpop = np.asarray(towns.column("population").to_pylist(), dtype=float)
    d_t, i_t = tree.query(_km_xy(tlon, tlat, lat0), k=1)
    cxy = _km_xy(cells_lon, cells_lat, lat0)
    d_c, i_c = tree.query(cxy, k=KNN)
    out: dict[str, np.ndarray] = {"access_km": d_c[:, 0]}
    for thr in THRESHOLDS:
        src = np.flatnonzero(tpop >= thr)
        # a super-source joined to each town's node by the walk from the town's centre;
        # several towns on one node keep the shortest walk
        tn, tw = i_t[src], d_t[src] / WALK_KMH + 1e-9
        o = np.lexsort((tw, tn))
        tn, tw = tn[o], tw[o]
        f = np.ones(len(tn), dtype=bool)
        f[1:] = tn[1:] != tn[:-1]
        tn, tw = tn[f], tw[f]
        rows = np.concatenate([lo, hi, np.full(len(tn), n)])
        cols = np.concatenate([hi, lo, tn])
        data = np.concatenate([hours, hours, tw])
        m = coo_matrix((data, (rows, cols)), shape=(n + 1, n + 1)).tocsr()
        dist = dijkstra(m, directed=True, indices=n)
        cand = dist[i_c] + d_c / WALK_KMH
        out[f"tt_{thr // 1000}k_h"] = np.min(cand, axis=1)
    return out


def country_cells(border: Any) -> list[str]:
    geo = shapely.geometry.mapping(border)
    polys = geo["coordinates"] if geo["type"] == "MultiPolygon" else [geo["coordinates"]]
    out: set[str] = set()
    for poly in polys:
        outer = [(y, x) for x, y in poly[0]]
        holes = [[(y, x) for x, y in ring] for ring in poly[1:]]
        out |= set(h3.polygon_to_cells(h3.LatLngPoly(outer, *holes), H3_RES))
    return sorted(out)


def ccg_masses(
    files: dict[str, bytes], cells_lon: np.ndarray, cells_lat: np.ndarray, lat0: float
) -> dict[str, np.ndarray]:
    out: dict[str, np.ndarray] = {}
    cxy = _km_xy(cells_lon, cells_lat, lat0)
    for g in GROUPS:
        t = pq.read_table(io.BytesIO(files[g]), columns=["h3_id", "y_total_var"])
        ids = t.column("h3_id").to_pylist()
        val = np.asarray(t.column("y_total_var").to_pylist(), dtype=float)
        ll = np.array([h3.cell_to_latlng(i) for i in ids])
        tree = cKDTree(_km_xy(ll[:, 1], ll[:, 0], lat0))
        for r in MASS_RADII_KM:
            hits = tree.query_ball_point(cxy, r=float(r))
            out[f"mass_{g.lower()}_{r}km"] = np.array([val[h].sum() if h else 0.0 for h in hits])
    return out


def zenodo_file(record: int, name: str) -> bytes:
    url = f"https://zenodo.org/records/{record}/files/{name}?download=1"
    with httpx.Client(follow_redirects=True, timeout=600) as c:
        r = c.get(url)
        r.raise_for_status()
        return r.content


def ccg_files(iso3: str) -> dict[str, bytes]:
    z = zipfile.ZipFile(io.BytesIO(zenodo_file(CCG_RECORD, "data.zip")))
    return {g: z.read(f"data/{iso3}_{g}_output.parquet") for g in GROUPS}


def afts_ports(bounds: tuple[float, float, float, float]) -> pa.Table:
    rows: dict[str, list[Any]] = {
        "id": [],
        "name": [],
        "infra": [],
        "waterbody": [],
        "lon": [],
        "lat": [],
        "source": [],
    }
    for layer, fname in (
        ("maritime", "africa_maritime_network.gpkg"),
        ("inland", "africa_iww_network.gpkg"),
    ):
        tmp = Path(f"/tmp/afts_{layer}.gpkg")
        tmp.write_bytes(zenodo_file(AFTS_RECORD, fname))
        con = sqlite3.connect(tmp)
        cols = [r[1] for r in con.execute('pragma table_info("nodes")')]
        srs = con.execute(
            "select srs_id from gpkg_geometry_columns where table_name = 'nodes'"
        ).fetchone()[0]
        from gisele.core.geometry import transformer

        to_ll = transformer(f"EPSG:{srs}", "EPSG:4326")
        wb = "waterbody" if "waterbody" in cols else "NULL"
        for fid, name, infra, water, blob in con.execute(
            f"select id, name, infra, {wb}, geom from nodes"
        ):
            # a GeoPackage blob: an 8-byte header, the envelope, then WKB
            flags = blob[3]
            env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(flags >> 1) & 0x07]
            geom = shapely.from_wkb(bytes(blob[8 + env :]))
            pt = shapely.Point(shapely.get_coordinates(geom)[0])
            if srs != 4326:  # the maritime layer is in World Mercator
                x_, y_ = to_ll.transform(pt.x, pt.y)
                pt = shapely.Point(x_, y_)
            if not (bounds[0] <= pt.x <= bounds[2] and bounds[1] <= pt.y <= bounds[3]):
                continue
            rows["id"].append(str(fid))
            rows["name"].append(name)
            rows["infra"].append(infra)
            rows["waterbody"].append(water)
            rows["lon"].append(round(pt.x, 6))
            rows["lat"].append(round(pt.y, 6))
            rows["source"].append(f"AfTS-Db {layer}")
        con.close()
        tmp.unlink()
    return pa.table(rows)


def build(
    iso3: str, segments_path: Path, dre_path: Path, border: Any, out: Path, log: Any = print
) -> dict[str, Any]:
    t0 = time.perf_counter()
    out.mkdir(parents=True, exist_ok=True)
    dre = pq.read_table(
        dre_path,
        columns=[
            "geohash",
            "village_name",
            "population",
            "lon",
            "lat",
            "num_buildings",
            "hull_area",
        ],
    )
    pop = np.nan_to_num(np.asarray(dre.column("population").to_pylist(), dtype=float))
    towns = dre.filter(pa.array(pop >= THRESHOLDS[0])).select(
        ["geohash", "village_name", "population", "lon", "lat"]
    )
    pq.write_table(towns, out / "towns.parquet", compression="zstd")
    log(f"{towns.num_rows} towns of 10,000 or more ({time.perf_counter() - t0:.0f} s)")

    seg = pq.read_table(segments_path, columns=["geometry", "subtype", "class", "surface"])
    g, lon, lat, info = road_graph(seg)
    del seg
    log(f"road graph {info} ({time.perf_counter() - t0:.0f} s, peak {peak_mb():.0f} MB)")

    cells = country_cells(border)
    ll = np.array([h3.cell_to_latlng(c) for c in cells])
    clat, clon = ll[:, 0], ll[:, 1]
    lat0 = float(np.mean(clat))
    log(f"{len(cells)} H3 res-{H3_RES} cells")
    tt = travel_times(g, lon, lat, towns, clon, clat, lat0)
    log(f"travel times ({time.perf_counter() - t0:.0f} s, peak {peak_mb():.0f} MB)")
    masses = ccg_masses(ccg_files(iso3), clon, clat, lat0)
    cols: dict[str, Any] = {"h3": cells, "lon": np.round(clon, 6), "lat": np.round(clat, 6)}
    cols.update({k: np.round(v, 4).astype(np.float32) for k, v in tt.items()})
    cols.update({k: np.round(v, 3).astype(np.float64) for k, v in masses.items()})
    pq.write_table(pa.table(cols), out / "cells.parquet", compression="zstd")

    # national references at the DRE settlements
    dlon = np.asarray(dre.column("lon").to_pylist(), dtype=float)
    dlat = np.asarray(dre.column("lat").to_pylist(), dtype=float)
    ctree = cKDTree(_km_xy(clon, clat, lat0))
    _, near = ctree.query(_km_xy(dlon, dlat, lat0), k=1)
    norms: dict[str, Any] = {
        "version": VERSION,
        "iso3": iso3,
        "source": "DRE Atlas settlements of the country",
    }
    for k in masses:
        v = masses[k][near]
        norms[f"{k}.p50"] = float(np.percentile(v, 50))
        norms[f"{k}.p95"] = float(np.percentile(v, 95))
    nb = np.nan_to_num(np.asarray(dre.column("num_buildings").to_pylist(), dtype=float))
    area = np.nan_to_num(np.asarray(dre.column("hull_area").to_pylist(), dtype=float))
    rural = (pop < THRESHOLDS[0]) & (area > 0)
    dens = nb[rural] / area[rural]
    norms["building_density.unit"] = "buildings per unit of the DRE hull_area"
    norms["building_density.quantiles"] = [float(q) for q in np.percentile(dens, np.arange(0, 101))]
    (out / "norms.json").write_text(json.dumps(norms, indent=1, sort_keys=True))

    xmin, ymin, xmax, ymax = border.bounds
    ports = afts_ports((xmin - 0.5, ymin - 0.5, xmax + 0.5, ymax + 0.5))
    pq.write_table(ports, out / "ports.parquet", compression="zstd")
    log(f"{ports.num_rows} AfTS ports and docking sites")
    return {
        "towns": towns.num_rows,
        "cells": len(cells),
        "graph": info,
        "ports": ports.num_rows,
        "seconds": round(time.perf_counter() - t0, 1),
        "peak_mb": round(peak_mb(), 0),
    }


def publish_tables(store: Any) -> list[str]:  # pragma: no cover - a batch job
    """Productive use v2's tables (catalogue, criteria, calendar...) into its own catalogue
    (`catalogue-productive-v2/`), never the shared one a default run reads."""
    import hashlib

    from gisele.data import adapters, layout
    from gisele.data.catalogue import Catalogue, CatalogueEntry, now_iso
    from gisele.data.sources import source

    cat = Catalogue.load(store, prefix=layout.PRODUCTIVE_V2_CATALOGUE)
    entries = []
    for t in adapters.PRODUCTIVE_V2_TABLES:
        body = t.package_text().encode("utf-8")
        key = layout.table(t.id, t.version, t.filename)
        store.put_bytes(key, body, "text/csv")
        src = source(t.id)
        e = CatalogueEntry(
            dataset_id=t.id,
            version=t.version,
            iso3=None,
            released=t.version,
            retrieved=now_iso(),
            mode=src.mode,
            uri=store.uri(key),
            format="csv",
            licence=src.licence,
            attribution=src.attribution,
            checksum="sha256:" + hashlib.sha256(body).hexdigest(),
            size_bytes=len(body),
            notes=src.title,
        )
        cat.add(e)
        entries.append(e)
    cat.publish(store, entries, prefix=layout.PRODUCTIVE_V2_CATALOGUE)
    return [f"{e.dataset_id}@{e.version}" for e in entries]


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - a batch job
    from gisele.data import layout
    from gisele.data.catalogue import Catalogue
    from gisele.data.mirror.common import entry_for, upload
    from gisele.data.storage import public_store

    ap = argparse.ArgumentParser()
    ap.add_argument("iso3")
    ap.add_argument("--work", default="/tmp/gisele-productive-v2")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--tables", action="store_true", help="publish only v2's tables")
    args = ap.parse_args(argv)
    store = public_store()
    if store is None:
        print("no public bucket configured")
        return 1
    if args.tables:
        print(publish_tables(store))
        return 0
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    cat = Catalogue.load(store)  # the shared catalogue, read only for the inputs
    v2cat = Catalogue.load(store, prefix=layout.PRODUCTIVE_V2_CATALOGUE)
    paths = {}
    from gisele.data.adapters import _key_of

    for ds, fname in (
        ("overture-segments", "segments.parquet"),
        ("dre-atlas-settlements", "settlements.parquet"),
        ("overture-division-areas", "country.parquet"),
    ):
        e = next(
            x
            for x in cat.entries
            if x.dataset_id == ds and x.iso3 == args.iso3 and not x.superseded_by
        )
        key = _key_of(store, e.uri).rsplit("/", 1)[0] + "/" + fname
        p = work / f"{ds}-{fname}"
        if not p.exists():
            p.write_bytes(store.get_bytes(key))
        paths[ds] = p
    border_t = pq.read_table(paths["overture-division-areas"])
    border = shapely.union_all(shapely.from_wkb(border_t.column("geometry").to_pylist()))
    out = work / "out"
    stats = build(
        args.iso3, paths["overture-segments"], paths["dre-atlas-settlements"], border, out
    )
    print(json.dumps(stats, indent=1))
    if args.publish:
        entries = []
        for fname, fmt in (
            ("cells.parquet", "parquet"),
            ("towns.parquet", "parquet"),
            ("ports.parquet", "parquet"),
            ("norms.json", "json"),
        ):
            key = layout.extract(args.iso3, "productive-cells", VERSION, fname)
            upload(
                store,
                key,
                out / fname,
                "application/octet-stream" if fmt == "parquet" else "application/json",
            )
            print("uploaded", key)
        key = layout.extract(args.iso3, "productive-cells", VERSION, "cells.parquet")
        entries.append(
            entry_for(
                "productive-cells",
                VERSION,
                args.iso3,
                store,
                key,
                out / "cells.parquet",
                "parquet",
                "EPSG:4326",
                border.bounds,
                notes="with towns.parquet, ports.parquet and norms.json beside it",
                extra={
                    "speeds_kmh": SPEED_KMH,
                    "unpaved_factor": UNPAVED_FACTOR,
                    "walk_kmh": WALK_KMH,
                    "stats": stats,
                },
            )
        )
        files = ccg_files(args.iso3)
        for g, body in files.items():
            p = work / f"ccg_{g}.parquet"
            p.write_bytes(body)
            key = layout.extract(
                args.iso3,
                "ccg-economic-activity",
                f"zenodo-{CCG_RECORD}",
                f"{args.iso3}_{g}_output.parquet",
            )
            upload(store, key, p, "application/octet-stream")
            if g == GROUPS[0]:
                entries.append(
                    entry_for(
                        "ccg-economic-activity",
                        f"zenodo-{CCG_RECORD}",
                        args.iso3,
                        store,
                        key,
                        p,
                        "parquet",
                        "EPSG:4326",
                        border.bounds,
                        released="2026-03-31",
                        notes="pre-release; the country's three sector-group files side by side",
                    )
                )
        key = layout.extract(args.iso3, "afts-ports", f"zenodo-{AFTS_RECORD}", "ports.parquet")
        upload(store, key, out / "ports.parquet", "application/octet-stream")
        entries.append(
            entry_for(
                "afts-ports",
                f"zenodo-{AFTS_RECORD}",
                args.iso3,
                store,
                key,
                out / "ports.parquet",
                "parquet",
                "EPSG:4326",
                border.bounds,
                released="2025-12-10",
                notes="maritime and inland port nodes within half a degree of the country",
            )
        )
        for e in entries:
            v2cat.add(e)
        v2cat.publish(store, entries, prefix=layout.PRODUCTIVE_V2_CATALOGUE)
        print("catalogue updated:", [f"{e.dataset_id}@{e.version}" for e in entries])
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
