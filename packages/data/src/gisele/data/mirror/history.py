"""Mirrors for "How this place has changed": the time series.

Each national raster series becomes one multi-band COG per country in the public
bucket, one band per year or epoch and pixel-interleaved, so a site reads every year
of a series in one windowed request. Band descriptions carry the year.

- `ntl-li-harmonised`: Li et al. harmonised DMSP and VIIRS night lights, v10, 1 km,
  1992 to 2024 (figshare, CC BY 4.0).
- `ntl-black-marble`: NASA Black Marble VNP46A4 annual radiance, 15 arc-seconds, 2012
  onward (LAADS DAAC, Earthdata token), with the quantile map that joins it to the Li
  series (`join.json`, see `quantile_map`).
- `ghsl-built-s`: GHSL built-up surface, 3 arc-seconds, epochs 1975 to 2030.
- `ghsl-pop`: GHSL population, 3 arc-seconds, epochs 2020, 2025 and 2030.
- `worldpop-series`: WorldPop Global2 constrained population, 100 m, 2015 to 2030.
- `worldpop-agesex`: WorldPop Global2 age and sex structures for 2025, summed to
  30 arc-seconds (the pyramid needs shares; the 100 m total comes from the series).
- `ob-temporal`: the index of Google Open Buildings 2.5D Temporal tiles over the
  country (read live, at the 4 m overview, from Google's public bucket).
- `un-wpp`: the national totals of UN WPP 2024, medium variant, a table.

Every job downloads to a scratch folder one source file at a time and deletes it once
used, so the disk holds one year of one series at a time.
"""

from __future__ import annotations

import gzip
import io
import json
import os
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from gisele.data import layout
from gisele.data.mirror.common import Log, entry_for, upload, workdir
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.sources import (
    BLACK_MARBLE_URL,
    BLACK_MARBLE_VERSION,
    BLACK_MARBLE_YEARS,
    GHSL_EPOCHS,
    GHSL_POP_EPOCHS,
    GHSL_R2023A,
    GHSL_TILE_URL,
    LI_NTL_ARTICLE,
    LI_NTL_VERSION,
    LI_NTL_YEARS,
    OB_TEMPORAL_BUCKET,
    OB_TEMPORAL_VERSION,
    OB_TEMPORAL_YEARS,
    WORLDPOP_AGES,
    WORLDPOP_AGESEX_URL,
    WORLDPOP_AGESEX_YEAR,
    WORLDPOP_RELEASE,
    WORLDPOP_SERIES_YEARS,
    WORLDPOP_URL,
    WPP_URL,
    WPP_VERSION,
)
from gisele.data.storage import ObjectStore

MARGIN_DEG = 0.1
# the Black Marble grid: 10 degree tiles of 2400 pixels, h from -180, v from +90
BM_RES = 10.0 / 2400
BM_LAYER = "HDFEOS/GRIDS/VIIRS_Grid_DNB_2d/Data_Fields/AllAngle_Composite_Snow_Free"
# quantiles kept for the join of Black Marble to the Li series
QUANTILES = np.linspace(0.0, 1.0, 2001)


# --------------------------------------------------------------------------- helpers


def _download(
    url: str, path: Path, log: Log, headers: dict[str, str] | None = None, attempts: int = 4
) -> Path:
    """Download to `path`; a connection the server drops mid-file (WorldPop's does) is
    tried again, up to `attempts` times."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    for attempt in range(1, attempts + 1):
        try:
            with httpx.stream(
                "GET", url, timeout=900, follow_redirects=True, headers=headers or {}
            ) as resp:
                resp.raise_for_status()
                with tmp.open("wb") as fh:
                    for chunk in resp.iter_bytes(4 * 2**20):
                        fh.write(chunk)
            break
        except (httpx.TransportError, httpx.RemoteProtocolError) as exc:
            if attempt == attempts:
                raise
            log(f"retrying {url.rsplit('/', 1)[-1]} ({type(exc).__name__}, attempt {attempt})")
    tmp.replace(path)
    log(f"downloaded {url.rsplit('/', 1)[-1]} ({path.stat().st_size / 1e6:.1f} MB)")
    return path


def _prefetch(jobs: Sequence[tuple[str, Path]], log: Log, workers: int = 4) -> list[Any]:
    """Downloads started `workers` at a time, in order; the caller waits on each future
    as it needs the file. WorldPop's server gives each connection about 1.5 MB/s."""
    from concurrent.futures import ThreadPoolExecutor

    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="mirror-dl")
    futures = [pool.submit(_download, url, path, log) for url, path in jobs]
    pool.shutdown(wait=False)
    return futures


def _bounds(iso3: str) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = COUNTRY_BOUNDS[iso3]
    return (x0 - MARGIN_DEG, y0 - MARGIN_DEG, x1 + MARGIN_DEG, y1 + MARGIN_DEG)


def snapped_grid(
    bounds: tuple[float, float, float, float], res: float, x_origin: float, y_origin: float
) -> tuple[tuple[float, float, float, float, float, float], int, int]:
    """A north-up grid of `res` covering `bounds`, its edges on the source's lattice
    (`x_origin`, `y_origin` any pixel corner of the source), so no pixel is resampled."""
    x0, y0, x1, y1 = bounds
    c0 = np.floor((x0 - x_origin) / res)
    c1 = np.ceil((x1 - x_origin) / res)
    r0 = np.floor((y_origin - y1) / res)
    r1 = np.ceil((y_origin - y0) / res)
    left = x_origin + c0 * res
    top = y_origin - r0 * res
    return (res, 0.0, left, 0.0, -res, top), int(c1 - c0), int(r1 - r0)


class StackWriter:
    """A multi-band tiled GeoTIFF written band by band, then copied to a COG."""

    def __init__(
        self,
        path: Path,
        transform: tuple[float, float, float, float, float, float],
        width: int,
        height: int,
        count: int,
        dtype: str,
        nodata: float | None,
        labels: Sequence[str],
    ) -> None:
        import rasterio
        from affine import Affine

        self.path = path
        self.tmp = path.with_suffix(".stack.tif")
        self.labels = list(labels)
        self.dst = rasterio.open(
            self.tmp,
            "w",
            driver="GTiff",
            width=width,
            height=height,
            count=count,
            dtype=dtype,
            crs="EPSG:4326",
            transform=Affine(*transform),
            nodata=nodata,
            tiled=True,
            blockxsize=256,
            blockysize=256,
            interleave="band",
            compress="DEFLATE",
            predictor=3 if np.dtype(dtype).kind == "f" else 2,
            BIGTIFF="YES",
        )

    def write(self, band: int, data: np.ndarray, window: Any = None) -> None:
        self.dst.write(data, band, window=window)

    def close(self) -> dict[str, Any]:
        import rasterio
        from rasterio.shutil import copy as rio_copy

        for i, label in enumerate(self.labels, start=1):
            self.dst.set_band_description(i, label)
        info = {
            "shape": [self.dst.height, self.dst.width],
            "count": self.dst.count,
            "dtype": self.dst.dtypes[0],
            "nodata": self.dst.nodata,
            "transform": list(self.dst.transform)[:6],
        }
        self.dst.close()
        with rasterio.Env(GDAL_NUM_THREADS="ALL_CPUS", GDAL_CACHEMAX=1024):
            rio_copy(
                self.tmp,
                self.path,
                driver="COG",
                COMPRESS="DEFLATE",
                PREDICTOR="YES",
                BLOCKSIZE=256,
                INTERLEAVE="PIXEL",
                OVERVIEWS="NONE",
                BIGTIFF="IF_SAFER",
            )
        self.tmp.unlink()
        info["bytes"] = self.path.stat().st_size
        return info


def _publish(
    store: ObjectStore,
    dataset_id: str,
    version: str,
    iso3: str,
    path: Path,
    info: dict[str, Any],
    notes: str,
    extra: dict[str, Any],
    released: str | None = None,
    fmt: str = "cog",
    content_type: str = "image/tiff",
) -> dict[str, Any]:
    key = layout.extract(iso3, dataset_id, version, path.name)
    upload(store, key, path, content_type)
    entry = entry_for(
        dataset_id,
        version,
        iso3,
        store,
        key,
        path,
        fmt,
        "EPSG:4326",
        COUNTRY_BOUNDS[iso3],
        released=released,
        notes=notes,
        extra={**extra, **{k: v for k, v in info.items() if k != "transform"}},
    )
    return entry.model_dump(mode="json")


def _read_into(
    src_path: str,
    transform: tuple[float, float, float, float, float, float],
    width: int,
    height: int,
    fill: float,
    dtype: str,
) -> np.ndarray:
    """The source's pixels on the target grid (same lattice, so a plain window)."""
    import rasterio
    from rasterio.windows import Window

    out = np.full((height, width), fill, dtype=dtype)
    with rasterio.open(src_path) as src:
        st = src.transform
        res = transform[0]
        col_off = round((transform[2] - st.c) / res)
        row_off = round((st.f - transform[5]) / res)
        win = Window(col_off, row_off, width, height)
        data = src.read(1, window=win, boundless=True, fill_value=fill)
        if src.nodata is not None and src.nodata != fill:
            data = np.where(data == src.nodata, fill, data)
        out[:] = data.astype(dtype, copy=False)
    return out


# --------------------------------------------------------------------------- Li et al.


# the v10 record's files, pinned (figshare's API answers 403 to scripted clients; the
# download host serves them): year to file id
LI_FILE_IDS = {
    1992: 17626052, 1993: 17626055, 1994: 17626061, 1995: 17626067, 1996: 17626070,
    1997: 17626073, 1998: 17626079, 1999: 17626082, 2000: 17626085, 2001: 17626088,
    2002: 17626091, 2003: 17626094, 2004: 17626097, 2005: 17626100, 2006: 17626103,
    2007: 17626109, 2008: 17626016, 2009: 17626019, 2010: 17626022, 2011: 17626025,
    2012: 17626031, 2013: 17626034, 2014: 57065276, 2015: 57065321, 2016: 57065291,
    2017: 57065282, 2018: 57065288, 2019: 57065285, 2020: 57065297, 2021: 57065294,
    2022: 57065303, 2023: 57065300, 2024: 57065306,
}  # fmt: skip


def li_files() -> dict[int, str]:
    """Year to download URL of the Li series (v10)."""
    return {y: f"https://ndownloader.figshare.com/files/{i}" for y, i in LI_FILE_IDS.items()}


def mirror_li(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    import rasterio

    urls = li_files()
    years = [y for y in LI_NTL_YEARS if y in urls]
    work = workdir()
    first = _download(urls[years[0]], work / f"li_{years[0]}.tif", log)
    with rasterio.open(first) as src:
        st = src.transform
    transform, width, height = snapped_grid(_bounds(iso3), st.a, st.c, st.f)
    cog = work / f"{iso3.lower()}_ntl_li_{years[0]}_{years[-1]}.tif"
    writer = StackWriter(
        cog, transform, width, height, len(years), "uint8", None, [str(y) for y in years]
    )
    min_lit: dict[str, int] = {}
    for i, year in enumerate(years, start=1):
        path = first if i == 1 else _download(urls[year], work / f"li_{year}.tif", log)
        data = _read_into(str(path), transform, width, height, 0, "int16")
        lit = data[data > 0]
        min_lit[str(year)] = int(lit.min()) if lit.size else 0
        writer.write(i, np.clip(data, 0, 255).astype("uint8"))
        path.unlink()
    info = writer.close()
    log(f"Li stack {info['shape']} x {info['count']} bands, {info['bytes'] / 1e6:.1f} MB")
    entry = _publish(
        store,
        "ntl-li-harmonised",
        LI_NTL_VERSION,
        iso3,
        cog,
        info,
        notes="one band per year (band description = year), DN 0 to 63; DMSP calibrated "
        "to 2013, simulated DMSP-like from VIIRS from 2014",
        extra={"years": years, "source": LI_NTL_ARTICLE, "min_lit_dn": min_lit},
        released=LI_NTL_VERSION,
    )
    return {"entries": [entry], "info": {"years": years, "min_lit_dn": min_lit}}


# --------------------------------------------------------------------------- Black Marble


def _bm_tiles(bounds: tuple[float, float, float, float]) -> list[tuple[int, int]]:
    x0, y0, x1, y1 = bounds
    hs = range(int((x0 + 180) // 10), int((x1 + 180) // 10) + 1)
    vs = range(int((90 - y1) // 10), int((90 - y0) // 10) + 1)
    return [(h, v) for h in hs for v in vs]


def _bm_listing(year: int, token: str) -> dict[str, str]:
    url = BLACK_MARBLE_URL.format(year=year) + ".json"
    resp = httpx.get(url, timeout=60, headers={"Authorization": f"Bearer {token}"})
    resp.raise_for_status()
    out = {}
    for f in resp.json()["content"]:
        name = f["name"]
        if name.endswith(".h5"):
            out[name.split(".")[2]] = name
    return out


def mirror_black_marble(
    store: ObjectStore, iso3: str = "MOZ", log: Log = print, li_url: str | None = None
) -> dict[str, Any]:
    """The VNP46A4 series (all-angle, snow-free composite, nW/cm2/sr), and the quantile
    map that puts each year's radiance on the Li DN scale (`join.json`)."""
    import rasterio

    token = os.environ.get("EARTHDATA_TOKEN")
    if not token:
        raise RuntimeError("EARTHDATA_TOKEN is not set")
    headers = {"Authorization": f"Bearer {token}"}
    bounds = _bounds(iso3)
    transform, width, height = snapped_grid(bounds, BM_RES, -180.0, 90.0)
    tiles = _bm_tiles(bounds)
    work = workdir()
    years: list[int] = []
    for year in BLACK_MARBLE_YEARS:
        try:
            listing = _bm_listing(year, token)
        except httpx.HTTPError:
            continue
        if all(f"h{h:02d}v{v:02d}" in listing for h, v in tiles):
            years.append(year)
    cog = work / f"{iso3.lower()}_ntl_black_marble_{years[0]}_{years[-1]}.tif"
    writer = StackWriter(
        cog, transform, width, height, len(years), "float32", float("nan"), [str(y) for y in years]
    )
    for i, year in enumerate(years, start=1):
        listing = _bm_listing(year, token)
        mosaic = np.full((height, width), np.nan, dtype="float32")
        for h, v in tiles:
            name = listing[f"h{h:02d}v{v:02d}"]
            path = _download(BLACK_MARBLE_URL.format(year=year) + name, work / name, log, headers)
            with rasterio.open(f'HDF5:"{path}"://{BM_LAYER}') as src:
                data = src.read(1).astype("float32")
                nodata = src.nodata
            if nodata is not None:
                data[data == nodata] = np.nan
            data[data < 0] = np.nan
            left, top = -180.0 + 10 * h, 90.0 - 10 * v
            c = round((left - transform[2]) / BM_RES)
            r = round((transform[5] - top) / BM_RES)
            # the tile's overlap with the grid
            gc0, gr0 = max(c, 0), max(r, 0)
            gc1, gr1 = min(c + 2400, width), min(r + 2400, height)
            if gc1 > gc0 and gr1 > gr0:
                mosaic[gr0:gr1, gc0:gc1] = data[gr0 - r : gr1 - r, gc0 - c : gc1 - c]
            path.unlink()
        writer.write(i, mosaic)
    info = writer.close()
    log(f"Black Marble stack {info['shape']} x {info['count']} bands, {info['bytes'] / 1e6:.1f} MB")
    entries = [
        _publish(
            store,
            "ntl-black-marble",
            BLACK_MARBLE_VERSION,
            iso3,
            cog,
            info,
            notes="one band per year (band description = year), AllAngle_Composite_Snow_Free, "
            "nW/cm2/sr, NaN where no good-quality composite",
            extra={"years": years, "source": BLACK_MARBLE_URL.format(year="{year}")},
            released=BLACK_MARBLE_VERSION,
        )
    ]
    join = None
    if li_url:
        join = quantile_maps(li_url, str(cog), iso3)
        jpath = work / "join.json"
        jpath.write_text(json.dumps(join, separators=(",", ":")))
        entries.append(
            _publish(
                store,
                "ntl-join",
                f"{LI_NTL_VERSION}-{BLACK_MARBLE_VERSION}",
                iso3,
                jpath,
                {"bytes": jpath.stat().st_size},
                notes="quantile maps from Black Marble radiance to the Li DN scale, one per "
                "overlap year, over the country's 30 arc-second cells",
                extra={"years": sorted(join["maps"])},
                fmt="json",
                content_type="application/json",
            )
        )
    return {
        "entries": entries,
        "info": {"years": years, "join_years": sorted(join["maps"]) if join else []},
    }


def quantile_map(li: np.ndarray, rad: np.ndarray) -> dict[str, list[float]]:
    """The radiance and DN at the same quantiles over the cells both cover: DN = Q_li(
    F_bm(radiance)), monotone by construction. Ties (most cells are dark in both) map
    the dark radiances to DN 0."""
    ok = np.isfinite(rad) & (li >= 0)
    r = np.quantile(rad[ok], QUANTILES)
    d = np.quantile(li[ok].astype("float64"), QUANTILES)
    return {"radiance": [round(float(x), 4) for x in r], "dn": [round(float(x), 3) for x in d]}


def quantile_maps(li_url: str, bm_path: str, iso3: str) -> dict[str, Any]:
    """Black Marble averaged onto the Li grid, then one quantile map per overlap year."""
    import rasterio
    from affine import Affine
    from rasterio.warp import Resampling, reproject

    from gisele.data.raster import open_raster

    with open_raster(li_url) as li_src, rasterio.open(bm_path) as bm_src:
        li_years = [int(d) for d in li_src.descriptions]
        bm_years = [int(d) for d in bm_src.descriptions]
        maps: dict[str, Any] = {}
        for year in sorted(set(li_years) & set(bm_years)):
            li = li_src.read(li_years.index(year) + 1)
            bm = bm_src.read(bm_years.index(year) + 1)
            dst = np.full(li.shape, np.nan, dtype="float32")
            reproject(
                bm,
                dst,
                src_transform=bm_src.transform,
                src_crs="EPSG:4326",
                src_nodata=np.nan,
                dst_transform=Affine(*list(li_src.transform)[:6]),
                dst_crs="EPSG:4326",
                dst_nodata=np.nan,
                resampling=Resampling.average,
            )
            maps[str(year)] = quantile_map(li, dst)
    return {"iso3": iso3, "quantiles": len(QUANTILES), "maps": maps}


# --------------------------------------------------------------------------- GHSL


def _ghsl_tiles(bounds: tuple[float, float, float, float]) -> list[tuple[int, int]]:
    """The R2023A 4326 tiles are 10 degrees."""
    x0, y0, x1, y1 = bounds
    top0 = 89.0995836  # R1's top edge in the 3 arc-second tiles
    cols = range(int((x0 + 180) // 10) + 1, int((x1 + 180) // 10) + 2)
    rows = range(int((top0 - y1) // 10) + 1, int((top0 - y0) // 10) + 2)
    return [(r, c) for r in rows for c in cols]


def mirror_ghsl(
    store: ObjectStore,
    iso3: str = "MOZ",
    log: Log = print,
    kind: str = "BUILT_S",
    epochs: Sequence[int] = GHSL_EPOCHS,
) -> dict[str, Any]:
    import rasterio

    dataset_id = {"BUILT_S": "ghsl-built-s", "POP": "ghsl-pop"}[kind]
    dtype, fill = ("uint16", 0) if kind == "BUILT_S" else ("float32", 0.0)
    bounds = _bounds(iso3)
    tiles = _ghsl_tiles(bounds)
    work = workdir()
    writer: StackWriter | None = None
    grid: Any = None
    for i, epoch in enumerate(epochs, start=1):
        mosaic = None
        for row, col in tiles:
            url = GHSL_TILE_URL.format(kind=kind, epoch=epoch, row=row, col=col)
            try:
                path = _download(url, work / url.rsplit("/", 1)[-1], log)
            except httpx.HTTPStatusError as exc:  # an all-sea tile is not published
                if exc.response.status_code == 404:
                    log(f"no tile R{row} C{col} for {epoch}")
                    continue
                raise
            with zipfile.ZipFile(path) as z:
                tif = next(n for n in z.namelist() if n.endswith(".tif"))
            vsi = f"/vsizip/{path}/{tif}"
            if grid is None:
                with rasterio.open(vsi) as src:
                    st = src.transform
                grid = snapped_grid(bounds, st.a, st.c, st.f)
                transform, width, height = grid
                writer = StackWriter(
                    work / f"{iso3.lower()}_ghs_{kind.lower()}_{epochs[0]}_{epochs[-1]}_3ss.tif",
                    transform,
                    width,
                    height,
                    len(epochs),
                    dtype,
                    None,
                    [str(e) for e in epochs],
                )
            transform, width, height = grid
            part = _read_into(vsi, transform, width, height, fill, dtype)
            mosaic = part if mosaic is None else np.maximum(mosaic, part)
            path.unlink()
        assert writer is not None
        assert mosaic is not None
        writer.write(i, mosaic)
        del mosaic
    assert writer is not None
    info = writer.close()
    log(f"GHSL {kind} stack {info['shape']} x {info['count']}, {info['bytes'] / 1e6:.1f} MB")
    unit = "m2 built-up per cell" if kind == "BUILT_S" else "people per cell"
    entry = _publish(
        store,
        dataset_id,
        f"{GHSL_R2023A}-{epochs[0]}-{epochs[-1]}",
        iso3,
        writer.path,
        info,
        notes=f"one band per epoch (band description = epoch), {unit}; epochs from 2025 are "
        "projections",
        extra={"epochs": list(epochs), "source": GHSL_TILE_URL, "tiles": tiles},
        released=GHSL_R2023A,
    )
    return {"entries": [entry], "info": {"epochs": list(epochs), "shape": info["shape"]}}


# --------------------------------------------------------------------------- WorldPop


def mirror_worldpop_series(
    store: ObjectStore, iso3: str = "MOZ", log: Log = print
) -> dict[str, Any]:
    import rasterio

    work = workdir()
    years = list(WORLDPOP_SERIES_YEARS)
    writer: StackWriter | None = None
    grid: Any = None
    urls = [
        WORLDPOP_URL.format(release=WORLDPOP_RELEASE, year=y, iso3=iso3, iso3l=iso3.lower())
        for y in years
    ]
    files = _prefetch([(u, work / f"wp_{y}.tif") for u, y in zip(urls, years, strict=True)], log)
    for i, fut in enumerate(files, start=1):
        path = fut.result()
        if grid is None:
            with rasterio.open(path) as src:
                st = src.transform
            grid = snapped_grid(_bounds(iso3), st.a, st.c, st.f)
            transform, width, height = grid
            writer = StackWriter(
                work / f"{iso3.lower()}_pop_{years[0]}_{years[-1]}_100m.tif",
                transform,
                width,
                height,
                len(years),
                "float32",
                float("nan"),
                [str(y) for y in years],
            )
        transform, width, height = grid
        data = _read_into(str(path), transform, width, height, np.nan, "float32")
        assert writer is not None
        writer.write(i, data)
        del data
        path.unlink()
    assert writer is not None
    info = writer.close()
    log(f"WorldPop series {info['shape']} x {info['count']}, {info['bytes'] / 1e6:.1f} MB")
    entry = _publish(
        store,
        "worldpop-series",
        f"{WORLDPOP_RELEASE}-{years[0]}-{years[-1]}",
        iso3,
        writer.path,
        info,
        notes="one band per year (band description = year), people per 100 m cell, "
        "constrained to built settlement",
        extra={"years": years, "source": WORLDPOP_URL},
        released=WORLDPOP_RELEASE,
    )
    return {"entries": [entry], "info": {"years": years, "shape": info["shape"]}}


def agesex_labels() -> list[str]:
    return [f"{sex}_{age:02d}" for sex in ("f", "m") for age in WORLDPOP_AGES]


def mirror_worldpop_agesex(
    store: ObjectStore, iso3: str = "MOZ", log: Log = print, factor: int = 10
) -> dict[str, Any]:
    """The 40 age and sex rasters for one year, each summed over `factor` by `factor`
    blocks of 100 m cells (30 arc-seconds)."""
    import rasterio

    work = workdir()
    labels = agesex_labels()
    year = WORLDPOP_AGESEX_YEAR
    writer: StackWriter | None = None
    grid: Any = None
    urls = [
        WORLDPOP_AGESEX_URL.format(
            release=WORLDPOP_RELEASE,
            year=year,
            iso3=iso3,
            iso3l=iso3.lower(),
            sex=lab.split("_")[0],
            age=int(lab.split("_")[1]),
        )
        for lab in labels
    ]
    files = _prefetch(
        [(u, work / f"as_{lab}.tif") for u, lab in zip(urls, labels, strict=True)], log
    )
    for i, fut in enumerate(files, start=1):
        path = fut.result()
        if grid is None:
            with rasterio.open(path) as src:
                st = src.transform
            fine = snapped_grid(_bounds(iso3), st.a * factor, st.c, st.f)
            (_, _, left, _, _, top), width, height = fine
            grid = ((st.a, 0.0, left, 0.0, -st.a, top), width * factor, height * factor)
            writer = StackWriter(
                work / f"{iso3.lower()}_agesex_{year}_30ss.tif",
                fine[0],
                width,
                height,
                len(labels),
                "float32",
                None,
                labels,
            )
        transform, width, height = grid
        data = _read_into(str(path), transform, width, height, 0.0, "float32")
        data = np.nan_to_num(data, nan=0.0)
        coarse = data.reshape(height // factor, factor, width // factor, factor).sum(axis=(1, 3))
        assert writer is not None
        writer.write(i, coarse.astype("float32"))
        del data
        path.unlink()
    assert writer is not None
    info = writer.close()
    log(f"WorldPop age-sex {info['shape']} x {info['count']}, {info['bytes'] / 1e6:.1f} MB")
    entry = _publish(
        store,
        "worldpop-agesex",
        f"{WORLDPOP_RELEASE}-{year}-30ss",
        iso3,
        writer.path,
        info,
        notes="one band per sex and age group (band description f_00 ... m_90), people per "
        "30 arc-second cell, summed from the 100 m constrained rasters",
        extra={"year": year, "labels": labels, "source": WORLDPOP_AGESEX_URL},
        released=WORLDPOP_RELEASE,
    )
    return {"entries": [entry], "info": {"year": year, "shape": info["shape"]}}


# --------------------------------------------------------------------------- Open Buildings


def _gcs_list(prefix: str) -> list[str]:
    names: list[str] = []
    token = None
    while True:
        params = {"prefix": prefix, "fields": "items(name),nextPageToken", "maxResults": "5000"}
        if token:
            params["pageToken"] = token
        resp = httpx.get(
            "https://storage.googleapis.com/storage/v1/b/open-buildings-temporal-data/o",
            params=params,
            timeout=60,
        )
        resp.raise_for_status()
        body = resp.json()
        names += [i["name"] for i in body.get("items", [])]
        token = body.get("nextPageToken")
        if not token:
            return names


def mirror_ob_index(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    """Every Open Buildings 2.5D Temporal tile over the country, per year: its URL, CRS
    and footprint (native and WGS84), from Google's Earth Engine manifests."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    import shapely
    from pyproj import Transformer

    x0, y0, x1, y1 = _bounds(iso3)
    country = shapely.box(x0, y0, x1, y1)
    rows: dict[str, list[Any]] = {
        k: []
        for k in ("year", "epsg", "url", "x0", "y0", "x1", "y1", "lon0", "lat0", "lon1", "lat1")
    }
    manifests = [
        n
        for n in _gcs_list(f"{OB_TEMPORAL_VERSION}/manifests/")
        if n.endswith(".json") and "_EPSG_327" in n
    ]
    for name in sorted(manifests):
        stem = name.rsplit("/", 1)[-1].removesuffix(".json")
        epsg = int(stem.split("_")[2])
        year = int(stem.split("_")[3])
        if year not in OB_TEMPORAL_YEARS:
            continue
        # a manifest's zone is within 6 degrees of the country, else skip without reading
        zone = epsg - 32700
        zlon0, zlon1 = -180 + (zone - 1) * 6, -180 + zone * 6
        if zlon1 < x0 or zlon0 > x1:
            continue
        body = httpx.get(
            f"https://storage.googleapis.com/open-buildings-temporal-data/{name}", timeout=120
        )
        body.raise_for_status()
        man = body.json()
        prefix = man["uriPrefix"].replace(
            "gs://open-buildings-temporal-data/v1", OB_TEMPORAL_BUCKET
        )
        to_ll = Transformer.from_crs(epsg, 4326, always_xy=True)
        for tile in man["tilesets"][0]["sources"]:
            a = tile["affineTransform"]
            w, h = tile["dimensions"]["width"], tile["dimensions"]["height"]
            tx0, ty1 = a["translateX"], a["translateY"]
            tx1, ty0 = tx0 + w * a["scaleX"], ty1 + h * a["scaleY"]
            lons, lats = to_ll.transform([tx0, tx1, tx1, tx0], [ty0, ty0, ty1, ty1])
            fp = shapely.box(min(lons), min(lats), max(lons), max(lats))
            if not fp.intersects(country):
                continue
            for uri in tile["uris"]:
                for k, v in zip(
                    rows,
                    (year, epsg, prefix + uri, tx0, ty0, tx1, ty1, *fp.bounds),
                    strict=True,
                ):
                    rows[k].append(v)
        log(f"{stem}: {len(rows['url'])} tiles so far")
    table = pa.table(rows)
    table = table.sort_by([("year", "ascending"), ("url", "ascending")])
    work = workdir()
    path = work / "tiles.parquet"
    pq.write_table(table, path, compression="zstd")
    entry = _publish(
        store,
        "ob-temporal",
        OB_TEMPORAL_VERSION,
        iso3,
        path,
        {"rows": table.num_rows, "bytes": path.stat().st_size},
        notes="tile index; the rasters are read live from Google's public bucket at their "
        "4 m overview (band 1, building_fractional_count)",
        extra={"years": list(OB_TEMPORAL_YEARS), "bucket": OB_TEMPORAL_BUCKET},
        fmt="parquet",
        content_type="application/vnd.apache.parquet",
    )
    return {"entries": [entry], "info": {"tiles": table.num_rows}}


# --------------------------------------------------------------------------- UN WPP


def wpp_rows(iso3s: Sequence[str], log: Log = print) -> list[dict[str, Any]]:
    """National totals, medium variant, every year from 2015 to 2050 (thousands)."""
    resp = httpx.get(WPP_URL, timeout=300, follow_redirects=True)
    resp.raise_for_status()
    text = gzip.decompress(resp.content).decode("utf-8-sig")
    import csv

    out = []
    for row in csv.DictReader(io.StringIO(text)):
        if (
            row["ISO3_code"] in iso3s
            and row["Variant"] == "Medium"
            and row["LocTypeName"] == "Country/Area"
        ):
            year = int(row["Time"])
            if 2015 <= year <= 2050:
                out.append(
                    {
                        "iso3": row["ISO3_code"],
                        "year": year,
                        "pop_thousands": float(row["PopTotal"]),
                    }
                )
    log(f"WPP rows {len(out)}")
    return sorted(out, key=lambda r: (r["iso3"], r["year"]))


JOBS: dict[str, Callable[..., dict[str, Any]]] = {
    "ntl-li": mirror_li,
    "ntl-black-marble": mirror_black_marble,
    "ghsl-built-s": lambda store, iso3="MOZ", log=print: mirror_ghsl(store, iso3, log, "BUILT_S"),
    "ghsl-pop": lambda store, iso3="MOZ", log=print: mirror_ghsl(
        store, iso3, log, "POP", GHSL_POP_EPOCHS
    ),
    "worldpop-series": mirror_worldpop_series,
    "worldpop-agesex": mirror_worldpop_agesex,
    "ob-index": mirror_ob_index,
}

__all__ = ["JOBS", "WPP_VERSION", "quantile_map", "snapped_grid", "wpp_rows"]
