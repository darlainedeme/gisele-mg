"""Every productive activity the run assumes will start, in one table.

One row per activity and origin, for a chosen year: how many, where they come from, the
energy they use in that year and the source behind them. Read from what the run stored, on
each call, and written nowhere, so no step, key or stored output moves:

- `business_cases.json` (block 4's cases file): each year's activities with their kind, units
  and kWh, the year-5 counts the Business cases cards show, and the population plan's record without
  its places (`population_productive`);
- block 4's output: the loads found on the map, whose rule says where each was found.

The origins, in the words the page uses:

- **found on the map:** businesses block 4 found (OpenStreetMap, Overture places, a pin);
- **placed by the resource screen:** the machines v2 sizes from cropland, harvest, fish or
  water, kept beside the population plan's plan (their ids start `v2:`);
- **placed from the household density:** the population plan's plan, an activity's businesses per
1,000
  households placed on suitable buildings (ids start `population:`);
- **counted from households:** household entrepreneurs, a share of households running a
  small business from home.

The machines and the plan never share an activity (`productive_wiring`, the plan leaves the
machines' activities out), so a candidate row's origin follows from its activity alone. A run
without the population plan has no plan: every candidate row is the resource screen's.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

FOUND = "found"
SCREEN = "screen"
PLAN = "plan"
HOUSEHOLDS = "households"

ORIGIN_WORDS = {
    FOUND: "found on the map",
    SCREEN: "placed by the resource screen",
    PLAN: "placed from the household density",
    HOUSEHOLDS: "counted from households",
}

FOUND_SOURCE = (
    "businesses found on the map or in the site's buildings; how each was found is in the "
    "row's breakdown"
)
HOUSEHOLDS_NAME = "Household businesses run from home"
SCREEN_SOURCE = (
    "the resource screen (productive use v2), which sizes these machines from the cropland, "
    "the harvest, the fish or the water around the site"
)


# how block 4 found each business it found, from the load's stored status (not text for the page to
# parse)
FOUND_FROM = {
    "existing": "a business mapped with its type (OpenStreetMap or Overture places)",
    "existing_untyped": "a building the site model marks as commercial, its type drawn "
    "from the sector shares",
    "expected": "expected from the density of productive users per household",
    "surveyed": "recorded in a survey",
    "pinned": "pinned by the user",
    "anchor": "an anchor load",
}


def _found(block4: Mapping[str, Any] | None, key: str) -> tuple[list[str], list[dict[str, Any]]]:
    """The distinct rules behind the found loads of one activity, as block 4 stored them, and
    how many were found each way."""
    from gisele.core.block4.v2.engine import V0_TO_V2

    rules: list[str] = []
    how: dict[str, int] = {}
    for ld in (block4 or {}).get("loads") or []:
        if not isinstance(ld, Mapping) or str(ld.get("status", "")).startswith("candidate"):
            continue
        tid = str(ld.get("type_id", ""))
        if V0_TO_V2.get(tid, tid) != key:
            continue
        status = str(ld.get("status") or "")
        how[status] = how.get(status, 0) + 1
        rule = str(ld.get("rule") or "").strip()
        if rule and rule not in rules:
            rules.append(rule)
    found_from = [
        {"status": s, "words": FOUND_FROM.get(s, "found by block 4"), "count": n}
        for s, n in sorted(how.items())
    ]
    return rules, found_from


SECTOR_HOUSEHOLDS = "not a catalogue activity: household businesses are counted, not typed"
SECTOR_NOT_IN_CATALOGUE = "not held: this activity is not in the activity catalogue read now"
SECTOR_NOT_READ = "not held: the activity catalogue could not be read just now"


def _sector(
    origin: str, key: str, sectors: Mapping[str, str] | None
) -> tuple[str | None, str | None]:
    """An activity's sector in the catalogue's own words, or None with the reason in words (legend =
    table)."""
    if origin == HOUSEHOLDS:
        return None, SECTOR_HOUSEHOLDS
    if sectors is None:
        return None, SECTOR_NOT_READ
    sector = sectors.get(key)
    return (sector, None) if sector else (None, SECTOR_NOT_IN_CATALOGUE)


def table(
    cases: Mapping[str, Any],
    block4: Mapping[str, Any] | None,
    year: int | None = None,
    sectors: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The table for `year` (default: the year the Business cases cards count, year 5).
    `sectors` maps each catalogue activity to its sector (the productive use v2 catalogue,
    `productive_activities_v2.csv`); None when the catalogue could not be read.

    Raises ValueError for a year the run does not hold."""
    by_year: Mapping[str, Any] = cases.get("kwh_by_activity") or {}
    years = sorted(int(y) for y in by_year)
    cards_year = next(
        (int(c["in_run_year"]) for c in cases.get("cases") or [] if c.get("in_run_year")), 5
    )
    y = str(year if year is not None else cards_year)
    if y not in by_year:
        raise ValueError(
            f"the run holds years {years[0]} to {years[-1]}" if years else "the run holds no year"
        )
    pp: Mapping[str, Any] = cases.get("population_productive") or {}
    machines: Mapping[str, Any] = pp.get("machines") or {}
    machine_acts = set((machines.get("by_activity") or {}).keys())
    mix_sources: Mapping[str, Any] = pp.get("mix_sources") or {}
    plan_on = bool(pp)
    cards = {str(c.get("activity_id")): c for c in cases.get("cases") or [] if c.get("activity_id")}

    rows: list[dict[str, Any]] = []
    for r in by_year[y]:
        kind = r.get("kind")
        key = str(r.get("key"))
        rules: list[str] = []
        found_from: list[dict[str, Any]] | None = None
        name = r.get("name")
        if kind == "found":
            origin = FOUND
            rules, found_from = _found(block4, key)
            source = FOUND_SOURCE
        elif kind == "entrepreneurs":
            origin = HOUSEHOLDS
            name = HOUSEHOLDS_NAME
            source = str(
                pp.get("entrepreneurs_note")
                or "a share of households running a small business from home; its basis is "
                "not held in this run"
            )
        elif plan_on and key not in machine_acts:
            origin = PLAN
            source = str(mix_sources.get(key) or "the population plan's activity mix")
        else:
            origin = SCREEN
            source = SCREEN_SOURCE + (
                f" ({machines['source']})" if key in machine_acts and machines.get("source") else ""
            )
        units = r.get("units")
        card = cards.get(key) if origin in (SCREEN, PLAN, FOUND) else None
        sector, sector_note = _sector(origin, key, sectors)
        rows.append(
            {
                "activity": key,
                "name": name,
                # the catalogue's sector, as written there; None with the reason in words
                "sector": sector,
                "sector_note": sector_note,
                "origin": origin,
                "origin_words": ORIGIN_WORDS[origin],
                "count": None if units is None else int(units),
                "kwh_year": round(float(r.get("kwh") or 0.0), 1),
                "source": source,
                # block 4's own rule for each found business of this activity, as stored
                "rules": rules,
                # how each found business was found, in plain words, with counts (found rows
                # only)
                "found_from": found_from,
                # the Business cases card for this activity, and the count it shows (its
                # own year, `in_run_year`), so the page can say the two agree
                "card": {
                    "in_run": None,
                    "year": None,
                    "note": "no Business cases card: household businesses are counted, "
                    "not costed one by one"
                    if origin == HOUSEHOLDS
                    else "no Business cases card for this activity in this run",
                }
                if card is None
                else {
                    "in_run": (card.get("in_run") or {}).get(
                        "found" if origin == FOUND else "candidate"
                    ),
                    "year": card.get("in_run_year"),
                },
            }
        )
    order = {FOUND: 0, SCREEN: 1, PLAN: 2, HOUSEHOLDS: 3}
    rows.sort(key=lambda r: (order[r["origin"]], -r["kwh_year"], str(r["activity"])))
    counted = [r for r in rows if r["count"] is not None]
    by_origin = {
        o: {
            "count": sum(r["count"] or 0 for r in rows if r["origin"] == o),
            "kwh_year": round(sum(r["kwh_year"] for r in rows if r["origin"] == o), 1),
        }
        for o in order
        if any(r["origin"] == o for r in rows)
    }
    return {
        "stored": True,
        "year": int(y),
        "years": years,
        "cards_year": cards_year,
        "item12": plan_on,
        "rows": rows,
        "by_origin": by_origin,
        "total": {
            "count": sum(r["count"] or 0 for r in counted),
            "kwh_year": round(sum(r["kwh_year"] for r in rows), 1),
        },
        "origins": ORIGIN_WORDS,
        "note": "Each year's rows add up to the run's productive energy for that year. "
        "Counts are whole businesses; household entrepreneurs are counted, not placed on a "
        "building.",
    }
