"""Road axes and an explicitly approximate annual azimuth-yield comparison."""

from __future__ import annotations

import math

import numpy as np
from shapely.geometry import LineString


def road_axis(road, site):
    """East-like fence axis, parallel/perpendicular to the nearest road segment."""
    segments = [LineString([a, b]) for a, b in zip(road.coords[:-1], road.coords[1:], strict=False)]
    segment = min((s for s in segments if s.length > 1e-9), key=lambda s: s.distance(site))
    a, b = segment.coords
    angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    # Millidegree precision prevents local-projection roundoff from creating a
    # second, effectively identical north-facing candidate on cardinal roads.
    return round((angle + 45) % 90 - 45, 3)


def yield_ratio(latitude, tilt_deg, azimuth_deg, diffuse_fraction=0.20, albedo=0.20):
    """Annual relative POA proxy: 20-minute solar geometry, clear-sky beam, isotropic sky.

    Solar-vector equations follow the standard declination/hour-angle model.
    Fixed atmospheric attenuation 0.14, diffuse fraction 20%, albedo 0.20 are
    exposed planning assumptions, not local irradiance observations. This is a
    relative azimuth estimate only; it excludes weather, terrain, module losses
    and row shading. Preserve the existing conservative full-shadow row pitch.
    """
    phi, beta = np.radians([latitude, tilt_deg])
    days = np.arange(1, 366)[:, None]
    hours = np.radians(np.arange(-177.5, 180, 5))[None, :]
    dec = np.radians(23.44) * np.sin(2 * np.pi * (284 + days) / 365)
    east = -np.cos(dec) * np.sin(hours)
    north = np.cos(phi) * np.sin(dec) - np.sin(phi) * np.cos(dec) * np.cos(hours)
    up = np.sin(phi) * np.sin(dec) + np.cos(phi) * np.cos(dec) * np.cos(hours)
    beam = np.where(up > 0, np.exp(-0.14 / np.maximum(up, 0.001)), 0)
    ghi = beam * np.maximum(up, 0) / (1 - diffuse_fraction)

    def total(azimuth):
        az = math.radians(azimuth)
        incidence = np.sin(beta) * (east * math.sin(az) + north * math.cos(az)) + up * np.cos(beta)
        poa = beam * np.maximum(incidence, 0)
        poa += diffuse_fraction * ghi * (1 + np.cos(beta)) / 2
        poa += albedo * ghi * (1 - np.cos(beta)) / 2
        return float(poa.sum())

    reference = total(0 if latitude < 0 else 180)
    return total(azimuth_deg) / reference if reference else 1.0
