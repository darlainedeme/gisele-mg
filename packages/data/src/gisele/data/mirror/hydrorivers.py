"""HydroRIVERS v1.0 cut to a country, kept in the private bucket only.

- HydroRIVERS is under the HydroSHEDS v1 License Agreement (WWF), free for commercial and
  non-commercial use, with no stand-alone distribution (2.1.2). It may reach end users only
  incorporated in the tool. So the national cut never goes out: it stays in the private
  bucket, no route serves it whole, and it has no catalogue entry in the public index.
- Exhibit B's statement goes with it (here, in the manifest beside the file, in `sources.py`,
  `NOTICE` and the dataset card), and on every page and report that later shows a reach.
- So writing it moves no run's key and no number.

Every column of the reaches is kept (HydroRIVERS' own attributes, the mean discharge `DIS_AV_CMS`
among them); the reaches kept are those whose bounding box meets the country's box plus 0.1 degree
(9.9 km of longitude at the southern edge, 11.1 km of latitude).

    gisele hydro rivers --country MOZ --zip FILE [--dry-run DIR]
"""

from __future__ import annotations

import hashlib
import io
import itertools
import json
import os
import zipfile
from collections.abc import Callable
from typing import Any

import numpy as np
import pyarrow as pa
import shapefile
import shapely

from gisele.core.types import FeatureSet
from gisele.data import geoparquet, layout
from gisele.data.catalogue import now_iso
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.sources import source

DATASET = "hydrorivers"
VERSION = "v10"
URL = "https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10_af_shp.zip"
STEM = "HydroRIVERS_v10_af"
# the country's box plus 0.1 degree each way: 9.9 to 11.0 km of longitude at Mozambique's
# latitudes (27.2 S to 10.1 S), 11.1 km of latitude
PAD_DEG = 0.1
LICENCE_NOTE = (
    "HydroSHEDS v1 License Agreement (WWF, HydroSHEDS TechDoc v1.4, Appendix A): free for "
    "commercial and non-commercial use; never distributed as a stand-alone product (2.1.2); "
    "it reaches end users only incorporated in the tool, under terms at least as protective; "
    "kept in the private bucket"
)

Log = Callable[[str], None]


def private_key(iso3: str, filename: str = "hydrorivers.parquet") -> str:
    """Where the country's cut is kept: the private bucket's source cache, never the public
    bucket's extracts."""
    return f"{layout.CACHE}/sources/{DATASET}/{iso3.upper()}/{VERSION}/{filename}"


def box(iso3: str) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = COUNTRY_BOUNDS[iso3.upper()]
    return (x0 - PAD_DEG, y0 - PAD_DEG, x1 + PAD_DEG, y1 + PAD_DEG)


def _members(zf: zipfile.ZipFile) -> dict[str, str]:
    """The shapefile's .shp, .shx and .dbf inside the zip, wherever they sit in it."""
    found: dict[str, str] = {}
    for name in zf.namelist():
        base = name.rsplit("/", 1)[-1]
        for ext in ("shp", "shx", "dbf"):
            if base.lower() == f"{STEM.lower()}.{ext}":
                found[ext] = name
    missing = {"shp", "shx", "dbf"} - set(found)
    if missing:
        raise ValueError(f"the zip has no {STEM} {', '.join(sorted(missing))}")
    return found


def _line(shape: Any) -> Any:
    """A reach's geometry: a LineString, or a MultiLineString for a reach of several parts."""
    pts = np.asarray(shape.points, dtype=float)
    parts = [*shape.parts, len(pts)]
    lines = [pts[a:b] for a, b in itertools.pairwise(parts) if b - a >= 2]
    if len(lines) == 1:
        return shapely.LineString(lines[0].tolist())
    return shapely.MultiLineString([shapely.LineString(x.tolist()) for x in lines])


def cut(zip_bytes: bytes, bounds: tuple[float, float, float, float]) -> FeatureSet:
    """The reaches whose bounding box meets `bounds`, every attribute kept, in the file's
    order."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = _members(zf)
        files = {ext: io.BytesIO(zf.read(name)) for ext, name in names.items()}
    reader = shapefile.Reader(shp=files["shp"], shx=files["shx"], dbf=files["dbf"])
    fields = [f[0] for f in reader.fields[1:]]
    geoms: list[Any] = []
    rows: list[list[Any]] = []
    for rec in reader.iterShapeRecords(bbox=list(bounds)):
        if not rec.shape.points:
            continue
        geoms.append(_line(rec.shape))
        rows.append(list(rec.record))
    columns = {
        name: np.asarray([r[i] for r in rows]) if rows else np.asarray([])
        for i, name in enumerate(fields)
    }
    return FeatureSet(geometry=np.asarray(geoms, dtype=object), columns=columns)


def _refuse_public(store: Any) -> None:
    """The cut never goes to the public bucket (the licence's 2.1.2). A bucket store with
    `GISELE_S3_PUBLIC_BUCKET` unset cannot be shown not to be the public bucket, so it is refused
    too; a store with no bucket (a local or test store) is never the public one."""
    bucket = getattr(store, "bucket", None)
    if bucket is None:
        return
    public = os.environ.get("GISELE_S3_PUBLIC_BUCKET")
    if not public:
        raise ValueError(
            "GISELE_S3_PUBLIC_BUCKET is unset, so this bucket cannot be shown not to be the public "
            "one: HydroRIVERS is never written to the public bucket"
        )
    if bucket == public:
        raise ValueError(
            "HydroRIVERS is never written to the public bucket (HydroSHEDS v1 licence, 2.1.2)"
        )


def run(
    private: Any,
    iso3: str = "MOZ",
    log: Log = print,
    zip_bytes: bytes | None = None,
    write: bool = True,
) -> dict[str, Any]:
    """Cut the country's reaches and, with `write`, keep them and their manifest in the
    private store. Returns the manifest."""
    _refuse_public(private)
    iso3 = iso3.upper()
    retrieved = now_iso()
    if zip_bytes is None:
        # the scripted download is not repeated: a later cut comes from a zip fetched by hand from
        # the product page (the card)
        raise ValueError(
            "HydroRIVERS is cut from a zip fetched by hand: pass it with --zip "
            f"(the product page's {URL}); the scripted download is not repeated"
        )
    zsha = hashlib.sha256(zip_bytes).hexdigest()
    bounds = box(iso3)
    fs = cut(zip_bytes, bounds)
    table = geoparquet.to_arrow(fs)
    body = geoparquet.to_bytes(table, extent=bounds) if len(fs) else b""
    src = source(DATASET)
    manifest: dict[str, Any] = {
        "dataset_id": DATASET,
        "version": VERSION,
        "iso3": iso3,
        "source_url": URL,
        "source_sha256": zsha,
        "source_bytes": len(zip_bytes),
        "retrieved": retrieved,
        "bounds": list(bounds),
        "reaches": len(fs),
        "columns": list(fs.columns),
        "file": private_key(iso3),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
        "licence": src.licence,
        "licence_note": LICENCE_NOTE,
        "attribution": src.attribution,
        "citation": (
            "Lehner, B., Grill G. (2013): Global river hydrography and network routing: "
            "baseline data and new approaches to study the world's large river systems. "
            "Hydrological Processes, 27(15): 2171-2186."
        ),
        "tag": "proxy",
        "private": True,
    }
    if write:
        private.put_bytes(private_key(iso3), body, "application/vnd.apache.parquet")
        private.put_bytes(
            private_key(iso3, "manifest.json"),
            json.dumps(manifest, indent=1, sort_keys=True).encode(),
            "application/json",
        )
        log(f"{iso3}: {len(fs):,} reaches, {len(body) / 1e6:.1f} MB -> {private_key(iso3)}")
    return manifest


def column_types(table: pa.Table) -> dict[str, str]:
    """Each column's Arrow type, for the dataset card."""
    return {f.name: str(f.type) for f in table.schema}
