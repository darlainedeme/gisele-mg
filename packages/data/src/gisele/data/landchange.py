"""Land-cover change over a site, keyless. Nothing is mirrored: a site reads a few windows once and
the API keeps the answer (`gisele.api.landchange`).

- Impact Observatory, Microsoft and Esri, 10 m annual land use and land cover, one
  cloud-optimised GeoTIFF per UTM zone, latitude band and year in the public bucket
  `io-10m-annual-lulc` (`<zone><band>_<year>.tif`, in the zone's UTM CRS), CC BY 4.0.
- Hansen et al. (2013), Global Forest Change v1.11 (2000 to 2023), 10 degree tiles of
  `treecover2000` and `lossyear` in Google's public bucket `earthenginepartners-hansen`,
  named by their north-west corner (`10S_030E`), 1 arc-second, CC BY 4.0.
- Potapov et al. (2022), GLAD's Global Land Cover and Land Use 2000 to 2020 v2, one map
  each for 2000, 2005, 2010, 2015 and 2020 on Hansen's tiles and grid, in the same bucket
  (`GLCLU2000-2020/v2/<year>/<tile>.tif`), CC BY 4.0.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

from gisele.core.geometry import utm_epsg
from gisele.core.landchange import utm_band
from gisele.core.types import RasterWindow
from gisele.data import raster

IO_ID = "io-lulc-annual"
IO_VERSION = "v02-2017-2024"
IO_BASE = "https://io-10m-annual-lulc.s3.amazonaws.com"
IO_YEARS = tuple(range(2017, 2025))
IO_NODATA = 0
IO_CLOUDS = 10
# the product's own legend (Karra et al. 2021; Impact Observatory's class table)
IO_CLASSES: dict[int, str] = {
    1: "water",
    2: "trees",
    4: "flooded vegetation",
    5: "crops",
    7: "built area",
    8: "bare ground",
    9: "snow and ice",
    11: "rangeland",
}
IO_LICENCE = "CC-BY-4.0"
IO_ATTRIBUTION = (
    "Impact Observatory, Microsoft and Esri, 10 m annual land use and land cover (9-class), "
    "v02, 2017 to 2024, CC BY 4.0"
)

HANSEN_ID = "hansen-gfc"
HANSEN_VERSION = "GFC-2023-v1.11"
HANSEN_BASE = "https://storage.googleapis.com/earthenginepartners-hansen"
HANSEN_FIRST, HANSEN_LAST = 2001, 2023
HANSEN_LICENCE = "CC-BY-4.0"
HANSEN_ATTRIBUTION = (
    "Hansen, M. C. et al. (2013), High-Resolution Global Maps of 21st-Century Forest Cover "
    "Change, Science 342, 850-853; Global Forest Change 2000-2023 v1.11, CC BY 4.0"
)
GLAD_ID = "glad-glclu"
GLAD_VERSION = "GLCLU2000-2020-v2"
GLAD_YEARS = (2000, 2005, 2010, 2015, 2020)
GLAD_NODATA = 255
# the product's general classes (its legend.xlsx, one table for every year), each a range of
# map values: the semi-arid and dense short vegetation of the legend's terra firma split at
# its own line, the wetland's sub-classes kept together, the ocean with the open water
GLAD_GROUPS: dict[int, tuple[str, tuple[tuple[int, int], ...]]] = {
    1: ("bare and sparse vegetation", ((0, 18),)),
    2: ("dense short vegetation", ((19, 24),)),
    3: ("trees", ((25, 48),)),
    4: ("wetland", ((100, 148),)),
    5: ("water", ((200, 207), (254, 254))),
    6: ("snow and ice", ((241, 241),)),
    7: ("cropland", ((244, 244),)),
    8: ("built-up", ((250, 250),)),
}
GLAD_ATTRIBUTION = (
    "Potapov, P. et al. (2022), The global 2000-2020 land cover and land use change dataset "
    "derived from the Landsat archive: first results, Front. Remote Sens. 3: 856903; GLAD, "
    "University of Maryland, Global Land Cover and Land Use 2000-2020 v2, CC BY 4.0"
)
CODE_VERSION = "landchange/1"
READ_WORKERS = 8


def io_tiles(bounds: tuple[float, float, float, float]) -> list[tuple[str, int]]:
    """The IO tiles (`<zone><band>`) a WGS 84 box touches, with each tile's UTM EPSG code."""
    x0, y0, x1, y1 = bounds
    out: list[tuple[str, int]] = []
    for lon in (x0, x1):
        for lat in (y0, y1):
            epsg = utm_epsg(lon, lat)
            zone = epsg % 100
            name = f"{zone:02d}{utm_band(lat)}"
            if (name, epsg) not in out:
                out.append((name, epsg))
    return sorted(out)


def io_url(tile: str, year: int) -> str:
    return f"{IO_BASE}/{tile}_{year}.tif"


def io_windows(
    bounds_utm: dict[str, tuple[float, float, float, float]], tiles: list[tuple[str, int]]
) -> Iterator[tuple[str, int, RasterWindow]]:
    """Each tile's window over the site, year by year: (tile, year, window). `bounds_utm`
    holds the box in each tile's own CRS, keyed by tile. The years are read at once, one
    request each, and come back in order."""
    jobs = [(tile, epsg, year) for tile, epsg in tiles for year in IO_YEARS]

    def read(job: tuple[str, int, int]) -> RasterWindow:
        tile, epsg, year = job
        return raster.read_window(
            io_url(tile, year), bounds_utm[tile], band=1, bounds_crs=f"EPSG:{epsg}"
        )

    with ThreadPoolExecutor(max_workers=min(len(jobs), READ_WORKERS) or 1) as ex:
        for (tile, _epsg, year), win in zip(jobs, ex.map(read, jobs), strict=True):
            yield tile, year, win


def hansen_tile(lon: float, lat: float) -> str:
    """The 10 degree tile holding a point, named by its north-west corner."""
    top = math.ceil(lat / 10.0) * 10
    left = math.floor(lon / 10.0) * 10
    ns = f"{abs(top):02d}{'N' if top >= 0 else 'S'}"
    ew = f"{abs(left):03d}{'E' if left >= 0 else 'W'}"
    return f"{ns}_{ew}"


def hansen_url(layer: str, tile: str) -> str:
    return f"{HANSEN_BASE}/{HANSEN_VERSION}/Hansen_{HANSEN_VERSION}_{layer}_{tile}.tif"


def hansen_windows(
    bounds: tuple[float, float, float, float],
) -> tuple[str, RasterWindow, RasterWindow]:
    """Tree cover in 2000 and the year of loss over a WGS 84 box, from the tile holding its
    centre (a site and its ring never span 10 degrees)."""
    tile = hansen_tile((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
    cover = raster.read_window(hansen_url("treecover2000", tile), bounds)
    loss = raster.read_window(hansen_url("lossyear", tile), bounds)
    return tile, cover, loss


def glad_url(year: int, tile: str) -> str:
    return f"{HANSEN_BASE}/GLCLU2000-2020/v2/{year}/{tile}.tif"


def glad_windows(
    bounds: tuple[float, float, float, float],
) -> tuple[str, list[tuple[int, RasterWindow]]]:
    """GLAD's map of each year over a WGS 84 box, from the Hansen tile holding its centre:
    (tile, [(year, window)]), the years read at once and returned in order."""
    tile = hansen_tile((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)
    with ThreadPoolExecutor(max_workers=len(GLAD_YEARS)) as ex:
        wins = list(ex.map(lambda y: raster.read_window(glad_url(y, tile), bounds), GLAD_YEARS))
    return tile, list(zip(GLAD_YEARS, wins, strict=True))
