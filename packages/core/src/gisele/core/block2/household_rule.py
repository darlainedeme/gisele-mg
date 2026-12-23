"""Block 2's household rule, the user's choice.

Three ways to say how many households a site holds:

- "homesteads", the default: a family's buildings grouped into one homestead, one household
  each, the count calibrated to the census by district (the country's homestead tables,
  `gisele.data.homesteads`). Where no table reaches a building, the rule before homesteads
  stands in for it.
- "buildings": each residential building is a household, the rule before homesteads: one
  per 120 m2 of residential footprint and at most 4 a building (`household_area_m2` and
  `max_households`), so nearly every building is one. No grouping, no calibration.
- "buildings_min_area": each building of at least `household_min_area_m2` (15 m2 by
  default) is one household and a smaller one is none. The buildings it counts are the
  residential ones and the untagged small ones block 2's size rule calls ancillary for
  their size alone, so a threshold under 15 m2 counts those too. No grouping, no
  calibration.

The choice is a block 2 parameter, so it is part of the run key and each choice gives its
own cached run. The two building rules carry the national check: the households the rule
implies across the country against the census's, from the country's check table.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.params import param

HOMESTEADS = "homesteads"
BUILDINGS = "buildings"
BUILDINGS_MIN_AREA = "buildings_min_area"
LABELS: dict[str, str] = {
    HOMESTEADS: "Households from homesteads",
    # the rule before homesteads, reproduced exactly the rule counts footprint, not buildings:
    # round(residential area / 120 m2), at least 1 and at most 4 a residential building, none in
    # other buildings
    BUILDINGS: (
        "Households by residential footprint (old rule: 1 per 120 m², at least 1 and at most 4 "
        "a residential building, none in other buildings)"
    ),
    BUILDINGS_MIN_AREA: "Each building is a household, ignoring small buildings",
}
# block 2's size rule: an untagged footprint under 15 m2 is ancillary for its size alone
SMALL_RULE = "size:<15m2"

PARAMS = {
    "household_rule": param(
        HOMESTEADS,
        None,
        "how households are counted: from homesteads, a family's buildings "
        "as one household calibrated to the census by district (the default); each "
        "residential building a household, the rule before homesteads; or each building of "
        "at least the set area one household, smaller ones ignored. The last two neither "
        "group nor calibrate, and the page shows their national check",
        choices=tuple(LABELS.items()),
    ),
    "households_fill_census": param(
        True,
        None,
        "read the homesteads with the districts short of the "
        "census filled (h3): a district whose homesteads hold fewer households than its "
        "census grown to 2025 gets the difference, homesteads its draw dropped back first, "
        "then households beyond the first in proportion to roofed area (Cabo Delgado not "
        "filled). Off: h2, nothing added where buildings fall short. On by default since the "
        "release's defaults (12 Dec 2026)",
    ),
    "homestead_caps_by_size": param(
        True,
        None,
        "read the homesteads grouped with a building cap and a "
        "width limit by the main building's area (h4, filled h5): a homestead holds no more "
        "buildings than the 95th percentile of isolated groups for its main building's area "
        "bin, never fewer for a larger main building, and is no wider than that bin's 95th "
        "percentile width, by province where a bin holds 200 groups (else the country's), "
        "recalibrated to the census as before. Off: at most 8 buildings and no width limit "
        "(h2, filled h3). On by default",
    ),
    "homestead_override_rule2": param(
        True,
        None,
        "a run that sets the homestead distances (homestead_distance_rural_m, "
        "homestead_distance_periurban_m; Cabo Delgado's central case at Nampula's 16.5 and 9.5 "
        "m) rebuilds its homesteads with the size limits by the main building for the site's "
        "province, as the h5 tables, and spreads again the households the census fill gave its "
        "homesteads beyond one each. Off: at most 8 buildings a homestead and one household "
        "each, as before. On by default",
    ),
    "household_min_area_m2": param(
        15.0,
        "m2",
        "placeholder: the smallest building counted as a household under "
        "'each building is a household, ignoring small buildings'; 15 m2 is where block 2's "
        "size classes start (DRE Atlas), about a round hut 4.4 m across",
    ),
}


def fill_on(edits: Mapping[str, Any] | None) -> bool:
    """Whether a run reads the filled homesteads, by its block 2 edits."""
    from gisele.core.params import resolve

    return bool(resolve(PARAMS, dict(edits or {}), "block2")["households_fill_census"].value)


def caps_on(edits: Mapping[str, Any] | None) -> bool:
    """Whether a run reads the homesteads grouped by rule 2 (caps and width by main building), by
    its block 2 edits."""
    from gisele.core.params import resolve

    return bool(resolve(PARAMS, dict(edits or {}), "block2")["homestead_caps_by_size"].value)


def override_rule2_on(edits: Mapping[str, Any] | None) -> bool:
    """Whether the homestead-distance override rebuilds with the size limits and the census fill,
    by block 2's edits."""
    from gisele.core.params import resolve

    return bool(resolve(PARAMS, dict(edits or {}), "block2")["homestead_override_rule2"].value)


def chosen(value: Any) -> tuple[str, str | None]:
    """The rule to use and, for a value that is not one of the three, why the default
    stands instead."""
    v = str(value)
    if v in LABELS:
        return v, None
    return HOMESTEADS, f"unknown household rule {value!r}: households from homesteads used"


def min_area(value: Any) -> tuple[float, str | None]:
    try:
        a = float(value)
    except (TypeError, ValueError):
        a = float("nan")
    if not np.isfinite(a) or a < 0:
        default = float(PARAMS["household_min_area_m2"].value)
        return default, f"household area {value!r} is not an area: {default:g} m2 used"
    return a, None


def counted(
    klass: np.ndarray, class_rule: np.ndarray, area: np.ndarray, at_least: float
) -> tuple[np.ndarray, np.ndarray]:
    """The buildings "ignoring small buildings" counts as one household each, and the ones
    it could count (a residential building, or an untagged small one the size rule made
    ancillary)."""
    could = (klass == "residential") | ((klass == "ancillary") & (class_rule == SMALL_RULE))
    return could & (area >= at_least), could


def national_check(
    rows: Sequence[Mapping[str, Any]] | None, rule: str, at_least: float | None = None
) -> dict[str, Any] | None:
    """The households `rule` implies across the country against the census's, from the
    country's check table (`gisele.data.homesteads.check_rows`); None where it has none.
    The area rule reads between the table's thresholds."""
    mine = [r for r in rows or () if r.get("rule") == rule]
    if not mine:
        return None
    first = mine[0]
    census = float(first["census_households"])
    if rule == BUILDINGS_MIN_AREA:
        pts = sorted((float(r["min_area_m2"]), float(r["households"])) for r in mine)
        xs = np.array([p[0] for p in pts])
        ys = np.array([p[1] for p in pts])
        a = float(at_least if at_least is not None else PARAMS["household_min_area_m2"].value)
        households = float(np.interp(a, xs, ys))
    else:
        households = float(first["households"])
    return {
        "rule": rule,
        "min_area_m2": at_least if rule == BUILDINGS_MIN_AREA else None,
        "households": round(households),
        "census_households": round(census),
        "ratio": round(households / census, 3) if census > 0 else None,
        "census_basis": str(first.get("census_basis") or "the census"),
        "country": str(first.get("country") or first.get("iso3") or ""),
        "source": str(first.get("source") or ""),
    }


def warning(
    rule: str,
    check: Mapping[str, Any] | None,
    at_least: float | None,
    fallback: bool = False,
) -> str | None:
    """What a user choosing one of the building rules should see: the national check, households
    implied against the census. `fallback`: homesteads were chosen but no table reaches the site, so
    the rule before them stands in."""
    if rule == HOMESTEADS:
        return None
    label = LABELS[rule]
    if rule == BUILDINGS_MIN_AREA and at_least is not None:
        label = f"{label} (under {at_least:g} m2)"
    if fallback:
        label = (
            "No homestead table reaches this site, so households come from the rule before "
            "homesteads: 1 per 120 m² of residential footprint, at least 1 and at most 4 a "
            "residential building, none in other buildings"
        )
    # what the rule counts as a household, in the national check's last sentence
    counts = (
        "counts each residential one as at least one household"
        if rule == BUILDINGS
        else "counts each as a household"
    )
    if check is None or not check.get("ratio"):
        return (
            f"{label}: this country has no national check yet (the homestead tables that "
            "give one exist for Mozambique only), so nothing shows how far this count is "
            "from the census. Households from homesteads, the default, groups a family's "
            "buildings and meets the census."
        )
    where = check.get("country") or "the country"
    return (
        f"{label}: across {where} this rule gives {check['households'] / 1e6:.2f} million "
        f"households against {check['census_households'] / 1e6:.2f} million in "
        f"{check['census_basis']}, {check['ratio']:.2f} times as many. A rural homestead is "
        f"several buildings (sleeping huts, a kitchen, a store), and this rule {counts}. "
        "Households from homesteads, the default, groups them and meets "
        "the census by district."
    )


# the edits block 1 reads too: its population and its households' consumption count households by
# the rule chosen here
CONTEXT_EDITS = (
    "block2.household_rule",
    "block2.households_fill_census",
    "block2.homestead_caps_by_size",
    "block2.homestead_override_rule2",
    "block2.household_min_area_m2",
    "block2.household_area_m2",
    "block2.max_households",
)


@dataclass
class Precomputed:
    """Households per building by the chosen rule on the precomputed classes, before a run's
    edits of buildings and the official lists: what block 1's people and wealth rows count."""

    households: np.ndarray
    homestead: np.ndarray  # the building holds a homestead's household
    rule: str  # the rule used (the rule before homesteads where no table reaches the site)
    label: str


def precomputed(b: Any, edits: Mapping[str, Any] | None) -> Precomputed:
    """Block 2's household rule on the site's precomputed buildings: a kept homestead's
    household at its head, each residential building's footprint households (with block 2's
    edits of that rule), or one household per building at or above the set area."""
    from gisele.core.block2.attributes import PARAMS as ATTR_PARAMS
    from gisele.core.block2.homesteads import homesteads_of
    from gisele.core.params import resolve, values

    n = len(b)
    edits = dict(edits or {})
    rule, _ = chosen(resolve(PARAMS, edits, "block2")["household_rule"].value)
    at_least, _ = min_area(resolve(PARAMS, edits, "block2")["household_min_area_m2"].value)
    klass = b.column("class").astype(object) if n else np.empty(0, dtype=object)
    hh = b.column("households").astype(np.int64).copy() if n else np.empty(0, dtype=np.int64)
    homestead = np.zeros(n, dtype=bool)
    if rule == BUILDINGS_MIN_AREA and n:
        take, _ = counted(
            klass, b.column("class_rule").astype(object), b.column("area_m2"), at_least
        )
        return Precomputed(take.astype(np.int64), homestead, rule, LABELS[rule])
    homes = homesteads_of(b) if rule == HOMESTEADS else None
    used = rule if homes is not None and homes.found.any() else BUILDINGS
    if homes is not None and used == HOMESTEADS:
        hh = np.where(homes.found, homes.households, hh)
        homestead = homes.found & (homes.households > 0)
    if n and any(f"block2.{k}" in edits for k in ("household_area_m2", "max_households")):
        own = values(resolve(ATTR_PARAMS, edits, "block2"))
        redo = (klass == "residential") & ~homestead
        if homes is not None and used == HOMESTEADS:
            redo &= ~homes.found
        area = b.column("area_m2").astype(float)
        hh[redo] = np.clip(
            np.floor(area[redo] / float(own["household_area_m2"]) + 0.5),
            1,
            int(own["max_households"]),
        ).astype(np.int64)
    return Precomputed(hh, homestead, used, LABELS[used])
