"""Block 10's hazard mirrors: per country, into the public bucket, under their own catalogue
namespace (gisele.data.risks). Small enough to build locally.

- `risks-flood`: the JRC 100-year flood depth, clipped to the country with a margin.
- `risks-ucdp`: UCDP GED 26.1 and the monthly candidate events, within 1.5 degrees of the country's
  bounds (so a site near the border counts the events across it). An event the release carries is
  kept as released; an event in several candidate files is kept as the latest file has it. Each
  event keeps its location precision, `where_prec`.
- `risks-ibtracs`: IBTrACS South Indian basin track points within 3 degrees of the bounds, each with
  its winds in knots by agency, never merged into one: the WMO agency's with the agency's name, La
  Réunion's (both a 10-minute mean), the USA agencies' (a 1-minute mean), and the track type. The
  reader (`gisele.data.risks.cyclone_points`) makes the 10-minute basis from them.
"""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from gisele.data import layout
from gisele.data.mirror.common import Log, entry_for, upload, workdir
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.storage import ObjectStore

FLOOD_URL = (
    "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/FLOODS/GlobalMaps/floodMapGL_rp100y.zip"
)
FLOOD_VERSION = "2016-11-22"
GED_URL = "https://ucdp.uu.se/downloads/ged/ged261-csv.zip"
# The consolidated January-June file includes events absent from the monthly files. July and August
# follow it, so their revisions win among candidates.
GED_CANDIDATE_URLS = (
    "https://ucdp.uu.se/downloads/candidateged/GEDEvent_v26_01_26_06.csv",
    *(f"https://ucdp.uu.se/downloads/candidateged/GEDEvent_v26_0_{i}.csv" for i in (7, 8)),
)
# -m3: consolidated candidates and clipping after deduplication.
GED_VERSION = "26.1+c26.01-06+c26.0.7-8-m3"
IBTRACS_URL = (
    "https://www.ncei.noaa.gov/data/international-best-track-archive-for-climate-stewardship-"
    "ibtracs/v04r01/access/csv/ibtracs.SI.list.v04r01.csv"
)
# -m2: the winds by agency with the WMO agency and the track type, not one merged wind
IBTRACS_VERSION = "v04r01-m2"


def _get(url: str, path: Path, log: Log) -> Path:
    log(f"downloading {url}")
    with httpx.stream("GET", url, timeout=900, follow_redirects=True) as r:
        r.raise_for_status()
        with path.open("wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    return path


def _bounds(iso3: str, margin: float) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = COUNTRY_BOUNDS[iso3]
    return (x0 - margin, y0 - margin, x1 + margin, y1 + margin)


def _publish(
    store: ObjectStore,
    dataset_id: str,
    version: str,
    iso3: str,
    path: Path,
    fmt: str,
    content_type: str,
    bbox: tuple[float, float, float, float],
    notes: str,
    extra: dict[str, Any],
) -> dict[str, Any]:
    key = layout.extract(iso3, dataset_id, version, path.name)
    upload(store, key, path, content_type)
    entry = entry_for(
        dataset_id, version, iso3, store, key, path, fmt, "EPSG:4326", bbox,
        notes=notes, extra=extra,
    )  # fmt: skip
    return entry.model_dump(mode="json")


def mirror_flood(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    import rasterio
    from rasterio.windows import from_bounds

    from gisele.data import raster

    work = workdir()
    z = _get(FLOOD_URL, work / "flood.zip", log)
    with zipfile.ZipFile(z) as zf:
        zf.extract("floodMapGL_rp100y.tif", work)
    bounds = _bounds(iso3, 0.25)
    with rasterio.open(work / "floodMapGL_rp100y.tif") as ds:
        w = from_bounds(*bounds, ds.transform).round_offsets().round_lengths()
        arr = ds.read(1, window=w, boundless=True, fill_value=0.0).astype(np.float32)
        tr = ds.window_transform(w)
    arr[~np.isfinite(arr) | (arr < 0) | (arr > 1e5)] = 0.0
    out = work / "flood_rp100_depth_m.tif"
    raster.write_cog(str(out), arr, tuple(tr)[:6], "EPSG:4326", None, 256)
    flooded = int((arr > 0).sum())
    log(f"flood: {arr.shape}, {flooded:,} flooded cells, max depth {float(arr.max()):.1f} m")
    e = _publish(
        store, "jrc-flood-rp100", FLOOD_VERSION, iso3, out, "cog", "image/tiff", bounds,
        "flood depth in metres at the 100-year return period; 0 outside the extent",
        {"flooded_cells": flooded, "shape": list(arr.shape)},
    )  # fmt: skip
    return {"entries": [e]}


GED_COLUMNS = (
    "id",
    "type_of_violence",
    "date_start",
    "latitude",
    "longitude",
    "best",
    "country",
    "where_prec",
)


def _ged_rows(
    text: io.TextIOBase, bounds: tuple[float, float, float, float] | None
) -> list[dict[str, Any]]:
    out = []
    for r in csv.DictReader(text):
        try:
            lat, lon = float(r["latitude"]), float(r["longitude"])
        except (KeyError, ValueError):
            continue
        if bounds is not None and not (
            bounds[0] <= lon <= bounds[2] and bounds[1] <= lat <= bounds[3]
        ):
            continue
        out.append(
            {
                "id": str(r["id"]),
                "type_of_violence": int(r["type_of_violence"] or 0),
                "date_start": str(r["date_start"])[:10],
                "latitude": lat,
                "longitude": lon,
                "best": int(float(r["best"] or 0)),
                "country": str(r["country"]),
                "where_prec": int(float(r["where_prec"] or 0)),
            }
        )
    return out


def merge_ged(
    release: list[dict[str, Any]], candidates: Sequence[list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    """The events of the release and the candidate files, one row per id.

    The release is the vetted version, so an id it carries keeps the release's row. The
    candidate files come in the order UCDP published them, each revising what the files
    before it carried, so an id in several keeps the row of the latest file (the first
    copy was kept before, and a revision was dropped). Sorted by date, then id.
    """
    out: dict[str, dict[str, Any]] = {}
    for rows in candidates:
        for r in rows:
            out[r["id"]] = r  # a later file replaces an earlier one
    for r in release:
        out[r["id"]] = r
    return sorted(out.values(), key=lambda r: (r["date_start"], r["id"]))


def mirror_ucdp(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    work = workdir()
    bounds = _bounds(iso3, 1.5)
    z = _get(GED_URL, work / "ged.zip", log)
    release: list[dict[str, Any]] = []
    with zipfile.ZipFile(z) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".csv"))
        with zf.open(name) as f:
            release += _ged_rows(io.TextIOWrapper(f, encoding="utf-8"), None)
    candidates: list[list[dict[str, Any]]] = []
    for i, url in enumerate(GED_CANDIDATE_URLS):
        cand = _get(url, work / f"cand{i}.csv", log)
        with cand.open(encoding="utf-8") as f:
            candidates.append(_ged_rows(f, None))
    # Resolve revisions before clipping: a later location outside the clip must also replace the old
    # point inside it, including a vetted release point.
    rows = [
        r
        for r in merge_ged(release, candidates)
        if bounds[0] <= r["longitude"] <= bounds[2] and bounds[1] <= r["latitude"] <= bounds[3]
    ]
    release_ids = {r["id"] for r in release}
    n_release = sum(r["id"] in release_ids for r in rows)
    schema = pa.schema(
        [
            ("id", pa.string()),
            ("type_of_violence", pa.int64()),
            ("date_start", pa.string()),
            ("latitude", pa.float64()),
            ("longitude", pa.float64()),
            ("best", pa.int64()),
            ("country", pa.string()),
            ("where_prec", pa.int64()),
        ]
    )
    table = pa.Table.from_pylist(rows, schema=schema)
    out = work / "ucdp_ged.parquet"
    pq.write_table(table, out, compression="zstd")
    latest = rows[-1]["date_start"] if rows else None
    log(f"ucdp: {n_release} release events, {len(rows) - n_release} candidate, latest {latest}")
    e = _publish(
        store, "ucdp-ged", GED_VERSION, iso3, out, "parquet", "application/octet-stream", bounds,
        "events within 1.5 degrees of the country's bounds; candidate events are provisional, "
        "each as the latest candidate file has it; where_prec is UCDP's location precision",
        {"events": len(rows), "release_events": n_release, "latest": latest,
         "source_urls": [GED_URL, *GED_CANDIDATE_URLS]},
    )  # fmt: skip
    return {"entries": [e]}


# the IBTrACS columns kept, in knots: one per agency, never merged
IBTRACS_WINDS = {
    "WMO_WIND": "wmo_wind_kt",
    "REUNION_WIND": "reunion_wind_kt",
    "USA_WIND": "usa_wind_kt",
}


def _ibtracs_rows(
    text: io.TextIOBase, bounds: tuple[float, float, float, float]
) -> list[dict[str, Any]]:
    """The track points inside `bounds` with each agency's wind kept apart: WMO_WIND with
    WMO_AGENCY, REUNION_WIND, USA_WIND (a 1-minute mean) and TRACK_TYPE. A blank or unreadable wind
    is NaN."""
    reader = csv.reader(text)
    head = next(reader)
    next(reader)  # the units row
    ix = {k: i for i, k in enumerate(head)}

    def cell(r: list[str], col: str) -> str:
        return r[ix[col]].strip() if col in ix and ix[col] < len(r) else ""

    def kt(r: list[str], col: str) -> float:
        try:
            return float(cell(r, col))
        except ValueError:
            return float("nan")

    rows: list[dict[str, Any]] = []
    for r in reader:
        try:
            lat, lon = float(r[ix["LAT"]]), float(r[ix["LON"]])
        except ValueError:
            continue
        if not (bounds[0] <= lon <= bounds[2] and bounds[1] <= lat <= bounds[3]):
            continue
        rows.append(
            {
                "sid": r[ix["SID"]],
                "season": int(r[ix["SEASON"]]),
                "name": r[ix["NAME"]],
                "iso_time": r[ix["ISO_TIME"]],
                "lat": lat,
                "lon": lon,
                "track_type": cell(r, "TRACK_TYPE"),
                "wmo_agency": cell(r, "WMO_AGENCY"),
                **{out: kt(r, col) for col, out in IBTRACS_WINDS.items()},
            }
        )
    return rows


def mirror_ibtracs(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    work = workdir()
    bounds = _bounds(iso3, 3.0)
    path = _get(IBTRACS_URL, work / "si.csv", log)
    with path.open(encoding="utf-8") as f:
        rows = _ibtracs_rows(f, bounds)
    table = pa.Table.from_pylist(rows)
    out = work / "ibtracs_si.parquet"
    pq.write_table(table, out, compression="zstd")
    years = [int(r["season"]) for r in rows]
    seasons = (min(years), max(years)) if years else None
    log(f"ibtracs: {len(rows)} points, {len({r['sid'] for r in rows})} storms, seasons {seasons}")
    e = _publish(
        store, "ibtracs-si", IBTRACS_VERSION, iso3, out, "parquet", "application/octet-stream",
        bounds, "track points within 3 degrees of the country's bounds; winds in knots by "
        "agency, never merged: the WMO agency's (with WMO_AGENCY) and La Réunion's, 10-minute "
        "means, and the USA agencies', a 1-minute mean; and the track type",
        {"points": len(rows), "seasons": list(seasons) if seasons else None},
    )  # fmt: skip
    return {"entries": [e]}


JOBS = {"risks-flood": mirror_flood, "risks-ucdp": mirror_ucdp, "risks-ibtracs": mirror_ibtracs}
