"""Land-cover change over a site: the share of each class inside the polygon and inside a ring
around it, year by year, and the tree cover lost by year, counted on a raster window the data layer
read. Pure: a window and a geometry in, counts out.

Both counts are by pixel centre: a pixel counts for the polygon when its centre lies inside
it. The ring is the
polygon grown by `RING_M`, less the polygon. Pixels on the raster's nodata, or on a class
the source marks as no observation, count for neither (`skip`).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
import shapely

from gisele.core.params import param
from gisele.core.types import RasterWindow

PARAMS = {
    "ring_m": param(
        2000.0,
        "m",
        "the ring around the polygon whose land is shown beside the polygon's, as the "
        "night lights read their 2 km ring",
    ),
    "tree_canopy_pct": param(
        30.0,
        "%",
        "the canopy cover in 2000 from which a Hansen pixel counts as tree cover: the "
        "threshold Hansen et al. (2013) report their forest figures at",
    ),
    "disagree_pp": param(
        10.0,
        "percentage points",
        "the gap in a class's share of the polygon, in the year both maps cover, from which "
        "the tab says Impact Observatory and GLAD disagree",
    ),
}
RING_M = float(PARAMS["ring_m"].value)
# the rings of land around the site the Land cover card shows beside the polygon (Context, Land
# cover: "rings at 2, 5 and 10 km"): each the land between two distances from the polygon, the first
# being `RING_M`'s ring
RINGS_M: tuple[float, ...] = (RING_M, 5000.0, 10000.0)
# the classes the two land maps share, by their names in each: Impact Observatory's, GLAD's
SHARED_CLASSES = (
    ("crops", "cropland"),
    ("built area", "built-up"),
    ("trees", "trees"),
    ("water", "water"),
)
EARTH_M_PER_DEG_LAT = 110_574.0
EARTH_M_PER_DEG_LON = 111_320.0


def masks(window: RasterWindow, inside: Any, ring: Any) -> tuple[np.ndarray, np.ndarray]:
    """The pixels whose centre lies in the polygon, and those in the ring, both in the
    window's CRS (shapely geometries already projected to it), for a north-up window."""
    a, _b, c, _d, e, f = window.transform
    h, w = window.data.shape[-2:]
    xs = c + a * (np.arange(w) + 0.5)
    ys = f + e * (np.arange(h) + 0.5)
    gx, gy = np.meshgrid(xs, ys)
    shapely.prepare(inside)
    pin = shapely.contains_xy(inside, gx, gy)
    if ring.is_empty:
        return pin, np.zeros((h, w), dtype=bool)
    shapely.prepare(ring)
    return pin, shapely.contains_xy(ring, gx, gy) & ~pin


def class_shares(
    data: np.ndarray, mask: np.ndarray, classes: Iterable[int], skip: Iterable[int] = ()
) -> dict[int, float]:
    """Each class's share of the masked pixels that observe something (skipped classes and
    unknown values excluded from the total); empty when no pixel observes."""
    vals = data[mask]
    keep = ~np.isin(vals, list(skip))
    vals = vals[keep]
    total = int(vals.size)
    if total == 0:
        return {}
    return {int(k): round(float((vals == k).sum()) / total, 6) for k in classes}


def regroup(
    data: np.ndarray, groups: Mapping[int, tuple[str, tuple[tuple[int, int], ...]]], other: int
) -> np.ndarray:
    """A class map whose values fall in ranges, as one code a group (`groups`: code to name
    and inclusive ranges of values); a value in no range becomes `other`."""
    out = np.full(data.shape, other, dtype=np.uint8)
    for code, (_name, ranges) in groups.items():
        for lo, hi in ranges:
            out[(data >= lo) & (data <= hi)] = code
    return out


def pixel_area_ha(window: RasterWindow) -> np.ndarray:
    """Each row's pixel area in hectares, for a window in degrees (EPSG:4326): the pixel's
    width shrinks with the cosine of its latitude."""
    a, _b, _c, _d, e, f = window.transform
    h = window.data.shape[-2]
    lat = f + e * (np.arange(h) + 0.5)
    m2 = abs(a) * EARTH_M_PER_DEG_LON * np.cos(np.radians(lat)) * abs(e) * EARTH_M_PER_DEG_LAT
    out: np.ndarray = m2 / 1e4
    return out


def loss_by_year(
    lossyear: RasterWindow,
    treecover: RasterWindow,
    mask: np.ndarray,
    first_year: int,
    last_year: int,
    canopy_pct: float | None = None,
) -> dict[str, Any]:
    """Hansen's tree cover in 2000 (canopy at or above `canopy_pct`) and the area of it lost
    each year, in hectares, over the masked pixels. `lossyear` holds 0 for no loss and
    1 to n for 2001 to 2000 + n; both windows share one grid."""
    pct = float(PARAMS["tree_canopy_pct"].value) if canopy_pct is None else canopy_pct
    area = np.broadcast_to(pixel_area_ha(lossyear)[:, None], lossyear.data.shape)
    tree = (treecover.data >= pct) & mask
    loss = lossyear.data
    by_year: dict[int, float] = {}
    for y in range(first_year, last_year + 1):
        sel = tree & (loss == y - 2000)
        by_year[y] = round(float(area[sel].sum()), 3)
    return {
        "tree_cover_2000_ha": round(float(area[tree].sum()), 3),
        "loss_ha": by_year,
        "loss_total_ha": round(sum(by_year.values()), 3),
        "canopy_pct": pct,
    }


def ring_of(polygon_m: Any, ring_m: float | None = None) -> Any:
    """The ring around a polygon in metres: grown by `ring_m`, less the polygon."""
    r = RING_M if ring_m is None else ring_m
    return polygon_m.buffer(r).difference(polygon_m)


def rings_of(polygon_m: Any, edges_m: Iterable[float] = RINGS_M) -> list[tuple[float, float, Any]]:
    """The bands of land around a polygon in metres, each between two distances from it:
    (inner, outer, geometry), the first from the polygon's edge to the first distance."""
    out: list[tuple[float, float, Any]] = []
    inner = 0.0
    inside = polygon_m
    for outer in edges_m:
        grown = polygon_m.buffer(outer)
        out.append((inner, float(outer), grown.difference(inside)))
        inner, inside = float(outer), grown
    return out


def transitions(
    first: np.ndarray,
    last: np.ndarray,
    mask: np.ndarray,
    classes: Mapping[int, str],
    pixel_ha: float,
    skip: Iterable[int] = (),
) -> dict[tuple[str, str], float]:
    """What each masked pixel was in the first year and became in the last, as hectares by
    (from, to) class, for two class maps on one grid. A pixel with no observation in either
    year, or a value of no class, counts for neither."""
    a, b = first[mask], last[mask]
    bad = list(skip)
    keep = (
        ~np.isin(a, bad) & ~np.isin(b, bad) & np.isin(a, list(classes)) & np.isin(b, list(classes))
    )
    a, b = a[keep], b[keep]
    out: dict[tuple[str, str], float] = {}
    if a.size == 0:
        return out
    pairs, counts = np.unique(np.stack([a, b]), axis=1, return_counts=True)
    for (x, y), n in zip(pairs.T.tolist(), counts.tolist(), strict=True):
        key = (classes[int(x)], classes[int(y)])
        out[key] = out.get(key, 0.0) + n * pixel_ha
    return out


def merge_shares(parts: Mapping[str, tuple[dict[int, float], int]]) -> dict[int, float]:
    """Shares from several tiles of one year, weighted by each tile's observed pixels."""
    total = sum(n for _s, n in parts.values())
    if total == 0:
        return {}
    keys = sorted({k for s, _n in parts.values() for k in s})
    return {k: round(sum(s.get(k, 0.0) * n for s, n in parts.values()) / total, 6) for k in keys}


def observed(data: np.ndarray, mask: np.ndarray, skip: Iterable[int] = ()) -> int:
    """The masked pixels that observe something."""
    vals = data[mask]
    return int((~np.isin(vals, list(skip))).sum())


def utm_band(lat: float) -> str:
    """The MGRS latitude band letter of a latitude (8 degree bands from 80S, C to X without
    I and O; X runs to 84N)."""
    letters = "CDEFGHJKLMNPQRSTUVWX"
    i = min(max(math.floor((lat + 80.0) / 8.0), 0), len(letters) - 1)
    return letters[i]


def disagreements(
    io: Mapping[str, float], glad: Mapping[str, float], pp: float | None = None
) -> list[dict[str, Any]]:
    """The shared classes whose shares of one place, in one year, differ by `pp` percentage
    points or more between Impact Observatory (`io`) and GLAD (`glad`), largest gap first."""
    limit = float(PARAMS["disagree_pp"].value) if pp is None else pp
    out = []
    for a, b in SHARED_CLASSES:
        x, y = float(io.get(a, 0.0)), float(glad.get(b, 0.0))
        gap = round((y - x) * 100, 1)
        if abs(gap) >= limit:
            out.append({"io_class": a, "glad_class": b, "io": x, "glad": y, "gap_pp": gap})
    return sorted(out, key=lambda d: -abs(d["gap_pp"]))
