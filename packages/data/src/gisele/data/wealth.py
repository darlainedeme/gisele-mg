"""The relative wealth index, the national tile table and the consumption tables.

- The relative wealth index (Meta, Chi et al. 2022) is CC BY-NC 4.0: fine for research, never
  in the public bucket. It is read live from HDX, checked against its hash, and cached in the
  private store (the private bucket hosted, ~/.gisele locally), so the keyless path holds.
- The national tile table counts, for every zoom-14 tile (the index's 2.4 km cells), the
  residential buildings and households the precompute holds, and the rural ones (GHSL SMOD 13
  or below at the building). It is built once per precompute version from the precompute and
  the SMOD mirror, holds nothing of the index, and lives in the public bucket.
- For a site, `site_inputs` ranks each building's footprint among every residential building
  of its tile, inside the polygon or not, by the precomputed classes.

The arithmetic is `gisele.core.wealth`'s; this module only reads and assembles.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import httpx
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from gisele.core import wealth as cw
from gisele.core.types import Artefact, FeatureSet, Mode, Provenance, Status
from gisele.data import adapters, layout
from gisele.data.adapters import MEMO, DataContext, TableAdapter, provenance
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.reads import read_or_fail

RWI_ID = "meta-rwi"
# HDX's per-country files of the Relative Wealth Index (dataset relative-wealth-index), each
# with the date HDX gives the file and its sha256 as read on 29 Sept 2026
RWI_FILES: dict[str, tuple[str, str, str]] = {
    "MOZ": (
        "2021-04-08",
        "https://data.humdata.org/dataset/76f2a2ea-ba50-40f5-b79c-db95d668b843/resource/"
        "d158da8d-b80c-4dac-a3f5-90d8344d36a4/download/moz_relative_wealth_index.csv",
        "7ee3e55fe1992e7f739faae0da774c7528e7c73cca03b9715b2e8ba0944b8e7c",
    ),
    "NGA": (
        "2021-04-08",
        "https://data.humdata.org/dataset/76f2a2ea-ba50-40f5-b79c-db95d668b843/resource/"
        "b112d3f9-7a9d-4798-b27d-a505219186aa/download/nga_relative_wealth_index.csv",
        "7a694a10122432a29a7ee68ae29df3adae72b735714a6b0cf269173471cb126a",
    ),
    "UGA": (
        "2021-04-08",
        "https://data.humdata.org/dataset/76f2a2ea-ba50-40f5-b79c-db95d668b843/resource/"
        "ae47ca7e-de1b-40f5-8b30-81ba30bed89b/download/uga_relative_wealth_index.csv",
        "b46a31c185993fa137e4b1fcddda5a26240ae1b677862efacc8e01144c9997f4",
    ),
    "RWA": (
        "2021-04-08",
        "https://data.humdata.org/dataset/76f2a2ea-ba50-40f5-b79c-db95d668b843/resource/"
        "254e5daf-1ab0-47db-b40d-4abc2476e4ab/download/rwa_relative_wealth_index.csv",
        "c3a01a2d497754a013377238c7e64ce7a8b0e2a5dbcd3c58cccd6353e4ac8009",
    ),
    "KEN": (
        "2021-04-08",
        "https://data.humdata.org/dataset/76f2a2ea-ba50-40f5-b79c-db95d668b843/resource/"
        "15d09fc4-8d0e-46f4-8a6b-c7580f9387b8/download/ken_relative_wealth_index.csv",
        "3b7c9b3d6c79dcd4b490b87ec6755a387798e048241a47dad5d3d9522c5294e4",
    ),
}
TILES_ID = "tile-households-z14"
TILES_CODE = "tiles/1"
RURAL_SMOD_MAX = 13  # GHSL SMOD: 10 water, 11 to 13 rural, 21 and above urban


# ------------------------------------------------------------------ the project's tables

PIP_QUANTILES = adapters.PIP_QUANTILES
INCOME_PRICES = adapters.INCOME_PRICES
HOUSEHOLD_SIZE = adapters.HOUSEHOLD_SIZE


def _rows(table: TableAdapter, ctx: DataContext | None) -> tuple[list[dict[str, str]], Provenance]:
    text, prov = table.text(ctx)
    return list(csv.DictReader(io.StringIO(text))), prov


def consumption_distribution(
    ctx: DataContext | None, iso3: str, fx_per_usd: float, currency: str
) -> Artefact[cw.ConsumptionDistribution | None]:
    rows, prov_q = _rows(PIP_QUANTILES, ctx)
    prices, prov_p = _rows(INCOME_PRICES, ctx)
    mine = [r for r in rows if r["iso3"] == iso3.upper()]
    price = next((r for r in prices if r["iso3"] == iso3.upper()), None)
    if not mine or price is None:
        return Artefact(
            payload=None,
            provenance=(prov_q, prov_p),
            status=Status.UNAVAILABLE,
            note=f"no consumption distribution for {iso3} in pip-quantiles@{PIP_QUANTILES.version}",
        )
    mine.sort(key=lambda r: float(r["p"]))
    first = mine[0]
    dist = cw.ConsumptionDistribution(
        iso3=iso3.upper(),
        p=np.array([float(r["p"]) for r in mine]),
        ppp_day=np.array([float(r["usd_2017ppp_day"]) for r in mine]),
        ppp_lcu_per_usd=float(price["ppp_lcu_per_usd_2017"]),
        cpi_ratio=float(price["cpi_latest"]) / float(price["cpi_2017"]),
        price_year=int(price["cpi_latest_year"]),
        fx_per_usd=fx_per_usd,
        currency=currency,
        survey=f"{first['survey']} {first['survey_year']} (PIP {first['pip_release']}, "
        f"{first['ppp_version']} PPP, {first['welfare_type']} per person)",
        note=price.get("note", ""),
    )
    return Artefact(payload=dist, provenance=(prov_q, prov_p))


def _norm(name: str) -> str:
    import unicodedata

    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    for word in ("provincia de ", "province of ", "provincia ", " province", "cidade de "):
        s = s.replace(word, "")
    return " ".join(s.replace("-", " ").split())


def household_size(
    ctx: DataContext | None, iso3: str, province: str | None, rural: bool | None
) -> Artefact[cw.HouseholdSize | None]:
    """The survey's household size for the site's province, else its residence, else the
    country's."""
    rows, prov = _rows(HOUSEHOLD_SIZE, ctx)
    mine = [r for r in rows if r["iso3"] == iso3.upper()]

    def pick(level: str, label: str | None) -> dict[str, str] | None:
        for r in mine:
            if r["level"] == level and (label is None or _norm(r["label"]) == _norm(label)):
                return r
        return None

    row = None
    if province:
        row = pick("region", province)
        if row is None and _norm(province) == "maputo":
            row = pick("region", "Maputo Provincia")
    if row is None and rural is not None:
        row = pick("residence", "Rural" if rural else "Urban")
    if row is None:
        row = pick("national", None)
    if row is None:
        return Artefact(
            payload=None, provenance=(prov,), status=Status.UNAVAILABLE, note="no survey row"
        )
    shares = [float(row[f"share_{k}"]) for k in ("1", "2", "3", "4", "5", "6", "7", "8", "9plus")]
    total = sum(shares)
    size = cw.HouseholdSize(
        mean=float(row["mean"]),
        shares=tuple(s / total for s in shares),
        label=row["label"],
        source=f"{row['survey']} ({row['source']})",
    )
    return Artefact(payload=size, provenance=(prov,))


# ------------------------------------------------------------------ the relative wealth index


@dataclass(frozen=True)
class RwiTable:
    x: np.ndarray
    y: np.ndarray
    key: np.ndarray
    rwi: np.ndarray
    err: np.ndarray
    version: str


def _parse_rwi(body: bytes, version: str) -> RwiTable:
    rows = list(csv.DictReader(io.StringIO(body.decode("utf-8"))))
    lat = np.array([float(r["latitude"]) for r in rows])
    lon = np.array([float(r["longitude"]) for r in rows])
    x, y = cw.tile_xy(lon, lat)
    return RwiTable(
        x=x,
        y=y,
        key=cw.tile_key(x, y),
        rwi=np.array([float(r["rwi"]) for r in rows]),
        err=np.array([float(r["error"]) for r in rows]),
        version=version,
    )


def read_rwi(ctx: DataContext, iso3: str) -> Artefact[RwiTable | None]:
    """The index for a country: the private cache, else HDX, checked against its hash."""
    iso3 = iso3.upper()
    entry = ctx.entry(RWI_ID, iso3)
    if entry is None:
        return Artefact(
            payload=None,
            provenance=(),
            status=Status.UNAVAILABLE,
            note=f"no relative wealth index registered for {iso3} (gisele wealth register-rwi)",
        )
    version, url = entry.version, entry.uri
    sha = (entry.checksum or "").removeprefix("sha256:")
    prov = provenance(
        RWI_ID,
        version,
        Mode.CLOUD,
        url,
        note="read from HDX and cached privately, never in the public bucket (CC BY-NC 4.0: "
        "fine for research, not for commercial use)",
        checksum=f"sha256:{sha}",
    )

    def load() -> RwiTable:
        store = ctx.point_cache.store if ctx.point_cache is not None else None
        key = rwi_cache_key(iso3, version)
        body: bytes | None = None
        if store is not None:
            try:
                body = store.get_bytes(key)
            except Exception:
                body = None
        if body is None or hashlib.sha256(body).hexdigest() != sha:
            resp = httpx.get(url, timeout=120, follow_redirects=True)
            resp.raise_for_status()
            body = resp.content
            if resp.status_code != 200 or not body:
                raise RuntimeError(
                    f"HDX did not serve the index file for {iso3} (HTTP {resp.status_code}, "
                    f"{len(body)} bytes); the private cache is the copy of record: seed it "
                    f"with `gisele wealth cache-rwi --country {iso3} --file <csv>`"
                )
            got = hashlib.sha256(body).hexdigest()
            if got != sha:
                raise RuntimeError(f"the index file for {iso3} changed on HDX: sha256 {got[:12]}")
            if store is not None:
                with contextlib.suppress(Exception):
                    store.put_bytes(key, body, "text/csv")
        return _parse_rwi(body, version)

    # registered for the country, so a failed read (HDX down, or its file changed under the
    # registered hash) fails the run, naming the index
    table = read_or_fail(
        f"the relative wealth index {iso3} {version}",
        lambda: MEMO.get((RWI_ID, iso3, version), load),
    )
    ctx.ledger.record(prov)
    return Artefact(payload=table, provenance=(prov,))


def rwi_cache_key(iso3: str, version: str) -> str:
    """Where the index's file is kept in the private bucket, never the public one."""
    return f"{layout.CACHE}/sources/{RWI_ID}/{iso3.upper()}/{version}.csv"


def cache_rwi(store: Any, iso3: str, body: bytes) -> str:
    """Put a copy of a country's index file in the private cache, the copy of record `read_rwi`
    reads before HDX, after checking it against the registered hash (`RWI_FILES`). For a file HDX no
    longer serves to automated clients."""
    version, _url, sha = RWI_FILES[iso3.upper()]
    got = hashlib.sha256(body).hexdigest()
    if got != sha:
        raise ValueError(
            f"this file is not the registered index for {iso3.upper()}: sha256 {got[:12]}, "
            f"registered {sha[:12]}"
        )
    key = rwi_cache_key(iso3, version)
    store.put_bytes(key, body, "text/csv")
    return key


# ------------------------------------------------------------------ the national tile table


def register_rwi(iso3: str) -> Any:
    """The index's catalogue entry: its HDX link, version, hash and licence, and no data in
    the public bucket (CC BY-NC 4.0). The entry puts the version in every run's dataset
    snapshot, so a new file re-keys the runs that read it."""
    from gisele.data.catalogue import CatalogueEntry, now_iso
    from gisele.data.sources import source

    version, url, sha = RWI_FILES[iso3.upper()]
    src = source(RWI_ID)
    return CatalogueEntry(
        dataset_id=RWI_ID,
        version=version,
        iso3=iso3.upper(),
        released=version,
        retrieved=now_iso(),
        mode=Mode.CLOUD,
        uri=url,
        format="csv",
        crs="EPSG:4326",
        bbox=COUNTRY_BOUNDS[iso3.upper()],
        licence=src.licence,
        attribution=src.attribution,
        checksum=f"sha256:{sha}",
        size_bytes=None,
        notes="read live from HDX and cached privately, never mirrored to the public bucket "
        "(CC BY-NC 4.0: fine for research, not for commercial use)",
    )


def tiles_version() -> str:
    from gisele.data.precompute import PRECOMPUTE_VERSION
    from gisele.data.sources import GHSL_SMOD_VERSION

    return f"v2-{PRECOMPUTE_VERSION}-smod-{GHSL_SMOD_VERSION}"


def _smod_sampler(ctx: DataContext, iso3: str) -> Callable[[np.ndarray, np.ndarray], np.ndarray]:
    x0, y0, x1, y1 = COUNTRY_BOUNDS[iso3]
    win = adapters.GHSL.fetch_bounds(ctx, (x0 - 0.1, y0 - 0.1, x1 + 0.1, y1 + 0.1), iso3).payload
    a, _b, c, _d, e, f = win.transform[:6]
    data = win.data

    def sample(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        col = np.floor((lon - c) / a).astype(np.int64)
        row = np.floor((lat - f) / e).astype(np.int64)
        ok = (row >= 0) & (row < data.shape[0]) & (col >= 0) & (col < data.shape[1])
        out = np.full(len(lon), 11, dtype=np.int64)  # outside the window: very low density rural
        out[ok] = data[row[ok], col[ok]]
        return out

    return sample


class _Sums:
    """Running sums of named columns by tile key."""

    def __init__(self, names: tuple[str, ...]) -> None:
        self.names = names
        self.data: dict[int, list[float]] = {}

    def add(self, keys: np.ndarray, **cols: np.ndarray) -> None:
        if not len(keys):
            return
        uk, inv = np.unique(keys, return_inverse=True)
        sums = [np.bincount(inv, weights=cols[n], minlength=len(uk)) for n in self.names]
        for i, t in enumerate(uk.tolist()):
            row = self.data.setdefault(t, [0.0] * len(self.names))
            for j in range(len(self.names)):
                row[j] += float(sums[j][i])

    def column(self, tiles: list[int], name: str) -> list[float]:
        j = self.names.index(name)
        return [self.data.get(t, [0.0] * len(self.names))[j] for t in tiles]


def build_tiles(ctx: DataContext, iso3: str, log: Callable[[str], None] = print) -> dict[str, Any]:
    """Per zoom-14 tile over the whole country: WorldPop's persons and the rural ones (the
    precompute's cells, by their centre), the weights of the national wealth rank, since
    PIP's percentiles are per person and WorldPop's totals are the census's; and the
    precompute's residential buildings and households, all and rural, beside them. Rural is
    GHSL SMOD 13 or below. Into the public bucket."""
    from gisele.data.precompute import PRECOMPUTE_VERSION

    store = ctx.public
    if store is None:
        raise RuntimeError("no public bucket")
    root = f"{layout.PRECOMPUTE}/{iso3.upper()}/{PRECOMPUTE_VERSION}"
    b_keys = [k for k in store.list(f"{root}/buildings/") if k.endswith(".parquet")]
    c_keys = [k for k in store.list(f"{root}/cells/") if k.endswith(".parquet")]
    log(f"{len(b_keys)} building and {len(c_keys)} cell partitions under {root}")
    smod = _smod_sampler(ctx, iso3)
    started = time.perf_counter()
    people = _Sums(("persons", "rural_persons"))
    homes = _Sums(("buildings", "households", "rural_households"))

    def cells(key: str) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        t = pq.read_table(io.BytesIO(store.get_bytes(key)), columns=["lon", "lat", "population"])
        lon = np.asarray(t.column("lon").to_numpy(zero_copy_only=False), dtype=float)
        lat = np.asarray(t.column("lat").to_numpy(zero_copy_only=False), dtype=float)
        raw = t.column("population").to_numpy(zero_copy_only=False)
        pop = np.nan_to_num(np.asarray(raw, dtype=float))
        x, y = cw.tile_xy(lon, lat)
        rural = (smod(lon, lat) <= RURAL_SMOD_MAX).astype(float)
        return cw.tile_key(x, y), {"persons": pop, "rural_persons": pop * rural}

    def buildings(key: str) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        t = pq.read_table(
            io.BytesIO(store.get_bytes(key)), columns=["lon", "lat", "class", "households"]
        )
        klass = np.asarray(t.column("class").to_pylist(), dtype=object)
        hh = np.asarray(t.column("households").to_numpy(zero_copy_only=False), dtype=float)
        res = (klass == "residential") & (hh > 0)
        lon = np.asarray(t.column("lon").to_numpy(zero_copy_only=False), dtype=float)[res]
        lat = np.asarray(t.column("lat").to_numpy(zero_copy_only=False), dtype=float)[res]
        x, y = cw.tile_xy(lon, lat)
        rural = (smod(lon, lat) <= RURAL_SMOD_MAX).astype(float)
        return cw.tile_key(x, y), {
            "buildings": np.ones(int(res.sum())),
            "households": hh[res],
            "rural_households": hh[res] * rural,
        }

    with ThreadPoolExecutor(max_workers=16) as pool:
        for k, cols in pool.map(cells, c_keys):
            people.add(k, **cols)
        log(f"  cells done in {time.perf_counter() - started:.0f} s")
        for i, (k, cols) in enumerate(pool.map(buildings, b_keys), start=1):
            homes.add(k, **cols)
            if i % 500 == 0:
                log(f"  {i}/{len(b_keys)} building partitions")
    tiles = sorted(set(people.data) | set(homes.data))
    arr = np.array(tiles, dtype=np.int64)
    table = pa.table(
        {
            "tile_x": pa.array(arr >> 20, pa.int32()),
            "tile_y": pa.array(arr & ((1 << 20) - 1), pa.int32()),
            "persons": pa.array(people.column(tiles, "persons"), pa.float64()),
            "rural_persons": pa.array(people.column(tiles, "rural_persons"), pa.float64()),
            "buildings": pa.array(homes.column(tiles, "buildings"), pa.float64()),
            "households": pa.array(homes.column(tiles, "households"), pa.float64()),
            "rural_households": pa.array(homes.column(tiles, "rural_households"), pa.float64()),
        }
    )
    sink = io.BytesIO()
    pq.write_table(table, sink, compression="zstd")
    body = sink.getvalue()
    version = tiles_version()
    key = layout.extract(iso3, TILES_ID, version, "tiles.parquet")
    store.put_bytes(key, body, "application/vnd.apache.parquet")
    from gisele.data.catalogue import CatalogueEntry, now_iso
    from gisele.data.sources import source

    src = source(TILES_ID)
    entry = CatalogueEntry(
        dataset_id=TILES_ID,
        version=version,
        iso3=iso3.upper(),
        released=version,
        retrieved=now_iso(),
        mode=Mode.MIRROR,
        uri=store.uri(key),
        format="parquet",
        crs="EPSG:4326",
        bbox=COUNTRY_BOUNDS[iso3.upper()],
        licence=src.licence,
        attribution=src.attribution,
        checksum="sha256:" + hashlib.sha256(body).hexdigest(),
        size_bytes=len(body),
        notes=f"WorldPop persons (the precompute's cells) and residential buildings and "
        f"households (the precompute {PRECOMPUTE_VERSION}) per zoom-14 tile, all and rural by "
        "GHSL SMOD 13 or below",
    )
    persons = float(np.sum(people.column(tiles, "persons")))
    rural_p = float(np.sum(people.column(tiles, "rural_persons")))
    hh_total = float(np.sum(homes.column(tiles, "households")))
    log(
        f"{len(tiles):,} tiles: {persons:,.0f} persons ({rural_p / persons:.1%} rural), "
        f"{hh_total:,.0f} households in the twin, in {time.perf_counter() - started:.0f} s"
    )
    return {
        "entries": [entry.model_dump(mode="json")],
        "tiles": len(tiles),
        "persons": persons,
        "rural_person_share": rural_p / persons if persons else None,
        "twin_households": hh_total,
    }


@dataclass(frozen=True)
class TileTable:
    key: np.ndarray
    persons: np.ndarray
    rural_persons: np.ndarray
    households: np.ndarray
    buildings: np.ndarray
    version: str


def read_tiles(ctx: DataContext, iso3: str) -> Artefact[TileTable | None]:
    entry = ctx.entry(TILES_ID, iso3)
    if entry is None or ctx.public is None:
        return Artefact(
            payload=None,
            provenance=(),
            status=Status.UNAVAILABLE,
            note=f"no national tile table for {iso3} (gisele wealth tiles)",
        )
    prov = provenance(TILES_ID, entry.version, Mode.MIRROR, entry.uri, checksum=entry.checksum)
    store = ctx.public

    def load() -> TileTable:
        body = store.get_bytes(adapters._key_of(store, entry.uri))
        t = pq.read_table(io.BytesIO(body))
        x = t.column("tile_x").to_numpy().astype(np.int64)
        y = t.column("tile_y").to_numpy().astype(np.int64)
        return TileTable(
            key=cw.tile_key(x, y),
            persons=t.column("persons").to_numpy().astype(float),
            rural_persons=t.column("rural_persons").to_numpy().astype(float),
            households=t.column("households").to_numpy().astype(float),
            buildings=t.column("buildings").to_numpy().astype(float),
            version=entry.version,
        )

    table = MEMO.get((TILES_ID, iso3, entry.version), load)
    ctx.ledger.record(prov)
    return Artefact(payload=table, provenance=(prov,))


# ------------------------------------------------------------------ the national mixture


@dataclass(frozen=True)
class National:
    wealth: cw.NationalWealth
    rwi: dict[int, tuple[float, float, float]]  # tile key -> (index, error, p_cell)
    place: Callable[[np.ndarray], np.ndarray]  # an index value -> its weighted percentile
    covered_persons: float  # WorldPop's persons in tiles with an index value
    uncovered_persons: float  # and in tiles without one
    totals: dict[str, float]  # the country's persons (WorldPop), twin households, buildings
    rwi_version: str
    tiles_version: str


def national(rwi: RwiTable, tiles: TileTable, iso3: str) -> National:
    """The index's cells ranked by the persons in them (WorldPop, as PIP's percentiles are per
    person), and the persons' histogram, all and rural. Kept per country: every country's index and
    tiles carry the same version strings (2021-04-08 and the precompute's tiles version), so a key
    of the versions alone handed one country's table to the next country's sites in a warm
    process."""

    def build() -> National:
        weights = dict(zip(tiles.key.tolist(), tiles.persons.tolist(), strict=True))
        rural = dict(zip(tiles.key.tolist(), tiles.rural_persons.tolist(), strict=True))
        w = np.array([weights.get(k, 0.0) for k in rwi.key.tolist()])
        r = np.array([rural.get(k, 0.0) for k in rwi.key.tolist()])
        p_cell, place = cw.weighted_mid_percentile(rwi.rwi, w)
        m, w_all, w_rural = cw.national_histogram(p_cell, w, r)
        covered = float(w.sum())
        uncovered = float(tiles.persons.sum()) - covered
        return National(
            wealth=cw.NationalWealth(
                m=m,
                w_all=w_all,
                w_rural=w_rural,
                persons=covered,
                rural_persons=float(r.sum()),
                cells=int((w > 0).sum()),
                source=f"{RWI_ID}@{rwi.version}, {TILES_ID}@{tiles.version}",
            ),
            rwi={
                k: (float(a), float(b), float(c))
                for k, a, b, c in zip(rwi.key.tolist(), rwi.rwi, rwi.err, p_cell, strict=True)
            },
            place=place,
            covered_persons=covered,
            uncovered_persons=max(uncovered, 0.0),
            totals={
                "worldpop_persons": float(tiles.persons.sum()),
                "twin_households": float(tiles.households.sum()),
                "twin_residential_buildings": float(tiles.buildings.sum()),
            },
            rwi_version=rwi.version,
            tiles_version=tiles.version,
        )

    key = ("national-wealth", iso3.upper(), rwi.version, tiles.version)
    got: National = MEMO.get(key, build)
    return got


# ------------------------------------------------------------------ one site


def site_inputs(
    ctx: DataContext,
    iso3: str,
    site_buildings: FeatureSet,
    national_: National,
    run_tables: str | None = None,
) -> cw.SiteWealthInputs:
    """Each site building's cell and its footprint rank among every residential building of that
    cell, inside the polygon or not (precomputed classes): the cells' buildings are read from the
    precompute over the cells' union. Where the country has homesteads, each homestead's building
    also gets the homestead's rank, its roofed area among the kept homesteads whose head is in the
    cell.

    `run_tables` names the homestead tables the site's own homesteads come from where they are
    not the catalogue's (rule 2's and the census fill's, "h5"): each homestead also gets its rank
    among the cell's homesteads of those tables, so both sides are grouped the same way
    (`block1.wealth_rank_run_tables`, 15 Dec 2026)."""
    from gisele.data import homesteads
    from gisele.data.precompute import read_precomputed

    n = len(site_buildings)
    ids = site_buildings.column("id").astype(str) if n else np.empty(0, str)
    lon = site_buildings.column("lon").astype(float) if n else np.empty(0)
    lat = site_buildings.column("lat").astype(float) if n else np.empty(0)
    area = site_buildings.column("area_m2").astype(float) if n else np.empty(0)
    x, y = cw.tile_xy(lon, lat)
    keys = cw.tile_key(x, y)
    uniq = sorted(set(zip(x.tolist(), y.tolist(), strict=True)))
    # every building of the site's tiles, inside the polygon or not, by the precomputed classes
    union = (
        shapely.union_all([shapely.box(*cw.tile_bounds(tx, ty)) for tx, ty in uniq])
        if uniq
        else None
    )
    sorted_areas: dict[int, np.ndarray] = {}
    sorted_homes: dict[int, np.ndarray] = {}
    sorted_run: dict[int, np.ndarray] = {}
    counts: dict[int, int] = {}
    if union is not None:
        read = read_precomputed(ctx, iso3, union)
        if read is not None:
            allb, _ = read
            if len(allb):
                ax, ay = cw.tile_xy(
                    allb.column("lon").astype(float), allb.column("lat").astype(float)
                )
                ak = cw.tile_key(ax, ay)
                res = (allb.column("class") == "residential") & (
                    allb.column("households").astype(float) > 0
                )
                a_area = allb.column("area_m2").astype(float)
                for k in np.unique(ak):
                    sel = (ak == k) & res
                    sorted_areas[int(k)] = np.sort(a_area[sel])
                    counts[int(k)] = int(sel.sum())
                for version, into in ((None, sorted_homes), (run_tables, sorted_run)):
                    if version is None and into is sorted_run:
                        continue
                    joined = homesteads.site_columns(ctx, iso3, allb, rule_version=version)
                    if "homestead_found" in joined.columns:
                        head = joined.column("homestead_found").astype(bool) & (
                            joined.column("homestead_households").astype(np.int64) > 0
                        )
                        h_area = joined.column("homestead_area_m2").astype(float)
                        for k in np.unique(ak):
                            into[int(k)] = np.sort(h_area[(ak == k) & head])
    q = np.full(n, 0.5)
    for k in np.unique(keys):
        sel = keys == k
        q[sel] = cw.mid_ranks(sorted_areas.get(int(k), np.empty(0)), area[sel])

    def ranked(homes: dict[int, np.ndarray]) -> np.ndarray | None:
        """Each homestead building's rank on its homestead's roofed area among `homes`."""
        if not homes or "homestead_found" not in site_buildings.columns:
            return None
        s_area = site_buildings.column("homestead_area_m2").astype(float)
        in_home = site_buildings.column("homestead_found").astype(bool) & (s_area > 0)
        out = np.full(n, np.nan)
        for k in np.unique(keys):
            sel = (keys == k) & in_home
            if sel.any():
                out[sel] = cw.mid_ranks(homes.get(int(k), np.empty(0)), s_area[sel])
        return out

    q_home, q_home_run = ranked(sorted_homes), ranked(sorted_run)
    # the index at each tile, or the nearest tile within two that has one
    rwi = np.full(n, np.nan)
    err = np.full(n, np.nan)
    p_cell = np.full(n, np.nan)
    note = np.full(n, "no cell", dtype=object)
    tiles_out: list[dict[str, Any]] = []
    for tx, ty in uniq:
        k = int(cw.tile_key(np.array([tx]), np.array([ty]))[0])
        got = national_.rwi.get(k)
        how = "own cell"
        if got is None:
            best = None
            for d in (1, 2):
                for dx in range(-d, d + 1):
                    for dy in range(-d, d + 1):
                        if max(abs(dx), abs(dy)) != d:
                            continue
                        kk = int(cw.tile_key(np.array([tx + dx]), np.array([ty + dy]))[0])
                        if kk in national_.rwi and best is None:
                            best = (national_.rwi[kk], d)
                if best is not None:
                    break
            if best is not None:
                plural = "s" if best[1] > 1 else ""
                got, how = best[0], f"nearest cell ({best[1]} tile{plural} away)"
        sel = keys == k
        if got is not None:
            rwi[sel], err[sel], p_cell[sel] = got
            note[sel] = how
        tiles_out.append(
            {
                "x": tx,
                "y": ty,
                "bounds": [round(v, 6) for v in cw.tile_bounds(tx, ty)],
                "rwi": None if got is None else round(got[0], 4),
                "error": None if got is None else round(got[1], 4),
                "national_rank": None if got is None else round(got[2], 4),
                "cell": how if got is not None else "no cell",
                "residential_in_tile": counts.get(k, 0),
                "homesteads_in_tile": len(sorted_homes.get(k, ())),
                "site_buildings": int(sel.sum()),
            }
        )
    return cw.SiteWealthInputs(
        ids=ids,
        rwi=rwi,
        err=err,
        p_cell=p_cell,
        q=q,
        cell_note=note,
        national=national_.wealth,
        place=national_.place,
        tiles=tuple(tiles_out),
        local_spread=_local_spread(national_, lon, lat),
        sources=(f"{RWI_ID}@{national_.rwi_version}", f"{TILES_ID}@{national_.tiles_version}"),
        totals=dict(national_.totals),
        q_home=q_home,
        q_home_run=q_home_run,
        run_tables=run_tables if q_home_run is not None else None,
        tiles_run=tuple(
            {
                **t,
                "homesteads_in_tile": len(
                    sorted_run.get(int(cw.tile_key(np.array([t["x"]]), np.array([t["y"]]))[0]), ())
                ),
            }
            for t in tiles_out
        )
        if q_home_run is not None
        else (),
    )


def _local_spread(national_: National, lon: np.ndarray, lat: np.ndarray) -> dict[str, Any]:
    """The index's spread between the cells within 5 km of the site, against their error:
    how far apart neighbouring cells are, next to how uncertain one cell is."""
    if not len(lon):
        return {}
    clon, clat = float(np.mean(lon)), float(np.mean(lat))
    x0, y0 = cw.tile_xy(np.array([clon]), np.array([clat]))
    vals, errs = [], []
    for dx in range(-3, 4):
        for dy in range(-3, 4):
            k = int(cw.tile_key(np.array([x0[0] + dx]), np.array([y0[0] + dy]))[0])
            if k in national_.rwi:
                x0b = cw.tile_bounds(int(x0[0] + dx), int(y0[0] + dy))
                cx, cy = (x0b[0] + x0b[2]) / 2, (x0b[1] + x0b[3]) / 2
                d = np.hypot(
                    (cx - clon) * 111_320 * np.cos(np.radians(clat)), (cy - clat) * 110_574
                )
                if d <= 5_000:
                    vals.append(national_.rwi[k][0])
                    errs.append(national_.rwi[k][1])
    if not vals:
        return {"cells": 0}
    v, e = np.array(vals), np.array(errs)
    return {
        "cells": len(v),
        "radius_m": 5000,
        "rwi_min": round(float(v.min()), 4),
        "rwi_max": round(float(v.max()), 4),
        "rwi_sd_between_cells": round(float(v.std(ddof=1)) if len(v) > 1 else 0.0, 4),
        "error_median": round(float(np.median(e)), 4),
        "error_over_spread": round(float(np.median(e) / v.std(ddof=1)), 2)
        if len(v) > 1 and v.std(ddof=1) > 0
        else None,
    }
