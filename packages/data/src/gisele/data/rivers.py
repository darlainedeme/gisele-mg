"""The river reaches near a site, with RiverATLAS's discharge (its first part). The reaches reading
reads it, keyed only with `block5.hydro_option` on, outside the catalogue digest every run keys on.

The two tables are private (HydroSHEDS v1 licence: never distributed as a stand-alone product), so
they are read from the private store the point cache sits in, never from the public bucket:

- HydroRIVERS v1.0, cut to the country with its geometry (`mirror/hydrorivers.py`);
- RiverATLAS v1.0's discharge (H01) and gradient (P03) columns, the same reaches in the same order,
  with no geometry (`mirror/riveratlas.py`).

Each file is checked against the sha256 its manifest records, and the two are joined row by
row only when their reach IDs agree exactly. A country without a cut, a missing store or a
file that fails its check is unavailable, with the reason, never an empty river network.
"""

from __future__ import annotations

import hashlib
import io
import json
import threading
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import shapely

from gisele.core.types import Artefact, FeatureSet, Mode, Status
from gisele.data import layout
from gisele.data.adapters import DataContext, provenance

VERSION = "v10"
HYDRORIVERS = "hydrorivers"
RIVERATLAS = "riveratlas"
DATASETS = (HYDRORIVERS, RIVERATLAS)
# the columns a reader of reaches needs, from each table
REACH_COLUMNS = (
    "HYRIV_ID",
    "NEXT_DOWN",
    "MAIN_RIV",
    "LENGTH_KM",
    "UPLAND_SKM",
    "ORD_STRA",
    "DIS_AV_CMS",
)
ATLAS_COLUMNS = ("dis_m3_pyr", "dis_m3_pmn", "dis_m3_pmx", "sgr_dk_rav")


def key(dataset: str, iso3: str, filename: str) -> str:
    """Where the mirrors wrote each file (`mirror/hydrorivers.private_key`,
    `mirror/riveratlas.private_key`)."""
    return f"{layout.CACHE}/sources/{dataset}/{iso3.upper()}/{VERSION}/{filename}"


@dataclass(frozen=True)
class Network:
    """A country's reaches, both tables joined, with a spatial index for the box query."""

    iso3: str
    reaches: FeatureSet
    checksums: dict[str, str]
    tree: Any


_MEMO: dict[tuple[str, str, str], Network] = {}
_LOCK = threading.Lock()


class Unavailable(Exception):
    """The country's river tables can't be read; the message says why."""


def _read(store: Any, k: str) -> bytes:
    try:
        return bytes(store.get_bytes(k))
    except Exception as exc:  # the store's own not-found or a network error, said plainly
        raise Unavailable(
            f"{k} could not be read from the private store ({type(exc).__name__})"
        ) from exc


def _manifest(store: Any, dataset: str, iso3: str) -> str:
    """The sha256 the mirror recorded for the country's file, after checking its version."""
    manifest = json.loads(_read(store, key(dataset, iso3, "manifest.json")))
    if manifest.get("version") != VERSION:
        raise Unavailable(f"{dataset} for {iso3}: version {manifest.get('version')}, not {VERSION}")
    want = str(manifest.get("sha256", ""))
    if not want:
        raise Unavailable(f"{dataset} for {iso3}: the manifest records no sha256")
    return want


def _table(store: Any, dataset: str, iso3: str, want: str) -> Any:
    body = _read(store, key(dataset, iso3, f"{dataset}.parquet"))
    got = hashlib.sha256(body).hexdigest()
    if got != want:
        raise Unavailable(
            f"{dataset} for {iso3}: the file's sha256 starts {got[:12]}, its manifest's "
            f"{want[:12]}; not read"
        )
    return pq.read_table(io.BytesIO(body))


def network(ctx: DataContext, iso3: str) -> Network:
    """The country's joined reaches. The two manifests are read each time, the tables only
    when their checksums are not already in memory."""
    store = ctx.point_cache.store if ctx.point_cache is not None else None
    if store is None:
        raise Unavailable("no private store in this profile, so no river tables")
    if not iso3:
        raise Unavailable("the site has no country, so no river tables")
    iso3 = iso3.upper()
    sha_r = _manifest(store, HYDRORIVERS, iso3)
    sha_a = _manifest(store, RIVERATLAS, iso3)
    memo = (iso3, sha_r, sha_a)
    with _LOCK:
        hit = _MEMO.get(memo)
    if hit is not None:
        return hit
    rivers = _table(store, HYDRORIVERS, iso3, sha_r)
    atlas = _table(store, RIVERATLAS, iso3, sha_a)
    ids_r = rivers.column("HYRIV_ID").to_numpy(zero_copy_only=False).astype(np.int64)
    ids_a = atlas.column("HYRIV_ID").to_numpy(zero_copy_only=False).astype(np.int64)
    if ids_r.shape != ids_a.shape or not np.array_equal(ids_r, ids_a):
        raise Unavailable(
            f"{iso3}: HydroRIVERS and RiverATLAS do not list the same reaches in one order"
        )
    geoms = shapely.from_wkb(rivers.column("geometry").to_numpy(zero_copy_only=False))
    cols: dict[str, np.ndarray] = {}
    for c in REACH_COLUMNS:
        cols[c] = rivers.column(c).to_numpy(zero_copy_only=False)
    for c in ATLAS_COLUMNS:
        cols[c] = atlas.column(c).to_numpy(zero_copy_only=False).astype(np.float64)
    cols["HYRIV_ID"] = ids_r
    fs = FeatureSet(geometry=np.asarray(geoms, dtype=object), columns=cols)
    net = Network(
        iso3=iso3,
        reaches=fs,
        checksums={HYDRORIVERS: sha_r, RIVERATLAS: sha_a},
        tree=shapely.STRtree(fs.geometry),
    )
    with _LOCK:
        _MEMO[memo] = net
    return net


def reaches_in(
    ctx: DataContext, iso3: str, bounds: tuple[float, float, float, float]
) -> Artefact[FeatureSet | None]:
    """The reaches whose line meets `bounds` (west, south, east, north, degrees), both tables'
    columns joined, with a provenance line per table; unavailable with the reason when the
    tables can't be read."""
    try:
        net = network(ctx, iso3)
    except Unavailable as exc:
        return Artefact(payload=None, provenance=(), status=Status.UNAVAILABLE, note=str(exc))
    hits = net.tree.query(shapely.box(*bounds), predicate="intersects")
    picked = net.reaches.take(np.sort(np.asarray(hits, dtype=np.int64)))
    prov = tuple(
        provenance(
            ds,
            VERSION,
            Mode.MIRROR,
            key(ds, net.iso3, f"{ds}.parquet"),
            note="read from the private store only (HydroSHEDS v1 licence: never a "
            "stand-alone product)",
            checksum=f"sha256:{net.checksums[ds]}",
        )
        for ds in DATASETS
    )
    return Artefact(payload=picked, provenance=prov)


def digest(ctx: DataContext, iso3: str) -> str | None:
    """What a run reading the reaches keys on: the two tables' checksums and version, or None
    when they can't be read (the reading then says not evaluated)."""
    try:
        net = network(ctx, iso3)
    except Unavailable:
        return None
    parts = [f"{ds}@{VERSION}:{net.checksums[ds]}" for ds in DATASETS]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()
