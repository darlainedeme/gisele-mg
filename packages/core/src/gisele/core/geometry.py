"""Geometry helpers: working CRS, projection, the AOI hash, areas and shapes."""

from __future__ import annotations

import hashlib
import math
from functools import lru_cache
from typing import Any

import numpy as np
import shapely
from pyproj import CRS, Transformer
from shapely.geometry.base import BaseGeometry

WGS84 = "EPSG:4326"
HASH_DECIMALS = 5  # 1e-5 degrees, about 1 m


def utm_epsg(lon: float, lat: float) -> int:
    """EPSG code of the UTM zone holding a point (WGS 84 / UTM, north or south)."""
    zone = math.floor((lon + 180.0) / 6.0) % 60 + 1
    return (32600 if lat >= 0 else 32700) + zone


def utm_zone_array(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    zone = (np.floor((np.asarray(lon) + 180.0) / 6.0).astype(np.int64) % 60) + 1
    return np.where(np.asarray(lat) >= 0, 32600, 32700) + zone


@lru_cache(maxsize=64)
def transformer(src: str, dst: str) -> Transformer:
    return Transformer.from_crs(CRS.from_user_input(src), CRS.from_user_input(dst), always_xy=True)


def project(geoms: Any, src: str, dst: str) -> Any:
    """Reproject a shapely geometry or geometry array."""
    if src == dst:
        return geoms
    tr = transformer(src, dst)

    def _xy(coords: np.ndarray) -> np.ndarray:
        x, y = tr.transform(coords[:, 0], coords[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(geoms, _xy)


def project_xy(x: np.ndarray, y: np.ndarray, src: str, dst: str) -> tuple[np.ndarray, np.ndarray]:
    if src == dst:
        return np.asarray(x), np.asarray(y)
    xx, yy = transformer(src, dst).transform(np.asarray(x), np.asarray(y))
    return np.asarray(xx), np.asarray(yy)


def round_coords(geom: BaseGeometry, decimals: int = HASH_DECIMALS) -> BaseGeometry:
    return shapely.transform(geom, lambda c: np.round(c, decimals))


def flatten_2d(geom: BaseGeometry) -> BaseGeometry:
    return shapely.force_2d(geom)


def polygonal(geom: BaseGeometry) -> BaseGeometry:
    """The polygonal part of a geometry, repaired, as a MultiPolygon (maybe empty)."""
    geom = shapely.force_2d(geom)
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    parts = [
        g
        for g in shapely.get_parts(geom)
        if isinstance(g, shapely.Polygon | shapely.MultiPolygon) and not g.is_empty
    ]
    polys: list[shapely.Polygon] = []
    for p in parts:
        polys.extend(shapely.get_parts(p))
    return shapely.MultiPolygon(polys) if polys else shapely.MultiPolygon()


def aoi_hash(geom: BaseGeometry, buffer_m: float) -> str:
    """sha256 of the normalised WKB of the rounded polygon, and the buffer.

    Rounding to 1e-5 degrees, then normalising ring start and orientation, makes
    the same polygon drawn, uploaded as GeoJSON or as KML hash alike.
    """
    g = shapely.normalize(round_coords(polygonal(geom)))
    wkb = shapely.to_wkb(g, output_dimension=2, byte_order=1, include_srid=False)
    h = hashlib.sha256()
    h.update(wkb)
    h.update(f"|buffer_m={float(buffer_m):.3f}".encode())
    return h.hexdigest()


def area_m2(geoms: Any, crs: str) -> Any:
    """Area in square metres, projecting to `crs` (a metric CRS) first."""
    return shapely.area(project(geoms, WGS84, crs))


def geodesic_area_km2(geom: BaseGeometry) -> float:
    """Ellipsoidal area, independent of the projection, for the area caps."""
    from pyproj import Geod

    area, _ = Geod(ellps="WGS84").geometry_area_perimeter(geom)
    return abs(area) / 1e6


def compactness(geoms_m: Any) -> Any:
    """Polsby-Popper, 4 pi A / P squared (1 for a circle, lower for strips)."""
    a = shapely.area(geoms_m)
    p = shapely.length(geoms_m)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(p > 0, 4 * np.pi * a / (p * p), 0.0)


def elongation(geoms_m: Any) -> np.ndarray:
    """Long side over short side of the minimum rotated rectangle (1 for a square)."""
    rect = shapely.oriented_envelope(geoms_m)
    coords = shapely.get_coordinates(shapely.get_exterior_ring(rect), include_z=False)
    counts = shapely.get_num_coordinates(shapely.get_exterior_ring(rect))
    out = np.ones(len(np.atleast_1d(counts)), dtype=np.float64)
    offsets = np.concatenate([[0], np.cumsum(counts)])
    for i in range(len(out)):
        c = coords[offsets[i] : offsets[i + 1]]
        if len(c) < 4:
            continue
        s1 = float(np.hypot(*(c[1] - c[0])))
        s2 = float(np.hypot(*(c[2] - c[1])))
        lo, hi = min(s1, s2), max(s1, s2)
        out[i] = hi / lo if lo > 0 else 1.0
    return out


def circle(lon: float, lat: float, radius_m: float, segments: int = 64) -> shapely.Polygon:
    """A circle of `radius_m` around a point, built in the local UTM zone."""
    crs = f"EPSG:{utm_epsg(lon, lat)}"
    x, y = project_xy(np.array([lon]), np.array([lat]), WGS84, crs)
    disk = shapely.Point(float(x[0]), float(y[0])).buffer(radius_m, quad_segs=segments // 4)
    back: shapely.Polygon = project(disk, crs, WGS84)
    return back


def _canonical_ring(coords: np.ndarray, ccw: bool) -> list[list[float]]:
    """A closed ring starting at its westernmost vertex (the southernmost of ties), wound
    counter-clockwise for a shell and clockwise for a hole."""
    ring = np.round(np.asarray(coords)[:-1, :2], 6)
    if shapely.LinearRing(ring).is_ccw != ccw:
        ring = ring[::-1]
    start = int(np.lexsort((ring[:, 1], ring[:, 0]))[0])
    ring = np.vstack([ring[start:], ring[:start], ring[start : start + 1]])
    return [[float(x), float(y)] for x, y in ring]


def site_hash(geom: BaseGeometry) -> str:
    """The site's identity: sha256 of the canonical GeoJSON of the polygon, WGS84, coordinates
    rounded to six decimals, each ring closed and started from its westernmost vertex, polygons
    ordered by that vertex. Two users drawing the same polygon get the same site; the buffer is not
    part of it."""
    import json

    polys = []
    for p in shapely.get_parts(polygonal(geom)):
        shell = _canonical_ring(np.asarray(p.exterior.coords), True)
        holes = sorted(
            (_canonical_ring(np.asarray(r.coords), False) for r in p.interiors),
            key=lambda r: r[0],
        )
        polys.append([shell, *holes])
    polys.sort(key=lambda p: p[0][0])
    body = {"type": "MultiPolygon", "coordinates": polys}
    text = json.dumps(body, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()
