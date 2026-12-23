"""Small enough to build locally.

- `opencellid`: OpenCelliD's file for the country's mobile country code, as published that day, kept
  whole but for cells placed outside the country's box with a 1 degree margin. The download needs
  the tool's free token (`OPENCELLID_TOKEN`), passed in by the caller. It goes into the request
  only: never into a log line, an error, the catalogue entry or the file, so the mirror can be read
  with no key.
- `map-health-motorised`, `map-health-walking`: the Malaria Atlas Project's 2020 travel time
  to health care surfaces (Weiss et al. 2020), read through MAP's own WCS on
  data.malariaatlas.org for the country's box with a 0.2 degree margin and written as COGs.
  MAP's per-country clip (`country-clip-api`) was tried and rejected: for Mozambique it holds
  54,875 valid cells where the box holds about a million inside the border.
- `wpdx-basic`: WPdx-Basic's points for the country (Socrata dataset `jfkt-jmqa` on
  data.waterpointdata.org, keyless), the columns the line reads.
- `iati-dportal`: IATI activities with a point in the country's box, from d-portal's keyless
  query API (two queries: locations, and sectors for each activity's main sector). Every row
  is kept; the reader leaves out the placeholder points and imprecise locations.
"""

from __future__ import annotations

import csv
import gzip
import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from gisele.data import layout
from gisele.data import siteintel as si
from gisele.data.mirror.common import Log, entry_for, upload, workdir
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.storage import ObjectStore

OPENCELLID_URL = "https://opencellid.org/ocid/downloads"
# each country's mobile country codes (ITU-T E.212); OpenCelliD publishes one file per MCC
OPENCELLID_MCC = {"MOZ": (643,), "KEN": (639,), "UGA": (641,), "RWA": (635,), "NGA": (621,)}
OPENCELLID_COLUMNS = (
    "radio",
    "mcc",
    "net",
    "area",
    "cell",
    "unit",
    "lon",
    "lat",
    "range",
    "samples",
    "changeable",
    "created",
    "updated",
    "averageSignal",
)
OPENCELLID_MARGIN_DEG = 1.0


def _download_opencellid(mcc: int, token: str, path: Path, log: Log) -> Path:
    log(f"downloading OpenCelliD's file for MCC {mcc} (token withheld)")
    params = {"token": token, "type": "mcc", "file": f"{mcc}.csv.gz"}
    try:
        with httpx.stream("GET", OPENCELLID_URL, params=params, timeout=300) as r:
            status = r.status_code
            if status == 200:
                with path.open("wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
    except httpx.HTTPError as e:
        # the request's URL carries the token: say what failed, never where
        raise RuntimeError(f"OpenCelliD did not answer ({type(e).__name__})") from None
    if status != 200:
        raise RuntimeError(f"OpenCelliD answered HTTP {status} for MCC {mcc}")
    if path.read_bytes()[:2] != b"\x1f\x8b":
        # a refused token or a spent daily allowance comes back as a short text body
        text = path.read_bytes()[:200].decode("utf-8", "replace").replace(token, "<token>")
        raise RuntimeError(f"OpenCelliD sent no file for MCC {mcc}: {text.strip()!r}")
    return path


def _iso_day(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, UTC).date().isoformat()


def opencellid_rows(
    raw: bytes, bounds: tuple[float, float, float, float]
) -> tuple[list[dict[str, Any]], int]:
    """The gzipped CSV's cells inside `bounds`, typed, and how many fell outside."""
    rows, outside = [], 0
    text = gzip.decompress(raw).decode("utf-8")
    for r in csv.reader(io.StringIO(text)):
        if not r or r[0] == "radio":  # the files carry no header; tolerate one
            continue
        rec = dict(zip(OPENCELLID_COLUMNS, r, strict=False))
        lon, lat = float(rec["lon"]), float(rec["lat"])
        if not (bounds[0] <= lon <= bounds[2] and bounds[1] <= lat <= bounds[3]):
            outside += 1
            continue
        rows.append(
            {
                "radio": rec["radio"],
                "mcc": int(rec["mcc"]),
                "net": int(rec["net"]),
                "area": int(rec["area"]),
                "cell": int(rec["cell"]),
                "lon": lon,
                "lat": lat,
                "range_m": int(rec["range"]),
                "samples": int(rec["samples"]),
                "created": _iso_day(int(rec["created"])),
                "updated": _iso_day(int(rec["updated"])),
            }
        )
    return rows, outside


def _gzip_day(raw: bytes) -> str | None:
    """The day OpenCelliD wrote the file, from the gzip header's MTIME."""
    mtime = int.from_bytes(raw[4:8], "little")
    return _iso_day(mtime) if mtime else None


def mirror_opencellid(
    store: ObjectStore,
    iso3: str = "MOZ",
    token: str | None = None,
    log: Log = print,
    files: dict[int, Path] | None = None,
) -> dict[str, Any]:
    """Download (or take from `files`, already downloaded) the country's MCC files, keep the
    cells inside its box, and publish one Parquet under `opencellid/<file day>`."""
    work = workdir()
    x0, y0, x1, y1 = COUNTRY_BOUNDS[iso3]
    m = OPENCELLID_MARGIN_DEG
    bounds = (x0 - m, y0 - m, x1 + m, y1 + m)
    rows: list[dict[str, Any]] = []
    outside, days = 0, []
    for mcc in OPENCELLID_MCC[iso3]:
        if files and mcc in files:
            path = files[mcc]
        else:
            if not token:
                raise RuntimeError("OPENCELLID_TOKEN is not set; the download needs it")
            path = _download_opencellid(mcc, token, work / f"{mcc}.csv.gz", log)
        raw = path.read_bytes()
        got, out = opencellid_rows(raw, bounds)
        rows += got
        outside += out
        days.append(_gzip_day(raw) or datetime.now(UTC).date().isoformat())
    version = max(days)
    table = pa.Table.from_pylist(
        sorted(rows, key=lambda r: (r["radio"], r["net"], r["area"], r["cell"]))
    )
    out_path = work / "opencellid_cells.parquet"
    pq.write_table(table, out_path, compression="zstd")
    radios: dict[str, int] = {}
    for r in rows:
        radios[r["radio"]] = radios.get(r["radio"], 0) + 1
    log(f"opencellid {iso3}: {len(rows):,} cells kept, {outside} outside the box, {radios}")
    key = layout.extract(iso3, "opencellid", version, out_path.name)
    upload(store, key, out_path, "application/octet-stream")
    entry = entry_for(
        "opencellid", version, iso3, store, key, out_path, "parquet", "EPSG:4326", bounds,
        released=version,
        notes=(
            f"OpenCelliD's cells for MCC {', '.join(map(str, OPENCELLID_MCC[iso3]))} as "
            f"published on {version}, from {OPENCELLID_URL}?type=mcc (token withheld); cells "
            f"placed outside the country's box with a {m:g} degree margin dropped"
        ),
        extra={"cells": len(rows), "outside_box": outside, "by_radio": radios},
    )  # fmt: skip
    si.publish(store, [entry])
    return {"entries": [entry.model_dump(mode="json")]}


MAP_WCS = "https://data.malariaatlas.org/geoserver/Accessibility/ows"
# the release's coverage ids, the 2020 surfaces of 2019's data (Weiss et al. 2020)
MAP_COVERAGES = {
    "map-health-motorised": "Accessibility__202001_Global_Motorized_Travel_Time_to_Healthcare",
    "map-health-walking": "Accessibility__202001_Global_Walking_Only_Travel_Time_To_Healthcare",
}
MAP_VERSION = "202001"
MAP_MARGIN_DEG = 0.2
MAP_NODATA = -9999.0


def _wcs_params(
    coverage: str, bounds: tuple[float, float, float, float]
) -> list[tuple[str, str | int | float | bool | None]]:
    x0, y0, x1, y1 = bounds
    return [
        ("service", "WCS"),
        ("version", "2.0.1"),
        ("request", "GetCoverage"),
        ("coverageId", coverage),
        ("format", "image/geotiff"),
        ("subset", f"Long({x0:g},{x1:g})"),
        ("subset", f"Lat({y0:g},{y1:g})"),
    ]


def _get_wcs(
    coverage: str, bounds: tuple[float, float, float, float], path: Path, log: Log
) -> Path:
    log(f"reading {coverage} over {bounds} from {MAP_WCS}")
    with httpx.stream("GET", MAP_WCS, params=_wcs_params(coverage, bounds), timeout=600) as r:
        r.raise_for_status()
        if "tiff" not in r.headers.get("content-type", ""):
            raise RuntimeError(f"MAP's WCS sent {r.headers.get('content-type')} for {coverage}")
        with path.open("wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    return path


def mirror_map_health(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    """Both surfaces over the country's box, as COGs with no data at -9999 (the sea, and
    cells MAP leaves empty)."""
    import numpy as np
    import rasterio

    from gisele.data import raster

    work = workdir()
    x0, y0, x1, y1 = COUNTRY_BOUNDS[iso3]
    m = MAP_MARGIN_DEG
    bounds = (round(x0 - m, 4), round(y0 - m, 4), round(x1 + m, 4), round(y1 + m, 4))
    entries = []
    for dataset_id, coverage in MAP_COVERAGES.items():
        src = _get_wcs(coverage, bounds, work / f"{dataset_id}-wcs.tif", log)
        with rasterio.open(src) as ds:
            arr = ds.read(1).astype(np.float32)
            tr = tuple(ds.transform)[:6]
            nd = ds.nodata
        bad = ~np.isfinite(arr) | (arr < 0)
        if nd is not None:
            bad |= arr == nd
        arr[bad] = MAP_NODATA
        out = work / f"{dataset_id}.tif"
        raster.write_cog(str(out), arr, tr, "EPSG:4326", MAP_NODATA, 256)
        valid = arr[arr != MAP_NODATA]
        stats = {
            "shape": list(arr.shape),
            "valid_cells": int(valid.size),
            "median_min": round(float(np.median(valid)), 1),
            "p99_min": round(float(np.percentile(valid, 99)), 1),
            "max_min": round(float(valid.max()), 1),
        }
        log(f"{dataset_id}: {stats}")
        key = layout.extract(iso3, dataset_id, MAP_VERSION, out.name)
        upload(store, key, out, "image/tiff")
        notes = (
            f"travel time to the nearest health care facility in minutes, 30 arc-seconds; "
            f"MAP's coverage {coverage} read through {MAP_WCS} (WCS 2.0.1) over the country's "
            f"box with a {m:g} degree margin; no data -9999"
        )
        entry = entry_for(
            dataset_id, MAP_VERSION, iso3, store, key, out, "cog", "EPSG:4326", bounds,
            released="2020-01", notes=notes, extra=stats,
        )  # fmt: skip
        entries.append(entry)
    si.publish(store, entries)
    return {"entries": [e.model_dump(mode="json") for e in entries]}


WPDX_URL = "https://data.waterpointdata.org/resource/jfkt-jmqa.csv"
WPDX_META = "https://data.waterpointdata.org/api/views/jfkt-jmqa.json"
WPDX_COLUMNS = {
    "row_id": int,
    "lon_deg": float,
    "lat_deg": float,
    "report_date": str,
    "status_id": str,
    "status_clean": str,
    "water_source_clean": str,
    "water_tech_clean": str,
    "water_tech_category": str,
    "install_year": int,
    "management_clean": str,
    "source": str,
    "clean_adm1": str,
    "clean_adm2": str,
}
DPORTAL_URL = "https://d-portal.org/q.csv"
ISO3_TO_ISO2 = {"MOZ": "MZ", "KEN": "KE", "UGA": "UG", "RWA": "RW", "NGA": "NG"}


def _get_text(url: str, params: dict[str, str], log: Log) -> str:
    log(f"reading {url} {params}")
    r = httpx.get(url, params=params, timeout=600, follow_redirects=True)
    r.raise_for_status()
    return r.text


def wpdx_rows(text: str) -> list[dict[str, Any]]:
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        rec: dict[str, Any] = {}
        for col, kind in WPDX_COLUMNS.items():
            v = (r.get(col) or "").strip()
            if kind is str:
                rec[col] = v or None
            else:
                try:
                    rec[col] = kind(float(v)) if kind is int else float(v)
                except ValueError:
                    rec[col] = None
        if rec["lon_deg"] is None or rec["lat_deg"] is None:
            continue
        rec["lon"], rec["lat"] = rec.pop("lon_deg"), rec.pop("lat_deg")
        rec["report_date"] = (rec["report_date"] or "")[:10] or None
        out.append(rec)
    return out


def mirror_wpdx(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    work = workdir()
    text = _get_text(WPDX_URL, {"$where": f"clean_country_id='{iso3}'", "$limit": "500000"}, log)
    rows = sorted(wpdx_rows(text), key=lambda r: r["row_id"] or 0)
    meta = httpx.get(WPDX_META, timeout=60).json()
    version = datetime.fromtimestamp(int(meta["rowsUpdatedAt"]), UTC).date().isoformat()
    out = work / "wpdx_points.parquet"
    pq.write_table(pa.Table.from_pylist(rows), out, compression="zstd")
    working = sum(r["status_id"] == "Yes" for r in rows)
    log(f"wpdx {iso3}: {len(rows):,} points, {working:,} reported working, version {version}")
    key = layout.extract(iso3, "wpdx-basic", version, out.name)
    upload(store, key, out, "application/octet-stream")
    entry = entry_for(
        "wpdx-basic", version, iso3, store, key, out, "parquet", "EPSG:4326",
        COUNTRY_BOUNDS[iso3], released=version,
        notes=(
            f"WPdx-Basic (jfkt-jmqa) rows with clean_country_id {iso3}, as updated on "
            f"{version}, from {WPDX_URL}; {len(WPDX_COLUMNS)} of its columns"
        ),
        extra={"points": len(rows), "status_id_yes": working},
    )  # fmt: skip
    si.publish(store, [entry])
    return {"entries": [entry.model_dump(mode="json")]}


def _day(v: str) -> str | None:
    """d-portal's dates are days since 1970-01-01."""
    try:
        return _iso_day(int(float(v)) * 86400)
    except ValueError:
        return None


def iati_rows(locations: str, sectors: str) -> list[dict[str, Any]]:
    """One row per activity and point, with the activity's main sector (its largest share,
    the lowest code on a tie) and how many activities share the point."""
    main: dict[str, tuple[float, str, str]] = {}
    for r in csv.DictReader(io.StringIO(sectors)):
        try:
            pct = float(r["sector_percent"])
        except ValueError:
            pct = 0.0
        cand = (-pct, r["sector_code"] or "", r["sector_group"] or "")
        if r["aid"] not in main or cand < main[r["aid"]]:
            main[r["aid"]] = cand
    seen: dict[tuple[str, float, float], dict[str, Any]] = {}
    for r in csv.DictReader(io.StringIO(locations)):
        try:
            lon, lat = float(r["location_longitude"]), float(r["location_latitude"])
        except ValueError:
            continue
        k = (r["aid"], lon, lat)
        if k in seen:
            continue
        prec = r["location_precision"]
        status = r["status_code"]
        sec = main.get(r["aid"])
        seen[k] = {
            "aid": r["aid"],
            "title": None if r["title"] == "null" else r["title"],
            "reporting": None if r["reporting"] == "null" else r["reporting"],
            "reporting_ref": None if r["reporting_ref"] == "null" else r["reporting_ref"],
            "status_code": int(status) if status.isdigit() else None,
            "start": _day(r["day_start"]),
            "end": _day(r["day_end"]),
            "location_name": None if r["location_name"] == "null" else r["location_name"],
            "lon": lon,
            "lat": lat,
            "precision": int(prec) if prec.isdigit() else None,
            "sector_code": sec[1] if sec else None,
            "sector_group": sec[2] if sec else None,
        }
    per_point: dict[tuple[float, float], set[str]] = {}
    for a, lon, lat in seen:
        per_point.setdefault((lon, lat), set()).add(a)
    rows = list(seen.values())
    for r in rows:
        r["shared_by"] = len(per_point[(r["lon"], r["lat"])])
    return sorted(rows, key=lambda r: (r["aid"], r["lon"], r["lat"]))


def mirror_iati(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    work = workdir()
    iso2 = ISO3_TO_ISO2[iso3]
    x0, y0, x1, y1 = COUNTRY_BOUNDS[iso3]
    loc_q = {
        "from": "act,location,country",
        "country_code": iso2,
        "select": "aid,reporting,reporting_ref,title,status_code,day_start,day_end,"
        "location_name,location_longitude,location_latitude,location_precision",
        "location_longitude_gteq": f"{x0:g}",
        "location_longitude_lteq": f"{x1:g}",
        "location_latitude_gteq": f"{y0:g}",
        "location_latitude_lteq": f"{y1:g}",
        "limit": "-1",
    }
    sec_q = {
        "from": "act,sector,country",
        "country_code": iso2,
        "select": "aid,sector_group,sector_code,sector_percent",
        "limit": "-1",
    }
    rows = iati_rows(_get_text(DPORTAL_URL, loc_q, log), _get_text(DPORTAL_URL, sec_q, log))
    version = datetime.now(UTC).date().isoformat()
    out = work / "iati_activity_points.parquet"
    pq.write_table(pa.Table.from_pylist(rows), out, compression="zstd")
    acts = len({r["aid"] for r in rows})
    log(f"iati {iso3}: {len(rows):,} activity points, {acts:,} activities, read {version}")
    key = layout.extract(iso3, "iati-dportal", version, out.name)
    upload(store, key, out, "application/octet-stream")
    entry = entry_for(
        "iati-dportal", version, iso3, store, key, out, "parquet", "EPSG:4326",
        COUNTRY_BOUNDS[iso3], released=version,
        notes=(
            f"IATI activities for recipient country {iso2} with a point in the country's "
            f"box, read from {DPORTAL_URL} on {version} (locations and sectors); one row per "
            "activity and point; each activity keeps its publisher's licence"
        ),
        extra={"activity_points": len(rows), "activities": acts},
    )  # fmt: skip
    si.publish(store, [entry])
    return {"entries": [entry.model_dump(mode="json")]}
