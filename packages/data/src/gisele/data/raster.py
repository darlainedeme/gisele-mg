"""Windowed reads of cloud-optimised GeoTIFFs (architecture s3: one or two range
requests for a village-sized window of a country raster).

Sources are addressed by URL:
- `https://...`            public HTTPS with range support (HREA, WorldCover)
- `store://bucket/key`        our mirrors, read through GDAL's S3 driver with your keys
- `file:///path`, or a path  local files (tests, the precompute scratch)
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import numpy as np

from gisele.core.types import RasterWindow

_GDAL_OPTIONS: dict[str, str | int] = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.tiff",
    # a COG header and its tile index in the first request, without a HEAD first:
    # each round trip to an object store costs 85 ms or more
    "GDAL_INGESTED_BYTES_AT_OPEN": str(64 * 1024),
    "CPL_VSIL_CURL_USE_HEAD": "NO",
    "GDAL_HTTP_MULTIRANGE": "YES",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    # bound a stalled request instead of waiting on it
    "GDAL_HTTP_TIMEOUT": "10",
    "GDAL_HTTP_MAX_RETRY": "2",
    "GDAL_HTTP_RETRY_DELAY": "0.5",
    "VSI_CACHE": "TRUE",
    "VSI_CACHE_SIZE": str(64 * 2**20),
    "GDAL_CACHEMAX": 256,
}
_lock = threading.Lock()


def gdal_path(url: str) -> tuple[str, Any, dict[str, str]]:
    """The GDAL path for a URL, the rasterio session it needs, and extra config.

    The credentials go through a rasterio `AWSSession` (rasterio refuses them as
    plain config options); they never appear in a path, a URL or a log.
    """
    if url.startswith("store://"):
        from rasterio.session import AWSSession

        bucket_key = url[len("store://") :]
        endpoint = os.environ.get("GISELE_S3_ENDPOINT", "")
        host = endpoint.split("://", 1)[-1].rstrip("/")
        session = AWSSession(
            aws_access_key_id=os.environ.get("GISELE_S3_KEY_ID", ""),
            aws_secret_access_key=os.environ.get("GISELE_S3_SECRET", ""),
            region_name="auto",
            endpoint_url=host,
        )
        return f"/vsis3/{bucket_key}", session, {"AWS_VIRTUAL_HOSTING": "FALSE"}
    if url.startswith(("https://", "http://")):
        return f"/vsicurl/{url}", None, {}
    if url.startswith("file://"):
        # the URL's path as this system writes paths: `file:///C:/x` is `C:\x` on Windows, where
        # `/C:/x` does not open; `/x` elsewhere, as before
        from urllib.parse import urlparse
        from urllib.request import url2pathname

        return url2pathname(urlparse(url).path), None, {}
    return url, None, {}


@contextmanager
def open_raster(url: str) -> Iterator[Any]:
    import rasterio

    path, session, extra = gdal_path(url)
    env_kwargs: dict[str, Any] = {**_GDAL_OPTIONS, **extra}
    if session is not None:
        env_kwargs["session"] = session
    with rasterio.Env(**env_kwargs), rasterio.open(path) as src:
        yield src


def read_window(
    url: str,
    bounds: tuple[float, float, float, float],
    band: int = 1,
    bounds_crs: str = "EPSG:4326",
    fill: float | None = None,
) -> RasterWindow:
    """Read the pixels covering `bounds`, snapped outwards to whole pixels.

    Outside the raster the window is filled with nodata, so a site at the edge of
    a country raster reads without error; `fill` gives the value where the raster
    declares no nodata (0 otherwise), so a mosaic of tiles can tell outside from zero.
    """
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window, from_bounds

    with open_raster(url) as src:
        crs = src.crs.to_string()
        b = bounds
        if bounds_crs != crs:
            b = transform_bounds(bounds_crs, crs, *bounds, densify_pts=21)
        win = from_bounds(*b, transform=src.transform)
        col0 = int(np.floor(win.col_off))
        row0 = int(np.floor(win.row_off))
        col1 = int(np.ceil(win.col_off + win.width))
        row1 = int(np.ceil(win.row_off + win.height))
        window = Window(col0, row0, max(col1 - col0, 1), max(row1 - row0, 1))
        nodata = src.nodata
        value = nodata if nodata is not None else (fill if fill is not None else 0)
        data = src.read(band, window=window, boundless=True, fill_value=value)
        t = src.window_transform(window)
    return RasterWindow(
        data=np.asarray(data),
        transform=(t.a, t.b, t.c, t.d, t.e, t.f),
        crs=crs,
        nodata=None if nodata is None else float(nodata),
    )


def raster_info(url: str) -> dict[str, Any]:
    with open_raster(url) as src:
        return {
            "crs": src.crs.to_string(),
            "bounds": tuple(src.bounds),
            "res": tuple(src.res),
            "dtype": src.dtypes[0],
            "nodata": src.nodata,
            "width": src.width,
            "height": src.height,
        }


def write_cog(
    path: str,
    data: np.ndarray,
    transform: tuple[float, float, float, float, float, float],
    crs: str,
    nodata: float | None,
    blocksize: int = 512,
) -> None:
    """Write a single-band cloud-optimised GeoTIFF (tiled, overviews, deflate)."""
    import rasterio
    from affine import Affine

    profile = {
        "driver": "COG",
        "height": data.shape[0],
        "width": data.shape[1],
        "count": 1,
        "dtype": data.dtype.name,
        "crs": crs,
        "transform": Affine(*transform),
        "nodata": nodata,
        "compress": "DEFLATE",
        "predictor": 2 if data.dtype.kind in "iu" else 3,
        "blocksize": blocksize,
        "overview_resampling": "nearest",
    }
    with _lock, rasterio.Env(**_GDAL_OPTIONS), rasterio.open(path, "w", **profile) as dst:
        dst.write(data, 1)


def read_stack(
    url: str, bounds: tuple[float, float, float, float], pad_px: int = 1
) -> tuple[np.ndarray, tuple[float, float, float, float, float, float], tuple[str, ...], Any]:
    """Every band of a multi-band COG over `bounds` (EPSG:4326 rasters), snapped outwards
    to whole pixels plus `pad_px`, in one windowed read: (data (bands, rows, cols),
    transform, band descriptions, nodata)."""
    from rasterio.windows import Window, from_bounds

    with open_raster(url) as src:
        win = from_bounds(*bounds, transform=src.transform)
        col0 = int(np.floor(win.col_off)) - pad_px
        row0 = int(np.floor(win.row_off)) - pad_px
        col1 = int(np.ceil(win.col_off + win.width)) + pad_px
        row1 = int(np.ceil(win.row_off + win.height)) + pad_px
        window = Window(col0, row0, max(col1 - col0, 1), max(row1 - row0, 1))
        nodata = src.nodata
        fill = nodata if nodata is not None else 0
        data = src.read(window=window, boundless=True, fill_value=fill)
        t = src.window_transform(window)
        labels = tuple(d or str(i + 1) for i, d in enumerate(src.descriptions))
    return np.asarray(data), (t.a, t.b, t.c, t.d, t.e, t.f), labels, nodata
