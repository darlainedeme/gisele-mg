"""Mirrors of the gridded sources productive use v2 reads, cut to a country and published as small
tables of cell centres, so a run reads them by bbox.

    uv run python -m gisele.data.mirror.productive_sources MOZ glw4 ggcmi mapspam [--publish]

- `glw4`: FAO Gridded Livestock of the World 4, cattle 2015, 5 arc-minutes (Harvard
  Dataverse doi 10.7910/DVN/LHBICE, CC0 1.0 on the record). The dasymetric head count
  over the cell's land area in km2 gives heads per km2.
- `ggcmi`: the GGCMI Phase 3 crop calendar (Jaegermeyr et al. 2021, Zenodo 5062513, CC BY
  4.0), 0.5 degrees, rainfed planting and maturity day of year per crop.
- `mapspam`: MapSPAM 2020 v2r2 production (IFPRI, Harvard Dataverse doi 10.7910/DVN/SWPENT, CC BY
  4.0 under IFPRI's terms s4), 5 arc-minutes, all technologies, tonnes per cell.

The FAO GIEWS calendar is not used (fao.org's terms are non-commercial).
"""

from __future__ import annotations

import argparse
import io
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

GLW4_VERSION = "2015-cattle-dvn-LHBICE-v1"
GLW4_FILES = {"heads": 6769711, "area_km2": 6769715}  # 5_Ct_2015_Da.tif, 8_Areakm.tif
GGCMI_VERSION = "phase3-v1.01-zenodo-5062513"
GGCMI_CROPS = {
    "maize": "mai",
    "rice": "ri1",
    "sorghum": "sor",
    "millet": "mil",
    "cassava": "cas",
    "groundnut": "nut",
    "soybean": "soy",
    "sunflower": "sun",
}
MAPSPAM_VERSION = "2020-v2r2"
MAPSPAM_INCOMING = "incoming/mapspam/spam2020V2r2_global_production.geotiff.zip"
# SPAM crop codes the engine reads (tonnes, all technologies)
MAPSPAM_CROPS = {
    "maize": "MAIZ",
    "rice": "RICE",
    "sorghum": "SORG",
    "pearl_millet": "PMIL",
    "small_millet": "MILL",  # SPAM 2020 names small millets MILL
    "cassava": "CASS",
    "groundnut": "GROU",
    "sesame": "SESA",
    "sunflower": "SUNF",
    "soybean": "SOYB",
}


def _dv(fid: int) -> bytes:
    with httpx.Client(follow_redirects=True, timeout=600) as c:
        r = c.get(f"https://dataverse.harvard.edu/api/access/datafile/{fid}")
        r.raise_for_status()
        return r.content


def _cut(
    path: str, bounds: tuple[float, float, float, float], band: int = 1
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Cell centres and values of a raster inside bounds (nodata and non-finite dropped)."""
    import rasterio
    from rasterio.windows import from_bounds

    with rasterio.open(path) as r:
        win = from_bounds(*bounds, transform=r.transform).round_offsets().round_lengths()
        data = r.read(band, window=win).astype(np.float64)
        t = r.window_transform(win)
        nod = r.nodata
    rows, cols = np.indices(data.shape)
    lon = t.c + (cols + 0.5) * t.a
    lat = t.f + (rows + 0.5) * t.e
    ok = np.isfinite(data)
    if nod is not None:
        ok &= data != nod
    ok &= data > -1e30
    return lon[ok], lat[ok], data[ok]


def glw4(bounds: tuple[float, float, float, float], work: Path) -> pa.Table:
    paths = {}
    for k, fid in GLW4_FILES.items():
        p = work / f"glw4_{k}.tif"
        if not p.exists():
            p.write_bytes(_dv(fid))
        paths[k] = str(p)
    lon, lat, heads = _cut(paths["heads"], bounds)
    lon2, lat2, area = _cut(paths["area_km2"], bounds)
    amap = {(round(a, 5), round(b, 5)): v for a, b, v in zip(lon2, lat2, area, strict=True)}
    dens = np.array(
        [
            h / amap.get((round(a, 5), round(b, 5)), np.nan)
            for a, b, h in zip(lon, lat, heads, strict=True)
        ]
    )
    ok = np.isfinite(dens)
    return pa.table(
        {
            "lon": np.round(lon[ok], 6),
            "lat": np.round(lat[ok], 6),
            "cattle_heads": np.round(heads[ok], 2),
            "cattle_per_km2": np.round(dens[ok], 4),
        }
    )


def ggcmi(bounds: tuple[float, float, float, float], work: Path) -> pa.Table:
    rows: dict[str, list[Any]] = {
        "crop": [],
        "lon": [],
        "lat": [],
        "planting_day": [],
        "maturity_day": [],
    }
    for crop, code in GGCMI_CROPS.items():
        name = f"{code}_rf_ggcmi_crop_calendar_phase3_v1.01.nc4"
        p = work / name
        if not p.exists():
            with httpx.Client(follow_redirects=True, timeout=600) as c:
                r = c.get(f"https://zenodo.org/records/5062513/files/{name}?download=1")
                r.raise_for_status()
                p.write_bytes(r.content)
        lon, lat, plant = _ggcmi_var(p, "planting_day", bounds)
        _, _, mat = _ggcmi_var(p, "maturity_day", bounds)
        for a, b, x, y in zip(lon, lat, plant, mat, strict=True):
            rows["crop"].append(crop)
            rows["lon"].append(round(float(a), 4))
            rows["lat"].append(round(float(b), 4))
            rows["planting_day"].append(round(x))
            rows["maturity_day"].append(round(y))
    return pa.table(rows)


def _ggcmi_var(
    p: Path, var: str, bounds: tuple[float, float, float, float]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    import rasterio

    with rasterio.open(f'netcdf:"{p}":{var}') as r:
        data = r.read(1).astype(np.float64)
        h, w = data.shape
    # a global 0.5 degree grid, north up from 90N (GGCMI Phase 3 README)
    res = 360.0 / w
    rows, cols = np.indices(data.shape)
    lon = -180.0 + (cols + 0.5) * res
    lat = 90.0 - (rows + 0.5) * (180.0 / h)
    if h and lat[0, 0] < lat[-1, 0]:
        lat = lat[::-1]
    inb = (lon >= bounds[0]) & (lon <= bounds[2]) & (lat >= bounds[1]) & (lat <= bounds[3])
    ok = inb & np.isfinite(data) & (data > 0) & (data < 400)
    return lon[ok], lat[ok], data[ok]


def mapspam(
    bounds: tuple[float, float, float, float], zip_bytes: bytes, kind: str = "P"
) -> pa.Table:
    """`kind` P: production (t), H: harvested area (ha)."""
    z = zipfile.ZipFile(io.BytesIO(zip_bytes))
    names = z.namelist()
    cols: dict[str, Any] = {}
    base: tuple[np.ndarray, np.ndarray] | None = None
    with tempfile.TemporaryDirectory() as tmp:
        for crop, code in MAPSPAM_CROPS.items():
            hit = [n for n in names if n.endswith(".tif") and f"_{kind}_{code}_A" in n.upper()]
            if not hit:
                raise KeyError(f"no SPAM file for {code} in the zip")
            p = Path(tmp) / Path(hit[0]).name
            p.write_bytes(z.read(hit[0]))
            lon, lat, v = _cut_full(str(p), bounds)
            if base is None:
                base = (lon, lat)
                cols["lon"] = np.round(lon, 6)
                cols["lat"] = np.round(lat, 6)
            cols[f"{crop}_t"] = np.round(np.where(np.isfinite(v) & (v > 0), v, 0.0), 3)
    t = pa.table(cols)
    keep = np.zeros(t.num_rows, dtype=bool)
    for c in t.column_names:
        if c.endswith("_t"):
            keep |= np.asarray(t.column(c).to_pylist(), dtype=float) > 0
    return t.filter(pa.array(keep))


def _cut_full(
    path: str, bounds: tuple[float, float, float, float]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    import rasterio
    from rasterio.windows import from_bounds

    with rasterio.open(path) as r:
        win = from_bounds(*bounds, transform=r.transform).round_offsets().round_lengths()
        data = r.read(1, window=win).astype(np.float64)
        t = r.window_transform(win)
        if r.nodata is not None:
            data = np.where(data == r.nodata, np.nan, data)
    rows, cols = np.indices(data.shape)
    return (t.c + (cols + 0.5) * t.a).ravel(), (t.f + (rows + 0.5) * t.e).ravel(), data.ravel()


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - a batch job
    import shapely

    from gisele.data import layout
    from gisele.data.adapters import _key_of
    from gisele.data.catalogue import Catalogue
    from gisele.data.mirror.common import entry_for, upload
    from gisele.data.storage import private_store, public_store

    ap = argparse.ArgumentParser()
    ap.add_argument("iso3")
    ap.add_argument("what", nargs="+", choices=["glw4", "ggcmi", "mapspam"])
    ap.add_argument("--work", default="/tmp/gisele-productive-sources")
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args(argv)
    store = public_store()
    if store is None:
        print("no public bucket configured")
        return 1
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    cat = Catalogue.load(store)  # the shared catalogue, read only for the inputs
    v2cat = Catalogue.load(store, prefix=layout.PRODUCTIVE_V2_CATALOGUE)
    e = next(
        x
        for x in cat.entries
        if x.dataset_id == "overture-division-areas" and x.iso3 == args.iso3 and not x.superseded_by
    )
    key = _key_of(store, e.uri).rsplit("/", 1)[0] + "/country.parquet"
    border = shapely.union_all(
        shapely.from_wkb(
            pq.read_table(io.BytesIO(store.get_bytes(key))).column("geometry").to_pylist()
        )
    )
    xmin, ymin, xmax, ymax = border.bounds
    bounds = (xmin - 0.5, ymin - 0.5, xmax + 0.5, ymax + 0.5)
    entries = []
    for what in args.what:
        if what == "glw4":
            t, ds, ver, fname, rel = (
                glw4(bounds, work),
                "glw4",
                GLW4_VERSION,
                "cattle.parquet",
                "2022-12-02",
            )
        elif what == "ggcmi":
            t, ds, ver, fname, rel = (
                ggcmi(bounds, work),
                "ggcmi-crop-calendar",
                GGCMI_VERSION,
                "calendar.parquet",
                "2021-07-02",
            )
        else:
            priv = private_store()
            t, ds, ver, fname, rel = (
                mapspam(bounds, priv.get_bytes(MAPSPAM_INCOMING)),
                "mapspam-2020",
                MAPSPAM_VERSION,
                "production.parquet",
                "2024",
            )
        p = work / f"{ds}.parquet"
        pq.write_table(t, p, compression="zstd")
        print(f"{ds}: {t.num_rows} cells, columns {t.column_names}")
        if args.publish:
            k = layout.extract(args.iso3, ds, ver, fname)
            upload(store, k, p, "application/octet-stream")
            entries.append(
                entry_for(
                    ds,
                    ver,
                    args.iso3,
                    store,
                    k,
                    p,
                    "parquet",
                    "EPSG:4326",
                    bounds,
                    released=rel,
                    notes="cell centres inside the country's bounds plus half a degree",
                )
            )
    if entries:
        for en in entries:
            v2cat.add(en)
        v2cat.publish(store, entries, prefix=layout.PRODUCTIVE_V2_CATALOGUE)
        print("catalogue updated:", [f"{en.dataset_id}@{en.version}" for en in entries])
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
