"""Small planar geometry helpers shared by the planner and router."""

from __future__ import annotations

import math

import numpy as np
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import orient

EPS = 1e-7  # Numerical containment tolerance in metres, not a design clearance.


def polygons(geom: BaseGeometry) -> list[Polygon]:
    if geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    return [p for child in getattr(geom, "geoms", []) for p in polygons(child)]


def edge_angles(geom: BaseGeometry, limit: int = 16) -> list[float]:
    edges = []
    for poly in polygons(geom):
        for ring in [poly.exterior, *poly.interiors]:
            coords = np.asarray(ring.coords)
            for dx, dy in np.diff(coords, axis=0):
                length = float(np.hypot(dx, dy))
                if length > EPS:
                    edges.append((length, round(math.degrees(math.atan2(dy, dx)) % 180, 7)))
    result: list[float] = []
    for _, angle in sorted(edges, reverse=True):
        if all(min(abs(angle - other), 180 - abs(angle - other)) > 1e-5 for other in result):
            result.append(angle)
        if len(result) >= limit:
            break
    return result


def geojson_winding(geom: BaseGeometry) -> BaseGeometry:
    """RFC 7946 exterior rings counterclockwise, interior rings clockwise."""
    if isinstance(geom, Polygon):
        return orient(geom, sign=1)
    if isinstance(geom, MultiPolygon):
        return MultiPolygon([orient(part, sign=1) for part in geom.geoms])
    if isinstance(geom, GeometryCollection):
        return GeometryCollection([geojson_winding(part) for part in geom.geoms])
    return geom
