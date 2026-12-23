"""How a place compares.

Five indicators of any polygon, measured with the tool's own national layers, and the
polygon's percentile among a reference set: Mozambique's DRE Atlas settlements, each
measured over its own outline by the same functions. Comparative context only: no block
reads any of it, and the page labels it "comparative, not business-grade".

- building density: the precompute's buildings whose centroid lies in the polygon, per km2
- median building size: their median footprint, m2
- lit share: the share of them whose HREA light score is at or above block 2's served
  threshold, among those with a score
- relative wealth index: their mean index, each building taking its zoom-14 tile's value or
  the nearest tile's within two (block 3's lookup)
- distance to the grid: from the polygon's edge to the nearest OSM-mapped connection point
  (MV line up to the MV ceiling, or substation), block 1's headline distance, km

The reading of the layers is `gisele.data.compare`'s; this module only does the arithmetic.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from gisele.core.block2 import attributes as battr
from gisele.core.household_size import plain
from gisele.core.params import Param, param

CODE_VERSION = "compare/1"

INDICATORS: tuple[tuple[str, str, str | None], ...] = (
    ("building_density", "Building density", "buildings per km2"),
    ("median_building_m2", "Median building size", "m2"),
    ("lit_share", "Lit share", "%"),
    ("rwi", "Relative wealth index", None),
    ("grid_km", "Distance to the grid", "km"),
)

PARAMS: dict[str, Param] = {
    "lit_threshold": battr.PARAMS["hrea_threshold"],
    "min_reference": param(
        5,
        "settlements",
        "a group (district or province) with fewer settlements holding a value gives no "
        "percentile, only the country's (placeholder, D)",
    ),
}


def indicators(
    area_km2: float,
    building_area_m2: np.ndarray,
    lightscore: np.ndarray,
    rwi: np.ndarray,
    grid_km: float | None,
) -> dict[str, float | None]:
    """The five indicators of one polygon from its buildings' attributes. A value with no
    building to measure it on is None, never zero."""
    areas = np.asarray(building_area_m2, dtype=np.float64)
    light = np.asarray(lightscore, dtype=np.float64)
    w = np.asarray(rwi, dtype=np.float64)
    n = len(areas)
    known = np.isfinite(light)
    rated = np.isfinite(w)
    threshold = float(PARAMS["lit_threshold"].value)
    return {
        "building_density": round(n / area_km2, 3) if area_km2 > 0 else None,
        "median_building_m2": round(float(np.median(areas)), 2) if n else None,
        "lit_share": (
            round(100.0 * float((light[known] >= threshold).sum()) / int(known.sum()), 3)
            if known.any()
            else None
        ),
        "rwi": round(float(w[rated].mean()), 4) if rated.any() else None,
        "grid_km": None if grid_km is None or not np.isfinite(grid_km) else round(grid_km, 3),
    }


def percentile(value: float | None, reference: np.ndarray) -> float | None:
    """The mid-rank percentile of `value` among the reference values: the share below it
    plus half the share equal to it, in percent. None without a value or a reference."""
    ref = np.asarray(reference, dtype=np.float64)
    ref = ref[np.isfinite(ref)]
    if value is None or not np.isfinite(value) or not len(ref):
        return None
    below = int((ref < value).sum())
    equal = int((ref == value).sum())
    return round(100.0 * (below + 0.5 * equal) / len(ref), 1)


def tied(value: float | None, reference: np.ndarray) -> float | None:
    """The share of the reference values equal to `value`, in percent: a percentile of a
    value most settlements share (no lit building at nine in ten) says little without it."""
    ref = np.asarray(reference, dtype=np.float64)
    ref = ref[np.isfinite(ref)]
    if value is None or not np.isfinite(value) or not len(ref):
        return None
    return round(100.0 * int((ref == value).sum()) / len(ref), 1)


@dataclass(frozen=True)
class Placing:
    scope: str  # "district", "province" or "country"
    name: str | None
    percentile: float | None
    n: int  # reference settlements holding a value in the scope
    note: str | None = None
    tied: float | None = None  # % of them with the site's very value


def placings(
    site: Mapping[str, float | None],
    reference: Mapping[str, np.ndarray],
    admin1: Sequence[str | None],
    admin2: Sequence[str | None],
    district: str | None,
    province: str | None,
) -> dict[str, list[Placing]]:
    """Each indicator's percentile in the site's district, province and country.
    `reference` holds one array per indicator, aligned with `admin1` and `admin2`. Names
    match with accents, case and "distrito de" ignored (`household_size.plain`): the Atlas
    may write a name without the accent the site record writes it with."""
    a1 = np.asarray([plain(a) for a in admin1], dtype=object)
    a2 = np.asarray([plain(a) for a in admin2], dtype=object)
    d_key, p_key = plain(district), plain(province)
    floor = int(PARAMS["min_reference"].value)
    out: dict[str, list[Placing]] = {}
    for key, _label, _unit in INDICATORS:
        ref = np.asarray(reference[key], dtype=np.float64)
        rows = []
        for scope, name, mask in (
            ("district", district, (a2 == d_key) & (a1 == p_key) if d_key else None),
            ("province", province, a1 == p_key if p_key else None),
            ("country", None, np.ones(len(ref), dtype=bool)),
        ):
            if mask is None:
                rows.append(Placing(scope, name, None, 0, "the site's area is not known"))
                continue
            vals = ref[mask]
            n = int(np.isfinite(vals).sum())
            if scope != "country" and n < floor:
                rows.append(Placing(scope, name, None, n, f"fewer than {floor} settlements"))
                continue
            value = site.get(key)
            rows.append(Placing(scope, name, percentile(value, vals), n, None, tied(value, vals)))
        out[key] = rows
    return out
