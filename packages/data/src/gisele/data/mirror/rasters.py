"""Raster mirrors: WorldPop (no range support at the source), GHSL SMOD (a global
zip) and GHS-POP (10-degree tiles). Each becomes a country COG in the public bucket.
"""

from __future__ import annotations

from typing import Any

import httpx

from gisele.data import layout
from gisele.data.mirror.common import Log, entry_for, upload, workdir
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.sources import (
    GHSL_POP_TILE_URL,
    GHSL_POP_VERSION,
    GHSL_SMOD_URL,
    GHSL_SMOD_VERSION,
    WORLDPOP_RELEASE,
    WORLDPOP_URL,
    WORLDPOP_YEAR,
    ghsl_pop_tiles,
)
from gisele.data.storage import ObjectStore


def _download(url: str, path: Any, log: Log) -> None:
    with httpx.stream("GET", url, timeout=600, follow_redirects=True) as resp:
        resp.raise_for_status()
        with open(path, "wb") as fh:
            for chunk in resp.iter_bytes(4 * 2**20):
                fh.write(chunk)
    log(f"downloaded {url.rsplit('/', 1)[-1]} ({path.stat().st_size / 1e6:.1f} MB)")


def _to_cog(
    src_path: str, dst_path: Any, bounds: tuple[float, float, float, float] | None
) -> dict[str, Any]:
    import rasterio
    from rasterio.windows import from_bounds

    with rasterio.open(src_path) as src:
        profile = src.profile.copy()
        if bounds is not None:
            win = from_bounds(*bounds, transform=src.transform).round_offsets().round_lengths()
            data = src.read(1, window=win, boundless=True, fill_value=src.nodata or 0)
            transform = src.window_transform(win)
        else:
            data = src.read(1)
            transform = src.transform
        profile.update(
            driver="COG",
            height=data.shape[0],
            width=data.shape[1],
            transform=transform,
            compress="DEFLATE",
            predictor=3 if data.dtype.kind == "f" else 2,
            blocksize=512,
            overview_resampling="nearest",
        )
        for k in ("tiled", "blockxsize", "blockysize", "interleave"):
            profile.pop(k, None)
        with rasterio.open(dst_path, "w", **profile) as dst:
            dst.write(data, 1)
        return {"crs": src.crs.to_string(), "shape": data.shape, "nodata": src.nodata}


def mirror_worldpop(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    url = WORLDPOP_URL.format(
        release=WORLDPOP_RELEASE, year=WORLDPOP_YEAR, iso3=iso3, iso3l=iso3.lower()
    )
    out = workdir()
    raw = out / "worldpop.tif"
    _download(url, raw, log)
    cog = out / f"{iso3.lower()}_pop_{WORLDPOP_YEAR}_100m.tif"
    info = _to_cog(str(raw), cog, None)
    version = f"{WORLDPOP_RELEASE}-{WORLDPOP_YEAR}"
    key = layout.extract(iso3, "worldpop-pop-100m", version, cog.name)
    upload(store, key, cog, "image/tiff")
    entry = entry_for(
        "worldpop-pop-100m",
        version,
        iso3,
        store,
        key,
        cog,
        "cog",
        info["crs"],
        COUNTRY_BOUNDS[iso3],
        released=WORLDPOP_RELEASE,
        notes=f"converted to COG from {url}",
        extra={"source_url": url, "year": WORLDPOP_YEAR},
    )
    return {
        "entries": [entry.model_dump(mode="json")],
        "info": {**info, "shape": list(info["shape"])},
    }


def mirror_ghsl_pop(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    """GHS-POP over the country's box: its 10-degree tiles merged into one COG."""
    import zipfile

    import rasterio
    from rasterio.merge import merge

    out = workdir()
    x0, y0, x1, y1 = COUNTRY_BOUNDS[iso3]
    box = (x0 - 0.02, y0 - 0.02, x1 + 0.02, y1 + 0.02)
    tiles = ghsl_pop_tiles(box)
    paths = []
    for tile in tiles:
        raw = out / f"{tile}.zip"
        _download(GHSL_POP_TILE_URL.format(tile=tile), raw, log)
        with zipfile.ZipFile(raw) as z:
            tif = next(n for n in z.namelist() if n.endswith(".tif"))
        paths.append(f"/vsizip/{raw}/{tif}")
    sources = [rasterio.open(p) for p in paths]
    try:
        data, transform = merge(sources, bounds=box, nodata=sources[0].nodata)
        profile = sources[0].profile.copy()
        crs = sources[0].crs.to_string()
    finally:
        for s in sources:
            s.close()
    merged = out / "merged.tif"
    profile.update(
        driver="GTiff", height=data.shape[1], width=data.shape[2], transform=transform, count=1
    )
    with rasterio.open(merged, "w", **profile) as dst:
        dst.write(data[0], 1)
    del data
    cog = out / f"{iso3.lower()}_ghs_pop_e2025_3ss.tif"
    info = _to_cog(str(merged), cog, None)
    key = layout.extract(iso3, "ghsl-pop-100m", GHSL_POP_VERSION, cog.name)
    upload(store, key, cog, "image/tiff")
    entry = entry_for(
        "ghsl-pop-100m",
        GHSL_POP_VERSION,
        iso3,
        store,
        key,
        cog,
        "cog",
        crs,
        COUNTRY_BOUNDS[iso3],
        released="R2023A",
        notes=f"the 3 arc-second tiles {', '.join(tiles)} merged over the country's box, epoch "
        "2025",
        extra={"source_url": GHSL_POP_TILE_URL, "tiles": tiles},
    )
    return {
        "entries": [entry.model_dump(mode="json")],
        "info": {**info, "shape": list(info["shape"])},
    }


def mirror_ghsl_smod(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    out = workdir()
    raw = out / "smod.zip"
    _download(GHSL_SMOD_URL, raw, log)
    import zipfile

    with zipfile.ZipFile(raw) as z:
        tif = next(n for n in z.namelist() if n.endswith(".tif"))
    cog = out / f"{iso3.lower()}_ghs_smod_e2020_30ss.tif"
    x0, y0, x1, y1 = COUNTRY_BOUNDS[iso3]
    info = _to_cog(f"/vsizip/{raw}/{tif}", cog, (x0 - 0.5, y0 - 0.5, x1 + 0.5, y1 + 0.5))
    key = layout.extract(iso3, "ghsl-smod", GHSL_SMOD_VERSION, cog.name)
    upload(store, key, cog, "image/tiff")
    entry = entry_for(
        "ghsl-smod",
        GHSL_SMOD_VERSION,
        iso3,
        store,
        key,
        cog,
        "cog",
        info["crs"],
        COUNTRY_BOUNDS[iso3],
        released="R2023A",
        notes="country window of the global 30 arc-second SMOD, epoch 2020",
        extra={"source_url": GHSL_SMOD_URL},
    )
    return {
        "entries": [entry.model_dump(mode="json")],
        "info": {**info, "shape": list(info["shape"])},
    }
