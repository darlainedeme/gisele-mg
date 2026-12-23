"""Resource adapters for block 5: solar at a point, the solar atlas check, and the DEM for slope.

- PVGIS (EU JRC, `re.jrc.ec.europa.eu`, API, no key). The typical year is PVGIS's own TMY month
  selection applied to PVGIS's own PV simulation: the `tmy` call says which year each month comes
  from, one `seriescalc` call per year of the database (in parallel) gives the hourly PV output of a
  1 kWp system facing the equator with the DEM horizon and 14% losses (`pv_request`), and the TMY
  months are stitched together. Every year's annual yield is kept beside it. `PVcalc` gives the
  long-term monthly and annual energy and the standard deviation between years (`SD_y`),
  `printhorizon` the horizon profile. Every call that reads the radiation database names it
  (`raddatabase`, `DATABASES`): PVGIS-SARAH3, and PVGIS-ERA5 where SARAH3 does not cover the point.
  A new point takes one round of requests, about 5 s; the result is cached per point rounded to 0.01
  degrees. SARAH3's record has holes, daylight hours PVGIS answers with no radiation and the sun's
  height 0: each is filled from PVGIS-ERA5's same hour, and a hole ERA5 cannot fill fails the fetch,
  never read as zero sun (`HOLE_RULE`).
- NASA POWER (`power.larc.nasa.gov`, API, no key), the fallback when PVGIS is
  unreachable: one hourly year of irradiance and temperature through the
  simple PV model of `gisele.core.solar`, tagged proxy with a note.
- Global Solar Atlas (World Bank, Solargis, CC BY 4.0), annual PVOUT and GHI
  mirrored as country COGs, sampled at the point for the sanity check printed
  beside PVGIS.
- Copernicus DEM GLO-30 (ESA, AWS open data), read by window from its 1 by 1
  degree COG tiles and mosaicked like WorldCover.

Hours are shifted from UTC to the country's standard time, so the solar year
lines up with the load profiles, which are in local hours.
"""

from __future__ import annotations

import copy
import functools
import json
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np

from gisele.core import solar
from gisele.core.types import Artefact, Mode, Provenance, RasterWindow, Status, Tag
from gisele.data import raster
from gisele.data.cache import cache_key
from gisele.data.catalogue import now_iso

PVGIS_API = "https://re.jrc.ec.europa.eu/api/v5_3"
POWER_API = "https://power.larc.nasa.gov/api/temporal/hourly/point"
POWER_YEAR = 2023
DEM_URL = (
    "https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_{ns}{lat:02d}_00_{ew}"
    "{lon:03d}_00_DEM/Copernicus_DSM_COG_10_{ns}{lat:02d}_00_{ew}{lon:03d}_00_DEM.tif"
)
# the copy read: AWS's COGs of COP-DEM_GLO-30-DGED, every tile folder written on 9 May 2022 (the
# bucket's own timestamps, 17 folders checked on 6 Nov 2026), whose readme and tile metadata name no
# release.
DEM_VERSION = "GLO-30-DGED-aws-2022-05-09"
PV_LOSS_PCT = 14.0
OPTIMAL_ANGLES: dict[str, Any] = {"peakpower": 1, "loss": PV_LOSS_PCT, "optimalangles": 1}
# PVGIS's aspect (azimuth) convention, as its API names it: 0 south, 90 west, -90 east,
# 180 north (`power_point` reports its plane on the same convention)
ASPECT_NORTH = 180
# the radiation database every PVGIS call that reads one names, in order: SARAH3, the satellite
# database PVGIS 5.3 answers from wherever it covers the point (all of Africa), then ERA5, its
# global reanalysis, where SARAH3 does not (PVGIS refuses SARAH3 there, `out_of_coverage`). Unnamed,
# PVGIS 5.3 made the same choice by itself, so naming it moves no value: it pins the choice against
# a change of PVGIS's default
DATABASES = ("PVGIS-SARAH3", "PVGIS-ERA5")
DATABASE_RULE = (
    "PVGIS-SARAH3 asked by name (raddatabase), PVGIS-ERA5 where PVGIS says the point is "
    "outside SARAH3's coverage"
)
# a hole in a SARAH3 year: an hour PVGIS answers with no radiation on the plane (G(i) 0) and the
# sun's height 0 while the sun stands more than HOLE_SUN_DEG above the horizon by NOAA's solar
# position, so no horizon shades it. Each is filled from PVGIS-ERA5's same hour on the same PV
# system; one ERA5 cannot fill either (a hole there too) fails the fetch
HOLE_SUN_DEG = 3.0
HOLE_FILL = "PVGIS-ERA5"
HOLE_RULE = (
    "an hour of SARAH3 with no radiation and the sun's height 0 while the sun is more than "
    f"{HOLE_SUN_DEG:g} degrees up is a hole in PVGIS's record, filled from {HOLE_FILL}'s same "
    "hour on the same PV system; a hole ERA5 cannot fill fails the fetch"
)
# the years asked with the first round of requests: both databases' in PVGIS 5.3. The
# reply's own range (PVcalc's year_min and year_max) decides; a year it adds is asked
# after it, a year it drops is not read
DEFAULT_YEARS = (2005, 2023)
# PVGIS's per-year optimisation broken near the equator: `seriescalc` asked for its optimal angles
# answers HTTP 500 for some years, every time, and lays others flat (0°) for about a third of the
# year's output. At one site near the equator 9 of SARAH3's 19 years answered 500, and 2005's flat
# year gave 553 kWh/kWp against 1,650 at PVcalc's long-term optimum (3°, -40). When any year breaks,
# every year of the site is asked at PVcalc's long-term angles, so one site never mixes two tilt
# rules. A year's 500 is asked again after each of BROKEN_WAIT_S before it counts as broken; its
# year asked at the long-term angles is then the proof that PVGIS is up (that request waits out an
# outage as any other does, `PATIENCE_S`)
BROKEN_WAIT_S = (2.0, 5.0)
LONGTERM_RULE = (
    "PVGIS's long-term optimum, PVcalc's inclination and aspect, for every year: PVGIS's "
    "per-year optimum broke at the site"
)
# a site whose 500s cleared on the confirmation keeps PVGIS's per-year optimum, and its record says
# so
CLEARED_RULE = (
    "a year answered HTTP 500 at its per-year optimum, then answered once PVGIS's long-term "
    "requests had: an outage, so the site keeps the per-year optimum"
)
# There PVcalc is asked with the aspect facing the equator, south, and the inclination alone
# optimised, the rule south of the equator follows (`pv_request`). PVGIS has then answered, so the
# optimal angles are asked once more, and an answer keeps them (an outage that cleared)
ASPECT_SOUTH = 0
CALC_RULE = (
    "PVcalc's optimal angles answered HTTP 500 at the site, every time: its long-term angles "
    "are the equator-facing aspect (south) with the inclination alone optimised, as south of "
    "the equator"
)
# PVcalc's optimum below flat (seen near the equator in Kenya): asked for its optimal angles
# PVcalc answers slope 0 with a nonsense azimuth (8, and -32,907,884 in a year's series) and 551
# kWh/kWp, where a flat array there yields 1,766. An optimum can never yield less than flat, flat
# being one of the angles it optimises over, so every point is asked flat too, in the same round,
# and an "optimum" more than BELOW_FLAT_SHARE under it is broken: the long-term angles then come
# from the equator-facing request (`CALC_RULE`'s), or from flat itself where that is below flat too.
# The share is a placeholder (D): at the equator a true optimum and flat differ by under 1%, a
# broken one by about two thirds
BELOW_FLAT_SHARE = 0.02
FLAT = {"angle": 0, "aspect": ASPECT_SOUTH}
BELOW_FLAT_RULE = (
    "PVcalc's optimal angles answered a long-term yield below a flat array's at the site: an "
    "optimum never yields less than flat, so its long-term angles come from the equator-facing "
    "request with the inclination alone optimised, or flat where that is below flat too"
)
# A flat plane has no azimuth: at slope 0 the aspect is taken as the equator-facing one, which
# changes no kWh. A tilted plane's azimuth matters, so one outside the range is not guessed and
# fails the fetch
ASPECT_RANGE = (-180.0, 180.0)
AZIMUTH_RULE = (
    "PVcalc's long-term optimum answered slope 0 with an azimuth outside PVGIS's own -180 to "
    "180: a flat plane has no azimuth, so the aspect is the equator-facing one, which changes "
    "no kWh"
)
# no year sizes the supply below this share of the site's long-term yield: a collapse that neither
# trigger catches fails the fetch
YEAR_FLOOR_SHARE = 0.70
# what the point key names of the rule (`key_request`): an entry stored before it may hold a year at
# a per-year tilt of 0 degrees that the rule now asks at the long-term angles, and such an entry
# must never answer (5 of the 40 live entries, all in Kenya, had one)
PER_YEAR_RULE = "longterm-where-broken/358"

# standard time of the case-study countries (hours from UTC); otherwise the longitude's zone
UTC_OFFSET = {"MOZ": 2, "UGA": 3, "KEN": 3, "RWA": 2, "NGA": 1, "TZA": 3, "ZMB": 2, "MWI": 2}

HttpJson = Callable[[str, dict[str, Any]], Any]
_client_lock = threading.Lock()
_client: Any = None


# PVGIS and NASA POWER answer most requests in seconds. A slow answer or a busy machine must not
# switch a run's solar year: each request waits up to two minutes, and a failure that may pass (no
# answer, a dropped connection, a cut-off document, HTTP 408, 429 or 5xx) is tried again after 5,
# 10, 20, 40, 80 and 160 s, then every 160 s, while ten minutes have not passed. Only then is it
# raised, and PVGIS is down. A refusal (any other 4xx, a point outside PVGIS's coverage say) is
# raised at once: it is the same on every machine. Before, two requests of 40 s decided it
REQUEST_TIMEOUT_S = 120.0
PATIENCE_S = 600.0
BACKOFF_S = (5.0, 10.0, 20.0, 40.0, 80.0, 160.0)


def may_pass(exc: BaseException) -> bool:
    """Whether a failed request is worth asking again: the service or the way to it, not
    the request itself."""
    import httpx

    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code in (408, 429) or code >= 500
    return isinstance(exc, httpx.TransportError | json.JSONDecodeError | OSError)


def status_of(exc: BaseException) -> int | None:
    """A failed request's HTTP status, where it had one."""
    import httpx

    if isinstance(exc, httpx.HTTPStatusError):
        return int(exc.response.status_code)
    return None


def http_json(
    url: str,
    params: dict[str, Any],
    timeout: float = REQUEST_TIMEOUT_S,
    patience_s: float = PATIENCE_S,
    sleep: Callable[[float], None] = time.sleep,
    retry_500: bool = True,
) -> Any:
    """GET a JSON document, asked again with backoff while a failure may pass and the patience lasts
    (above). Without `retry_500`, an HTTP 500 is raised at once, so the caller can tell PVGIS's
    broken optimisation from an outage. Tests replace this with a fake."""
    import httpx

    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(
                timeout=timeout,
                follow_redirects=True,
                headers={"User-Agent": "GISEle-L (+https://github.com/darlainedeme/gisele-mg)"},
            )
    started = time.monotonic()
    attempt = 0
    while True:
        try:
            resp = _client.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            wait = BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)]
            if not may_pass(exc) or time.monotonic() - started + wait > patience_s:
                raise
            if not retry_500 and status_of(exc) == 500:
                raise
            attempt += 1
            LOG.warning(
                "solar request %s failed (%s), asked again in %.0f s (attempt %d)",
                url,
                type(exc).__name__,
                wait,
                attempt + 1,
            )
            sleep(wait)


def point_key(lat: float, lon: float) -> tuple[float, float]:
    """The cache point: rounded to 0.01 degrees."""
    return round(lat, 2), round(lon, 2)


def utc_offset(iso3: str | None, lon: float) -> int:
    if iso3 and iso3.upper() in UTC_OFFSET:
        return UTC_OFFSET[iso3.upper()]
    return round(lon / 15.0)


def sun_height_deg(lat: float, lon: float, stamps: list[str]) -> np.ndarray:
    """The sun's height above the horizon, degrees, at PVGIS's UTC stamps ("20080517:1004"),
    by `gisele.core.solar`'s NOAA solar position: enough to tell day from night for
    `holes`."""
    if not stamps:
        return np.zeros(0)
    days = np.array([np.datetime64(f"{t[0:4]}-{t[4:6]}-{t[6:8]}") for t in stamps])
    doy = (days - days.astype("datetime64[Y]")).astype(int) + 1
    hours = np.array([int(t[9:11]) + int(t[11:13]) / 60.0 for t in stamps])
    zen, _az = solar.sun_position(hours, doy, lat, lon)
    return np.asarray(90.0 - zen)


def _on_plane(row: dict[str, Any]) -> float:
    """A `seriescalc` hour's radiation on the plane, W/m2: G(i), or its beam, diffuse and
    reflected parts (Gb(i), Gd(i), Gr(i)) as PVGIS 5.3 writes them, else the PV power."""
    if "G(i)" in row:
        return float(row["G(i)"])
    parts = [k for k in ("Gb(i)", "Gd(i)", "Gr(i)") if k in row]
    return sum(float(row[k]) for k in parts) if parts else float(row.get("P", 0.0))


def holes(rows: list[dict[str, Any]], lat: float, lon: float) -> np.ndarray:
    """Which of a `seriescalc` reply's hours are holes in PVGIS's record (`HOLE_RULE`). An
    hour without PVGIS's sun height (H_sun) is never one: the rule needs PVGIS's 0."""
    if not rows:
        return np.zeros(0, dtype=bool)
    up = sun_height_deg(lat, lon, [str(r["time"]) for r in rows]) > HOLE_SUN_DEG
    dark = np.array([_on_plane(r) <= 0.0 for r in rows])
    no_sun = np.array(["H_sun" in r and float(r["H_sun"]) <= 0.0 for r in rows])
    return np.asarray(up & dark & no_sun)


def fill_holes(
    replies: dict[int, Any], lat: float, lon: float, fill: Callable[[int], Any]
) -> dict[int, list[str]]:
    """SARAH3's holes (`holes`) filled in place from `fill(year)`, PVGIS-ERA5's reply for the year,
    matched by the hour; the filled hours by year, PVGIS's UTC stamps. A hole the fill does not
    cover, or that is a hole in ERA5 too, raises: never zero sun."""
    found = {y: holes(r["outputs"]["hourly"], lat, lon) for y, r in replies.items()}
    years = sorted(y for y, h in found.items() if h.any())
    if not years:
        return {}
    with ThreadPoolExecutor(max_workers=len(years)) as pool:
        era = dict(zip(years, pool.map(fill, years), strict=True))
    filled: dict[int, list[str]] = {}
    left: list[str] = []
    for y in years:
        named = _database_named(era[y])
        if named is not None and named != HOLE_FILL:
            raise ValueError(f"PVGIS's seriescalc {y} answered from {named}, asked for {HOLE_FILL}")
        erows = era[y]["outputs"]["hourly"]
        ehole = holes(erows, lat, lon)
        by_hour = {str(r["time"])[:11]: (r, bool(h)) for r, h in zip(erows, ehole, strict=True)}
        rows = replies[y]["outputs"]["hourly"]
        for i in np.flatnonzero(found[y]):
            t = str(rows[i]["time"])
            got = by_hour.get(t[:11])
            if got is None or got[1]:
                left.append(t)
                continue
            rows[i] = {**rows[i], "P": float(got[0]["P"]), "filled_from": HOLE_FILL}
            filled.setdefault(y, []).append(t)
    if left:
        raise ValueError(
            f"PVGIS has no radiation for {len(left)} daylight hour(s) at {lat:.2f}, {lon:.2f} "
            f"in SARAH3 or ERA5, the first {', '.join(left[:3])}: no year is sized on them"
        )
    return filled


def _year_hours(rows: list[dict[str, Any]], key: str = "P") -> dict[tuple[int, int], np.ndarray]:
    """Hourly values by (year, month), leap days dropped, in UTC order."""
    out: dict[tuple[int, int], list[float]] = {}
    for r in rows:
        t = str(r["time"])
        y, m, d = int(t[0:4]), int(t[4:6]), int(t[6:8])
        if m == 2 and d == 29:
            continue
        out.setdefault((y, m), []).append(float(r[key]))
    return {k: np.asarray(v, dtype=np.float64) for k, v in out.items()}


def pv_request(lat: float) -> dict[str, Any]:
    """The 1 kWp system PVGIS simulates at a point, facing the equator. On and north of the equator,
    PVGIS's optimal angles (`optimalangles`), as before."""
    if lat < 0:
        return {
            "peakpower": 1,
            "loss": PV_LOSS_PCT,
            "aspect": ASPECT_NORTH,
            "optimalinclination": 1,
        }
    return dict(OPTIMAL_ANGLES)


def request_label(request: dict[str, Any]) -> str:
    """A request's settings as one stable string, for its cache key."""
    return ";".join(f"{k}={request[k]}" for k in sorted(request))


def key_request(lat: float) -> dict[str, Any]:
    """What a point's PVGIS cache key names: the PV system (`pv_request`), the databases in the
    order they are asked (`DATABASES`) and, what fills SARAH3's holes, so a year cached with its
    holes read as zero sun never answers, and, the rule for a site whose per-year optimum breaks
    (`PER_YEAR_RULE`), so a year cached at a per-year tilt of 0 degrees never answers. At a point
    the database PVGIS answers from is fixed by its coverage, so the key holds that one."""
    return {
        **pv_request(lat),
        "raddatabase": ",".join(DATABASES),
        "holes": HOLE_FILL,
        "per_year_rule": PER_YEAR_RULE,
    }


def out_of_coverage(exc: BaseException) -> bool:
    """PVGIS's refusal of a point outside the database asked for: HTTP 400, "Location out of
    the spatial coverage of the radiation database selected" (PVGIS 5.3, read 19 Oct 2026).
    A point over the sea is refused in other words, and stays refused."""
    import httpx

    if not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code != 400:
        return False
    try:
        text = exc.response.text
    except Exception:
        return False
    return "spatial coverage" in text


def _database_named(reply: Any) -> str | None:
    meteo = ((reply or {}).get("inputs") or {}).get("meteo_data") or {}
    db = meteo.get("radiation_db")
    return None if db is None else str(db)


def pvgis_point(
    lat: float, lon: float, iso3: str | None, http: HttpJson = http_json
) -> dict[str, Any]:
    """The PVGIS typical year of PV output (kW per kWp, local hours) and its context, with the
    request's settings (`pv_request` and the database) in `mounting`, the annual yield of every year
    of the database and PVGIS's `SD_y`. SARAH3 by name, and ERA5 where PVGIS says SARAH3 does not
    cover the point (`DATABASES`)."""
    first, *others = DATABASES
    try:
        return _pvgis_point(lat, lon, iso3, http, first)
    except Exception as exc:
        if not others or not out_of_coverage(exc):
            raise
    return _pvgis_point(lat, lon, iso3, http, others[0])


def _pvgis_point(
    lat: float, lon: float, iso3: str | None, http: HttpJson, database: str
) -> dict[str, Any]:
    base = {"lat": lat, "lon": lon, "outputformat": "json"}
    request = {**pv_request(lat), "raddatabase": database}
    pv = {**base, **request}
    series_params = {**pv, "pvcalculation": 1}
    # a year's HTTP 500 raised at once, its other failures waited out as before
    once: HttpJson = functools.partial(http_json, retry_500=False) if http is http_json else http

    def series(y: int) -> Any:
        params = {**series_params, "startyear": y, "endyear": y}
        for wait in (*BROKEN_WAIT_S, None):
            try:
                return once(f"{PVGIS_API}/seriescalc", params)
            except Exception as exc:
                if status_of(exc) != 500:
                    raise
                if wait is None:
                    return _Broken(exc)
                time.sleep(wait)
        raise AssertionError("unreachable")

    def longterm_calc() -> tuple[Any, dict[str, Any] | None]:
        """PVcalc at the site's request, or, where its optimal angles answer HTTP 500 every
        time, at the equator-facing aspect with the inclination optimised (`CALC_RULE`)."""
        url = f"{PVGIS_API}/PVcalc"
        if "optimalangles" not in pv:
            return http(url, pv), None
        for wait in (*BROKEN_WAIT_S, None):
            try:
                return once(url, pv), None
            except Exception as exc:
                if status_of(exc) != 500:
                    raise
                if wait is None:
                    break
                time.sleep(wait)
        facing = {k: v for k, v in pv.items() if k != "optimalangles"}
        facing.update(aspect=ASPECT_SOUTH, optimalinclination=1)
        reply = http(url, facing)  # waits out an outage, as any request does
        try:
            return once(url, pv), None  # PVGIS is up: an answer now was an outage
        except Exception as exc:
            if status_of(exc) != 500:
                raise
        return reply, {"rule": CALC_RULE, "aspect": ASPECT_SOUTH, "optimalinclination": 1}

    # one round: the TMY months, the long-term energy, the horizon and every year of the default
    # range at once, so a new point waits for one round of requests, as long as the slowest; the
    # years the reply's range adds are asked after it
    guess = range(DEFAULT_YEARS[0], DEFAULT_YEARS[1] + 1)
    flat_params = {
        **{k: v for k, v in pv.items() if k not in ("optimalangles", "optimalinclination")},
        **FLAT,
    }
    with ThreadPoolExecutor(max_workers=4 + len(guess)) as pool:
        f_calc = pool.submit(longterm_calc)
        f_flat = pool.submit(http, f"{PVGIS_API}/PVcalc", flat_params)
        f_tmy = pool.submit(http, f"{PVGIS_API}/tmy", {**base, "raddatabase": database})
        f_hor = pool.submit(http, f"{PVGIS_API}/printhorizon", base)
        asked = {y: pool.submit(series, y) for y in guess}
        (calc, calc_broke), tmy, hor = f_calc.result(), f_tmy.result(), f_hor.result()
        calc, calc_broke = _not_below_flat(calc, calc_broke, f_flat.result(), pv, http)
        calc, azimuth_fixed = _azimuth_in_range(calc)
        meteo = calc["inputs"]["meteo_data"]
        months = [(int(m["month"]), int(m["year"])) for m in tmy["outputs"]["months_selected"]]
        years = sorted({y for _, y in months})
        span = list(range(int(meteo["year_min"]), int(meteo["year_max"]) + 1))
        for y in sorted({*span, *years} - set(asked)):
            asked[y] = pool.submit(series, y)
        replies = {y: asked[y].result() for y in sorted({*span, *years})}
    # PVGIS's per-year optimum broken at the site: every year asked again at PVcalc's long-term
    # angles, the whole site so it never mixes two tilt rules
    broken = sorted(y for y, r in replies.items() if isinstance(r, _Broken))
    flat = sorted(y for y, r in replies.items() if not isinstance(r, _Broken) and _slope(r) == 0)
    switched: dict[str, Any] | None = None
    cleared: dict[str, Any] | None = None
    if broken or flat:
        per_year_params, per_year_request = series_params, request
        longterm = calc["inputs"]["mounting_system"]["fixed"]
        request = {
            "peakpower": 1,
            "loss": PV_LOSS_PCT,
            "angle": float(longterm["slope"]["value"]),
            "aspect": float(longterm["azimuth"]["value"]),
            "raddatabase": database,
        }
        series_params = {**base, **request, "pvcalculation": 1}
        with ThreadPoolExecutor(max_workers=len(replies)) as pool:
            again = {
                y: pool.submit(
                    http,
                    f"{PVGIS_API}/seriescalc",
                    {**series_params, "startyear": y, "endyear": y},
                )
                for y in replies
            }
            at_longterm = {y: f.result() for y, f in again.items()}
        # the confirmation: with the long-term requests answered PVGIS is up, so a year that
        # answered 500 is asked once more at its per-year optimum. The broken optimum answers 500
        # every time; an outage clears, and a site whose optimum holds stays on the per-year path
        # with that year's answer
        confirmed = _confirm_500(broken, per_year_params, once) if broken and not flat else {}
        still = sorted(y for y, r in confirmed.items() if r is None)
        newly_flat = sorted(y for y, r in confirmed.items() if r is not None and _slope(r) == 0)
        if broken and not flat and not still and not newly_flat:
            replies = {**replies, **{y: r for y, r in confirmed.items() if r is not None}}
            series_params, request = per_year_params, per_year_request
            cleared = {"years_http_500": broken, "rule": CLEARED_RULE}
        else:
            replies = at_longterm
            switched = {
                "years_http_500": still if confirmed else broken,
                "years_flat": sorted({*flat, *newly_flat}),
                **(
                    {"years_cleared_on_confirmation": sorted(set(broken) - set(still))}
                    if confirmed
                    else {}
                ),
            }
    for what, reply in (
        ("PVcalc", calc),
        ("tmy", tmy),
        *((f"seriescalc {y}", r) for y, r in replies.items()),
    ):
        named = _database_named(reply)
        if named is not None and named != database:
            raise ValueError(f"PVGIS's {what} answered from {named}, asked for {database}")
    # SARAH3's holes filled from ERA5's same hours; with ERA5 itself asked, a hole has nothing to be
    # filled from and fails the fetch
    if database == HOLE_FILL:
        bad = {y: holes(r["outputs"]["hourly"], lat, lon) for y, r in replies.items()}
        if any(h.any() for h in bad.values()):
            n = sum(int(h.sum()) for h in bad.values())
            raise ValueError(f"PVGIS-ERA5 has no radiation for {n} daylight hour(s) at the point")
        filled: dict[int, list[str]] = {}
    else:
        filled = fill_holes(
            replies,
            lat,
            lon,
            lambda y: http(
                f"{PVGIS_API}/seriescalc",
                {**series_params, "raddatabase": HOLE_FILL, "startyear": y, "endyear": y},
            ),
        )
    hours = {y: _year_hours(replies[y]["outputs"]["hourly"]) for y in replies}
    by_month: dict[tuple[int, int], np.ndarray] = {}
    for y in years:
        by_month.update(hours[y])
    offset = utc_offset(iso3, lon)
    typical = np.concatenate([by_month[(y, m)] for m, y in sorted(months)]) / 1000.0
    if len(typical) != 8760:
        raise ValueError(f"PVGIS typical year has {len(typical)} hours")
    per_year = {}
    for y in years:
        yr = np.concatenate([by_month[(y, m)] for m in range(1, 13)]) / 1000.0
        per_year[str(y)] = [round(float(v), 5) for v in np.roll(yr, offset)]
    # every year's annual yield on the typical year's basis: 365 days, 29 February dropped as it is
    # from the typical year; only the totals are kept for the years the typical year does not use
    by_year = {}
    for y in span:
        yr = np.concatenate([hours[y][(y, m)] for m in range(1, 13)]) / 1000.0
        if len(yr) != 8760:
            raise ValueError(f"PVGIS year {y} has {len(yr)} hours")
        by_year[str(y)] = round(float(yr.sum()), 3)
    fixed = calc["outputs"]["monthly"]["fixed"]
    mounting = calc["inputs"]["mounting_system"]["fixed"]
    totals = calc["outputs"]["totals"]["fixed"]
    # the guard: no year under YEAR_FLOOR_SHARE of the long-term yield sizes the supply, so a
    # collapse neither trigger caught fails the fetch with the reason
    floor = YEAR_FLOOR_SHARE * float(totals["E_y"])
    low = {y: v for y, v in by_year.items() if v < floor}
    if low:
        years_low = ", ".join(f"{y} ({v:,.0f})" for y, v in sorted(low.items()))
        raise ValueError(
            f"year(s) {years_low} kWh/kWp under {YEAR_FLOOR_SHARE:.0%} of the long-term "
            f"{float(totals['E_y']):,.0f}; a broken year must not size the supply"
        )
    return {
        "source": "pvgis",
        "database": str(meteo.get("radiation_db", "")),
        "years_available": [int(meteo.get("year_min", 0)), int(meteo.get("year_max", 0))],
        "database_asked": database,
        "database_rule": DATABASE_RULE,
        "meteo_data": {str(k): v for k, v in sorted(meteo.items())},
        "annual_kwh_per_kwp_by_year": by_year,
        # SARAH3's holes and what filled them: every year's, and the typical year's
        "holes": {
            "rule": HOLE_RULE,
            "filled_from": HOLE_FILL if filled else None,
            "filled_hours_by_year": {str(y): len(v) for y, v in sorted(filled.items())},
            "typical_year_filled_hours": sum(
                1 for y, v in filled.items() for t in v if (int(t[4:6]), y) in set(months)
            ),
            "typical_year_filled_days": sorted(
                {
                    f"{t[0:4]}-{t[4:6]}-{t[6:8]}"
                    for y, v in filled.items()
                    for t in v
                    if (int(t[4:6]), y) in set(months)
                }
            ),
        },
        "sd_y_kwh_per_kwp": float(totals["SD_y"]) if totals.get("SD_y") is not None else None,
        "lat": lat,
        "lon": lon,
        "utc_offset_h": offset,
        "pv_kw_per_kwp": [round(float(v), 5) for v in np.roll(typical, offset)],
        "tmy_months": [{"month": m, "year": y} for m, y in sorted(months)],
        "per_year": per_year,
        "monthly_kwh_per_kwp_longterm": [float(r["E_m"]) for r in fixed],
        "annual_kwh_per_kwp_longterm": float(totals["E_y"]),
        "horizon": [
            {"azimuth": float(h["A"]), "height": float(h["H_hor"])}
            for h in hor["outputs"]["horizon_profile"]
        ],
        "mounting": {
            "slope_deg": float(mounting["slope"]["value"]),
            "azimuth_deg": float(mounting["azimuth"]["value"]),
            "loss_pct": PV_LOSS_PCT,
            "technology": "c-Si",
            # what PVGIS was asked for: the aspect on PVGIS's convention, 0 south and 180 north,
            # which angles it optimised and the database
            "request": dict(request),
            "rule": LONGTERM_RULE
            if switched
            else "facing north, the inclination optimised by PVGIS (south of the equator)"
            if "aspect" in request
            else "PVGIS's optimal inclination and aspect",
            # which years broke the per-year optimum, where one did
            **({"per_year_optimum_broke": switched} if switched else {}),
            # which years answered 500 and then cleared on the confirmation
            **({"per_year_500_cleared": cleared} if cleared else {}),
            # PVcalc's optimal angles broke too, and what its long-term angles came from
            **({"longterm_optimum_broke": calc_broke} if calc_broke else {}),
            # its long-term azimuth was outside PVGIS's own range, at slope 0
            **({"longterm_azimuth_out_of_range": azimuth_fixed} if azimuth_fixed else {}),
        },
    }


def _e_y(reply: Any) -> float:
    return float(reply["outputs"]["totals"]["fixed"]["E_y"])


def _not_below_flat(
    calc: Any,
    calc_broke: dict[str, Any] | None,
    flat: Any,
    pv: dict[str, Any],
    http: HttpJson,
) -> tuple[Any, dict[str, Any] | None]:
    """PVcalc's long-term answer, or, where it yields more than BELOW_FLAT_SHARE under a
    flat array's (`BELOW_FLAT_RULE`), the equator-facing request's, or flat's where that
    is below flat too. A point whose answer is not below flat keeps it as it was."""
    floor = (1.0 - BELOW_FLAT_SHARE) * _e_y(flat)
    if _e_y(calc) >= floor:
        return calc, calc_broke
    record: dict[str, Any] = {
        "rule": BELOW_FLAT_RULE,
        "optimum_kwh_per_kwp": round(_e_y(calc), 2),
        "flat_kwh_per_kwp": round(_e_y(flat), 2),
    }
    if "optimalangles" in pv and calc_broke is None:
        facing = {k: v for k, v in pv.items() if k != "optimalangles"}
        facing.update(aspect=ASPECT_SOUTH, optimalinclination=1)
        reply = http(f"{PVGIS_API}/PVcalc", facing)
        if _e_y(reply) >= floor:
            return reply, {**record, "aspect": ASPECT_SOUTH, "optimalinclination": 1}
    # flat itself: the equator-facing answer was below flat too, or the point had already
    # taken it (south of the equator, or PVcalc's optimum answering 500, `CALC_RULE`)
    return flat, {**record, **FLAT, **({"pvcalc_500": calc_broke} if calc_broke else {})}


def _azimuth_in_range(calc: Any) -> tuple[Any, dict[str, Any] | None]:
    """PVcalc's long-term answer with an azimuth PVGIS itself accepts (`AZIMUTH_RULE`): as
    it was where the azimuth is within -180 to 180; at slope 0, a copy at the equator-facing
    aspect and the record of what was answered; tilted, a ValueError."""
    fixed = calc["inputs"]["mounting_system"]["fixed"]
    azimuth, slope = float(fixed["azimuth"]["value"]), float(fixed["slope"]["value"])
    if ASPECT_RANGE[0] <= azimuth <= ASPECT_RANGE[1]:
        return calc, None
    if slope != 0.0:
        raise ValueError(
            f"PVGIS's PVcalc answered slope {slope:g} with azimuth {azimuth:g}, outside PVGIS's "
            "own -180 to 180: the fetch stops rather than guess the plane"
        )
    out = copy.deepcopy(calc)
    out["inputs"]["mounting_system"]["fixed"]["azimuth"]["value"] = float(ASPECT_SOUTH)
    return out, {
        "rule": AZIMUTH_RULE,
        "azimuth_answered": azimuth,
        "azimuth_taken": ASPECT_SOUTH,
    }


def _confirm_500(years: list[int], params: dict[str, Any], once: HttpJson) -> dict[int, Any]:
    """Each year asked once more at its per-year optimum: its reply, or None where it
    answers 500 again (any other failure raises, as any failure of the fetch does)."""
    out: dict[int, Any] = {}
    for y in years:
        try:
            out[y] = once(f"{PVGIS_API}/seriescalc", {**params, "startyear": y, "endyear": y})
        except Exception as exc:
            if status_of(exc) != 500:
                raise
            out[y] = None
    return out


class _Broken:
    """A year PVGIS's per-year optimisation answered HTTP 500 for, every time."""

    def __init__(self, exc: BaseException) -> None:
        self.exc = exc


def _slope(reply: Any) -> float | None:
    """The inclination a `seriescalc` reply was computed at, where it says."""
    fixed = (((reply or {}).get("inputs") or {}).get("mounting_system") or {}).get("fixed") or {}
    value = (fixed.get("slope") or {}).get("value")
    return None if value is None else float(value)


def power_point(
    lat: float, lon: float, iso3: str | None, http: HttpJson = http_json
) -> dict[str, Any]:
    """NASA POWER's hourly year through the simple PV model (the fallback)."""
    params = {
        "parameters": "ALLSKY_SFC_SW_DWN,ALLSKY_SFC_SW_DNI,ALLSKY_SFC_SW_DIFF,T2M",
        "community": "RE",
        "longitude": lon,
        "latitude": lat,
        "start": f"{POWER_YEAR}0101",
        "end": f"{POWER_YEAR}1231",
        "format": "JSON",
        "time-standard": "UTC",
    }
    reply = http(POWER_API, params)
    p = reply["properties"]["parameter"]

    def col(name: str) -> np.ndarray:
        vals = np.array([float(v) for _, v in sorted(p[name].items())], dtype=np.float64)
        return np.where(vals < -900, 0.0, vals)  # -999 is POWER's missing value

    ghi, dni, dhi, t2m = (
        col("ALLSKY_SFC_SW_DWN"),
        col("ALLSKY_SFC_SW_DNI"),
        col("ALLSKY_SFC_SW_DIFF"),
        col("T2M"),
    )
    kw, tilt, az = solar.pv_from_irradiance(ghi, dni, dhi, t2m, lat, lon)
    if len(kw) != 8760:
        raise ValueError(f"NASA POWER year has {len(kw)} hours")
    offset = utc_offset(iso3, lon)
    local = np.roll(kw, offset)
    monthly = [
        float(v) for v in np.add.reduceat(local, np.cumsum([0, *[d * 24 for d in _DAYS[:-1]]]))
    ]
    return {
        "source": "nasa-power",
        "database": f"NASA POWER {POWER_YEAR}",
        "years_available": [POWER_YEAR, POWER_YEAR],
        "lat": lat,
        "lon": lon,
        "utc_offset_h": offset,
        "pv_kw_per_kwp": [round(float(v), 5) for v in local],
        "tmy_months": [],
        "per_year": {str(POWER_YEAR): [round(float(v), 5) for v in local]},
        "monthly_kwh_per_kwp_longterm": [round(v, 3) for v in monthly],
        "annual_kwh_per_kwp_longterm": round(float(local.sum()), 3),
        "horizon": [],
        "mounting": {
            "slope_deg": tilt,
            "azimuth_deg": az - 180.0,  # PVGIS convention: 0 south, 180 north
            "loss_pct": PV_LOSS_PCT,
            "technology": "c-Si",
        },
    }


_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _prov(
    dataset_id: str, version: str, uri: str, note: str | None, tag: Tag = Tag.PROXY
) -> Provenance:
    from gisele.data.sources import source

    src = source(dataset_id)
    return Provenance(
        dataset_id=dataset_id,
        version=version,
        mode=src.mode,
        tag=tag,
        licence=src.licence,
        attribution=src.attribution,
        uri=uri,
        retrieved_at=now_iso(),
        note=note,
    )


# every solar fetch says what it got, from where and how long it took: the next time two runs
# differ, the worker's log says which year each one read
LOG = logging.getLogger("gisele.data.solar")


def _log_fetch(event: str, plat: float, plon: float, t0: float, **fields: Any) -> None:
    if not LOG.handlers and not logging.getLogger().handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
        LOG.addHandler(handler)
    if LOG.level == logging.NOTSET:
        LOG.setLevel(logging.INFO)
    record = {
        "event": event,
        "point": f"{plat:.2f},{plon:.2f}",
        "seconds": round(time.perf_counter() - t0, 3),
        **fields,
    }
    LOG.info("solar fetch %s", json.dumps(record, sort_keys=True))


class SolarUnavailable(RuntimeError):
    """PVGIS gave no year for the point and the run does not take NASA POWER's in its place: the run
    fails, naming PVGIS, rather than size on another solar year."""


def _as_measured(artefact: Artefact[Any]) -> Artefact[Any]:
    """PVGIS's year tagged measured (M for PVGIS, P for NASA POWER)."""
    prov = tuple(
        p.model_copy(update={"tag": Tag.MEASURED}) if p.dataset_id == "pvgis" else p
        for p in artefact.provenance
    )
    return Artefact(
        payload=artefact.payload, provenance=prov, status=artefact.status, note=artefact.note
    )


def _with_request(artefact: Artefact[Any]) -> Artefact[Any]:
    """A PVGIS year cached by an earlier version kept no request: every one of them was asked for
    the optimal angles (`OPTIMAL_ANGLES`), which its mounting then says."""
    mounting = dict(artefact.payload.get("mounting") or {})
    if "request" in mounting:
        return artefact
    mounting["request"] = dict(OPTIMAL_ANGLES)
    mounting["rule"] = "PVGIS's optimal inclination and aspect"
    return Artefact(
        payload={**artefact.payload, "mounting": mounting},
        provenance=artefact.provenance,
        status=artefact.status,
        note=artefact.note,
    )


def solar_record(artefact: Artefact[Any]) -> dict[str, Any]:
    """Which solar year an artefact holds, as a run records it (`gisele.core.solar`)."""
    return solar.solar_source(artefact.provenance)


class SolarAdapter:
    """PVGIS at a point; NASA POWER only when the run allows it (off by default, a PVGIS that gives
    no year fails the run); cached per 0.01 degree point, each source under its own key: the
    fallback kept under PVGIS's key stood for PVGIS at that point for good after one outage."""

    id = "pvgis"
    code_version = "solar/1"
    needs_key = False
    # the stem PVGIS's entries were written under, which the request's settings follow (`key`); the
    # fallback has its own
    PVGIS_KEY_VERSION = "pvgis-5.3|power"
    POWER_KEY_VERSION = f"nasa-power-hourly-{POWER_YEAR}"

    def __init__(self) -> None:
        self.http: HttpJson = http_json

    def key(self, source: str, lat: float, lon: float) -> str:
        """The cache key of a point's year from `source` ("pvgis" or "nasa-power"). PVGIS's names
        the request's settings: the PV system and, the databases (`key_request`), so a year cached
        before either, which kept neither the database's name nor the years beside the typical year,
        never answers. NASA POWER's key is as it was."""
        plat, plon = point_key(lat, lon)
        if source == "pvgis":
            version = f"{self.PVGIS_KEY_VERSION}|{request_label(key_request(plat))}"
        else:
            version = self.POWER_KEY_VERSION
        return cache_key("solar-point", version, f"pt:{plat:.2f},{plon:.2f}", self.code_version)

    def fetch_point(
        self,
        ctx: Any,
        lat: float,
        lon: float,
        iso3: str | None,
        fallback_nasa: bool = False,
    ) -> Artefact[dict[str, Any]]:
        """PVGIS's typical year at the point. When PVGIS gives none (an outage past the
        fetch's patience, or a refusal of the point), NASA POWER's year with `fallback_nasa`
        (the Study options switch "Solar source when PVGIS is down", off by default), else
        `SolarUnavailable`: the run fails rather than size on another year."""
        t0 = time.perf_counter()
        plat, plon = point_key(lat, lon)
        cache = getattr(ctx, "point_cache", None)
        pv_key = self.key("pvgis", plat, plon)
        if cache is not None:
            hit = cache.get(pv_key)
            # an entry under PVGIS's key that is not PVGIS's is asked again, and replaced once PVGIS
            # answers
            if hit is not None and source_of(hit) == "pvgis":
                hit = _with_request(_as_measured(hit))
                ctx.ledger.record_artefact(hit)
                _log_fetch("cached", plat, plon, t0, **solar_record(hit))
                return hit
        try:
            payload = pvgis_point(plat, plon, iso3, self.http)
        except Exception as exc:
            refused = not may_pass(exc)
            why = (
                f"PVGIS gives no typical year at {plat:.2f}, {plon:.2f} "
                f"({type(exc).__name__}: {str(exc)[:120]})"
                if refused
                else f"PVGIS did not answer for {PATIENCE_S / 60:.0f} minutes "
                f"({type(exc).__name__})"
            )
            if not fallback_nasa:
                _log_fetch("failed", plat, plon, t0, source="pvgis", error=why)
                raise SolarUnavailable(
                    f"{why}: the run stops rather than size the supply on another solar "
                    "year. Study options, Solar source when PVGIS is down, takes NASA "
                    "POWER's year instead, tagged proxy."
                ) from exc
            return self._fallback(ctx, cache, plat, plon, iso3, why, t0)
        prov = _prov(
            "pvgis",
            f"5.3-{payload['database']}",
            f"{PVGIS_API}/seriescalc?lat={plat}&lon={plon}",
            f"typical year from PVGIS's TMY months, {payload['years_available']}, "
            f"{payload['database_asked']} asked by name, every year's annual yield beside it",
            tag=Tag.MEASURED,
        )
        artefact = Artefact(payload=payload, provenance=(prov,))
        if cache is not None:
            cache.put(pv_key, artefact)
        ctx.ledger.record_artefact(artefact)
        _log_fetch("fetched", plat, plon, t0, **solar_record(artefact))
        return artefact

    def _fallback(
        self,
        ctx: Any,
        cache: Any,
        plat: float,
        plon: float,
        iso3: str | None,
        why: str,
        t0: float,
    ) -> Artefact[dict[str, Any]]:
        """NASA POWER's year while PVGIS gives none, the run having allowed it, under its
        own key: the next call asks PVGIS first again."""
        power_key = self.key("nasa-power", plat, plon)
        note = f"{why}: NASA POWER {POWER_YEAR} in its place (Study options)"
        hit = cache.get(power_key) if cache is not None else None
        if hit is not None:
            ctx.ledger.record_artefact(hit)
            out = Artefact(
                payload=hit.payload, provenance=hit.provenance, status=hit.status, note=note
            )
            _log_fetch("cached", plat, plon, t0, fallback=why, **solar_record(out))
            return out
        try:
            payload = power_point(plat, plon, iso3, self.http)
        except Exception as exc2:
            _log_fetch("failed", plat, plon, t0, source="nasa-power", error=type(exc2).__name__)
            raise SolarUnavailable(
                f"{why}, and NASA POWER gave none either ({type(exc2).__name__})"
            ) from exc2
        prov = _prov(
            "nasa-power",
            f"hourly-{POWER_YEAR}",
            f"{POWER_API}?latitude={plat}&longitude={plon}",
            note + ", simple PV model (isotropic sky, NOCT, 14% losses)",
        )
        artefact = Artefact(payload=payload, provenance=(prov,), note=note)
        if cache is not None:
            cache.put(power_key, artefact)
        ctx.ledger.record_artefact(artefact)
        _log_fetch("fetched", plat, plon, t0, fallback=why, **solar_record(artefact))
        return artefact


def source_of(artefact: Artefact[Any]) -> str | None:
    """Which service a solar artefact's year came from ("pvgis", "nasa-power"), None
    without one."""
    for p in artefact.provenance:
        if p.dataset_id in ("pvgis", "nasa-power"):
            return str(p.dataset_id)
    return None


SOLAR = SolarAdapter()


class SolarAtlasAdapter:
    """Global Solar Atlas annual PVOUT and GHI at a point, from the country mirror."""

    id = "global-solar-atlas"
    code_version = "gsa/1"
    needs_key = False

    def sample(
        self, ctx: Any, lat: float, lon: float, iso3: str | None
    ) -> Artefact[dict[str, Any]]:
        entry = ctx.entry(self.id, iso3) if iso3 else None
        if entry is None or ctx.public is None:
            return Artefact(
                payload={},
                provenance=(),
                status=Status.UNAVAILABLE,
                note=f"no Global Solar Atlas mirror for {iso3}",
            )
        out: dict[str, Any] = {}
        uris = []
        for layer, key in sorted(entry.extra.get("layers", {}).items()):
            uri = ctx.public.uri(key)
            win = raster.read_window(uri, (lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01))
            val = float(win.sample(np.array([lon]), np.array([lat]))[0])
            per_day = entry.extra.get("per_day", True)
            out[layer] = None if np.isnan(val) else round(val * (365.0 if per_day else 1.0), 2)
            uris.append(uri)
        prov = Provenance(
            dataset_id=self.id,
            version=entry.version,
            mode=Mode.MIRROR,
            tag=Tag.PROXY,
            licence=entry.licence,
            attribution=entry.attribution,
            uri=";".join(uris),
            retrieved_at=now_iso(),
            checksum=entry.checksum,
        )
        artefact = Artefact(payload=out, provenance=(prov,))
        ctx.ledger.record_artefact(artefact)
        return artefact


SOLAR_ATLAS = SolarAtlasAdapter()


class WindAtlasAdapter:
    """Global Wind Atlas mean speed at 50 m at a point, from the country mirror."""

    id = "global-wind-atlas"
    code_version = "gwa/1"
    needs_key = False

    def sample(
        self, ctx: Any, lat: float, lon: float, iso3: str | None
    ) -> Artefact[dict[str, Any]]:
        entry = ctx.entry(self.id, iso3) if iso3 else None
        if entry is None or ctx.public is None:
            return Artefact(
                payload={},
                provenance=(),
                status=Status.UNAVAILABLE,
                note=f"no Global Wind Atlas mirror for {iso3}",
            )
        uri = ctx.public.uri(_store_key(ctx.public, entry.uri))
        win = raster.read_window(uri, (lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01))
        val = float(win.sample(np.array([lon]), np.array([lat]))[0])
        prov = Provenance(
            dataset_id=self.id,
            version=entry.version,
            mode=Mode.MIRROR,
            tag=Tag.PROXY,
            licence=entry.licence,
            attribution=entry.attribution,
            uri=uri,
            retrieved_at=now_iso(),
            checksum=entry.checksum,
        )
        payload = {
            "mean_speed_ms": None if np.isnan(val) else round(val, 3),
            "height_m": int(entry.extra.get("height_m", 50)),
        }
        artefact = Artefact(payload=payload, provenance=(prov,))
        ctx.ledger.record_artefact(artefact)
        return artefact


def _store_key(store: Any, uri: str) -> str:
    from gisele.data.adapters import _key_of

    return _key_of(store, uri)


WIND_ATLAS = WindAtlasAdapter()


class WindCellsAdapter:
    """The Global Wind Atlas's mean speed at 10 m and at 50 m, cell by cell over a window: the 10 m
    mirror's cells, the 50 m mirror read at their centres. Read only with `block5.wind_option`
    on."""

    id = "global-wind-atlas-10m"
    code_version = "gwa-cells/1"
    needs_key = False

    def fetch(
        self, ctx: Any, bounds: tuple[float, float, float, float], iso3: str | None
    ) -> Artefact[dict[str, Any]]:
        e10 = ctx.entry(self.id, iso3) if iso3 else None
        e50 = ctx.entry(WIND_ATLAS.id, iso3) if iso3 else None
        if e10 is None or e50 is None or ctx.public is None:
            missing = "10 m" if e10 is None else "50 m"
            return Artefact(
                payload={},
                provenance=(),
                status=Status.UNAVAILABLE,
                note=f"no Global Wind Atlas {missing} mirror for {iso3}",
            )
        if e10.version != e50.version:
            # one release for both layers: never two releases' means
            return Artefact(
                payload={},
                provenance=(),
                status=Status.UNAVAILABLE,
                note=f"the Global Wind Atlas 10 m mirror ({e10.version}) and 50 m mirror "
                f"({e50.version}) are different releases, so no hub-height reading",
            )
        provs = []
        wins = {}
        for height, entry in ((10, e10), (50, e50)):
            uri = ctx.public.uri(_store_key(ctx.public, entry.uri))
            wins[height] = raster.read_window(uri, bounds)
            provs.append(
                Provenance(
                    dataset_id=entry.dataset_id,
                    version=entry.version,
                    mode=Mode.MIRROR,
                    tag=Tag.PROXY,
                    licence=entry.licence,
                    attribution=entry.attribution,
                    uri=uri,
                    retrieved_at=now_iso(),
                    checksum=entry.checksum,
                )
            )
        w10 = wins[10]
        h, w = w10.data.shape
        a, _, c, _, e, f = w10.transform[:6]
        xs = c + (np.arange(w) + 0.5) * a
        ys = f + (np.arange(h) + 0.5) * e
        gx, gy = np.meshgrid(xs, ys)
        lon, lat = gx.ravel(), gy.ravel()
        v10 = np.asarray(w10.data, dtype=float).ravel()
        v50 = np.asarray(wins[50].sample(lon, lat), dtype=float)
        ok = np.isfinite(v10) & np.isfinite(v50) & (v10 > 0) & (v50 > 0)
        payload = {
            "lon": lon[ok],
            "lat": lat[ok],
            "v10": v10[ok],
            "v50": v50[ok],
            "cell_deg": abs(float(a)),
            # the release, from each mirrored file's own folder
            "releases": [e10.version, e50.version],
        }
        artefact = Artefact(payload=payload, provenance=tuple(provs))
        ctx.ledger.record_artefact(artefact)
        return artefact


WIND_CELLS = WindCellsAdapter()
# the datasets only the wind reading reads, out of every run's catalogue digest; a run with
# the switch on keys on them apart (`gisele.api.runner.wind_digest`)
WIND_DATASETS = frozenset({WindCellsAdapter.id})


class WindPointAdapter:
    """The hourly wind of the solar typical year at a point: ERA5's 10 m speed in PVGIS's `tmy`
    reply, asked from the solar year's own database so the months are the solar year's, shifted to
    local standard time as the PV year is; where the solar year is NASA POWER's (the solar
    fallback), NASA POWER's 50 m speed (`WS50M`) in the same year, the design's fallback, tagged a
    separate proxy with its own height. Cached per 0.01 degree point under its own key, so the solar
    cache doesn't move. Read only with `block5.wind_option` on."""

    id = "wind-point"
    code_version = "wind-point/1"
    needs_key = False

    def __init__(self) -> None:
        self.http: HttpJson = http_json

    def key(self, lat: float, lon: float, database: str) -> str:
        plat, plon = point_key(lat, lon)
        version = (
            f"nasa-power-hourly-{POWER_YEAR}|WS50M"
            if database == "nasa-power"
            else f"pvgis-5.3|tmy|{database}"
        )
        return cache_key("wind-point", version, f"pt:{plat:.2f},{plon:.2f}", self.code_version)

    def fetch_power(
        self, ctx: Any, lat: float, lon: float, iso3: str | None
    ) -> Artefact[dict[str, Any]]:
        """NASA POWER's hourly 50 m speed in the solar fallback's year, local standard time
        as the fallback's PV year is. A missing hour (-999) stays missing: the reading then
        has no hours, never calm ones."""
        t0 = time.perf_counter()
        plat, plon = point_key(lat, lon)
        cache = getattr(ctx, "point_cache", None)
        key = self.key(plat, plon, "nasa-power")
        if cache is not None:
            hit: Artefact[dict[str, Any]] | None = cache.get(key)
            if hit is not None:
                ctx.ledger.record_artefact(hit)
                return hit
        reply = self.http(
            POWER_API,
            {
                "parameters": "WS50M",
                "community": "RE",
                "longitude": plon,
                "latitude": plat,
                "start": f"{POWER_YEAR}0101",
                "end": f"{POWER_YEAR}1231",
                "format": "JSON",
                "time-standard": "UTC",
            },
        )
        vals = reply["properties"]["parameter"]["WS50M"]
        ws = np.array([float(v) for _, v in sorted(vals.items())], dtype=float)
        ws = np.where(ws < -900, np.nan, ws)  # -999 is POWER's missing value
        if len(ws) != 8760:
            raise ValueError(f"NASA POWER's year has {len(ws)} hours of wind")
        offset = utc_offset(iso3, plon)
        local = np.roll(ws, offset)
        payload = {
            "speed_ms": [None if not np.isfinite(v) else round(float(v), 3) for v in local],
            "height_m": 50,
            "source": "nasa-power",
            "year": POWER_YEAR,
            "tmy_months": [],
            "utc_offset_h": offset,
        }
        prov = _prov(
            "nasa-power",
            f"hourly-{POWER_YEAR}",
            f"{POWER_API}?latitude={plat}&longitude={plon}&parameters=WS50M",
            f"NASA POWER's hourly wind speed at 50 m (WS50M) in {POWER_YEAR}, the solar "
            "fallback's year, local standard time: the wind reading's fallback hours",
            tag=Tag.PROXY,
        )
        artefact = Artefact(payload=payload, provenance=(prov,))
        if cache is not None:
            cache.put(key, artefact)
        ctx.ledger.record_artefact(artefact)
        _log_fetch("wind", plat, plon, t0, source="nasa-power")
        return artefact

    def fetch_point(
        self, ctx: Any, lat: float, lon: float, iso3: str | None, database: str
    ) -> Artefact[dict[str, Any]]:
        t0 = time.perf_counter()
        plat, plon = point_key(lat, lon)
        cache = getattr(ctx, "point_cache", None)
        key = self.key(plat, plon, database)
        if cache is not None:
            hit: Artefact[dict[str, Any]] | None = cache.get(key)
            if hit is not None:
                ctx.ledger.record_artefact(hit)
                return hit
        reply = self.http(
            f"{PVGIS_API}/tmy",
            {"lat": plat, "lon": plon, "outputformat": "json", "raddatabase": database},
        )
        hours = reply["outputs"]["tmy_hourly"]
        ws = np.array([float(row["WS10m"]) for row in hours])
        if len(ws) != 8760:
            raise ValueError(f"PVGIS's typical year has {len(ws)} hours of wind")
        months = [(int(m["month"]), int(m["year"])) for m in reply["outputs"]["months_selected"]]
        offset = utc_offset(iso3, plon)
        local = np.roll(ws, offset)
        payload = {
            "speed_ms": [round(float(v), 3) for v in local],
            "height_m": 10,
            "source": "pvgis",
            "tmy_months": [{"month": m, "year": y} for m, y in sorted(months)],
            "database": database,
            "utc_offset_h": offset,
        }
        prov = _prov(
            "pvgis",
            f"5.3-{database}",
            f"{PVGIS_API}/tmy?lat={plat}&lon={plon}",
            "ERA5's hourly wind speed at 10 m (WS10m) in PVGIS's typical year, the solar "
            "year's months, local standard time",
            tag=Tag.PROXY,
        )
        artefact = Artefact(payload=payload, provenance=(prov,))
        if cache is not None:
            cache.put(key, artefact)
        ctx.ledger.record_artefact(artefact)
        _log_fetch("wind", plat, plon, t0, source="pvgis", database=database)
        return artefact


WIND_POINT = WindPointAdapter()


def _pixel_offset(edge: float) -> float:
    """Where a grid's edge sits off whole pixels, `edge` in pixels: 0 or 0.5. Anything
    else is a tile on no arcsecond grid, refused."""
    frac = edge - np.floor(edge)
    if abs(frac - 0.5) < 1e-6:
        return 0.5
    if min(frac, 1.0 - frac) < 1e-6:
        return 0.0
    raise ValueError(f"DEM tile edge {edge!r} px is on no arcsecond grid")


class DemAdapter:
    """Copernicus DEM GLO-30, windowed reads of the 1 degree COG tiles on AWS."""

    id = "copernicus-dem-glo30"
    # 2: outside a tile reads NaN, not 0, so a window across a whole degree keeps the tile read
    # before it (GLO-30 declares no nodata) 3: the grid's edges sit where the tiles put them. GLO-30
    # is AREA_OR_POINT=Point, its pixel centres on whole arcseconds and its edges half an arcsecond
    # off them, and the grid had its edges on whole arcseconds: each window was placed with round()
    # of a half-integer, half a pixel east or west and north or south by where it started, so a
    # point read its own pixel or a neighbour's
    code_version = "dem/3"
    needs_key = False

    @staticmethod
    def tile_url(lat_floor: int, lon_floor: int) -> str:
        return DEM_URL.format(
            ns="N" if lat_floor >= 0 else "S",
            lat=abs(lat_floor),
            ew="E" if lon_floor >= 0 else "W",
            lon=abs(lon_floor),
        )

    @staticmethod
    def tile_name(lat_floor: int, lon_floor: int) -> str:
        ns = "N" if lat_floor >= 0 else "S"
        ew = "E" if lon_floor >= 0 else "W"
        return f"{ns}{abs(lat_floor):02d}{ew}{abs(lon_floor):03d}"

    def fetch_bounds(
        self, ctx: Any, bounds: tuple[float, float, float, float], iso3: str | None = None
    ) -> Artefact[RasterWindow]:
        entry = ctx.entry(self.id, iso3) if iso3 else None
        mirrored: dict[str, str] = dict(entry.extra.get("tiles", {})) if entry else {}
        xmin, ymin, xmax, ymax = bounds
        res = 1 / 3600.0
        wins: list[RasterWindow] = []
        urls = []
        version = DEM_VERSION
        for la in range(int(np.floor(ymin)), int(np.floor(ymax)) + 1):
            for lo in range(int(np.floor(xmin)), int(np.floor(xmax)) + 1):
                name = self.tile_name(la, lo)
                if name in mirrored and ctx.public is not None and entry is not None:
                    url = ctx.public.uri(mirrored[name])
                    version = entry.version  # the copy read is the mirror's
                else:
                    url = self.tile_url(la, lo)
                try:
                    win = raster.read_window(url, bounds, fill=np.nan)
                except Exception:
                    continue  # no tile over the sea
                urls.append(url)
                wins.append(win)
        # the grid's edges, in pixels off whole arcseconds: where the first tile puts its
        # own (0.5 for GLO-30, whose pixel centres sit on whole arcseconds), so every tile
        # lands on whole pixels and a point samples the pixel whose centre is nearest
        fx = fy = 0.0
        if wins:
            fx = _pixel_offset(wins[0].transform[2] / res)
            fy = _pixel_offset(-wins[0].transform[5] / res)
        c0 = int(np.floor(xmin / res - fx))
        c1 = int(np.ceil(xmax / res - fx))
        r0 = int(np.floor(-ymax / res - fy))
        r1 = int(np.ceil(-ymin / res - fy))
        out = np.full((max(r1 - r0, 1), max(c1 - c0, 1)), np.nan, dtype=np.float32)
        for win in wins:
            _, _, c, _, _, f = win.transform
            if _pixel_offset(c / res) != fx or _pixel_offset(-f / res) != fy:
                raise ValueError("DEM tiles on different pixel grids: " + ";".join(urls))
            wc0 = round(c / res - fx)
            wr0 = round(-f / res - fy)
            h, w = win.data.shape
            rr0, cc0 = wr0 - r0, wc0 - c0
            ys = slice(max(rr0, 0), min(rr0 + h, out.shape[0]))
            xs = slice(max(cc0, 0), min(cc0 + w, out.shape[1]))
            src = win.data[ys.start - rr0 : ys.stop - rr0, xs.start - cc0 : xs.stop - cc0]
            np.copyto(out[ys, xs], src.astype(np.float32), where=~np.isnan(src))
        window = RasterWindow(
            data=out,
            transform=(res, 0.0, (c0 + fx) * res, 0.0, -res, -(r0 + fy) * res),
            crs="EPSG:4326",
            nodata=None,
        )
        if not urls:
            return Artefact(
                payload=window, provenance=(), status=Status.UNAVAILABLE, note="no DEM tile"
            )
        prov = _prov("copernicus-dem-glo30", version, ";".join(urls), None)
        artefact = Artefact(payload=window, provenance=(prov,))
        ctx.ledger.record_artefact(artefact)
        return artefact


DEM = DemAdapter()
