"""RiverATLAS v1.0's discharge and gradient columns, joined to a country's HydroRIVERS cut by reach
ID and kept in the private bucket only.

- Take `HYRIV_ID` and the columns of two attribute groups only, each CC BY 4.0 in its own
  right: **H01**, natural discharge (WaterGAP v2.2, the long-term 1971 to 2000 mean and the
  lowest and highest month of the average year), and **P03**, stream gradient
  (EarthEnv-DEM90). No ODbL, share-alike or non-commercial-original column comes in.
- RiverATLAS's lines are HydroRIVERS' reaches and stay under the HydroSHEDS v1 licence, so no
  geometry comes in: the columns join to the HydroRIVERS cut by `HYRIV_ID`, and the
  table is private because it joins to that geometry.
- Each column's group, licence and version are recorded in `sources.py`, `NOTICE`, the
  manifest and the dataset card. The data sheet's warning that the minimum and maximum
  statistics are less certain in (semi-)arid areas stays with the figures, and the tag stays
  proxy.
- Writing it moves no run's key and no number.

The source is HydroATLAS's figshare record (doi 10.6084/m9.figshare.9890531), the global
geodatabase `RiverATLAS_Data_v10.gdb.zip` that the HydroATLAS page links. figshare answers
scripts with a challenge, so the file is downloaded by hand and put at `incoming/riveratlas/`
in the private store; this module never downloads it.

The repository has no GDAL, so the geodatabase is read with pyogrio, added for the run alone
and never to the lock (as Kenya's planned grid is):

    uv run --extra hosted --with pyogrio==0.13.0 gisele hydro atlas --country MOZ \\
        [--zip FILE] [--dry-run DIR]
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from gisele.data import geoparquet, layout
from gisele.data.catalogue import now_iso
from gisele.data.mirror import hydrorivers
from gisele.data.sources import RIVERATLAS_CITATION, source

DATASET = "riveratlas"
VERSION = "v10"
INCOMING = "incoming/riveratlas/RiverATLAS_Data_v10.gdb.zip"
GDB = "RiverATLAS_v10.gdb"
LAYER = "RiverATLAS_v10"
FIGSHARE = "https://doi.org/10.6084/m9.figshare.9890531"
# the HydroATLAS page's own link to the global RiverATLAS geodatabase ("2.33GB")
DOWNLOAD = "https://figshare.com/ndownloader/files/20087486"
PAGE = "https://www.hydrosheds.org/hydroatlas"
RETRIEVED = "2026-11-04"
RETRIEVED_HOW = (
    "downloaded by hand on 4 Nov 2026 from HydroATLAS's figshare record (figshare "
    "answers scripts with a challenge) and uploaded to the private bucket's "
    f"`{INCOMING}`"
)
ID = "HYRIV_ID"
GROUPS: dict[str, dict[str, str]] = {
    "H01": {
        "attribute": "Natural Discharge",
        "source": "WaterGAP v2.2 (data of 2014), Doll et al. 2003",
        "licence": "CC-BY-4.0",
        "note": (
            "the long-term (1971 to 2000) average 'naturalised' discharge, downscaled from "
            "0.5 degree to the 15 arc-second HydroSHEDS network; the minimum and maximum are "
            "the lowest and highest of the 12 long-term monthly means. The data sheet warns of "
            "larger uncertainty, in particular in the minimum and maximum, for areas dominated "
            "by snow, glaciers, wetlands and (semi-)arid conditions"
        ),
    },
    "P03": {
        "attribute": "Stream Gradient",
        "source": "EarthEnv-DEM90, Robinson et al. 2014",
        "licence": "CC-BY-4.0",
        "note": (
            "the elevation drop within the reach (its minimum to maximum elevation on the DEM "
            "aggregated to 15 arc-seconds by the minimum) over the reach's length"
        ),
    },
}
COLUMNS: dict[str, dict[str, str]] = {
    "dis_m3_pyr": {"group": "H01", "units": "m3/s", "what": "annual average at the pour point"},
    "dis_m3_pmn": {
        "group": "H01",
        "units": "m3/s",
        "what": "annual minimum (the lowest month of the average year) at the pour point",
    },
    "dis_m3_pmx": {
        "group": "H01",
        "units": "m3/s",
        "what": "annual maximum (the highest month of the average year) at the pour point",
    },
    "sgr_dk_rav": {"group": "P03", "units": "dm/km", "what": "reach average"},
}
LICENCE_NOTE = (
    "RiverATLAS v1.0 is CC BY 4.0 as a collective database, with a licence per attribute group; "
    "H01 and P03 are each CC BY 4.0 in their own right. The reaches it describes are "
    "HydroRIVERS' and stay under the HydroSHEDS v1 licence, so no geometry is kept and the "
    "table joins to the private HydroRIVERS cut by HYRIV_ID; kept in the private bucket"
)

Log = Callable[[str], None]
Reader = Callable[[Path], tuple[pa.Table, dict[str, Any]]]


def private_key(iso3: str, filename: str = "riveratlas.parquet") -> str:
    """Where the country's columns are kept: the private bucket's source cache, beside the
    HydroRIVERS cut, never the public bucket's extracts."""
    return f"{layout.CACHE}/sources/{DATASET}/{iso3.upper()}/{VERSION}/{filename}"


def read_atlas(zip_path: Path) -> tuple[pa.Table, dict[str, Any]]:
    """`HYRIV_ID` and the ruled columns of every reach in the global geodatabase, read inside
    the zip without the geometry, and what read them."""
    try:
        import pyogrio  # type: ignore[import-not-found,unused-ignore]
    except ImportError as e:  # pragma: no cover - the repository has no GDAL
        raise RuntimeError(
            "reading RiverATLAS's geodatabase needs pyogrio, added for the run alone: "
            "uv run --extra hosted --with pyogrio==0.13.0 gisele hydro atlas ..."
        ) from e
    path = f"/vsizip/{zip_path}/{GDB}"
    info = pyogrio.read_info(path, layer=LAYER)
    _, table = pyogrio.read_arrow(path, layer=LAYER, columns=[ID, *COLUMNS], read_geometry=False)
    reader = {
        "layer": LAYER,
        "layer_features": int(info["features"]),
        "layer_fields": len(info["fields"]),
        "layer_crs": str(info["crs"]),
        "pyogrio": str(pyogrio.__version__),
        "gdal": str(pyogrio.__gdal_version_string__),
    }
    return table, reader


def join(atlas: pa.Table, ids: np.ndarray) -> pa.Table:
    """The ruled columns of the reaches `ids`, in their order, `HYRIV_ID` as int64 like the
    HydroRIVERS cut's. Every reach must be in the atlas exactly once; any other column of the
    atlas is dropped."""
    missing_cols = [c for c in (ID, *COLUMNS) if c not in atlas.column_names]
    if missing_cols:
        raise ValueError(f"RiverATLAS has no {', '.join(missing_cols)}")
    want = np.asarray(ids, dtype=np.int64)
    if len(np.unique(want)) != len(want):
        raise ValueError("the HydroRIVERS cut repeats a reach ID")
    have = np.asarray(atlas.column(ID).to_numpy(zero_copy_only=False), dtype=np.int64)
    rows = np.flatnonzero(np.isin(have, want))
    found = have[rows]
    uniq, counts = np.unique(found, return_counts=True)
    if (counts > 1).any():
        raise ValueError(f"RiverATLAS repeats {int((counts > 1).sum())} of the cut's reach IDs")
    if len(uniq) != len(want):
        lost = np.setdiff1d(want, uniq)
        raise ValueError(
            f"RiverATLAS lacks {len(lost)} of the cut's {len(want)} reaches "
            f"(first {lost[:5].tolist()})"
        )
    order = rows[np.argsort(found)][np.argsort(np.argsort(want))]
    picked = atlas.take(pa.array(order))
    out = {ID: pa.array(want, type=pa.int64())}
    for c in COLUMNS:
        out[c] = picked.column(c).combine_chunks()
    return pa.table(out)


def to_bytes(table: pa.Table) -> bytes:
    """The table as Parquet (zstd, one row group), the same bytes for the same table."""
    buf = io.BytesIO()
    pq.write_table(table, buf, compression="zstd", row_group_size=max(1, len(table)))
    return buf.getvalue()


def file_digest(path: Path) -> tuple[str, str, int]:
    """sha256, MD5 and size of a file on disk, read in 64 MB pieces."""
    sha, md5, n = hashlib.sha256(), hashlib.md5(usedforsecurity=False), 0
    with path.open("rb") as f:
        while chunk := f.read(64 << 20):
            sha.update(chunk)
            md5.update(chunk)
            n += len(chunk)
    return sha.hexdigest(), md5.hexdigest(), n


def fetch_incoming(private: Any, dest: Path, log: Log = print) -> Path:
    """Copy the upload from the private bucket to `dest` by range reads; never from figshare."""
    size = int(private.size(INCOMING))
    out = dest / INCOMING.rsplit("/", 1)[-1]
    step = 64 << 20
    with out.open("wb") as f:
        for start in range(0, size, step):
            f.write(private.get_range(INCOMING, start, min(step, size - start)))
    log(f"{INCOMING}: {size:,} bytes -> {out}")
    return out


def _refuse_public(store: Any) -> None:
    """The table joins to HydroRIVERS' reaches, so it never goes to the public bucket. A bucket
    store with `GISELE_S3_PUBLIC_BUCKET` unset cannot be shown not to be the public bucket, so it is
    refused too; a store with no bucket (a local or test store) is never the public one."""
    bucket = getattr(store, "bucket", None)
    if bucket is None:
        return
    public = os.environ.get("GISELE_S3_PUBLIC_BUCKET")
    if not public:
        raise ValueError(
            "GISELE_S3_PUBLIC_BUCKET is unset, so this bucket cannot be shown not to be the public "
            "one: RiverATLAS's columns are never written to the public bucket"
        )
    if bucket == public:
        raise ValueError(
            "RiverATLAS's columns are never written to the public bucket: they join to "
            "HydroRIVERS' reaches (HydroSHEDS v1 licence, 2.1.2)"
        )


def _reach_ids(reaches: Any, iso3: str) -> tuple[np.ndarray, dict[str, Any]]:
    """The HydroRIVERS cut's reach IDs, in its order, and its manifest's file and digest."""
    key = hydrorivers.private_key(iso3)
    ids = geoparquet.open_parquet(reaches, key).read(columns=[ID]).column(ID).to_numpy()
    m = json.loads(reaches.get_bytes(hydrorivers.private_key(iso3, "manifest.json")))
    return np.asarray(ids, dtype=np.int64), {
        "dataset_id": hydrorivers.DATASET,
        "version": hydrorivers.VERSION,
        "file": key,
        "sha256": m["sha256"],
        "reaches": int(m["reaches"]),
    }


def _write_once(store: Any, key: str, body: bytes, content_type: str) -> bool:
    """Write `body` at `key` unless the same bytes are there; refuse other bytes (nothing is
    overwritten). True when written."""
    if store.exists(key):
        if hashlib.sha256(store.get_bytes(key)).digest() == hashlib.sha256(body).digest():
            return False
        raise ValueError(f"{key} exists with other bytes: nothing is overwritten")
    store.put_bytes(key, body, content_type)
    return True


def run(
    private: Any,
    iso3: str = "MOZ",
    zip_path: Path | None = None,
    log: Log = print,
    write: bool = True,
    reaches: Any = None,
    read: Reader = read_atlas,
) -> dict[str, Any]:
    """Join RiverATLAS's ruled columns to the country's HydroRIVERS cut (read from `reaches`,
    the private store unless named) and, with `write`, keep them and their manifest in the
    private store. Without `zip_path` the upload is copied from the private bucket first.
    Returns the manifest."""
    _refuse_public(private)
    iso3 = iso3.upper()
    reaches = reaches if reaches is not None else private
    with tempfile.TemporaryDirectory() as tmp:
        if zip_path is None:
            zip_path = fetch_incoming(reaches, Path(tmp), log)
        zsha, zmd5, zbytes = file_digest(Path(zip_path))
        ids, joined_to = _reach_ids(reaches, iso3)
        atlas, reader = read(Path(zip_path))
    table = join(atlas, ids)
    body = to_bytes(table)
    src = source(DATASET)
    manifest: dict[str, Any] = {
        "dataset_id": DATASET,
        "version": VERSION,
        "iso3": iso3,
        "source_page": PAGE,
        "source_record": FIGSHARE,
        "source_url": DOWNLOAD,
        "source_file": INCOMING.rsplit("/", 1)[-1],
        "source_sha256": zsha,
        "source_md5": zmd5,
        "source_bytes": zbytes,
        "incoming": INCOMING,
        "retrieved": RETRIEVED,
        "retrieved_how": RETRIEVED_HOW,
        "reader": reader,
        "joined_to": joined_to,
        "reaches": table.num_rows,
        "columns": {
            ID: {"group": None, "units": None, "what": "the HydroRIVERS reach ID, the join key"},
            **{c: dict(v) for c, v in COLUMNS.items()},
        },
        "groups": {g: dict(v) for g, v in GROUPS.items()},
        "file": private_key(iso3),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        "licence": src.licence,
        "licence_note": LICENCE_NOTE,
        "attribution": src.attribution,
        "citation": RIVERATLAS_CITATION,
        "tag": "proxy",
        "private": True,
        "made": now_iso(),
    }
    if write:
        manifest_key = private_key(iso3, "manifest.json")
        wrote = _write_once(private, private_key(iso3), body, "application/vnd.apache.parquet")
        # a rerun after a failed manifest write writes the manifest it lacks; a table already there
        # with its manifest is left as it is
        if wrote or not private.exists(manifest_key):
            private.put_bytes(
                manifest_key,
                json.dumps(manifest, indent=1, sort_keys=True).encode(),
                "application/json",
            )
            log(f"{iso3}: {table.num_rows:,} reaches, {len(body):,} bytes -> {private_key(iso3)}")
        else:
            log(f"{iso3}: {private_key(iso3)} already holds these bytes; nothing written")
    return manifest
