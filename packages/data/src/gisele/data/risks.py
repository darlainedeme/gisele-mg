"""Block 10's hazard layers: their own catalogue namespace and readers.

The layers the keyless path may use through the tool, whoever the user is, mirrored per country in
the public bucket:

- `jrc-flood-rp100`: the JRC Global Flood Hazard map at the 100-year return period, flood
  depth in metres at about 1 km (European Commission, CC BY 4.0).
- `ucdp-ged`: UCDP Georeferenced Event Dataset events around the country, the yearly
  release and the monthly candidate events after it (Uppsala University, CC BY 4.0).
- `ibtracs-si`: IBTrACS tropical cyclone track points in the South Indian basin around the country
  (NOAA NCEI, public domain). The wind the count reads is a 10-minute mean (`cyclone_points`).

Like the time series, they keep their own namespace (`catalogue-risks-v1/`), never the
shared catalogue, so the default run's dataset digest does not move when they are added.
"""

from __future__ import annotations

import io
import json
import math
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from gisele.core.types import Artefact, Mode, Status, Tag
from gisele.data.adapters import MEMO, DataContext, provenance
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.storage import NotFound, ObjectStore, StoreError

NAMESPACE = "catalogue-risks-v1"
DATASETS = ("jrc-flood-rp100", "ucdp-ged", "ibtracs-si")


def _index_key() -> str:
    return f"{NAMESPACE}/index.parquet"


def _entry_key(e: CatalogueEntry) -> str:
    return f"{NAMESPACE}/{e.dataset_id}/{e.version}" + (f"-{e.iso3}" if e.iso3 else "") + ".json"


class UnreadCatalogue(Catalogue):
    """The hazard index could not be read (a store error, not a missing index): empty like a
    namespace with no mirror yet, but never memoised, and the register that reads it is not kept."""


def load_catalogue(store: ObjectStore | None, *, strict: bool = False) -> Catalogue:
    """The namespace's index; an empty one where there is none. With `strict`, a store
    error is raised instead of read as "no mirror yet"."""
    if store is None:
        return Catalogue()
    try:
        data = store.get_bytes(_index_key())
    except NotFound:
        return Catalogue()
    except StoreError:
        if strict:
            raise
        return Catalogue()
    entries = []
    for row in pq.read_table(pa.BufferReader(data)).to_pylist():
        row["bbox"] = tuple(row["bbox"]) if row.get("bbox") else None
        row["extra"] = json.loads(row.pop("extra_json", None) or "{}")
        entries.append(CatalogueEntry(**{k: v for k, v in row.items() if v is not None}))
    return Catalogue(entries)


def risks_catalogue(store: ObjectStore | None) -> Catalogue:
    """The namespace's index, once per process. A failed read is an `UnreadCatalogue`, kept
    out of the memo so the next request reads the index again."""
    where = store.uri("") if store is not None else "none"
    try:
        cat: Catalogue = MEMO.get(
            ("risks-catalogue", NAMESPACE, where), lambda: load_catalogue(store, strict=True)
        )
    except StoreError:
        return UnreadCatalogue()
    return cat


def publish(store: ObjectStore, entries: list[CatalogueEntry]) -> Catalogue:
    """Add `entries` to the namespace and check every entry, old and new, is there."""
    before = load_catalogue(store)
    old = {(e.dataset_id, e.version, e.iso3) for e in before.entries}
    for e in entries:
        if e.dataset_id not in DATASETS:
            raise ValueError(f"{e.dataset_id} is not a risks dataset")
        before.add(e)
        store.put_bytes(
            _entry_key(e),
            json.dumps(e.stac(), indent=2, sort_keys=True).encode(),
            "application/json",
        )
    sink = pa.BufferOutputStream()
    pq.write_table(before.index_table(), sink, compression="zstd")
    store.put_bytes(_index_key(), sink.getvalue().to_pybytes(), "application/octet-stream")
    after = load_catalogue(store)
    have = {(e.dataset_id, e.version, e.iso3) for e in after.entries}
    want = old | {(e.dataset_id, e.version, e.iso3) for e in entries}
    if have != want:
        raise RuntimeError(f"risks index check failed: missing {sorted(map(str, want - have))}")
    with MEMO._lock:
        MEMO._data.pop(("risks-catalogue", NAMESPACE, store.uri("")), None)
    return after


def _entry(ctx: DataContext, dataset_id: str, iso3: str) -> CatalogueEntry | None:
    return risks_catalogue(ctx.public).current(dataset_id, iso3)


def _key(ctx: DataContext, uri: str) -> str:
    if ctx.public is None:
        return uri
    base = ctx.public.uri("")
    return uri[len(base) :].lstrip("/") if uri.startswith(base) else uri.split("/", 3)[-1]


def _unavailable(dataset_id: str, iso3: str) -> Artefact[Any]:
    return Artefact(
        payload=None,
        provenance=(),
        status=Status.UNAVAILABLE,
        note=f"no {dataset_id} mirror for {iso3} yet",
    )


def flood_window(
    ctx: DataContext, iso3: str, bounds: tuple[float, float, float, float]
) -> Artefact[dict[str, Any] | None]:
    """The 100-year flood depth (m) over `bounds`, with its transform. Cells outside the
    flood extent are 0."""
    entry = _entry(ctx, "jrc-flood-rp100", iso3)
    if entry is None or ctx.public is None:
        return _unavailable("jrc-flood-rp100", iso3)

    def load() -> bytes:
        assert ctx.public is not None
        return ctx.public.get_bytes(_key(ctx, entry.uri))

    body: bytes = MEMO.get(("risks-flood", iso3, entry.version), load)
    import rasterio
    from rasterio.windows import from_bounds

    with rasterio.MemoryFile(body) as mem, mem.open() as ds:
        pad = ds.res[0]
        w = (
            from_bounds(
                bounds[0] - pad, bounds[1] - pad, bounds[2] + pad, bounds[3] + pad, ds.transform
            )
            .round_offsets()
            .round_lengths()
        )
        arr = ds.read(1, window=w, boundless=True, fill_value=0.0).astype(np.float64)
        tr = ds.window_transform(w)
    arr[~np.isfinite(arr) | (arr < 0) | (arr > 1e5)] = 0.0
    prov = provenance("jrc-flood-rp100", entry.version, Mode.MIRROR, entry.uri, tag=Tag.PROXY)
    art: Artefact[dict[str, Any] | None] = Artefact(
        payload={"depth_m": arr, "transform": tuple(tr)[:6]}, provenance=(prov,)
    )
    ctx.ledger.record_artefact(art)
    return art


def _points(ctx: DataContext, dataset_id: str, iso3: str) -> tuple[pa.Table | None, Any]:
    entry = _entry(ctx, dataset_id, iso3)
    if entry is None or ctx.public is None:
        return None, None

    def load() -> pa.Table:
        assert ctx.public is not None
        return pq.read_table(io.BytesIO(ctx.public.get_bytes(_key(ctx, entry.uri))))

    table: pa.Table = MEMO.get(("risks-points", dataset_id, iso3, entry.version), load)
    prov = provenance(dataset_id, entry.version, Mode.MIRROR, entry.uri, tag=Tag.PROXY)
    return table, prov


def km_between(lon: float, lat: float, lons: np.ndarray, lats: np.ndarray) -> np.ndarray:
    """Great-circle distance in km from one point to many."""
    r = 6371.0
    p1, p2 = math.radians(lat), np.radians(lats)
    dp, dl = p2 - p1, np.radians(lons - lon)
    a = np.sin(dp / 2) ** 2 + math.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    out: np.ndarray = 2 * r * np.arcsin(np.sqrt(a))
    return out


def conflict_events(
    ctx: DataContext, iso3: str, lon: float, lat: float, radius_km: float = 50.0
) -> Artefact[dict[str, Any] | None]:
    """UCDP GED events within `radius_km` of a point: date, deaths, distance, type, and UCDP's
    location precision `where_prec` (1 exact to 7 at sea, 0 where not recorded), which the count
    reports by band."""
    table, prov = _points(ctx, "ucdp-ged", iso3)
    if table is None or table.num_rows == 0:
        return _unavailable("ucdp-ged", iso3)
    lons = table.column("longitude").to_numpy()
    lats = table.column("latitude").to_numpy()
    d = km_between(lon, lat, lons, lats)
    keep = np.flatnonzero(d <= radius_km)
    sub = table.take(pa.array(keep))
    art: Artefact[dict[str, Any] | None] = Artefact(
        payload={
            "km": d[keep],
            "date": np.array(sub.column("date_start").to_pylist(), dtype=object),
            "deaths": sub.column("best").to_numpy(),
            "type": sub.column("type_of_violence").to_numpy(),
            "where_prec": (
                sub.column("where_prec").to_numpy().astype(int)
                if "where_prec" in sub.column_names
                else np.zeros(len(keep), dtype=int)
            ),
            "latest": str(max(table.column("date_start").to_pylist())),
        },
        provenance=(prov,),
    )
    ctx.ledger.record_artefact(art)
    return art


# Use the South-West Indian Ocean's Réunion basis throughout.
TEN_MINUTE_AGENCIES = ("reunion",)
BASIS_10MIN = "10-minute"
BASIS_MIXED = "mixed"  # a mirror from before the winds were kept by agency


def ten_minute_wind(table: pa.Table) -> tuple[np.ndarray, np.ndarray, str]:
    """Per track point, the wind on one 10-minute basis and the USA agencies' 1-minute wind beside
    it (kt, NaN where none), and the basis.

    The 10-minute wind is WMO_WIND only where WMO_AGENCY is reunion, else La Réunion's
    own. The USA wind is never mixed in. An older mirror has one merged wind (WMO, else
    USA, else La Réunion's): it comes back as it is, with the basis "mixed".
    """
    n = table.num_rows

    def col(name: str) -> np.ndarray:
        if name not in table.column_names:
            return np.full(n, np.nan)
        return np.asarray(table.column(name).to_numpy(zero_copy_only=False), dtype=float)

    if "wmo_wind_kt" not in table.column_names:
        return col("wind_kt"), np.full(n, np.nan), BASIS_MIXED
    agency = np.array(
        [str(a or "").strip().lower() for a in table.column("wmo_agency").to_pylist()]
        if "wmo_agency" in table.column_names
        else [""] * n,
        dtype=object,
    )
    wmo = col("wmo_wind_kt")
    wmo = np.where(np.isin(agency, TEN_MINUTE_AGENCIES), wmo, np.nan)
    wind10 = np.where(np.isfinite(wmo), wmo, col("reunion_wind_kt"))
    return wind10, col("usa_wind_kt"), BASIS_10MIN


def cyclone_points(
    ctx: DataContext, iso3: str, lon: float, lat: float, radius_km: float = 100.0
) -> Artefact[dict[str, Any] | None]:
    """IBTrACS track points within `radius_km`: storm id, season, name, the wind on one
    10-minute basis and the USA agencies' 1-minute wind (kt), the basis and the track type
    (`ten_minute_wind`)."""
    table, prov = _points(ctx, "ibtracs-si", iso3)
    if table is None:
        return _unavailable("ibtracs-si", iso3)
    d = km_between(lon, lat, table.column("lon").to_numpy(), table.column("lat").to_numpy())
    keep = np.flatnonzero(d <= radius_km)
    sub = table.take(pa.array(keep))
    wind10, wind1, basis = ten_minute_wind(sub)
    art: Artefact[dict[str, Any] | None] = Artefact(
        payload={
            "km": d[keep],
            "sid": np.array(sub.column("sid").to_pylist(), dtype=object),
            "season": sub.column("season").to_numpy(),
            "name": np.array(sub.column("name").to_pylist(), dtype=object),
            "wind_kt": wind10,
            "wind_1min_kt": wind1,
            "basis": basis,
            "track_type": np.array(
                sub.column("track_type").to_pylist()
                if "track_type" in sub.column_names
                else [None] * len(keep),
                dtype=object,
            ),
            "seasons": (
                int(min(table.column("season").to_pylist())),
                int(max(table.column("season").to_pylist())),
            ),
        },
        provenance=(prov,),
    )
    ctx.ledger.record_artefact(art)
    return art
