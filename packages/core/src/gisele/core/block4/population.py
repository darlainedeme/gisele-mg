"""The population plan: one yearly count of productive users per 100 households, split over the
activities that pass their gates and placed on the site."""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from typing import Any

import numpy as np

from gisele.core.block4.productive import logistic_ramp
from gisele.core.params import Param, param, resolve
from gisele.core.types import Tag

CODE_VERSION = "productive-population/7"
SWITCH = "block4.population_productive"
SOURCE = "docs/methods/05-productive-use.md"
RULING = "docs/methods/05-productive-use.md"
HOME_SHARE = "docs/methods/05-productive-use.md"
# The source, named on the value; nbs.go.tz could not be reached when this was written, so
# the census is cited by its title, tables and date, with no link check
CENSUS_HOME_SHOPS = (
    "NBS and OCGS, March 2024, Tanzania Building Census 2022: Basic Statistics Report, "
    "tables 2.4 and 2.5, all rural areas: 242,259 mixed home-and-shop buildings among "
    "486,017 commercial, mixed home-and-shop or industrial buildings, 49.8%"
)
SHOPS_RULING = "docs/methods/05-productive-use.md"
# The shop-like places, by the catalogue's type ids: shop and retail (v2's `shop`; `retail_shop` is
# block 4's id for the same, which only found businesses carry, and they stay businesses), phone
# charging, tailoring, barber, hair salon and mobile money. Every other type keeps its places as
# businesses: The brick press, bakery, welding, milling, bar or restaurant, freezers, incubators,
# brooders, soap, cinema and agro-input shops, and carpentry, which the rule does not name (a
# workshop with machines).
SHOP_LIKE = frozenset(
    {
        "shop",
        "retail_shop",
        "phone_charging",
        "tailoring",
        "barber",
        "hair_salon",
        "mobile_money",
    }
)
# the rule's reading, named where the class and its share show
SHOPS_LINE = (
    "They come only from shop-like places: shop or retail, phone charging, tailoring, "
    "barber, hair salon and mobile money. Brick presses, bakeries, welding, milling, bars "
    "and restaurants, freezers, incubators, brooders, soap, cinemas, agro-input shops and "
    "carpentry keep their places as businesses. Where the shop-like places are fewer than "
    "half, the entrepreneurs stop at their count."
)
# The line, word for word
ENTREPRENEURS_LINE = (
    "About half of rural productive buildings are homes with a shop (Tanzania's 2022 "
    "census); no study gives this for Mozambique. Check it on the field visit."
)
# household entrepreneurs come inside the one total, never on top, half of it by default
ENTREPRENEURS_NOTE = (
    "On, inside the one population total, never on top: the 5, 8 and 15 per 100 households "
    "count every productive user, businesses started at home included. By default half of those "
    "users run from their homes (block4.household_entrepreneur_share). "
    + ENTREPRENEURS_LINE
    + " "
    + SHOPS_LINE
    + " "
    "They take places inside the total and have no extra household meter. With the population "
    "plan off, "
    "lever 2's share stays 0%."
)
NOTE = (
    "The same at every settlement size: no study gives a share by size. "
    "Count the businesses on the field visit. The count follows each year's households, "
    "held from year 5: the model has no household growth yet."
)
# The citations; each figure keeps its own denominator
SOURCES = (
    "NBS and OCGS, March 2024, Tanzania Building Census 2022: Basic Statistics Report, "
    "tables 2.4 and 2.5: 4.8% of rural buildings in commercial, mixed home-and-shop or "
    "industrial use; the low 5 per 100 households assumes one household per building",
    "Come Zebra et al. 2026, Sustainability 18(12), 5841, doi 10.3390/su18125841, sections 2.1 "
    "and 2.2, 52 shops for about 652 households in 2024, 8.0 per 100 households; households "
    "estimated by the authors",
    "AMDA 2024, Benchmarking Africa's Minigrids Report 2024, p. 61: 15 commercial users per "
    "100 households, the central of its 5, 15 and 35; its 10 to 15% of mini-grid "
    "connections is a different denominator",
    SOURCE,
)
PARAMS: dict[str, Param] = {
    "population_productive": param(
        True,
        None,
        "Count productive users from population, then place by suitability. On by "
        "default; off keeps the preset list. It needs productive use v2 on and yields to the "
        "candidates count, the alternative count.",
        sources=(SOURCE,),
    ),
    "productive_users_per_100_households": param(
        {"low": 5.0, "central": 8.0, "high": 15.0},
        "productive users per 100 households",
        "One total including found businesses and household entrepreneurs. " + NOTE,
        tag=Tag.PROXY,
        sources=SOURCES,
    ),
    "household_entrepreneur_share": param(
        0.5,
        "share of the population plan's productive users",
        "Household entrepreneurs (homes with a shop) inside the one total, never on top"
        ". " + ENTREPRENEURS_LINE + " " + SHOPS_LINE,
        tag=Tag.PROXY,
        sources=(CENSUS_HOME_SHOPS, HOME_SHARE, SHOPS_RULING),
    ),
    "productive_dropped_placements": param(
        [],
        "placement ids",
        "User review: stable placement ids to drop on the next Run. "
        "Dropped locations stay in the evidence and are not silently replaced.",
    ),
}
KEYS = tuple(f"block4.{k}" for k in PARAMS)


def is_on(edits: Mapping[str, Any]) -> bool:
    return resolve(PARAMS, edits, "block4")["population_productive"].value is True


def validate(edits: Mapping[str, Any]) -> None:
    p = resolve(PARAMS, edits, "block4")
    if not isinstance(p["population_productive"].value, bool):
        raise ValueError(f"{SWITCH} must be true or false")
    rates = p["productive_users_per_100_households"].value
    if not isinstance(rates, dict) or set(rates) != {"low", "central", "high"}:
        raise ValueError("block4.productive_users_per_100_households needs low, central and high")
    values = [rates[k] for k in ("low", "central", "high")]
    if any(
        isinstance(v, bool)
        or not isinstance(v, int | float)
        or not math.isfinite(v)
        or not 0 <= v <= 100
        for v in values
    ) or values != sorted(values):
        raise ValueError("productive-user rates must be ordered, finite and between 0 and 100")
    share = p["household_entrepreneur_share"].value
    if (
        isinstance(share, bool)
        or not isinstance(share, int | float)
        or not math.isfinite(share)
        or not 0 <= share <= 1
    ):
        raise ValueError("block4.household_entrepreneur_share must be between 0 and 1")
    dropped = p["productive_dropped_placements"].value
    if not isinstance(dropped, list) or any(not isinstance(v, str) for v in dropped):
        raise ValueError("block4.productive_dropped_placements must be a list of placement ids")
    if p["population_productive"].value:
        from gisele.core.block4.productive import PARAMS as BASE
        from gisele.core.block4.productive import SCENARIOS

        resolved = resolve(
            {**BASE, "lever2_share": SCENARIOS["central"]["lever2_share"]}, edits, "block4"
        )
        for key, low, high in (("logistic_years", 0.01, 100), ("lever2_share", 0, 1)):
            value = resolved[key].value
            if (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not math.isfinite(value)
                or not low <= value <= high
            ):
                raise ValueError(f"block4.{key} must be finite and between {low} and {high}")


# the year the rate's count is met: 5, 8 and 15 per 100 households are every productive user by year
# 5
TARGET_YEAR = 5


def households_by_year(
    households: float, series: Mapping[int, float], years: list[int]
) -> dict[int, float]:
    """Block 2's households in each year, grown as the demand step's yearly households grow.

    The growth is block 3's own series (`by_year[].households`) relative to the first year;
    no growth rate is assumed here. Block 2's unrounded count stays the base, so where the
    series is flat, as block 3's is today, every year has block 2's households.
    """
    first = float(series.get(years[0], 0.0)) if years else 0.0
    out: dict[int, float] = {}
    last = first
    for year in years:
        last = float(series.get(year, last))
        out[year] = households * last / first if first > 0 else households
    return out


def counts(
    households: float | Mapping[int, float],
    rate: float,
    years: list[int],
    found: int,
    entrepreneur_share: float,
    full_by: float,
) -> dict[str, dict[str, int]]:
    """Integer planning users, found businesses retained even above the proxy envelope.

    Year 5 meets its households times the rate: earlier years ramp from the businesses found toward
    year 5's target on the existing logistic, a scenario, not a measured adoption curve; from year 5
    the target follows each year's households, so the counts change as the households do. Each
    year's `half` is `entrepreneur_share` of its users, found and added (half by default), rounded
    half up: the household entrepreneurs it asks for, which `split` takes from the year's added
    places, the shop-like ones only, inside the total, never on top.
    """
    anchor = min(TARGET_YEAR, years[-1]) if years else TARGET_YEAR

    def target(year: int) -> float:
        if isinstance(households, Mapping):
            # the year's households, or the nearest year's where the series stops short
            h = float(households[min(households, key=lambda y: (abs(y - year), y))])
        else:
            h = float(households)
        return max(0.0, h * rate / 100.0 - found)

    ramps = logistic_ramp(np.asarray(years), full_by)
    out = {}
    for year, ramp in zip(years, ramps, strict=True):
        if year < anchor:
            extra = math.floor(target(anchor) * float(ramp) + 0.5)
        else:
            extra = math.floor(target(year) + 0.5)
        out[str(year)] = {
            "found": found,
            "added": extra,
            "half": max(0, math.floor(entrepreneur_share * (found + extra) + 0.5)),
            "target": found + extra,
        }
    return out


def split(
    places: Sequence[tuple[str, str]], added: int, half: int, dropped: Collection[str]
) -> tuple[list[str], list[str]]:
    """One year's added places, as (household entrepreneurs, placed businesses) by place id.

    Every other place keeps its business. `places` holds (place id, activity id) in placement order;
    a dropped place is neither, and no other place takes it.
    """
    kept = [(uid, act) for uid, act in places[: max(0, added)] if uid not in dropped]
    homes = [uid for uid, act in kept if act in SHOP_LIKE][: max(0, half)]
    own = set(homes)
    return homes, [uid for uid, _ in kept if uid not in own]


def cap_note(by_year: Mapping[str, Mapping[str, int]]) -> str:
    """The years the household entrepreneurs stop at the shop-like places, in the words, consecutive
    years with the same counts together; empty if none."""
    runs: list[tuple[int, int, int, int]] = []
    for year in sorted(by_year, key=int):
        row = by_year[year]
        if row["entrepreneurs"] >= row["half"]:
            continue
        y, got, half = int(year), int(row["entrepreneurs"]), int(row["half"])
        if runs and runs[-1][1] == y - 1 and runs[-1][2:] == (got, half):
            runs[-1] = (runs[-1][0], y, got, half)
        else:
            runs.append((y, y, got, half))
    if not runs:
        return ""
    parts = [
        f"{got} of the half ({half}) in "
        + (f"year {first}" if first == last else f"years {first} to {last}")
        for first, last, got, half in runs
    ]
    return "Capped at the shop-like places: " + "; ".join(parts) + "."


def allocate(
    weights: Mapping[str, float],
    locations: Mapping[str, list[tuple[str, float]]],
    n: int,
    occupied: set[str],
    held: Mapping[str, int] | None = None,
) -> list[tuple[str, str]]:
    """Nested activity mix and highest available score; one added business per building.

    They are D assumptions, not field evidence. `held` counts the found businesses of each type as
    seats the split already holds (`block4.productive_fixes_bp2`), so a type the site already has
    gets fewer placed; None, every type starts from none, as before.
    """
    ranked = {a: sorted(locations[a], key=lambda p: (-p[1], p[0])) for a in weights}
    cursors = dict.fromkeys(weights, 0)
    used = {a: int((held or {}).get(a, 0)) for a in weights}
    buildings = set(occupied)
    order = []
    for _ in range(n):
        available = []
        for act, rows in ranked.items():
            i = cursors[act]
            while i < len(rows) and (rows[i][0] in buildings or rows[i][1] <= 0):
                i += 1
            cursors[act] = i
            if weights[act] > 0 and i < len(rows):
                available.append(act)
        if not available:
            break
        act = min(available, key=lambda a: (-weights[a] / (used[a] + 1), a))
        building = ranked[act][cursors[act]][0]
        order.append((act, building))
        buildings.add(building)
        used[act] += 1
    return order
