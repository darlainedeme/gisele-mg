"""Solar geometry and a simple PV model, for the NASA POWER fallback (block 5).

PVGIS returns PV output directly, from its own model with the horizon. When
PVGIS is unreachable, NASA POWER gives hourly irradiance (global, direct normal
and diffuse horizontal) and air temperature, and this module turns them into kW
per kWp: sun position (Spencer 1971 declination and equation of time),
isotropic-sky transposition to a fixed plane facing the equator at the latitude
tilt, a NOCT cell temperature and a linear power temperature coefficient, then
the same 14% system loss PVGIS uses by default. It is a screening model; the
result carries the proxy tag and a note that it is the fallback.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import numpy as np

from gisele.core.types import Provenance, Tag

SYSTEM_LOSS = 0.14  # PVGIS's default system loss
GAMMA_PER_C = -0.004  # c-Si power temperature coefficient
NOCT_C = 45.0
ALBEDO = 0.2


def sun_position(
    hours_utc: np.ndarray, day_of_year: np.ndarray, lat: float, lon: float
) -> tuple[np.ndarray, np.ndarray]:
    """Solar zenith and azimuth (degrees, azimuth clockwise from north) at hour centres."""
    g = 2 * np.pi / 365.0 * (day_of_year - 1 + (hours_utc - 12) / 24.0)
    decl = (
        0.006918
        - 0.399912 * np.cos(g)
        + 0.070257 * np.sin(g)
        - 0.006758 * np.cos(2 * g)
        + 0.000907 * np.sin(2 * g)
        - 0.002697 * np.cos(3 * g)
        + 0.00148 * np.sin(3 * g)
    )
    eot_min = 229.18 * (
        0.000075
        + 0.001868 * np.cos(g)
        - 0.032077 * np.sin(g)
        - 0.014615 * np.cos(2 * g)
        - 0.040849 * np.sin(2 * g)
    )
    solar_time = hours_utc * 60 + eot_min + 4 * lon  # minutes
    ha = np.radians(solar_time / 4 - 180)
    phi = np.radians(lat)
    cos_z = np.sin(phi) * np.sin(decl) + np.cos(phi) * np.cos(decl) * np.cos(ha)
    zen = np.degrees(np.arccos(np.clip(cos_z, -1, 1)))
    sin_z = np.sqrt(np.maximum(1 - cos_z**2, 1e-12))
    cos_az = (np.sin(decl) - np.sin(phi) * cos_z) / (np.cos(phi) * sin_z)
    az = np.degrees(np.arccos(np.clip(cos_az, -1, 1)))
    az = np.where(ha > 0, 360 - az, az)
    return zen, az


def plane_of_array(
    ghi: np.ndarray,
    dni: np.ndarray,
    dhi: np.ndarray,
    zenith: np.ndarray,
    azimuth: np.ndarray,
    tilt: float,
    surface_azimuth: float,
) -> np.ndarray:
    """Irradiance on the tilted plane, isotropic sky (W/m2)."""
    zr, ar = np.radians(zenith), np.radians(azimuth)
    tr, sr = np.radians(tilt), np.radians(surface_azimuth)
    cos_aoi = np.cos(zr) * np.cos(tr) + np.sin(zr) * np.sin(tr) * np.cos(ar - sr)
    beam = np.where(zenith < 90, dni * np.maximum(cos_aoi, 0), 0.0)
    sky = dhi * (1 + np.cos(tr)) / 2
    ground = ghi * ALBEDO * (1 - np.cos(tr)) / 2
    out: np.ndarray = np.maximum(beam + sky + ground, 0.0)
    return out


def pv_output(poa: np.ndarray, t_air: np.ndarray) -> np.ndarray:
    """kW per kWp from plane-of-array irradiance and air temperature."""
    t_cell = t_air + (NOCT_C - 20.0) / 800.0 * poa
    out: np.ndarray = np.maximum(
        poa / 1000.0 * (1 + GAMMA_PER_C * (t_cell - 25.0)) * (1 - SYSTEM_LOSS), 0.0
    )
    return out


def pv_from_irradiance(
    ghi: np.ndarray,
    dni: np.ndarray,
    dhi: np.ndarray,
    t_air: np.ndarray,
    lat: float,
    lon: float,
) -> tuple[np.ndarray, float, float]:
    """An hourly year (UTC hours, 8760) of kW per kWp, with the tilt and azimuth used.

    The plane faces the equator at a tilt equal to the latitude, a common rule
    close to PVGIS's optimum at low latitudes.
    """
    n = len(ghi)
    hours = np.arange(n) % 24 + 0.5
    doy = np.arange(n) // 24 + 1
    zen, az = sun_position(hours, doy, lat, lon)
    tilt = abs(lat)
    surface_az = 0.0 if lat < 0 else 180.0
    poa = plane_of_array(ghi, dni, dhi, zen, az, tilt, surface_az)
    return pv_output(poa, t_air), tilt, surface_az


def solar_source(provenance: Iterable[Provenance]) -> dict[str, Any]:
    """Which solar year a run sized on, as it records it: the service, its version and dataset, the
    tag (M for PVGIS's satellite year, P for NASA POWER's year through the simple model above) and
    when it was read. Empty fields without one."""
    for p in provenance:
        if p.dataset_id == "pvgis":
            version, _, dataset = p.version.partition("-")
            return {
                "source": "pvgis",
                "label": f"PVGIS {version}, {dataset}" if dataset else f"PVGIS {version}",
                "service_version": version,
                "dataset": dataset,
                "version": p.version,
                "tag": Tag.MEASURED.value,
                "retrieved_at": p.retrieved_at,
                "uri": p.uri,
            }
        if p.dataset_id == "nasa-power":
            return {
                "source": "nasa-power",
                "label": f"NASA POWER, {p.version.replace('-', ' ')}",
                "service_version": p.version,
                "dataset": f"NASA POWER {p.version}",
                "version": p.version,
                "tag": Tag.PROXY.value,
                "retrieved_at": p.retrieved_at,
                "uri": p.uri,
            }
    return {"source": None, "label": None, "tag": None}
