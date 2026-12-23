"""How this place has changed: the time series of a polygon.

Pure functions on raster windows and building points; the API layer reads the
windows (`gisele.api.history`) and hands them here. Nothing here reads a file or the
network.

- Night lights. The Li et al. harmonised series (DMSP to 2013, VIIRS made DMSP-like
  from 2014, DN 0 to 63, 1 km) is the long series. NASA Black Marble (VNP46A4, VIIRS
  radiance in nW/cm2/sr, 500 m) gives the radiance and extends it past Li's last year.
  The join: each Black Marble pixel is put on the Li DN scale by the quantile map of
  the join year (Black Marble averaged onto the Li grid over the whole country,
  radiance and DN matched at the same quantile), then summed over the polygon like a
  Li year. The joined series is Li up to the join year and converted Black Marble
  after it; the converted Black Marble is also computed for the overlap years, so the
  chart shows how well the conversion tracks Li where both exist.
- Buildings lit by year. HREA lightscore at each building's centroid, every year.
- Settlement growth. GHSL built-up surface per epoch, Open Buildings 2.5D Temporal
  building counts per year. Never merged.
- Population. WorldPop per year, the pyramid from its age and sex structure, and a
  projection to 2035 from WorldPop's 2025 count grown at the UN WPP national rate;
  GHSL's modelled population (2020 to 2030) is its own series.
  The building-based count from block 2 sits beside it, never merged.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import shapely

from gisele.core.params import Param, param
from gisele.core.types import Tag

CODE_VERSION = "history/8"

GROWTH_FROM = 2015
GROWTH_TO = 2025
# the projection starts from WorldPop's release year and runs to 2035
PROJECTION_FROM = 2025
PROJECTION_TO = 2035

# the default's source
LEE_2020 = (
    "Lee, K., Miguel, E., Wolfram, C. (2020), Experimental evidence on the economics of "
    "rural electrification, Journal of Political Economy 128(4), 1523-1565"
)

PARAMS: dict[str, Param] = {
    "ntl_lit_dn": param(
        7,
        "DN",
        "a Li cell is lit at DN 7 or more: the VIIRS-derived years (2014 on) hold nothing "
        "below DN 6 to 7 in Mozambique (the series' own noise floor), while the DMSP years "
        "go down to DN 1 to 4; one threshold on every year keeps the two parts comparable; "
        "placeholder, a published threshold to find",
    ),
    "first_lit_share": param(
        0.5,
        "share of the polygon",
        "the first-lit year is the first year the lit share of the polygon's night-light "
        "cells reaches this, with some light the year after too (a single bright year "
        "followed by darkness is not light); placeholder",
    ),
    "ntl_trend_band": param(
        0.1,
        "share",
        "display threshold for the night-lights trend word, not measured: the joined series' "
        "mean DN in its last year against the first lit year's, up by more than this share "
        "reads grown, down by more reads dimmed, else held about steady",
    ),
    "ntl_join_year": param(
        2024,
        "year",
        "the last Li year used; Black Marble, put on the Li scale by that year's quantile "
        "map, carries the series after it. Li v10 runs to 2024; 2018 reproduces the "
        "published 1992 to 2018 release",
    ),
    "grid_arrival_migration": param(
        0.0,
        "percentage points a year",
        "the change in the settlement's population growth after grid arrival, added to the "
        "projection's yearly growth from the arrival year; 0 by default: a randomised grid "
        "expansion in Kenya found no meaningful medium-run effects (Lee, Miguel and Wolfram "
        "2020), and no study publishes a growth-rate magnitude",
        tag=Tag.DEFAULT,
        sources=(LEE_2020,),
    ),
    "ob_presence_threshold": param(
        0.5,
        "confidence",
        "a twin building counts as built in the first year Open Buildings 2.5D Temporal's "
        "building_presence at its centroid (4 m overview) reaches this; placeholder",
    ),
    "grid_arrival_year": param(
        2027,
        "year",
        "the year the projection applies the migration change from: the mini-grid's first "
        "year of operation; placeholder",
    ),
}

# no published study gives a growth-rate magnitude for migration after grid arrival, so no number
# carries a study's name: two illustrative values, labelled as such
MIGRATION_SENSITIVITIES: dict[str, dict[str, Any]] = {
    "migration_illustrative_0_5": {
        "value": 0.5,
        "label": "illustrative +0.5 points a year, no published magnitude",
        "source": "illustrative only; no study gives a growth-rate magnitude",
        "tag": "default",
    },
    "migration_illustrative_1_0": {
        "value": 1.0,
        "label": "illustrative +1.0 point a year, no published magnitude",
        "source": "illustrative only; no study gives a growth-rate magnitude",
        "tag": "default",
    },
}

# what the studies do find, shown as text beside the parameter
MIGRATION_FINDINGS: tuple[dict[str, str], ...] = (
    {
        "study": "Lee, Miguel and Wolfram (2020), Kenya",
        "finding": "A randomised grid expansion found no meaningful medium-run effects on "
        "economic or other outcomes. The default, no change, rests on it.",
        "source": LEE_2020,
    },
    {
        "study": "Fried and Lagakos (2021), Ethiopia",
        "finding": "Electrified villages saw more in-migration and less out-migration: 20.9% "
        "less likely to be net senders of migrants and 7.0% more likely to be net "
        "receivers. These are shares of villages, a direction, not a growth rate.",
        "source": "Fried, S., Lagakos, D. (2021), Rural electrification, migration and "
        "structural transformation: evidence from Ethiopia, Regional Science and Urban "
        "Economics 91, 103625; IGC working paper (2017), section 5.4 and Figure 7, printed "
        "p. 26",
    },
    {
        "study": "Schmidt and Moradi (2026), Burkina Faso",
        "finding": "The study does not estimate an effect on locality population: population "
        "is a baseline control, and the electrified localities were larger to begin with "
        "(web appendix Table B.2).",
        "source": "Schmidt, M., Moradi, A. (2026), Community effects of electrification: "
        "evidence from Burkina Faso's grid extension, Journal of Development Economics 178",
    },
)

EVIDENCE_NOTE = (
    "The evidence on whether people move to a place when the grid arrives is mixed, and no "
    "study publishes how much faster a place grows: a randomised grid expansion in Kenya "
    "found no meaningful medium-run effects, a study in Ethiopia found the direction only "
    "(more in-migration, less out-migration), and a study of Burkina Faso's grid extension "
    "does not estimate an effect on population. The default is no change; +0.5 and +1.0 "
    "points a year are illustrative, with no published magnitude."
)

# the site's growth class from its GHSL settlement class (SMOD, epoch 2020, at the centroid, as
# block 0 reads it): 11 to 13 grow at the rural rate, 30 (urban centres) at the urban rate, and 21
# to 23 (suburban, semi-dense and dense urban clusters, the small towns) at the national rate,
# because the national urban rate includes reclassification (places newly counted as urban) and the
# big cities' growth, which smaller towns do not share
RURAL_SMOD = (11, 12, 13)
URBAN_CENTRE_SMOD = (30,)
TOWN_SMOD = (21, 22, 23)


def growth_class(smod: int | None) -> str | None:
    """The WDI rate a class grows at: "rural", "urban", or "national" (towns and any other
    class)."""
    if smod in RURAL_SMOD:
        return "rural"
    if smod in URBAN_CENTRE_SMOD:
        return "urban"
    return "national"


def class_rate_name(smod: int | None) -> str | None:
    """The rural or urban rate the class belongs to by the GHSL split (towns are urban),
    shown as a sensitivity where the projection does not use it."""
    if smod in RURAL_SMOD:
        return "rural"
    if smod in URBAN_CENTRE_SMOD or smod in TOWN_SMOD:
        return "urban"
    return None


@dataclass(frozen=True)
class Stack:
    """A multi-band window: data (bands, rows, cols), a north-up transform, labels."""

    data: np.ndarray
    transform: tuple[float, float, float, float, float, float]
    labels: tuple[str, ...]
    nodata: float | None = None


# --------------------------------------------------------------------------- zonal


def cover_fractions(
    transform: tuple[float, float, float, float, float, float],
    shape: tuple[int, int],
    polygon: Any,
) -> np.ndarray:
    """The share of each pixel's area inside the polygon (in degrees, which is fine for
    a share within a pixel)."""
    a, _, c, _, e, f = transform
    rows, cols = shape
    if rows == 0 or cols == 0:
        return np.zeros(shape)
    x0 = c + a * np.arange(cols)
    y0 = f + e * np.arange(rows)
    xx0, yy0 = np.meshgrid(x0, y0)
    boxes = shapely.box(xx0.ravel(), (yy0 + e).ravel(), (xx0 + a).ravel(), yy0.ravel())
    inside = np.asarray(shapely.area(shapely.intersection(boxes, polygon))) / abs(a * e)
    return np.asarray(np.clip(inside.reshape(shape), 0.0, 1.0))


def _valid(stack: Stack) -> np.ndarray:
    d = stack.data.astype("float64")
    if stack.nodata is not None and not math.isnan(stack.nodata):
        d = np.where(stack.data == stack.nodata, np.nan, d)
    return d


def zonal(stack: Stack, polygon: Any, lit_at: float | None = None) -> dict[str, dict[str, Any]]:
    """Per band: the cover-weighted sum and mean over the polygon, and the lit share
    (the cover-weighted share of pixels at or above `lit_at`)."""
    w = cover_fractions(stack.transform, stack.data.shape[-2:], polygon)
    d = _valid(stack)
    out: dict[str, dict[str, Any]] = {}
    for i, label in enumerate(stack.labels):
        band = d[i]
        ok = np.isfinite(band) & (w > 0)
        wsum = float(w[ok].sum())
        s = float((band[ok] * w[ok]).sum())
        row: dict[str, Any] = {
            "sum": s,
            "mean": s / wsum if wsum > 0 else None,
            "cover": wsum,
        }
        if lit_at is not None:
            row["lit_share"] = float((w[ok] * (band[ok] >= lit_at)).sum() / wsum) if wsum else None
        out[label] = row
    return out


# --------------------------------------------------------------------------- night lights


def to_dn(radiance: np.ndarray, qmap: Mapping[str, Sequence[float]]) -> np.ndarray:
    """Radiance on the Li DN scale through a quantile map (monotone, NaN kept)."""
    r = np.asarray(qmap["radiance"], dtype="float64")
    d = np.asarray(qmap["dn"], dtype="float64")
    # a radiance held over a run of quantiles (the dark cells, most of the country) takes
    # the DN at the run's middle quantile, the usual mid-rank for ties: a dark radiance
    # maps to DN 0 as long as more than half its run is dark in Li too
    r_u, first, counts = np.unique(r, return_index=True, return_counts=True)
    d_u = d[first + (counts - 1) // 2]
    d_u = np.maximum.accumulate(d_u)
    out = np.interp(radiance, r_u, d_u, left=d_u[0], right=d_u[-1])
    return np.where(np.isfinite(radiance), out, np.nan)


def first_lit_year(years: Sequence[int], shares: Sequence[float | None], at: float) -> int | None:
    """The first year the lit share reaches `at` with some light the year after (a
    flash followed by a dark year does not count; the last year needs no year after)."""
    for i, (_year, s) in enumerate(zip(years, shares, strict=True)):
        if s is None or s < at:
            continue
        nxt = shares[i + 1] if i + 1 < len(shares) else s
        if nxt is not None and nxt > 0:
            return int(years[i])
    return None


def night_lights(
    li: Stack | None,
    bm: Stack | None,
    join: Mapping[str, Any] | None,
    polygon: Any,
    p: Mapping[str, Param],
) -> dict[str, Any]:
    lit_dn = float(p["ntl_lit_dn"].value)
    join_year = int(p["ntl_join_year"].value)
    at = float(p["first_lit_share"].value)
    out: dict[str, Any] = {"lit_dn": lit_dn, "join_year": None, "first_lit_share": at}
    li_rows: dict[str, Any] = zonal(li, polygon, lit_dn) if li is not None else {}
    li_years = sorted(int(y) for y in li_rows)
    bm_rows: dict[str, Any] = zonal(bm, polygon) if bm is not None else {}
    bm_years = sorted(int(y) for y in bm_rows)
    out["li"] = [
        {
            "year": y,
            "sum_dn": li_rows[str(y)]["sum"],
            "mean_dn": li_rows[str(y)]["mean"],
            "lit_share": li_rows[str(y)]["lit_share"],
        }
        for y in li_years
    ]
    out["black_marble"] = [
        {
            "year": y,
            "sum_radiance": bm_rows[str(y)]["sum"],
            "mean_radiance": bm_rows[str(y)]["mean"],
        }
        for y in bm_years
    ]
    # the join: Black Marble on the Li scale by the join year's quantile map
    maps = (join or {}).get("maps") or {}
    jy = min(join_year, li_years[-1]) if li_years else None
    converted: list[dict[str, Any]] = []
    if bm is not None and jy is not None and str(jy) in maps:
        out["join_year"] = jy
        dn = np.stack([to_dn(_valid(bm)[i], maps[str(jy)]) for i in range(len(bm.labels))])
        conv = zonal(Stack(dn, bm.transform, bm.labels, None), polygon, lit_dn)
        converted = [
            {
                "year": int(y),
                "sum_dn": conv[y]["sum"] * _cell_ratio(bm, li),
                "mean_dn": conv[y]["mean"],
                "lit_share": conv[y]["lit_share"],
            }
            for y in bm.labels
        ]
    out["black_marble_as_dn"] = converted
    joined = [dict(r, source="li") for r in out["li"] if jy is None or r["year"] <= jy]
    joined += [
        dict(r, source="black_marble") for r in converted if jy is not None and r["year"] > jy
    ]
    out["joined"] = joined
    years = [r["year"] for r in joined]
    out["first_lit_year"] = first_lit_year(years, [r["lit_share"] for r in joined], at)
    # the first year Black Marble registers any light over the polygon (above its 0.5
    # nW/cm2/sr floor in some pixel): small mini-grids show here before the lit-share rule
    # reads them, and the Li series (which drops DN below 7) may miss them altogether
    bm_first = next((r["year"] for r in out["black_marble"] if (r["mean_radiance"] or 0) > 0), None)
    out["black_marble_first_light"] = bm_first
    # how well the conversion tracks Li over the overlap: the mean absolute gap in mean DN
    overlap = [
        (a["mean_dn"], b["mean_dn"])
        for a in out["li"]
        for b in converted
        if a["year"] == b["year"] and a["mean_dn"] is not None and b["mean_dn"] is not None
    ]
    out["overlap_mean_abs_gap_dn"] = (
        float(np.mean([abs(x - y) for x, y in overlap])) if overlap else None
    )
    out["overlap_years"] = [b["year"] for b in converted if b["year"] in li_years]
    return out


def _cell_ratio(bm: Stack, li: Stack | None) -> float:
    """A Black Marble pixel's area over a Li pixel's, so a sum of converted DN counts Li
    cells (a sum over four 15 arc-second pixels of DN d is one 30 arc-second cell of d)."""
    if li is None:
        return 1.0
    return abs(bm.transform[0] * bm.transform[4]) / abs(li.transform[0] * li.transform[4])


# --------------------------------------------------------------------------- HREA


def buildings_lit(
    lon: np.ndarray,
    lat: np.ndarray,
    ids: Sequence[str],
    years: Sequence[int],
    scores: Sequence[np.ndarray | None],
    threshold: float,
) -> dict[str, Any]:
    """The share of buildings lit each year (lightscore at the centroid at or above the
    threshold, block 1's), and each building's first lit year."""
    n = len(lon)
    first = np.full(n, 0, dtype=np.int32)
    ever_known = np.zeros(n, dtype=bool)
    series = []
    for year, score in zip(years, scores, strict=True):
        if score is None:
            series.append({"year": int(year), "lit_share": None, "lit": None, "sampled": 0})
            continue
        known = np.isfinite(score)
        ever_known |= known
        lit = known & (score >= threshold)
        first[(first == 0) & lit] = int(year)
        row: dict[str, Any] = {
            "year": int(year),
            "lit_share": float(lit.sum() / known.sum()) if known.sum() else None,
            "lit": int(lit.sum()),
            "sampled": int(known.sum()),
        }
        series.append(row)
    return {
        "threshold": threshold,
        "buildings": n,
        "series": series,
        "first_lit": {
            "id": list(ids),
            "lon": [round(float(x), 6) for x in lon],
            "lat": [round(float(y), 6) for y in lat],
            "year": [int(y) if y else None for y in first],
        },
        # HREA has no value outside its settlement mask: such a building is unknown, not
        # dark (block 1 reads it the same way)
        "never_lit": int(((first == 0) & ever_known).sum()),
        "not_covered": int((~ever_known).sum()),
        "steadiness": rolling_steady([r["lit_share"] for r in series]),
    }


def rolling_steady(
    shares: Sequence[float | None], window: int = 3, floor: float = 0.90
) -> dict[str, Any]:
    """HREA's lit share smoothed by a `window`-year rolling mean. A settlement on a stable grid
    keeps the rolling mean at or above `floor` every year; the largest year-to-year fall is reported
    as a diagnostic, never tested, since HREA drifts on its own."""
    vals = [v for v in shares if v is not None]
    means = [sum(vals[i - window + 1 : i + 1]) / window for i in range(window - 1, len(vals))]
    drops = [means[i - 1] - means[i] for i in range(1, len(means))]
    return {
        "rolling_mean": means,
        "lowest": min(means) if means else None,
        "floor": floor,
        "steady": bool(means) and min(means) >= floor,
        "largest_drop": max(drops) if drops else 0.0,
    }


# --------------------------------------------------------------------------- growth


def settlement_growth(
    built: Stack | None,
    polygon: Any,
    ob_counts: Mapping[int, float | None],
    projected_from: int,
) -> dict[str, Any]:
    rows = zonal(built, polygon) if built is not None else {}
    ghsl = [
        {
            "year": int(y),
            "built_ha": rows[y]["sum"] / 10_000,
            "projected": int(y) >= projected_from,
        }
        for y in sorted(rows, key=int)
    ]
    ob = [{"year": int(y), "buildings": v} for y, v in sorted(ob_counts.items())]
    return {"ghsl": ghsl, "open_buildings": ob}


# --------------------------------------------------------------------------- population

AGE_GROUPS = (0, 1, *range(5, 95, 5))


def _age_label(age: int) -> str:
    if age == 0:
        return "0"
    if age == 1:
        return "1-4"
    if age == 90:
        return "90+"
    return f"{age}-{age + 4}"


def pyramid(agesex: Stack | None, polygon: Any, total: float | None) -> dict[str, Any] | None:
    """The age and sex structure over the polygon, as shares of its people, scaled to
    `total` (WorldPop's 100 m count for the same year); with the sex ratio (men per 100
    women) and the dependency ratio ((0-14 + 65 and over) per 100 aged 15 to 64)."""
    if agesex is None:
        return None
    rows = zonal(agesex, polygon)
    raw = {k: max(v["sum"], 0.0) for k, v in rows.items()}
    whole = sum(raw.values())
    if whole <= 0:
        return None
    scale = (total / whole) if total else 1.0
    groups = []
    for age in AGE_GROUPS:
        f = raw.get(f"f_{age:02d}", 0.0) * scale
        m = raw.get(f"m_{age:02d}", 0.0) * scale
        groups.append({"age": _age_label(age), "from": age, "female": f, "male": m})
    females = sum(g["female"] for g in groups)
    males = sum(g["male"] for g in groups)
    young = sum(g["female"] + g["male"] for g in groups if g["from"] < 15)
    old = sum(g["female"] + g["male"] for g in groups if g["from"] >= 65)
    working = sum(g["female"] + g["male"] for g in groups if 15 <= g["from"] < 65)
    return {
        "groups": groups,
        "total": females + males,
        "raw_total_1km": whole,
        "sex_ratio": 100 * males / females if females else None,
        "dependency_ratio": 100 * (young + old) / working if working else None,
        "child_dependency": 100 * young / working if working else None,
        "old_dependency": 100 * old / working if working else None,
    }


def cagr(a: float | None, b: float | None, years: int) -> float | None:
    if not a or not b or a <= 0 or b <= 0 or years <= 0:
        return None
    return float((b / a) ** (1 / years) - 1)


def population(
    series: Stack | None,
    polygon: Any,
    ghs_pop: Stack | None,
    wpp: Mapping[int, float],
    p: Mapping[str, Param],
    buildings_estimate: float | None,
    rates: Mapping[str, float] | None = None,
    smod: int | None = None,
) -> dict[str, Any]:
    rows = zonal(series, polygon) if series is not None else {}
    worldpop = [{"year": int(y), "people": rows[y]["sum"]} for y in sorted(rows, key=int)]
    by_year = {r["year"]: r["people"] for r in worldpop}
    growth = cagr(by_year.get(GROWTH_FROM), by_year.get(GROWTH_TO), GROWTH_TO - GROWTH_FROM)
    peak = max(worldpop, key=lambda r: (r["people"], -r["year"]))["year"] if worldpop else None
    last = worldpop[-1]["year"] if worldpop else None
    ghs = zonal(ghs_pop, polygon) if ghs_pop is not None else {}
    ghs_rows = [{"year": int(y), "people": ghs[y]["sum"]} for y in sorted(ghs, key=int)]
    return {
        "worldpop": worldpop,
        "growth_rate": growth,
        "growth_period": [GROWTH_FROM, GROWTH_TO],
        "peak_year": peak,
        "peak_is_last": peak is not None and peak == last,
        "ghsl": ghs_rows,
        "projection": with_twin(
            projections(worldpop, wpp, p, rates, smod, growth), buildings_estimate
        ),
        "buildings_estimate": buildings_estimate,
    }


def projections(
    worldpop: Sequence[Mapping[str, Any]],
    wpp: Mapping[int, float],
    p: Mapping[str, Param],
    rates: Mapping[str, float] | None = None,
    smod: int | None = None,
    site_trend: float | None = None,
) -> dict[str, Any] | None:
    """WorldPop's count in its release year (2025, the latest year it does not project) grown each
    year to 2035 at the rate for the site's GHSL class (`growth_class`): the country's 2025 rural
    rate for villages and its 2025 urban rate for urban centres, held constant (World Bank WDI, from
    UN World Urbanization Prospects), and the UN WPP national rate for towns and any other class;
    plus the migration change after grid arrival. `rates` holds the 2025 rates, "rural" and "urban",
    as fractions a year. Sensitivities: the national rate where the projection does not use it, the
    class's own rural or urban rate where it does not (towns), the site's WorldPop trend for 2015 to
    2025 held constant (`site_trend`), and the illustrative migration values. GHSL's 2025 and 2030
    population never anchors this."""
    anchor = next((r for r in worldpop if r["year"] == PROJECTION_FROM), None)
    if anchor is None or any(y not in wpp for y in range(PROJECTION_FROM, PROJECTION_TO + 1)):
        return None
    delta = float(p["grid_arrival_migration"].value) / 100
    arrival = int(p["grid_arrival_year"].value)
    rates = rates or {}
    cls = growth_class(smod)
    rate = rates.get(cls) if cls in ("rural", "urban") else None
    if rate is None:
        cls = "national"
    own = class_rate_name(smod)

    def run(d: float, constant: float | None) -> list[dict[str, Any]]:
        out = [{"year": PROJECTION_FROM, "people": anchor["people"]}]
        people = anchor["people"]
        for y in range(PROJECTION_FROM + 1, PROJECTION_TO + 1):
            r = constant if constant is not None else wpp[y] / wpp[y - 1] - 1
            people *= 1 + r + (d if y > arrival else 0.0)
            out.append({"year": y, "people": people})
        return out

    span = PROJECTION_TO - PROJECTION_FROM
    national = (wpp[PROJECTION_TO] / wpp[PROJECTION_FROM]) ** (1 / span) - 1
    base = (
        f"WorldPop R2025A's count over the polygon in {PROJECTION_FROM} (its release year, the "
        f"latest it does not project), grown each year to {PROJECTION_TO}"
    )
    urban_note = (
        "The national urban rate includes reclassification (places newly counted as urban) "
        "and the big cities' growth, which smaller towns do not share, so only urban "
        "centres (GHSL class 30) grow at it"
    )
    if cls == "rural":
        method = (
            f"{base} at Mozambique's rural population growth in {PROJECTION_FROM}, "
            f"{(rate or 0.0) * 100:.2f}% a year, held constant (World Bank WDI, from UN World "
            f"Urbanization Prospects), because the site's GHSL settlement class is {smod} "
            "(rural)"
        )
    elif cls == "urban":
        method = (
            f"{base} at Mozambique's urban population growth in {PROJECTION_FROM}, "
            f"{(rate or 0.0) * 100:.2f}% a year, held constant (World Bank WDI, from UN World "
            f"Urbanization Prospects), because the site's GHSL settlement class is {smod} "
            f"(an urban centre). {urban_note}"
        )
    elif smod in TOWN_SMOD:
        method = (
            f"{base} at Mozambique's UN WPP 2024 medium-variant national rate, because the "
            f"site's GHSL settlement class is {smod}, a town (suburban or an urban cluster). "
            f"{urban_note}; the urban rate is kept as a sensitivity"
        )
    else:
        if smod is None:
            why = "its GHSL settlement class is not available"
        elif smod in RURAL_SMOD + URBAN_CENTRE_SMOD:
            why = f"no {class_rate_name(smod)} rate is available for the country"
        else:
            why = f"its GHSL settlement class ({smod}) is neither rural nor urban"
        method = f"{base} at Mozambique's UN WPP 2024 medium-variant national rate, since {why}"
    method += (
        ". The migration change after grid arrival (default 0) is added from the year after "
        "the arrival year"
    )
    sens: dict[str, dict[str, Any]] = {}
    if cls != "national":
        sens["national_rate"] = {
            "label": f"national rate (UN WPP 2024), {national * 100:.2f}% a year",
            "value": None,
            "series": run(delta, None),
        }
    if own is not None and own != cls and rates.get(own) is not None:
        sens["class_rate"] = {
            "label": f"the {own} rate (World Bank WDI), {rates[own] * 100:.2f}% a year, held "
            "constant",
            "value": None,
            "series": run(delta, rates[own]),
        }
    if site_trend is not None:
        sens["site_trend"] = {
            "label": f"this site's WorldPop trend {GROWTH_FROM} to {GROWTH_TO}, "
            f"{site_trend * 100:.2f}% a year, held constant",
            "value": None,
            "series": run(delta, site_trend),
        }
    for k, s in MIGRATION_SENSITIVITIES.items():
        sens[k] = {
            "label": s["label"],
            "value": s["value"],
            "series": run(float(s["value"]) / 100, rate),
        }
    return {
        "method": method,
        "tag": Tag.PROXY.value,
        "anchor_year": PROJECTION_FROM,
        "growth_class": cls,
        "smod": smod,
        "rate": rate if rate is not None else national,
        "rate_source": "World Bank WDI (UN WUP)" if rate is not None else "UN WPP 2024",
        "rate_held_constant": rate is not None,
        "central": run(delta, rate),
        "sensitivities": sens,
        "national_growth": national,
    }


def _factor(series: Sequence[Mapping[str, Any]]) -> float | None:
    first = series[0]["people"] if series else None
    return float(series[-1]["people"] / first) if first else None


def with_twin(proj: dict[str, Any] | None, twin: float | None) -> dict[str, Any] | None:
    """The projection's growth factor to 2035, and the twin's building-based people grown by the
    same factor each year (WorldPop undercounts rural places, Láng-Ritter et al. 2025, and sizing
    uses the twin). The twin's count is taken as of the projection's first year."""
    if proj is None:
        return None
    base = proj["central"][0]["people"]
    proj["factor"] = _factor(proj["central"])
    for s in proj["sensitivities"].values():
        s["factor"] = _factor(s["series"])

    def grow(series: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]] | None:
        if not twin or not base:
            return None
        return [{"year": r["year"], "people": twin * r["people"] / base} for r in series]

    proj["twin"] = grow(proj["central"])
    for s in proj["sensitivities"].values():
        s["twin"] = grow(s["series"])
    return proj


# --------------------------------------------------------------------------- Open Buildings


def count_in(values: np.ndarray, transform: Any, polygon_native: Any, keep: Any) -> float:
    """Sum of Open Buildings fractional counts over pixel centres inside the polygon (in
    the tile's CRS) and inside `keep` (the part of the tile no earlier tile covers), times
    the overview's pixel area in native pixels."""
    a, _, c, _, e, f = transform
    rows, cols = values.shape
    if rows == 0 or cols == 0:
        return 0.0
    xs = c + a * (np.arange(cols) + 0.5)
    ys = f + e * (np.arange(rows) + 0.5)
    xx, yy = np.meshgrid(xs, ys)
    region = shapely.intersection(polygon_native, keep)
    if region.is_empty:
        return 0.0
    inside = shapely.contains_xy(region, xx, yy)
    ok = inside & (values >= 0)
    return float(values[ok].sum()) * float(abs(a) / 0.5) ** 2


def site_params(overrides: Mapping[str, Any] | None = None) -> dict[str, Param]:
    from gisele.core.params import resolve

    return resolve(PARAMS, overrides, "history")
