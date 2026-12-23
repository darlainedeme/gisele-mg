"""Find sites: screens and a ranking over a country's settlement table.

A user who doesn't know where to study picks a region, then a preset or filters, and gets
candidate settlements. Screening only: every figure is a column of the country's table,
precomputed once by `gisele.data.find_sites`; nothing here starts a study. The arithmetic
is here and is pure; reading the table is `gisele.data.find_sites`'s.

- A **screen** is a pass or fail on one column against an editable threshold. A missing
  distance or size never passes, as the batch's filter reads it (`gisele.core.batch`).
- "Likely unserved" joins three readings, none enough alone: no light in the latest annual
  night-light composite, a low lit share in HREA's last year, and few buildings served by
  the tool's own served rule. Darkness never decides alone: a dark settlement within the MV
  distance reads "dark, but near a line".
- The **ranking** is a weighted mean of mid-rank percentiles within the region picked, so
  every term runs 0 to 100 and a weight means what it says. The region's settlements are
  the reference, not only those that pass, so a score doesn't move as filters change.
- **Wealth** is a column, never a ranking weight or a filter. Its percentile within the region is
  shown; the download carries it with its non-commercial licence stated in the file.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from gisele.core import batch
from gisele.core.params import Param, param
from gisele.core.types import Tag

CODE_VERSION = "find-sites/1"

DARES_PIM = "DARES Project Implementation Manual, October 2024, p. 44 (Nigeria, REA)"
PLACEHOLDER = "placeholder (D)"

PARAMS: dict[str, Param] = {
    # likely unserved
    "radiance_max": param(
        0.0,
        "nW/cm2/sr",
        f"{PLACEHOLDER}: a settlement reads dark when no pixel of the latest annual "
        "night-light composite over its outline is above this. The composite misses most "
        "villages' lamps, so darkness never decides alone",
    ),
    "lit_share_max": param(
        0.5,
        "share",
        f"{PLACEHOLDER}: most buildings unlit in HREA's last year (2020). A building counts "
        "as lit at a lightscore of 0.5, the midpoint of HREA's scale, a design choice",
    ),
    "served_share_max": param(
        0.10,
        "share",
        f"{PLACEHOLDER}: under 10% of buildings lit with a mapped power line within 100 m, "
        "the tool's served rule",
    ),
    # distances to the grid
    "min_mv_km": param(
        float(batch.PARAMS["min_grid_km"].value),
        "km",
        f"{PLACEHOLDER}: the tool's grid rule and its batch filter (5 km), read against "
        "mapped and predicted medium-voltage lines, the nearer counting",
    ),
    "min_hv_km": param(10.0, "km", f"{PLACEHOLDER}: from the nearest high-voltage line"),
    "min_substation_km": param(15.0, "km", f"{PLACEHOLDER}: from the nearest substation"),
    # size and density
    "min_buildings": param(
        int(batch.PARAMS["min_buildings"].value),
        "buildings",
        f"{PLACEHOLDER}: the tool's batch filter, 100 to 2,000 buildings",
    ),
    "max_buildings": param(
        int(batch.PARAMS["max_buildings"].value),
        "buildings",
        f"{PLACEHOLDER}: the tool's batch filter; also a stand-in for rural, since the "
        "settlement release has no rural flag",
    ),
    "min_density": param(50.0, "buildings per km2", f"{PLACEHOLDER}: buildings per km2 of outline"),
    # exclusions
    "max_protected_share": param(
        0.0,
        "share",
        f"{PLACEHOLDER}: no part of the outline in a protected area (OpenStreetMap's)",
    ),
    "max_flood_share": param(
        0.5,
        "share",
        f"{PLACEHOLDER}: under half of the outline in the 100-year flood zone",
    ),
    # the presets' extra screens
    "max_road_km": param(2.0, "km", f"{PLACEHOLDER}: near a road, for the investor preset"),
    "investor_min_buildings": param(
        300, "buildings", f"{PLACEHOLDER}: larger settlements, for the investor preset"
    ),
    "investor_min_density": param(
        100.0, "buildings per km2", f"{PLACEHOLDER}: denser settlements, for the investor preset"
    ),
    "min_cropland_near_water": param(
        0.2,
        "share",
        f"{PLACEHOLDER}: a fifth of the land within the cropland radius is cropland, with a "
        "river that flows all year within the water radius",
    ),
    "dares_min_connections": param(
        100,
        "connections",
        "Nigeria's DARES: \"The minimum number of connections for a proposed mini grid "
        'project should not be less than 100." Read here with buildings standing in for '
        "connections; another country's programme rule",
        sources=(DARES_PIM,),
    ),
    # the build's radii
    "cropland_radius_km": param(2.0, "km", f"{PLACEHOLDER}: cropland counted around the point"),
    "water_radius_km": param(2.0, "km", f"{PLACEHOLDER}: a river that flows all year, within"),
    "services_radius_km": param(5.0, "km", f"{PLACEHOLDER}: health posts and schools counted"),
    # the ranking
    "weight": param(1.0, None, f"{PLACEHOLDER}: equal weights for the ranking's terms"),
}

BRILHO_NOTE = (
    "BRILHO (Mozambique): no published site rule. Its project page and November 2024 "
    "factsheet give none, so this preset adds no BRILHO screen."
)
DARES_NOTE = (
    "DARES is Nigeria's programme; its minimum of 100 connections is read here with "
    "buildings standing in for connections."
)
WEALTH_TENSION = (
    "Filtering for wealthier settlements finds sites a private developer can finance, and "
    "leaves the poorest out."
)
RWI_TERMS = "Relative Wealth Index by Meta and CIESIN, CC BY-NC 4.0 (non-commercial use only)"
WEALTH_NOTE = (
    "Wealth is shown as a column, its percentile within the region: it doesn't rank or "
    f"filter the list. {RWI_TERMS}."
)


@dataclass(frozen=True)
class Screen:
    key: str
    label: str  # plain words, shown on the filter
    column: str  # the table's column it reads
    kind: str  # "min": value >= threshold; "max": value <= threshold; "range"; "unserved"
    param: str  # the PARAMS key of its threshold (the lower one for a range)
    param2: str | None = None  # the upper threshold of a range
    unit: str | None = None
    default_on: bool = True
    source_column: str | None = None  # the column naming the source of the distance read
    # an exclusion (a protected area, a flood zone): a settlement the layer gives no reading
    # for passes, and its reasons say there was none, rather than being excluded unread
    missing_passes: bool = False


SCREENS: tuple[Screen, ...] = (
    Screen("unserved", "Likely unserved", "radiance", "unserved", "radiance_max"),
    Screen(
        "mv",
        "Distance from the nearest medium-voltage line",
        "mv_km",
        "min",
        "min_mv_km",
        unit="km",
        source_column="mv_source",
    ),
    Screen(
        "hv",
        "Distance from the nearest high-voltage line",
        "hv_km",
        "min",
        "min_hv_km",
        unit="km",
        source_column="hv_source",
    ),
    # off by default: the map's substations are incomplete, so the distance to one reads farther
    # than it is wherever one is missing, and places near one pass; "Access first" names the screen
    # itself and keeps it on
    Screen(
        "substation",
        "Distance from the nearest substation",
        "substation_km",
        "min",
        "min_substation_km",
        unit="km",
        default_on=False,
        source_column="substation_source",
    ),
    Screen(
        "buildings",
        "Buildings",
        "num_buildings",
        "range",
        "min_buildings",
        "max_buildings",
        unit="buildings",
    ),
    Screen("density", "Buildings per km²", "density", "min", "min_density", unit="per km²"),
    Screen(
        "protected",
        "Outside protected areas",
        "protected_share",
        "max",
        "max_protected_share",
        missing_passes=True,
    ),
    Screen(
        "flood", "Outside flood zones", "flood_share", "max", "max_flood_share", missing_passes=True
    ),
    Screen(
        "road",
        "Distance to the nearest road",
        "road_km",
        "max",
        "max_road_km",
        unit="km",
        default_on=False,
    ),
    Screen(
        "cropland",
        "Cropland near a river that flows all year",
        "cropland_near_water",
        "min",
        "min_cropland_near_water",
        default_on=False,
    ),
)
SCREEN_BY_KEY = {s.key: s for s in SCREENS}


@dataclass(frozen=True)
class Term:
    key: str
    label: str
    parts: tuple[tuple[str, bool], ...]  # (column, higher is better)


TERMS: tuple[Term, ...] = (
    Term(
        "productive",
        "Productive-use potential",
        (("cropland_near_water", True), ("tt_50k_h", False), ("econ_mass_25km", True)),
    ),
    Term("access", "Access to a town and a road", (("tt_town_h", False), ("road_km", False))),
    Term("services", "Health posts and schools nearby", (("health_n", True), ("school_n", True))),
    Term("growth", "Growth", (("growth_pp", True),)),
)
TERM_BY_KEY = {t.key: t for t in TERMS}


@dataclass
class Setting:
    on: bool
    value: float | None
    value2: float | None = None  # a range's upper bound; None for no upper bound


@dataclass
class Settings:
    screens: dict[str, Setting] = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=dict)


def _value(key: str) -> float | None:
    v = PARAMS[key].value
    return None if v is None else float(v)


def defaults() -> Settings:
    """Every screen at its default threshold and on or off as declared; equal weights."""
    screens = {
        s.key: Setting(s.default_on, _value(s.param), _value(s.param2) if s.param2 else None)
        for s in SCREENS
    }
    w = float(PARAMS["weight"].value)
    weights = {t.key: w for t in TERMS}
    return Settings(screens=screens, weights=weights)


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    summary: str
    notes: tuple[str, ...]
    screens: Mapping[str, tuple[bool, float | None, float | None]]  # key: (on, value, value2)
    weights: Mapping[str, float]


def _p(key: str) -> float | None:
    return _value(key)


PRESETS: tuple[Preset, ...] = (
    Preset(
        "access",
        "Access first",
        "Likely unserved and far from every line and substation, ranked on services and access.",
        (WEALTH_TENSION, WEALTH_NOTE),
        {
            "unserved": (True, _p("radiance_max"), None),
            "mv": (True, _p("min_mv_km"), None),
            "hv": (True, _p("min_hv_km"), None),
            "substation": (True, _p("min_substation_km"), None),
        },
        {"services": 1.0, "access": 1.0},
    ),
    Preset(
        "investor",
        "Investor ready",
        "Larger and denser settlements near a road, ranked on access and growth.",
        (WEALTH_TENSION, WEALTH_NOTE),
        {
            "buildings": (True, _p("investor_min_buildings"), None),
            "density": (True, _p("investor_min_density"), None),
            "road": (True, _p("max_road_km"), None),
        },
        {"access": 2.0, "growth": 1.0},
    ),
    Preset(
        "programme",
        "Programme eligible",
        "Programme rules as written: DARES's minimum size; BRILHO publishes no site rule.",
        (DARES_NOTE, BRILHO_NOTE),
        {
            "unserved": (True, _p("radiance_max"), None),
            "mv": (True, _p("min_mv_km"), None),
            "buildings": (True, _p("dares_min_connections"), None),
        },
        {},
    ),
    Preset(
        "productive",
        "Productive use",
        "Cropland near a river that flows all year, near markets, ranked on productive use.",
        (),
        {"cropland": (True, _p("min_cropland_near_water"), None)},
        {"productive": 3.0},
    ),
)
PRESET_BY_KEY = {p.key: p for p in PRESETS}


def preset(key: str) -> Settings:
    """A preset's settings: the defaults with the preset's screens and weights set. It only
    sets what the page shows; the user can change any of it."""
    p = PRESET_BY_KEY[key]
    s = defaults()
    for k, (on, v, v2) in p.screens.items():
        s.screens[k] = Setting(on, v, v2)
    s.weights.update(p.weights)
    return s


def _f(a: Any) -> np.ndarray:
    if isinstance(a, np.ndarray) and a.dtype.kind == "f":
        return a
    return np.array([np.nan if v is None else float(v) for v in a], dtype=np.float64)


def dark(cols: Mapping[str, Any], s: Settings) -> np.ndarray:
    """No light in the latest composite and a lit share in HREA's last year at or below the
    cut. A settlement with no reading of either counts as dark, as the batch reads a missing
    light flag; its reasons say there was no reading."""
    st = s.screens.get("unserved") or defaults().screens["unserved"]
    rad_max = _value("radiance_max") if st.value is None else st.value
    rad = _f(cols["radiance"])
    lit = _f(cols["lit_share"])
    lit_max = float(PARAMS["lit_share_max"].value)
    with np.errstate(invalid="ignore"):
        no_rad = ~(rad > (rad_max or 0.0))
        no_lit = ~(lit > lit_max)
    return np.asarray(no_rad & no_lit, dtype=bool)


def passes(cols: Mapping[str, Any], s: Settings) -> dict[str, np.ndarray]:
    """Each screen that is on, as a mask over the rows. A missing value never passes a
    distance, size, density or share screen."""
    out: dict[str, np.ndarray] = {}
    for scr in SCREENS:
        st = s.screens.get(scr.key)
        if st is None or not st.on:
            continue
        if scr.kind == "unserved":
            served = _f(cols["served_share"])
            with np.errstate(invalid="ignore"):
                few = ~(served > float(PARAMS["served_share_max"].value))
            out[scr.key] = dark(cols, s) & few
            continue
        v = _f(cols[scr.column])
        lo = st.value
        unread = ~np.isfinite(v) if scr.missing_passes else np.zeros(len(v), dtype=bool)
        with np.errstate(invalid="ignore"):
            if scr.kind == "min":
                m = np.isfinite(v) & (v >= (lo if lo is not None else -np.inf))
            elif scr.kind == "max":
                m = np.isfinite(v) & (v <= (lo if lo is not None else np.inf))
            else:
                hi = st.value2
                m = (
                    np.isfinite(v)
                    & (v >= (lo if lo is not None else -np.inf))
                    & (v <= (hi if hi is not None else np.inf))
                )
        out[scr.key] = np.asarray(m | unread, dtype=bool)
    return out


def midrank(values: Any) -> np.ndarray:
    """The mid-rank percentile of each value among the finite values given (the share below
    plus half the share equal, in percent), as `gisele.core.compare.percentile` reads one
    value; NaN stays NaN."""
    v = _f(values)
    out = np.full(len(v), np.nan)
    fin = np.isfinite(v)
    ref = np.sort(v[fin])
    if not len(ref):
        return out
    below = np.searchsorted(ref, v[fin], side="left")
    upto = np.searchsorted(ref, v[fin], side="right")
    out[fin] = np.round(100.0 * (below + 0.5 * (upto - below)) / len(ref), 1)
    return out


def term_scores(cols: Mapping[str, Any], region: np.ndarray) -> dict[str, np.ndarray]:
    """Each term's score, 0 to 100, for the region's rows: the mean of its parts'
    percentiles among the region's settlements (lower-is-better parts reversed). NaN where
    the row has none of the term's parts."""
    idx = np.flatnonzero(region)
    out: dict[str, np.ndarray] = {}
    for t in TERMS:
        parts = []
        for col, higher in t.parts:
            if col not in cols:
                continue
            v = _f(cols[col])[idx]
            parts.append(midrank(v if higher else -v))
        full = np.full(len(region), np.nan)
        if parts:
            stack = np.vstack(parts)
            have = np.isfinite(stack).sum(axis=0)
            with np.errstate(invalid="ignore"):
                mean = np.where(have > 0, np.nansum(stack, axis=0) / np.maximum(have, 1), np.nan)
            full[idx] = mean
        out[t.key] = full
    return out


def score(terms: Mapping[str, np.ndarray], s: Settings) -> np.ndarray:
    """The weighted mean of the term scores a row has; NaN where it has none."""
    n = len(next(iter(terms.values()))) if terms else 0
    num = np.zeros(n)
    den = np.zeros(n)
    for key, vals in terms.items():
        w = float(s.weights.get(key, 0.0))
        if w <= 0:
            continue
        ok = np.isfinite(vals)
        num[ok] += w * vals[ok]
        den[ok] += w
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, np.round(num / np.where(den > 0, den, 1.0), 1), np.nan)


@dataclass
class Result:
    order: np.ndarray  # row indices of the region's passing rows, best first
    score: np.ndarray  # every row's score (NaN outside the region)
    terms: dict[str, np.ndarray]
    region_n: int
    failed: dict[str, int]  # region rows each screen fails, on its own
    near_line: int  # dark settlements within the MV distance ("dark, but near a line")
    wealth_pct: np.ndarray  # the wealth index's percentile within the region; a column only


def screen(cols: Mapping[str, Any], region: np.ndarray, s: Settings) -> Result:
    """Apply the screens to the region's rows and rank the rows that pass all of them, best
    score first, then more buildings, then the settlement id, so the order is stable."""
    region = np.asarray(region, dtype=bool)
    masks = passes(cols, s)
    ok = region.copy()
    failed: dict[str, int] = {}
    for k, m in masks.items():
        failed[k] = int((region & ~m).sum())
        ok &= m
    terms = term_scores(cols, region)
    sc = score(terms, s)
    idx = np.flatnonzero(ok)
    b = _f(cols["num_buildings"])[idx]
    ids = np.asarray([str(x) for x in np.asarray(cols["geohash"], dtype=object)[idx]])
    key_score = np.where(np.isfinite(sc[idx]), -sc[idx], np.inf)
    key_b = np.where(np.isfinite(b), -b, np.inf)
    order = idx[np.lexsort((ids, key_b, key_score))]
    mv = _f(cols["mv_km"])
    mv_min = s.screens["mv"].value if "mv" in s.screens else _value("min_mv_km")
    with np.errstate(invalid="ignore"):
        near = region & dark(cols, s) & (mv < (mv_min if mv_min is not None else 0.0))
    wealth = np.full(len(region), np.nan)
    if "rwi" in cols:
        wealth[region] = midrank(_f(cols["rwi"])[region])
    return Result(order, sc, terms, int(region.sum()), failed, int(near.sum()), wealth)


SOURCE_WORDS = {
    "osm": "OpenStreetMap",
    "gridfinder": "gridfinder, predicted",
    "worldbank-2017": "World Bank grid map, 2017",
    "dre-atlas": "DRE Atlas",
}


def _num(v: float, unit: str | None) -> str:
    if unit == "km":
        return f"{v:,.1f} km"
    if unit:
        return f"{v:,.0f} {unit}"
    return f"{v:,.2f}"


def _finite(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def _pct(v: float) -> str:
    return "none" if v <= 0 else "under 1%" if v < 0.01 else f"{100 * v:.0f}%"


def reasons(row: Mapping[str, Any], s: Settings) -> list[str]:
    """Why a row passed, one line per screen that is on, with its value and threshold."""
    out: list[str] = []
    for scr in SCREENS:
        st = s.screens.get(scr.key)
        if st is None or not st.on:
            continue
        if scr.kind == "unserved":
            rad = _finite(row.get("radiance"))
            lit = _finite(row.get("lit_share"))
            served = _finite(row.get("served_share"))
            year = _finite(row.get("radiance_year"))
            when = f"in {int(year)}" if year is not None else "in the latest year"
            cut = st.value if st.value is not None else 0.0
            parts = [
                "no night-light reading"
                if rad is None
                else f"dark at night {when}"
                if rad <= cut
                else f"night light {rad:.2f} nW/cm²/sr {when}",
                "no lit-share reading" if lit is None else f"{_pct(lit)} of buildings lit in 2020",
                "no served reading"
                if served is None
                else f"{_pct(served)} of buildings served by a mapped line",
            ]
            out.append("Likely unserved: " + "; ".join(parts))
            continue
        got = _finite(row.get(scr.column))
        if got is None:
            out.append(f"{scr.label}: no reading")
            continue
        v = got
        src = row.get(scr.source_column) if scr.source_column else None
        where = f" ({SOURCE_WORDS.get(str(src), str(src))})" if src else ""
        if scr.kind == "min":
            limit = f"at least {_num(st.value, scr.unit)}" if st.value is not None else ""
        elif scr.kind == "max":
            limit = (
                ""
                if st.value is None
                else f"at most {_num(st.value, scr.unit)}"
                if scr.unit
                else f"at most {_pct(st.value)}"
            )
        else:
            hi = "" if st.value2 is None else f" to {_num(st.value2, scr.unit)}"
            limit = f"{_num(st.value or 0, scr.unit)}{hi}"
        shown = _num(v, scr.unit) if scr.unit else _pct(v)
        out.append(f"{scr.label}: {shown}{where}, {limit}".rstrip(", "))
    return out


def settings_from(raw: Mapping[str, Any] | None, base: Settings | None = None) -> Settings:
    """Settings from a request's JSON-like mapping, over `base` (the defaults): unknown
    screens and terms are ignored rather than trusted (wealth is not a term)."""
    s = base or defaults()
    if not raw:
        return s
    for k, v in (raw.get("screens") or {}).items():
        if k not in SCREEN_BY_KEY or not isinstance(v, Mapping):
            continue
        cur = s.screens[k]
        s.screens[k] = Setting(
            bool(v.get("on", cur.on)),
            _opt(v.get("value", cur.value)),
            _opt(v.get("value2", cur.value2)),
        )
    for k, w in (raw.get("weights") or {}).items():
        if k in TERM_BY_KEY and isinstance(w, int | float) and w >= 0:
            s.weights[k] = float(w)
    return s


def _opt(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def describe() -> dict[str, Any]:
    """Everything the page draws its filters from: the screens with their defaults, units
    and sources, the terms, the presets and the notes, and the parameters behind them."""
    d = defaults()

    def p(key: str | None) -> dict[str, Any] | None:
        if key is None:
            return None
        pr = PARAMS[key]
        return {
            "key": key,
            "value": pr.value,
            "unit": pr.unit,
            "tag": "D" if pr.tag == Tag.DEFAULT and not pr.sources else pr.tag.value,
            "basis": pr.basis,
            "sources": list(pr.sources),
        }

    return {
        "version": CODE_VERSION,
        "screens": [
            {
                "key": s.key,
                "label": s.label,
                "kind": s.kind,
                "unit": s.unit,
                "on": d.screens[s.key].on,
                "value": d.screens[s.key].value,
                "value2": d.screens[s.key].value2,
                "param": p(s.param),
                "param2": p(s.param2),
            }
            for s in SCREENS
        ],
        "terms": [{"key": t.key, "label": t.label, "weight": d.weights[t.key]} for t in TERMS],
        "presets": [
            {
                "key": pr.key,
                "label": pr.label,
                "summary": pr.summary,
                "notes": list(pr.notes),
                "settings": as_dict(preset(pr.key)),
            }
            for pr in PRESETS
        ],
        "wealth": {"note": WEALTH_NOTE, "tension": WEALTH_TENSION, "terms": RWI_TERMS},
        "unserved_parts": [p("radiance_max"), p("lit_share_max"), p("served_share_max")],
        "params": {k: p(k) for k in PARAMS},
    }


def as_dict(s: Settings) -> dict[str, Any]:
    return {
        "screens": {
            k: {"on": v.on, "value": v.value, "value2": v.value2} for k, v in s.screens.items()
        },
        "weights": dict(s.weights),
    }


def columns_needed() -> Sequence[str]:
    """The table columns the screens and the ranking read."""
    cols = {"geohash", "num_buildings", "radiance", "lit_share", "served_share", "mv_km"}
    cols |= {s.column for s in SCREENS if s.kind != "unserved"}
    cols |= {c for t in TERMS for c, _ in t.parts}
    return sorted(cols)
