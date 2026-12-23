"""A deterministic stand-in for the PVGIS and NASA POWER APIs, for offline tests.

It answers the four PVGIS calls (`tmy`, `PVcalc`, `printhorizon`, `seriescalc`)
and the POWER hourly call with the shapes the real services return, from a
clear-sky model with a seeded daily cloudiness. `fail_pvgis` makes every PVGIS
call raise, to test the fallback.

PVGIS's per-year optimisation near the equator: a year in `broken` answers HTTP 500 when asked for
optimal angles (every time, and at explicit angles too with `broken_always`); a year in `flat` comes
back at a 0° tilt with a third of its output; a year in `low` comes back at a fifth of its output
whatever it is asked, the collapse no trigger catches. A `seriescalc` reply names the inclination it
was computed at, as PVGIS's does, at least 1° unless the year is flat.

The radiation database: a call that names `raddatabase` is answered from it and says so in
`inputs.meteo_data`, as PVGIS 5.3 does; PVGIS-SARAH3 refuses a point outside its coverage (here
outside 65 degrees of latitude and longitude) with PVGIS's HTTP 400, and PVGIS-ERA5 answers
everywhere. `years` is the databases' range of years: a `seriescalc` year outside it is refused as
PVGIS refuses it. The two databases give the same numbers here.
"""

from __future__ import annotations

import calendar
from functools import lru_cache
from typing import Any

import numpy as np

from gisele.core import solar

DEFAULT_DATABASE = "PVGIS-SARAH3"
SARAH3_LIMIT_DEG = 65.0


def _clear_sky(lat: float, lon: float, year: int) -> dict[str, np.ndarray]:
    n = 8784 if calendar.isleap(year) else 8760
    hours = np.arange(n) % 24 + 0.5
    doy = np.arange(n) // 24 + 1
    zen, _az = solar.sun_position(hours, doy, lat, lon)
    cos_z = np.clip(np.cos(np.radians(zen)), 0, None)
    rng = np.random.default_rng([year, 7])
    cloud = np.repeat(rng.uniform(0.55, 1.0, n // 24), 24)
    ghi = 1000.0 * cos_z**1.15 * cloud
    dni = np.where(cos_z > 0.05, 850.0 * cloud**2, 0.0)
    dhi = np.clip(ghi - dni * cos_z, 0, None)
    t2m = 24 + 6 * np.sin(np.pi * (hours - 9) / 12)
    return {"ghi": ghi, "dni": dni, "dhi": dhi, "t2m": t2m, "n": np.array(n)}


@lru_cache(maxsize=512)
def _pv_year(lat: float, lon: float, year: int) -> np.ndarray:
    cs = _clear_sky(lat, lon, year)
    kw, _tilt, _az = solar.pv_from_irradiance(cs["ghi"], cs["dni"], cs["dhi"], cs["t2m"], lat, lon)
    kw.setflags(write=False)
    return kw


@lru_cache(maxsize=64)
def _tmy_hourly(lat: float, lon: float) -> list[dict[str, Any]]:
    """The typical year's hours as PVGIS's `tmy` gives them, UTC, with ERA5's wind at 10 m: a seeded
    daily level and an afternoon peak, never below zero."""
    hours = np.arange(8760)
    rng = np.random.default_rng([abs(round(lat * 100)), abs(round(lon * 100)), 10])
    daily = np.repeat(rng.uniform(1.5, 4.5, 365), 24)
    ws = np.clip(daily + 1.2 * np.sin(np.pi * ((hours % 24) - 9) / 12), 0.0, None)
    start = np.datetime64("2007-01-01T00")
    return [
        {
            "time(UTC)": (start + np.timedelta64(int(h), "h"))
            .astype(object)
            .strftime("%Y%m%d:%H%M"),
            "WS10m": round(float(v), 2),
        }
        for h, v in zip(hours, ws, strict=True)
    ]


@lru_cache(maxsize=32)
def _times(year: int) -> tuple[str, ...]:
    """A year's hour stamps as `seriescalc` writes them."""
    n = 8784 if calendar.isleap(year) else 8760
    start = np.datetime64(f"{year}-01-01T00")
    return tuple(
        (start + np.timedelta64(i, "h")).astype(object).strftime("%Y%m%d:%H10") for i in range(n)
    )


@lru_cache(maxsize=256)
def _watts(lat: float, lon: float, year: int) -> tuple[float, ...]:
    """A year's hourly PV output of 1 kWp in W, rounded as PVGIS rounds it, once per point
    and year (the suite asks the same points many times)."""
    return tuple(round(float(v) * 1000, 2) for v in _pv_year(lat, lon, year))


@lru_cache(maxsize=256)
def _sun(lat: float, lon: float, year: int) -> tuple[float, ...]:
    """A year's sun height at each stamp, degrees, 0 below the horizon, as `seriescalc`
    writes H_sun."""
    n = 8784 if calendar.isleap(year) else 8760
    zen, _az = solar.sun_position(np.arange(n) % 24 + 10 / 60, np.arange(n) // 24 + 1, lat, lon)
    return tuple(round(max(0.0, 90.0 - float(z)), 2) for z in zen)


def _hourly(lat: float, lon: float, year: int) -> list[dict[str, Any]]:
    """A `seriescalc` year's hourly rows."""
    return [
        {"time": t, "P": w, "H_sun": h}
        for t, w, h in zip(_times(year), _watts(lat, lon, year), _sun(lat, lon, year), strict=True)
    ]


def server_error() -> Exception:
    """PVGIS's HTTP 500, as `http_json` raises it."""
    import httpx

    req = httpx.Request("GET", "https://re.jrc.ec.europa.eu/api/v5_3/seriescalc")
    resp = httpx.Response(500, json={"message": "Internal Server Error"}, request=req)
    return httpx.HTTPStatusError("500 Internal Server Error", request=req, response=resp)


def refusal(message: str) -> Exception:
    """PVGIS's HTTP 400 with its message, as `http_json` raises it."""
    import httpx

    req = httpx.Request("GET", "https://re.jrc.ec.europa.eu/api/v5_3/")
    resp = httpx.Response(400, json={"message": message, "status": 400}, request=req)
    return httpx.HTTPStatusError(message, request=req, response=resp)


COVERAGE = (
    "Location out of the spatial coverage of the radiation database selected. Please, "
    "selectanother database (PVGIS-ERA5)."
)


TMY_YEARS = (2015, 2016, 2019, 2020, 2015, 2016, 2019, 2020, 2015, 2016, 2019, 2020)


class FakeSolarApis:
    def __init__(
        self,
        fail_pvgis: bool = False,
        years: tuple[int, int] = (2005, 2023),
        broken: frozenset[int] = frozenset(),
        flat: frozenset[int] = frozenset(),
        low: frozenset[int] = frozenset(),
        broken_always: bool = False,
        outage: dict[int, int] | None = None,
        calc_broken: bool = False,
        calc_outage: int = 0,
        calc_below_flat: bool = False,
        facing_below_flat: bool = False,
        calc_angles: tuple[float, float] | None = None,
    ) -> None:
        self.fail_pvgis = fail_pvgis
        self.years = years
        self.broken, self.flat, self.low = broken, flat, low
        self.broken_always = broken_always
        # a 500 that clears: the year answers 500 at its per-year optimum that many times, then
        # answers as any year does
        self.outage = dict(outage or {})
        # PVcalc's optimal angles broken near the equator: its optimalangles
        # request answers 500 every time, or that many times then answers
        self.calc_broken = calc_broken
        self.calc_outage = calc_outage
        # PVcalc's optimum below flat: its optimalangles request answers slope
        # 0, a nonsense azimuth and a third of the yield; with `facing_below_flat` the
        # equator-facing request does too
        self.calc_below_flat = calc_below_flat
        self.facing_below_flat = facing_below_flat
        # PVcalc's optimum answering these angles (slope, azimuth) at its full yield: one point
        # answers slope 0 with azimuth -965, outside PVGIS's own aspect range
        self.calc_angles = calc_angles
        self.calls: list[str] = []
        self.params: list[dict[str, Any]] = []  # each call's parameters, in order

    def meteo(self, params: dict[str, Any]) -> dict[str, Any]:
        """PVGIS's account of the data a reply comes from."""
        return {
            "radiation_db": str(params.get("raddatabase", DEFAULT_DATABASE)),
            "meteo_db": "ERA5",
            "year_min": self.years[0],
            "year_max": self.years[1],
            "use_horizon": True,
            "horizon_db": "DEM-calculated",
        }

    def annual_sd(self, lat: float, lon: float) -> float:
        """PVGIS's SD_y: the sample standard deviation of the calendar years' yields."""
        totals = [
            float(_pv_year(lat, lon, y).sum()) for y in range(self.years[0], self.years[1] + 1)
        ]
        return round(float(np.std(totals, ddof=1)), 2)

    def __call__(self, url: str, params: dict[str, Any]) -> Any:
        self.calls.append(url)
        self.params.append(dict(params))
        lat, lon = (
            float(params.get("lat", params.get("latitude", 0))),
            float(params.get("lon", params.get("longitude", 0))),
        )
        if "re.jrc.ec.europa.eu" in url:
            if self.fail_pvgis:
                raise ConnectionError("PVGIS unreachable (test)")
            return self._pvgis(url, params, lat, lon)
        if "power.larc.nasa.gov" in url:
            if "WS50M" in str(params.get("parameters", "")):
                return self._power_wind(lat, lon)
            return self._power(lat, lon)
        raise ValueError(url)

    def _pvgis(self, url: str, params: dict[str, Any], lat: float, lon: float) -> Any:
        sarah3 = params.get("raddatabase", DEFAULT_DATABASE) == "PVGIS-SARAH3"
        outside = abs(lat) > SARAH3_LIMIT_DEG or abs(lon) > SARAH3_LIMIT_DEG
        if sarah3 and outside and not url.endswith("/printhorizon"):
            raise refusal(COVERAGE)
        if url.endswith("/tmy"):
            return {
                "inputs": {"meteo_data": self.meteo(params)},
                "outputs": {
                    "months_selected": [
                        {"month": m + 1, "year": y} for m, y in enumerate(TMY_YEARS)
                    ],
                    "tmy_hourly": _tmy_hourly(round(lat, 2), round(lon, 2)),
                },
            }
        if url.endswith("/printhorizon"):
            return {
                "outputs": {
                    "horizon_profile": [
                        {"A": float(a), "H_hor": 1.5} for a in np.arange(-180, 181, 7.5)
                    ]
                }
            }
        if url.endswith("/PVcalc"):
            if "optimalangles" in params and (self.calc_broken or self.calc_outage > 0):
                self.calc_outage = max(self.calc_outage - 1, 0)
                raise server_error()
            kw = np.concatenate([_pv_year(lat, lon, y)[:8760] for y in (2015, 2019)]) / 2
            month_ends = np.cumsum(
                [d * 24 for d in (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)]
            )
            e_m = np.diff(np.concatenate([[0], np.cumsum(kw[:8760])[month_ends - 1]]))
            slope: float = float(params["angle"]) if "angle" in params else abs(round(lat))
            azimuth = float(params.get("aspect", -179))
            optimum = "optimalangles" in params
            facing = "optimalinclination" in params and "aspect" in params
            if (optimum and self.calc_below_flat) or (facing and self.facing_below_flat):
                e_m, slope = e_m / 3, 0.0
                azimuth = 8.0 if optimum else azimuth
            elif optimum and self.calc_angles is not None:
                slope, azimuth = self.calc_angles
            return {
                "inputs": {
                    "mounting_system": {
                        # PVGIS echoes an angle and an aspect it was given, else the ones it
                        # optimised
                        "fixed": {
                            "slope": {"value": slope},
                            "azimuth": {"value": azimuth},
                        }
                    },
                    "meteo_data": self.meteo(params),
                },
                "outputs": {
                    "monthly": {
                        "fixed": [
                            {"month": i + 1, "E_m": round(float(v), 2)} for i, v in enumerate(e_m)
                        ]
                    },
                    "totals": {
                        "fixed": {
                            "E_y": round(float(e_m.sum()), 2),
                            "SD_y": self.annual_sd(lat, lon),
                        }
                    },
                },
            }
        if url.endswith("/seriescalc"):
            if "aspect" in params and not -180.0 <= float(params["aspect"]) <= 180.0:
                # PVGIS refuses an aspect outside its own range
                raise refusal(
                    "aspect: Incorrect value. Please, enter a number between -180 and 180."
                )
            year = int(params["startyear"])
            if not self.years[0] <= year <= self.years[1]:
                raise refusal(
                    f"startyear: Incorrect value. Please, enter an integer between "
                    f"{self.years[0]} and {self.years[1]}."
                )
            explicit = "angle" in params
            if year in self.broken and (self.broken_always or not explicit):
                raise server_error()
            if not explicit and self.outage.get(year, 0) > 0:
                self.outage[year] -= 1
                raise server_error()
            rows = _hourly(lat, lon, year)
            slope = float(params.get("angle", max(abs(round(lat)), 1)))
            share = 1.0
            if year in self.flat and not explicit:
                share, slope = 1 / 3, 0.0
            if year in self.low:
                share = 0.2
            if share != 1.0:
                rows = [{**r, "P": round(r["P"] * share, 2)} for r in rows]
            return {
                "inputs": {
                    "meteo_data": self.meteo(params),
                    "mounting_system": {"fixed": {"slope": {"value": slope}}},
                },
                "outputs": {"hourly": rows},
            }
        raise ValueError(url)

    def _power_wind(self, lat: float, lon: float) -> Any:
        """NASA POWER's hourly wind at 50 m in 2023, UTC: the typical year's shape at 1.4 times the
        level, one hour missing (-999)."""
        start = np.datetime64("2023-01-01T00")
        ws = [1.4 * float(r["WS10m"]) for r in _tmy_hourly(round(lat, 2), round(lon, 2))]
        ws[5000] = -999.0
        return {
            "properties": {
                "parameter": {
                    "WS50M": {
                        (start + np.timedelta64(i, "h")).astype(object).strftime("%Y%m%d%H"): round(
                            v, 2
                        )
                        for i, v in enumerate(ws)
                    }
                }
            }
        }

    def _power(self, lat: float, lon: float) -> Any:
        cs = _clear_sky(lat, lon, 2023)
        start = np.datetime64("2023-01-01T00")

        def series(a: np.ndarray) -> dict[str, float]:
            return {
                (start + np.timedelta64(i, "h")).astype(object).strftime("%Y%m%d%H"): round(
                    float(v), 2
                )
                for i, v in enumerate(a)
            }

        return {
            "properties": {
                "parameter": {
                    "ALLSKY_SFC_SW_DWN": series(cs["ghi"]),
                    "ALLSKY_SFC_SW_DNI": series(cs["dni"]),
                    "ALLSKY_SFC_SW_DIFF": series(cs["dhi"]),
                    "T2M": series(cs["t2m"]),
                }
            }
        }
