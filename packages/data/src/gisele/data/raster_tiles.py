"""Map tiles from a run's stored rasters: each band the raster store holds
(`gisele.api.raster_store`) drawn once, coloured by a ramp or by its classes, into 256 px Web
Mercator tiles in a PMTiles archive the map reads by range request, as it reads the national grid.
Plus the elevation model's hillshade.

Nothing here changes a value: a tile is a drawing of the source's own band. The legend that
goes with each archive says what each colour means: stops with their values and unit for a
ramp, the classes present for a classed band.
"""

from __future__ import annotations

import io
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.data.tiles import WORLD, tile_bounds

TILE = 256
CODE_VERSION = "raster-tiles/1"
# the zooms drawn: the site's surroundings (10 km around it) from a district's view to a
# village's; the map stretches the deepest zoom's tiles beyond it
MIN_ZOOM = 9
MAX_ZOOM = 14
# a continuous band's ramp spans its 2nd to 98th percentile, so one outlier pixel does not
# wash out the rest; the legend says so
CLIP = (2.0, 98.0)
STOPS = 5

# the ramps per layer (matplotlib's perceptually uniform maps); a layer not listed takes
# viridis
RAMPS: dict[str, str] = {
    "elevation": "terrain",
    "population": "magma_r",
    "population_ghsl": "magma_r",
    "built_up": "inferno_r",
    "night_lights": "cividis",
    "electrification": "YlOrBr",
    "solar": "YlOrRd",
    "wind": "Blues",
    "hillshade": "gray",
}
# ESA WorldCover's published class colours (its product user manual), and Impact
# Observatory's for its land use classes
CLASS_COLOURS: dict[str, dict[int, str]] = {
    "land_cover": {
        10: "#006400",
        20: "#ffbb22",
        30: "#ffff4c",
        40: "#f096ff",
        50: "#fa0000",
        60: "#b4b4b4",
        70: "#f0f0f0",
        80: "#0064c8",
        90: "#0096a0",
        95: "#00cf75",
        100: "#fae6a0",
    },
    "land_use": {
        1: "#419bdf",
        2: "#397d49",
        4: "#7a87c6",
        5: "#e49635",
        7: "#c4281b",
        8: "#a59b8f",
        9: "#a8ebff",
        10: "#616161",
        11: "#e3e2c3",
    },
}


@dataclass(frozen=True)
class Band:
    """One stored band, as the raster store wrote it."""

    layer: str
    band: str
    kind: str  # "continuous" or "classes"
    data: np.ndarray
    transform: tuple[float, ...]
    crs: str
    nodata: float | None
    classes: Mapping[str, str] | None = None
    unit: str | None = None


def read_band(
    tif: bytes,
    layer: str,
    band: str,
    kind: str,
    classes: Mapping[str, str] | None = None,
    unit: str | None = None,
) -> Band:
    """A stored band's GeoTIFF bytes as an array with its grid."""
    from rasterio.io import MemoryFile

    with MemoryFile(tif) as mem, mem.open() as src:
        data = src.read(1)
        return Band(
            layer,
            band,
            kind,
            data,
            tuple(src.transform)[:6],
            str(src.crs),
            None if src.nodata is None else float(src.nodata),
            classes,
            unit,
        )


def valid(b: Band) -> np.ndarray:
    v = np.isfinite(b.data.astype(np.float64))
    if b.nodata is not None:
        v &= b.data != b.nodata
    return v


def hillshade(dem: Band, azimuth: float = 315.0, altitude: float = 45.0) -> Band:
    """The elevation model's hillshade (Horn's slope and aspect, the sun in the north-west
    at 45 degrees), 0 to 255. A grid in degrees is measured in metres at its mid latitude."""
    z = dem.data.astype(np.float64)
    ok = valid(dem)
    z = np.where(ok, z, np.nan)
    a, _b, _c, _d, e, f = dem.transform
    dx, dy = abs(a), abs(e)
    if dem.crs.upper() in ("EPSG:4326", "OGC:CRS84"):
        lat = f + e * z.shape[0] / 2
        dx *= 111_320.0 * math.cos(math.radians(lat))
        dy *= 110_574.0
    zp = np.pad(z, 1, mode="edge")
    gx = (
        (zp[:-2, 2:] + 2 * zp[1:-1, 2:] + zp[2:, 2:])
        - (zp[:-2, :-2] + 2 * zp[1:-1, :-2] + zp[2:, :-2])
    ) / (8 * dx)
    gy = (
        (zp[2:, :-2] + 2 * zp[2:, 1:-1] + zp[2:, 2:])
        - (zp[:-2, :-2] + 2 * zp[:-2, 1:-1] + zp[:-2, 2:])
    ) / (8 * dy)
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(gy, -gx)
    zen, azi = math.radians(90.0 - altitude), math.radians(360.0 - azimuth + 90.0)
    shade = math.cos(zen) * np.cos(slope) + math.sin(zen) * np.sin(slope) * np.cos(azi - aspect)
    out = np.where(np.isfinite(shade), np.clip(shade, 0, 1) * 255.0, 0).astype(np.uint8)
    return Band("hillshade", dem.band, "continuous", out, dem.transform, dem.crs, 0.0, None, None)


def _hex(c: Sequence[float]) -> str:
    return "#" + "".join(f"{round(float(x) * 255):02x}" for x in c[:3])


def legend(b: Band) -> dict[str, Any]:
    """What the colours mean: for a ramp, its stops with their values and unit, and that it
    spans the band's 2nd to 98th percentile; for classes, each class present."""
    v = b.data[valid(b)]
    if b.kind == "classes":
        colours = CLASS_COLOURS.get(b.layer, {})
        present = sorted({int(x) for x in np.unique(v)}) if len(v) else []
        return {
            "type": "classes",
            "classes": [
                {
                    "value": k,
                    "label": (b.classes or {}).get(str(k), str(k)),
                    "colour": colours.get(k, "#999999"),
                }
                for k in present
            ],
        }
    import matplotlib

    cmap = matplotlib.colormaps[RAMPS.get(b.layer, "viridis")]
    lo, hi = _span(b)
    return {
        "type": "ramp",
        "unit": b.unit,
        "span": "the band's 2nd to 98th percentile" if b.layer != "hillshade" else "relief",
        "stops": [
            {
                "value": round(lo + (hi - lo) * i / (STOPS - 1), 4),
                "colour": _hex(cmap(i / (STOPS - 1))),
            }
            for i in range(STOPS)
        ],
    }


def _span(b: Band) -> tuple[float, float]:
    v = b.data[valid(b)].astype(np.float64)
    if not len(v):
        return 0.0, 1.0
    lo, hi = (float(x) for x in np.percentile(v, CLIP))
    return (lo, hi) if hi > lo else (lo, lo + 1.0)


def colourise(b: Band, values: np.ndarray, ok: np.ndarray) -> np.ndarray:
    """RGBA for a tile's resampled values; transparent where there is no value."""
    rgba = np.zeros((*values.shape, 4), dtype=np.uint8)
    if b.kind == "classes":
        for k, colour in CLASS_COLOURS.get(b.layer, {}).items():
            hit = ok & (values == k)
            if hit.any():
                rgba[hit, :3] = [int(colour[i : i + 2], 16) for i in (1, 3, 5)]
                rgba[hit, 3] = 200
        other = ok & (rgba[..., 3] == 0)
        rgba[other] = [153, 153, 153, 200]
        return rgba
    import matplotlib

    cmap = matplotlib.colormaps[RAMPS.get(b.layer, "viridis")]
    lo, hi = _span(b)
    t = np.clip((values.astype(np.float64) - lo) / (hi - lo), 0, 1)
    rgba[...] = (cmap(t) * 255).astype(np.uint8)
    rgba[..., 3] = np.where(ok, 180 if b.layer != "hillshade" else 140, 0)
    return rgba


def _wgs84_bounds(b: Band) -> tuple[float, float, float, float]:
    from rasterio.transform import Affine, array_bounds
    from rasterio.warp import transform_bounds

    h, w = b.data.shape
    west, south, east, north = array_bounds(h, w, Affine(*b.transform))
    w2, s2, e2, n2 = transform_bounds(b.crs, "EPSG:4326", west, south, east, north)
    return (float(w2), float(s2), float(e2), float(n2))


def _merc_bounds(wgs: Sequence[float]) -> tuple[float, float, float, float]:
    from pyproj import Transformer

    t = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    x0, y0 = t.transform(wgs[0], max(wgs[1], -85.05))
    x1, y1 = t.transform(wgs[2], min(wgs[3], 85.05))
    return (x0, y0, x1, y1)


def _tiles(z: int, merc: Sequence[float]) -> list[tuple[int, int]]:
    size = 2 * WORLD / (1 << z)
    n = (1 << z) - 1
    x0 = int(np.clip((merc[0] + WORLD) // size, 0, n))
    x1 = int(np.clip((merc[2] + WORLD) // size, 0, n))
    y0 = int(np.clip((WORLD - merc[3]) // size, 0, n))
    y1 = int(np.clip((WORLD - merc[1]) // size, 0, n))
    return [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def max_zoom_for(b: Band, cap: int = MAX_ZOOM) -> int:
    """The deepest zoom worth drawing: the first whose pixel is no wider than the band's own
    (the map stretches that zoom's tiles beyond it), within `MIN_ZOOM` and `cap`."""
    a, _b, _c, _d, e, f = b.transform
    res = abs(float(a))
    if b.crs.upper() in ("EPSG:4326", "OGC:CRS84"):
        lat = f + e * b.data.shape[0] / 2
        res *= 111_320.0 * math.cos(math.radians(lat))
        cos = math.cos(math.radians(lat))
    else:
        cos = 1.0
    if res <= 0:
        return cap
    z = math.ceil(math.log2(156_543.03 * cos / res))
    return int(min(cap, max(MIN_ZOOM - 3, z)))


def _encode(b: Band, rgba: np.ndarray) -> bytes:
    """PNG for classes (crisp edges, few colours), WebP for ramps (a quarter of the size)."""
    from PIL import Image

    buf = io.BytesIO()
    img = Image.fromarray(rgba, "RGBA")
    if b.kind == "classes":
        img.save(buf, format="PNG", optimize=True)
    else:
        img.save(buf, format="WEBP", quality=80, method=4)
    return buf.getvalue()


def zoom_tiles(b: Band, z: int, merc: Sequence[float]) -> list[tuple[int, int, bytes]]:
    """Every tile of the band at zoom `z`: the band reprojected once into a mosaic of the
    zoom's tiles over its bounds, then cut; a tile with no value is left out."""
    from rasterio.transform import Affine
    from rasterio.warp import Resampling, reproject

    size = 2 * WORLD / (1 << z)
    n = (1 << z) - 1
    x0 = int(np.clip((merc[0] + WORLD) // size, 0, n))
    x1 = int(np.clip((merc[2] + WORLD) // size, 0, n))
    y0 = int(np.clip((WORLD - merc[3]) // size, 0, n))
    y1 = int(np.clip((WORLD - merc[1]) // size, 0, n))
    w, h = (x1 - x0 + 1) * TILE, (y1 - y0 + 1) * TILE
    dst_t = Affine(size / TILE, 0.0, -WORLD + x0 * size, 0.0, -size / TILE, WORLD - y0 * size)
    src = np.where(valid(b), b.data, np.nan).astype(np.float32)
    mosaic = np.full((h, w), np.nan, dtype=np.float32)
    reproject(
        src,
        mosaic,
        src_transform=Affine(*b.transform),
        src_crs=b.crs,
        src_nodata=np.nan,
        dst_transform=dst_t,
        dst_crs="EPSG:3857",
        dst_nodata=np.nan,
        resampling=Resampling.nearest if b.kind == "classes" else Resampling.bilinear,
    )
    out = []
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            r, c = (ty - y0) * TILE, (tx - x0) * TILE
            values = mosaic[r : r + TILE, c : c + TILE]
            ok = np.isfinite(values)
            if ok.any():
                out.append((tx, ty, _encode(b, colourise(b, np.where(ok, values, 0), ok))))
    return out


def tile_png(b: Band, z: int, x: int, y: int) -> bytes | None:
    """One tile of the band, as PNG; None where the tile holds no value."""
    from PIL import Image
    from rasterio.transform import Affine, from_bounds
    from rasterio.warp import Resampling, reproject

    minx, miny, maxx, maxy = tile_bounds(z, x, y)
    dst_t = from_bounds(minx, miny, maxx, maxy, TILE, TILE)
    src = np.where(valid(b), b.data, np.nan).astype(np.float32)
    out = np.full((TILE, TILE), np.nan, dtype=np.float32)
    reproject(
        src,
        out,
        src_transform=Affine(*b.transform),
        src_crs=b.crs,
        src_nodata=np.nan,
        dst_transform=dst_t,
        dst_crs="EPSG:3857",
        dst_nodata=np.nan,
        resampling=Resampling.nearest if b.kind == "classes" else Resampling.bilinear,
    )
    ok = np.isfinite(out)
    if not ok.any():
        return None
    rgba = colourise(b, np.where(ok, out, 0), ok)
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def build(
    b: Band, min_zoom: int = MIN_ZOOM, max_zoom: int | None = None, attribution: str = ""
) -> tuple[bytes, dict[str, Any]]:
    """The band's PMTiles archive and its summary (tiles, bytes, zooms, bounds, legend). The
    deepest zoom is the band's own resolution's (`max_zoom_for`) unless given."""
    from pmtiles.tile import Compression, TileType, zxy_to_tileid
    from pmtiles.writer import Writer

    top = max_zoom_for(b) if max_zoom is None else max_zoom
    min_zoom = min(min_zoom, top)
    max_zoom = top
    wgs = _wgs84_bounds(b)
    merc = _merc_bounds(wgs)
    tiles: list[tuple[int, bytes]] = []
    for z in range(min_zoom, max_zoom + 1):
        for x, y, data in zoom_tiles(b, z, merc):
            tiles.append((zxy_to_tileid(z, x, y), data))
    tiles.sort(key=lambda t: t[0])
    buf = io.BytesIO()
    writer: Any = Writer(buf)  # type: ignore[no-untyped-call]
    for tid, data in tiles:
        writer.write_tile(tid, data)
    lon0, lat0, lon1, lat1 = wgs
    writer.finalize(
        {
            "tile_type": TileType.PNG if b.kind == "classes" else TileType.WEBP,
            "tile_compression": Compression.NONE,
            "min_zoom": min_zoom,
            "max_zoom": max_zoom,
            "min_lon_e7": int(lon0 * 1e7),
            "min_lat_e7": int(lat0 * 1e7),
            "max_lon_e7": int(lon1 * 1e7),
            "max_lat_e7": int(lat1 * 1e7),
            "center_zoom": min_zoom + 2,
            "center_lon_e7": int((lon0 + lon1) / 2 * 1e7),
            "center_lat_e7": int((lat0 + lat1) / 2 * 1e7),
        },
        {
            "name": f"{b.layer}/{b.band}",
            "format": "png" if b.kind == "classes" else "webp",
            "attribution": attribution,
        },
    )
    data = buf.getvalue()
    return data, {
        "tiles": len(tiles),
        "bytes": len(data),
        "min_zoom": min_zoom,
        "max_zoom": max_zoom,
        "bounds_wgs84": [round(v, 6) for v in wgs],
        "legend": legend(b),
    }
