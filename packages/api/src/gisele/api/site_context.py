"""The site's context lines (8.5 and 8.6, sections 3 to 6): mobile money, access and economy, and
displacement around a stored run's site, read on request and kept, never a step of the run. No block
reads them, so a run's key and outputs cannot depend on them.

- Money (8.3): the country's Findex mobile money and account shares (packaged table), and the banks,
  ATMs and money transfer places Overture maps within `money_radius_km`.
- Access and economy (8.5): productive use v2's own site features (`site_features_of`), read
  and never computed again: the travel times to towns, the port, the CCG economic mass; and
  the nearest drivable road's surface and class within `road_window_m`.
- Displacement (8.6): IOM DTM round 23 for the site's district (packaged table).
- The field plan's check for the mobile signal (`field_checks`) is built and off
  (`gsm_meter_check`).

Each line is {key, label, value, unit, text, tag, source, date, available, note}. A line that
cannot be read says why in `note` and the rest still show. `LINES` is one list of small
functions, one per line or family of lines, so later lines (towers, travel time to health
care) are added without touching these.
"""

from __future__ import annotations

import csv
import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core.block4.v2.scoring import Feature
from gisele.core.geometry import WGS84, project, project_xy, utm_epsg
from gisele.core.household_size import plain
from gisele.core.params import param
from gisele.core.types import AOI, Artefact, Tag
from gisele.data import adapters
from gisele.data import siteintel as si
from gisele.data.adapters import DataContext
from gisele.data.cache import Cache, cache_key
from gisele.data.sources import OVERTURE_RELEASE

CODE_VERSION = "site-context/1"
TABLES = Path(adapters.__file__).parent / "tables"
FINDEX_TABLE = "findex_mobile_money_v0.csv"
DTM_TABLE = "dtm_moz_districts_v0.csv"

PARAMS = {
    "money_radius_km": param(
        10.0,
        "km",
        "banks, ATMs and money transfer places counted within 10 km of the polygon's edge "
        "(placeholder)",
    ),
    "money_categories": param(
        ("bank", "bank_or_credit_union", "atm", "money_transfer_service"),
        None,
        "Overture places' categories counted as a place to bank or move money (placeholder)",
    ),
    "money_basic_categories": param(
        ("bank_or_credit_union", "atm"),
        None,
        "Overture places' basic categories counted the same way (placeholder)",
    ),
    "gsm_meter_check": param(
        False,
        None,
        "whether the field plan asks for the mobile signal to be checked when no tower is "
        "mapped within gsm_meter_km. Off: OpenCelliD maps 786 cells in "
        "Mozambique and none within 10 km at 18 of the 19 batch sites, so the tool cannot "
        "tell whether a site has GSM coverage; the row waits for a coverage source",
    ),
    "gsm_meter_km": param(
        5.0,
        "km",
        "the distance to a mobile cell within which a GSM smart meter is taken to report; past "
        "it, or with no cell measured at all, the field plan asks for the signal to be checked "
        "on site. a rural macro cell's reliable reach is a few km, and OpenCelliD's cells are "
        "not a coverage map",
    ),
    "road_window_m": param(
        100.0,
        "m",
        "the access road is the drivable segment nearest the polygon within 100 m, the window "
        "productive use v2 reads roads in (placeholder)",
    ),
}
NOT_DRIVABLE = ("path", "footway", "steps", "pedestrian", "bridleway", "cycleway")
PAVED = ("paved", "asphalt", "concrete", "paving_stones", "concrete:plates", "sett")
UNPAVED = ("unpaved", "gravel", "dirt", "ground", "sand", "compacted", "earth", "mud", "grass")
# CCG's activity groups by ISIC section (Schlosser and Russell 2026)
MASS_GROUPS = {
    "cdef": "industry (ISIC C to F)",
    "ghijklm": "market services (ISIC G to M)",
    "nopqrs": "public and other services (ISIC N to S)",
}
DTM_NONE = "not assessed in DTM round 23 (not the same as no one displaced)"
MONEY_NONE = "none mapped within {r:g} km; OpenStreetMap and Overture map few agents in rural areas"


@dataclass
class Inputs:
    """What the lines read. The run's features and Overture's layers are read only when a
    line asks, and once."""

    ctx: DataContext
    aoi: AOI
    district: str | None
    province: str | None
    features: Callable[[], tuple[dict[str, Feature] | None, str | None]]
    _memo: dict[str, Any] = field(default_factory=dict)

    def once(self, name: str, fn: Callable[[], Any]) -> Any:
        if name not in self._memo:
            self._memo[name] = fn()
        return self._memo[name]

    @property
    def geom(self) -> BaseGeometry:
        return self.aoi.shape()


def line(
    key: str,
    label: str,
    value: Any = None,
    unit: str | None = None,
    text: str = "",
    tag: Tag | None = Tag.PROXY,
    source: str = "",
    date: str | None = None,
    available: bool = True,
    note: str | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "value": value,
        "unit": unit,
        "text": text,
        "tag": tag.value if tag is not None and available else None,
        "source": source,
        "date": date,
        "available": available,
        "note": note,
    }


def missing(key: str, label: str, note: str, source: str = "") -> dict[str, Any]:
    return line(key, label, source=source, available=False, note=note)


# ------------------------------------------------------------------ the packaged tables


@cache
def read_table(name: str) -> tuple[dict[str, str], ...]:
    with (TABLES / name).open(encoding="utf-8", newline="") as fh:
        return tuple(csv.DictReader(fh))


def findex_latest(iso3: str | None, column: str) -> dict[str, str] | None:
    rows = [r for r in read_table(FINDEX_TABLE) if r["iso3"] == iso3 and r[column]]
    return max(rows, key=lambda r: int(r["year"])) if rows else None


def dtm_row(district: str | None) -> dict[str, str] | None:
    want = plain(district)
    if not want:
        return None
    for r in read_table(DTM_TABLE):
        if plain(r["district"]) == want:
            return r
    return None


# ------------------------------------------------------------------ distances


def distances_km(geom: BaseGeometry, lons: np.ndarray, lats: np.ndarray) -> np.ndarray:
    """From the polygon's edge (0 inside) to each point, in the polygon's UTM zone."""
    if not len(lons):
        return np.zeros(0)
    c = geom.centroid
    crs = f"EPSG:{utm_epsg(float(c.x), float(c.y))}"
    x, y = project_xy(np.asarray(lons, float), np.asarray(lats, float), WGS84, crs)
    out: np.ndarray = shapely.distance(project(geom, WGS84, crs), shapely.points(x, y)) / 1000.0
    return out


def _pad_deg(km: float, lat: float) -> float:
    return float(km / (111.32 * max(np.cos(np.radians(lat)), 0.2)))


def _release(art: Artefact[Any], fallback: str) -> str:
    return next((f"{p.dataset_id}@{p.version}" for p in art.provenance), fallback)


# ------------------------------------------------------------------ 8.3, money


def money_shares(inp: Inputs) -> list[dict[str, Any]]:
    out = []
    for key, col, what in (
        ("money.mobile_money_share", "mobile_money_pct", "a mobile money account"),
        ("money.account_share", "account_pct", "an account (a bank or mobile money)"),
    ):
        label = f"People aged 15 and over with {what}"
        r = findex_latest(inp.aoi.iso3, col)
        if r is None:
            out.append(missing(key, label, "no Findex survey for this country"))
            continue
        v = float(r[col])
        out.append(
            line(
                key,
                label,
                v,
                "%",
                f"{v:.1f}% of people aged 15 and over had {what} in {r['year']} (Findex, national)",
                source=r["source"],
                date=r["year"],
            )
        )
    return out


def _money_kind(category: str, basic: str) -> str | None:
    if category in ("bank", "bank_or_credit_union") or basic == "bank_or_credit_union":
        return "bank"
    if category == "atm" or basic == "atm":
        return "ATM"
    if category == "money_transfer_service":
        return "money transfer"
    return None


def money_places(inp: Inputs) -> list[dict[str, Any]]:
    key, label = "money.places_10km", "Banks, ATMs and money transfer places nearby"
    r = float(PARAMS["money_radius_km"].value)
    lat = float(inp.geom.centroid.y)
    art = inp.once(
        "places", lambda: adapters.PLACES.fetch(inp.ctx, inp.aoi, _pad_deg(r + 1.0, lat))
    )
    src = _release(art, f"overture-places@{OVERTURE_RELEASE}")
    if not art.available:
        return [missing(key, label, art.note or "Overture places not read", src)]
    fs = art.payload
    cats = set(PARAMS["money_categories"].value)
    basics = set(PARAMS["money_basic_categories"].value)
    n = len(fs)
    cat = fs.columns.get("category", np.full(n, None))
    basic = fs.columns.get("basic_category", np.full(n, None))
    keep = np.array(
        [str(c) in cats or str(b) in basics for c, b in zip(cat, basic, strict=True)], bool
    )
    pts = shapely.point_on_surface(fs.geometry[keep]) if keep.any() else np.zeros(0, object)
    xy = shapely.get_coordinates(pts) if len(pts) else np.zeros((0, 2))
    d = distances_km(inp.geom, xy[:, 0], xy[:, 1])
    near = d <= r
    kinds = [
        _money_kind(str(c), str(b)) for c, b in zip(cat[keep][near], basic[keep][near], strict=True)
    ]
    by: dict[str, int] = {}
    for k in kinds:
        if k is not None:
            by[k] = by.get(k, 0) + 1
    count = sum(by.values())
    if count == 0:
        return [line(key, label, 0, "places", MONEY_NONE.format(r=r), source=src)]
    nearest = round(float(d[near].min()), 1)
    words = ", ".join(
        f"{v} {k}{'s' if v > 1 and k != 'money transfer' else ''}" for k, v in sorted(by.items())
    )
    out = line(
        key,
        label,
        count,
        "places",
        f"{count} within {r:g} km ({words}); the nearest {nearest:g} km away",
        source=src,
    )
    out["by_kind"] = dict(sorted(by.items()))
    out["nearest_km"] = nearest
    return [out]


# ------------------------------------------------------------------ 8.5, access and economy


def _features(inp: Inputs) -> tuple[dict[str, Feature] | None, str | None]:
    got: tuple[dict[str, Feature] | None, str | None] = inp.once("features", inp.features)
    return got


def _say(fmt: str) -> Callable[[float], str]:
    """A line's text from its value: `fmt` with `{v}` in it."""
    return lambda v: fmt.format(v=v)


def _feature_line(
    inp: Inputs, name: str, key: str, label: str, text: Callable[[float], str]
) -> dict[str, Any]:
    feats, why = _features(inp)
    if feats is None:
        return missing(key, label, why or "productive use v2's features not read")
    f = feats.get(name)
    if f is None or f.value is None:
        note = (f.note if f is not None else None) or "not in productive use v2's features"
        return missing(key, label, note)
    v = float(f.value)
    return line(key, label, v, f.unit, text(v), tag=f.tag or Tag.PROXY, source="; ".join(f.sources))


def access_towns(inp: Inputs) -> list[dict[str, Any]]:
    out = []
    for thr in ("10k", "20k", "50k", "100k"):
        size = thr.replace("k", ",000")
        out.append(
            _feature_line(
                inp,
                f"tt_{thr}_h",
                f"access.tt_town_{thr}",
                f"Travel time to a town of {size} or more",
                _say("{v:.1f} h by road to a town of " + size + " or more"),
            )
        )
    return out


def access_port(inp: Inputs) -> list[dict[str, Any]]:
    return [
        _feature_line(
            inp,
            "port_km",
            "access.port_km",
            "Distance to the nearest port",
            _say("{v:.0f} km to the nearest port (AfTS-Db)"),
        )
    ]


def economy_mass(inp: Inputs) -> list[dict[str, Any]]:
    feats, why = _features(inp)
    if feats is None:
        return [missing("economy.mass", "Economic mass nearby", why or "features not read")]
    names = sorted((k for k in feats if k.startswith("mass_")), key=_mass_order)
    if not names:
        note = feats["tt_10k_h"].note if "tt_10k_h" in feats else None
        return [missing("economy.mass", "Economic mass nearby", note or "no CCG cells here")]
    out = []
    for name in names:
        _, group, radius = name.split("_")
        what = MASS_GROUPS.get(group, group)
        km = radius.removesuffix("km")
        out.append(
            _feature_line(
                inp,
                name,
                f"economy.{name}",
                f"Economic mass within {km} km, {what}",
                _say("{v:,.0f} CCG units of " + what + " within " + km + " km"),
            )
        )
    return out


def _mass_order(name: str) -> tuple[int, int]:
    _, group, radius = name.split("_")
    order = list(MASS_GROUPS).index(group) if group in MASS_GROUPS else 9
    return int(radius.removesuffix("km")), order


def road_surface(inp: Inputs) -> list[dict[str, Any]]:
    key, label = "access.road_surface", "The access road"
    window = float(PARAMS["road_window_m"].value)
    lat = float(inp.geom.centroid.y)
    art = inp.once(
        "segments",
        lambda: adapters.SEGMENTS.fetch(inp.ctx, inp.aoi, _pad_deg(window / 1000 + 0.5, lat)),
    )
    src = _release(art, f"overture-segments@{OVERTURE_RELEASE}")
    if not art.available:
        return [missing(key, label, art.note or "Overture segments not read", src)]
    fs = art.payload
    n = len(fs)
    klass = np.asarray(fs.columns.get("class", np.full(n, None)), dtype=object)
    surface = np.asarray(fs.columns.get("surface", np.full(n, None)), dtype=object)
    drive = np.array([str(k) not in NOT_DRIVABLE and k is not None for k in klass], bool)
    if n and drive.any():
        crs = inp.aoi.crs
        poly = project(inp.geom, WGS84, crs)
        d = np.asarray(shapely.distance(project(fs.geometry[drive], WGS84, crs), poly))
        i = int(np.argmin(d))
        if d[i] <= window:
            k, s = str(klass[drive][i]), surface[drive][i]
            words = _road_words(k, None if s is None else str(s))
            return [
                line(
                    key,
                    label,
                    words,
                    None,
                    f"{words}, {d[i]:.0f} m from the site" if d[i] > 0 else f"{words}, at the site",
                    source=src,
                )
            ]
    return [line(key, label, None, None, f"no mapped road within {window:g} m", source=src)]


def _road_words(klass: str, surface: str | None) -> str:
    if klass == "track":
        return "track"
    kind = klass.replace("_", " ")
    if surface in PAVED:
        return f"paved {kind} road"
    if surface in UNPAVED:
        return f"unpaved {kind} road"
    return f"{kind} road, surface not mapped"


# ------------------------------------------------------------------ 8.6, displacement


def displacement(inp: Inputs) -> list[dict[str, Any]]:
    key, label = "security.displacement", "Displaced people in the district"
    if inp.aoi.iso3 != "MOZ":
        return [missing(key, label, "no DTM round mirrored for this country")]
    r = dtm_row(inp.district)
    if r is None:
        return [missing(key, label, DTM_NONE, source="IOM DTM Mozambique, round 23")]
    idp, ret, loc = int(r["idp_individuals"]), int(r["returnee_individuals"]), int(r["locations"])
    out = line(
        key,
        label,
        idp,
        "people",
        f"{idp:,} internally displaced people and {ret:,} returnees counted at {loc} "
        f"locations in {r['district']} district (IOM DTM round {r['round']}, Oct to Dec 2025)",
        tag=Tag.MEASURED,
        source=r["source"],
        date=r["collected_to"],
    )
    out["returnees"], out["locations"], out["district"] = ret, loc, r["district"]
    return [out]


# ------------------------------------------------------------------


def _country(iso3: str | None) -> str:
    return {"MOZ": "Mozambique", "KEN": "Kenya", "UGA": "Uganda", "RWA": "Rwanda"}.get(
        iso3 or "", iso3 or "this country"
    )


def _sources(art: Artefact[Any]) -> str:
    return "; ".join(f"{p.dataset_id}@{p.version}" for p in art.provenance)


def _nearest(km: float | None) -> str:
    return f"; the nearest {km:.1f} km away" if km is not None else ""


def towers(inp: Inputs) -> list[dict[str, Any]]:
    """OpenCelliD's cells around the site (8.3): where the crowd has measured a signal, never a
    coverage map, so an empty ring reads "no tower mapped", not "no signal"."""
    key, label = "telecom.towers", "Mobile towers mapped nearby"
    art = si.towers(inp.ctx, inp.aoi.iso3 or "", inp.geom)
    q = art.payload
    if q is None:
        return [missing(key, label, art.note or "no OpenCelliD mirror here")]
    r = [f"{x:g}" for x in q["radii_km"]]
    outer = q["within"][r[-1]]
    radios = ", ".join(f"{v} {k}" for k, v in q["by_radio"][r[-1]].items() if v)
    if outer:
        text = (
            f"{outer} cells mapped within {r[-1]} km ({radios}), {q['within'][r[0]]} within "
            f"{r[0]} km; the nearest {q['nearest_km']:.1f} km away ({q['nearest_radio']})"
        )
    else:
        # An absent tower is a gap in the map, not evidence of no coverage, so the line says "no
        # tower mapped", never "no signal"
        text = (
            f"no tower mapped within {r[-1]} km"
            + _nearest(q["nearest_km"])
            + f". OpenCelliD maps {q['cells_in_country']} cells in {_country(inp.aoi.iso3)}, "
            "few of them rural, so this cannot say whether the site has coverage"
        )
    out = line(key, label, outer, "cells", text, source=_sources(art), date=q["version"])
    out["nearest_km"], out["within"] = q["nearest_km"], q["within"]
    return [out]


def health(inp: Inputs) -> list[dict[str, Any]]:
    """Travel time to the nearest health care facility (8.5), MAP's 2020 surfaces."""
    art = si.health_travel(inp.ctx, inp.aoi.iso3 or "", inp.geom)
    out = []
    for mode, words in (("motorised", "by motorised transport"), ("walking", "on foot")):
        key, label = f"access.health_{mode}", f"Travel time to health care, {mode}"
        q = (art.payload or {}).get(mode)
        if art.payload is None or q is None:
            note = art.note if art.payload is None else "no value at this site (the sea, or a gap)"
            out.append(missing(key, label, note or "no MAP mirror here"))
            continue
        span = f" ({q['min']:g} to {q['max']:g} across the site)" if q["min"] != q["max"] else ""
        text = (
            f"{q['median']:g} min {words} to the nearest health care facility{span} "
            "(Malaria Atlas Project, 2019's facilities)"
        )
        out.append(line(key, label, q["median"], "min", text, source=_sources(art), date="2019"))
    return out


def water(inp: Inputs) -> list[dict[str, Any]]:
    """WPdx's water points (8.7): what programmes reported, not every water point."""
    key, label = "water.points", "Water points reported nearby"
    art = si.water_points(inp.ctx, inp.aoi.iso3 or "", inp.geom)
    q = art.payload
    if q is None:
        return [missing(key, label, art.note or "no WPdx mirror here")]
    r = [f"{x:g}" for x in q["radii_km"]]
    ring = q["rings"][r[-1]]
    if ring["points"]:
        tech = ", ".join(f"{v} {k.lower()}" for k, v in ring["by_tech"].items())
        text = (
            f"{ring['points']} water points reported within {r[-1]} km ({tech}), "
            f"{ring['reported_working']} reported working; the nearest {q['nearest_km']:.1f} km "
            f"away, reported {q['nearest_reported'] or 'undated'} (WPdx)"
        )
    else:
        # As for the towers, a thin register is not evidence that the site has no water point
        text = (
            f"no water point reported to WPdx within {r[-1]} km"
            + _nearest(q["nearest_km"])
            + f". WPdx holds {q['points_in_country']:,} points for "
            f"{_country(inp.aoi.iso3)}, so this cannot say whether the site has a water point"
        )
    out = line(key, label, ring["points"], "points", text, source=_sources(art), date=q["version"])
    out["nearest_km"] = q["nearest_km"]
    return [out]


def projects(inp: Inputs) -> list[dict[str, Any]]:
    """IATI activities with a point near the site (8.7), placeholder points left out; their
    statuses are as reported, so each carries its dates."""
    key, label = "projects.nearby", "Development projects nearby"
    art = si.projects(inp.ctx, inp.aoi.iso3 or "", inp.geom)
    q = art.payload
    if q is None:
        return [missing(key, label, art.note or "no IATI mirror here")]
    r = [f"{x:g}" for x in q["radii_km"]]
    n_in, n_out = q["rings"][r[0]]["activities"], q["rings"][r[-1]]["activities"]
    if q["nearest"]:
        p = q["nearest"][0]
        when = f"{p['start'] or '?'} to {p['end'] or '?'}"
        text = (
            f"{n_out} activities with a point within {r[-1]} km, {n_in} within {r[0]} km; the "
            f"nearest: {p['title']} ({p['reporting']}, {p['status']}, {when}, {p['km']:g} km)"
        )
    else:
        text = f"no IATI activity with a point within {r[-1]} km (placeholder points left out)"
    out = line(key, label, n_out, "activities", text, source=_sources(art), date=q["version"])
    out["nearest"] = q["nearest"]
    return [out]


# one list, one function a line or a family of lines
LINES: list[Callable[[Inputs], list[dict[str, Any]]]] = [
    money_shares,
    money_places,
    towers,
    access_towns,
    access_port,
    health,
    road_surface,
    economy_mass,
    water,
    projects,
    displacement,
]


def field_checks(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """What the context lines ask the field plan to check: the mobile signal, when no tower is
    mapped within `gsm_meter_km` (a GSM meter's reach, a placeholder). Off by default
    (`gsm_meter_check`): it waits for a coverage source. Nothing either when the towers line was not
    read: no mirror is not a reason to send anyone."""
    if not PARAMS["gsm_meter_check"].value:
        return []
    limit = float(PARAMS["gsm_meter_km"].value)
    t = next((ln for ln in answer.get("lines", []) if ln["key"] == "telecom.towers"), None)
    if t is None or not t["available"]:
        return []
    d = t.get("nearest_km")
    if d is not None and d <= limit:
        return []
    seen = f"the nearest OpenCelliD cell is {d:.1f} km away" if d is not None else "no cell"
    return [
        {
            "id": "mobile_signal",
            "item": "Mobile signal at the site",
            "why": f"{seen}, past the {limit:g} km a GSM meter is taken to need (placeholder)",
            "field_check": (
                "Check the signal of each network at the power house site and at three homes "
                "at the edge, with a phone: bars, a call and a mobile money test. Note the "
                "network that reaches; GSM meters and PAYG need one."
            ),
            "sets": "the metering and payment plan (GSM meters, PAYG)",
        }
    ]


def _key(ctx: DataContext, aoi: AOI, versions: list[str], extra: str) -> str:
    mirrors = sorted(
        f"{e.dataset_id}@{e.version}"
        for e in si.siteintel_catalogue(ctx.public).entries
        if e.iso3 in (None, aoi.iso3) and not e.superseded_by
    )
    raw = ";".join(
        [FINDEX_TABLE, DTM_TABLE, f"overture@{OVERTURE_RELEASE}", *mirrors, *versions, extra]
    )
    return cache_key(
        "site-context", hashlib.sha256(raw.encode()).hexdigest(), aoi.hash, CODE_VERSION
    )


def cached(
    ctx: DataContext, aoi: AOI, cache: Cache | None, versions: list[str], extra: str
) -> dict[str, Any] | None:
    """Read the same site-intelligence entry the answer builder fills."""
    hit = cache.get(_key(ctx, aoi, versions, extra)) if cache is not None else None
    return hit.payload if hit is not None and isinstance(hit.payload, dict) else None


def answer(
    ctx: DataContext,
    aoi: AOI,
    site: dict[str, Any],
    features: Callable[[], tuple[dict[str, Feature] | None, str | None]],
    cache: Cache | None,
    versions: list[str],
    extra: str = "",
) -> dict[str, Any]:
    """The lines for a stored site, kept under sha256 of the tables' and features' versions,
    the AOI hash and the code version."""
    key = _key(ctx, aoi, versions, extra)
    hit = cache.get(key) if cache is not None else None
    if hit is not None:
        cached: dict[str, Any] = hit.payload
        return cached
    card = site.get("site_card") or {}
    district = (card.get("district") or {}).get("value")
    province = (card.get("province") or {}).get("value")
    inp = Inputs(ctx, aoi, district, province, features)
    lines = [ln for fn in LINES for ln in fn(inp)]
    disp = next((ln for ln in lines if ln["key"] == "security.displacement"), None)
    out = {
        "lines": lines,
        "district": {
            "name": district,
            "matched": bool(disp and disp["available"]),
        },
        "rule": {
            k: {"value": v.value, "unit": v.unit, "basis": v.basis} for k, v in PARAMS.items()
        },
        "code_version": CODE_VERSION,
        "note": "read on request and kept; no step of the run reads it",
    }
    if cache is not None:
        cache.put(key, Artefact(payload=out, provenance=()))
    return out
