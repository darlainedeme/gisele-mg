"""Local WGS84 ellipsoid tangent coordinates, without a projection dependency.

Forward projection drops the up coordinate of ECEF -> ENU. The inverse intersects
the corresponding up-axis with the ellipsoid. Appropriate for flat sites within
20 km of the origin; it is not a terrain or cadastral survey model.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from shapely import get_coordinates, transform
from shapely.errors import GEOSException
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.validation import explain_validity

from .models import InputError

A = 6_378_137.0
F = 1 / 298.257223563
B = A * (1 - F)
E2 = F * (2 - F)


def read_geometry(value: dict[str, Any], allowed: tuple[str, ...], name: str) -> BaseGeometry:
    try:
        if value.get("crs") is not None:
            raise InputError(f"{name} must be RFC 7946 WGS84 GeoJSON without a crs member.")
        raw = value["geometry"] if value.get("type") == "Feature" else value
        if raw.get("crs") is not None:
            raise InputError(f"{name} must be WGS84 GeoJSON without a crs member.")
        geom = shape(raw)
    except InputError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError, GEOSException) as exc:
        raise InputError(f"{name} must be a valid GeoJSON geometry or Feature.") from exc
    if geom.geom_type not in allowed or geom.is_empty:
        raise InputError(f"{name} must be a nonempty {' or '.join(allowed)}.")
    if geom.has_z:
        raise InputError(f"{name} must contain 2D longitude, latitude coordinates.")
    coords = get_coordinates(geom)
    if (
        not np.isfinite(coords).all()
        or np.any(np.abs(coords[:, 0]) > 180)
        or np.any(np.abs(coords[:, 1]) > 90)
    ):
        raise InputError(f"{name} coordinates must be finite WGS84 longitude, latitude.")
    if np.ptp(coords[:, 0]) > 180:
        raise InputError(f"{name} crosses the antimeridian; split/reproject it before planning.")
    if not geom.is_valid:
        raise InputError(f"{name} is invalid: {explain_validity(geom)}")
    if geom.geom_type.endswith("LineString") and geom.length == 0:
        raise InputError(f"{name} must have positive length.")
    return geom


@dataclass(frozen=True)
class LocalProjection:
    longitude: float
    latitude: float
    max_radius_m: float = 20_000.0

    @classmethod
    def for_plot(cls, plot: BaseGeometry) -> LocalProjection:
        minx, miny, maxx, maxy = plot.bounds
        lat = (miny + maxy) / 2
        if abs(lat) > 85:
            raise InputError("Plot latitude must be within 85 degrees of the equator.")
        return cls((minx + maxx) / 2, lat)

    def _basis(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        lon, lat = np.radians([self.longitude, self.latitude])
        east = np.array([-np.sin(lon), np.cos(lon), 0.0])
        north = np.array([-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon), np.cos(lat)])
        up = np.cross(east, north)
        radius = A / np.sqrt(1 - E2 * np.sin(lat) ** 2)
        origin = np.array(
            [
                radius * np.cos(lat) * np.cos(lon),
                radius * np.cos(lat) * np.sin(lon),
                radius * (1 - E2) * np.sin(lat),
            ]
        )
        return origin, east, north, up

    def forward_xy(self, longitude, latitude):
        lon, lat = np.radians(np.asarray(longitude)), np.radians(np.asarray(latitude))
        radius = A / np.sqrt(1 - E2 * np.sin(lat) ** 2)
        ecef = np.stack(
            [
                radius * np.cos(lat) * np.cos(lon),
                radius * np.cos(lat) * np.sin(lon),
                radius * (1 - E2) * np.sin(lat),
            ],
            axis=-1,
        )
        origin, east, north, _ = self._basis()
        delta = ecef - origin
        return delta @ east, delta @ north

    def inverse_xy(self, x, y):
        origin, east, north, up = self._basis()
        base = origin + np.asarray(x)[..., None] * east + np.asarray(y)[..., None] * north
        weights = np.array([1 / A**2, 1 / A**2, 1 / B**2])
        qa = np.sum(weights * up**2)
        qb = 2 * np.sum(weights * base * up, axis=-1)
        qc = np.sum(weights * base**2, axis=-1) - 1
        discriminant = qb**2 - 4 * qa * qc
        if np.any(discriminant < 0):
            raise InputError("Metric coordinates are outside the local projection domain.")
        height = -2 * qc / (qb + np.sqrt(discriminant))
        point = base + height[..., None] * up
        horizontal = np.hypot(point[..., 0], point[..., 1])
        latitude = np.arctan2(point[..., 2], horizontal * (1 - E2))
        for _ in range(8):
            radius = A / np.sqrt(1 - E2 * np.sin(latitude) ** 2)
            latitude = np.arctan2(point[..., 2] + E2 * radius * np.sin(latitude), horizontal)
        return np.degrees(np.arctan2(point[..., 1], point[..., 0])), np.degrees(latitude)

    def project(self, geom: BaseGeometry) -> BaseGeometry:
        coords = get_coordinates(geom)
        if np.any(np.abs(coords[:, 0] - self.longitude) > 180):
            raise InputError("All geometries must be on the same side of the antimeridian.")
        result = transform(
            geom,
            lambda coordinates: np.column_stack(
                self.forward_xy(coordinates[:, 0], coordinates[:, 1])
            ),
        )
        if np.max(np.linalg.norm(get_coordinates(result), axis=1)) > self.max_radius_m:
            raise InputError("All inputs must lie within 20 km of the plot's projection origin.")
        if not result.is_valid:
            raise InputError("Geometry becomes invalid in the local metric projection.")
        return result

    def unproject(self, geom: BaseGeometry) -> BaseGeometry:
        return transform(
            geom,
            lambda coordinates: np.column_stack(
                self.inverse_xy(coordinates[:, 0], coordinates[:, 1])
            ),
        )

    def metadata(self) -> dict[str, Any]:
        return {
            "method": "WGS84 ellipsoid local east/north tangent plane",
            "origin_lon": self.longitude,
            "origin_lat": self.latitude,
            "max_radius_m": self.max_radius_m,
            "bearings": "clockwise from true north at projection origin",
            "units": "metres",
        }
