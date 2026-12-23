"""Households by type for the Demand page: for each household type of block 3's stored record,
how many there are, which appliances they run and their kWh a year, summed over the type so that no
household can be told apart.

Computed on request from block 3's stored households table (`households.FILE`) and its
output's `load_shapes`, at the bundle's median draw, as `households.aggregates` sums the same
table for the shared reports. Nothing is stored and no number moves: the summary is a view
of what the run already wrote, with its own version (`VERSION`), which moves only when what
this view gives moves.

A type is a service level (25 W, 50 W, 100 W, 200 W, 500 W). Its appliances are the basket of
the RAMP tier whose hourly shape block 3 gave the level (`load_shapes.levels`), as the RAMP
release lists them (`BASKETS`). Its kWh are the level's own, block 3's: block 3 takes only the
timing from RAMP and rescales it to the level's energy (`gisele.core.block3.profiles`), so a
level's kWh a year is not the tier's.

From the release (`gisele.api.release`), a type with fewer than 3 households shows its count but
neither its connected households nor its kWh (`few_households`), and if those types together hold
fewer than 3 households, the smallest other types show none either, so the site's totals less the
shown types never give one household's. A site with fewer than 3 households shows no connected or
kWh total. Until the release every type and the totals show their figures, as the rest of the
granular view does (the small-group blanking follows the release switch).
"""

from __future__ import annotations

import io
import json
from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from gisele.api.households import watts
from gisele.core.block3.profiles import tier_for_power

VERSION = 2
SUMMED = (
    "Households appear only summed by type: each row is a type's count, its connected "
    "households and its kWh, with no household id, building or place."
)
RULE = (
    f"{SUMMED} A type with fewer than "
    "3 households shows neither its connected households nor its kWh, and if those types "
    "together hold fewer than 3, the smallest other types show none either, so the totals "
    "less the shown types never give one household's. A site with fewer than 3 households "
    "shows no connected or kWh total either."
)
# until the release (the granular view): every type shows its figures, however few
RULE_GRANULAR = (
    f"{SUMMED} Every type shows its figures, however few households it holds. From the public "
    "release a type with fewer than 3 households shows neither its connected households nor "
    "its kWh."
)
# Fewer households than this in a type, no kWh for it
K_MIN = 3
BASIS = (
    "The run's households at its median draw, summed by type. Connected households follow "
    "the run's adoption ramp, and the kWh include that share and the year's growth. A "
    "type's appliances are the basket of the appliance level whose "
    "hours of use the demand model gave it; its kWh are the type's own, since the demand "
    "model takes only the hours of use from the archetype library."
)
PLACEHOLDER = (
    "This run used placeholder hours of use, not the archetype library, so each type's "
    "basket is the appliance level its connection's power can run, not a level the run used."
)
RAMP_SOURCE = (
    "RAMP household archetypes 1.0.0, household_tiers.csv (Stevanato 2026, Zenodo doi "
    "10.5281/zenodo.22832973, CC BY 4.0)"
)
# no cooling months in this regime (RAMP's NC), so no cooling appliance runs
NO_COOLING = "NC"

Appliance = tuple[str, int, float]

# the RAMP release's household_tiers.csv, "appliance_basket (units x rated power)", by tier
BASKETS: dict[int, tuple[Appliance, ...]] = {
    1: (("light bulb", 2, 20.0), ("phone charger", 2, 7.0)),
    2: (("light bulb", 3, 20.0), ("radio", 1, 10.0), ("phone charger", 2, 7.0)),
    3: (
        ("light bulb", 3, 20.0),
        ("radio", 1, 10.0),
        ("TV", 1, 70.0),
        ("phone charger", 2, 7.0),
    ),
    4: (
        ("light bulb", 4, 20.0),
        ("radio", 1, 10.0),
        ("stereo", 1, 50.0),
        ("TV", 1, 70.0),
        ("DVD", 1, 20.0),
        ("decoder", 1, 15.0),
        ("fridge", 1, 140.0),
        ("phone charger", 3, 7.0),
    ),
    5: (
        ("light bulb", 6, 20.0),
        ("radio", 1, 10.0),
        ("stereo", 1, 50.0),
        ("TV", 2, 70.0),
        ("DVD", 1, 20.0),
        ("decoder", 1, 15.0),
        ("toaster", 1, 1000.0),
        ("fridge", 1, 140.0),
        ("phone charger", 3, 7.0),
        ("PC", 1, 65.0),
        ("iron", 1, 1000.0),
        ("oven", 1, 1500.0),
        ("water heater", 1, 500.0),
    ),
}
# its "cooling_appliances (only in cooling months)"
COOLING: dict[int, tuple[Appliance, ...]] = {
    1: (),
    2: (),
    3: (("fan", 1, 50.0),),
    4: (("fan", 2, 50.0),),
    5: (("fan", 2, 50.0), ("air conditioner", 1, 1000.0)),
}
# the release's notes on one appliance's use
NOTES = {(5, "iron"): "weekends"}
MONTHS = 12


def blanked(counts: Sequence[int]) -> set[int]:
    """The rows (by position) that show no kWh: each with fewer than K_MIN households, then, while
    those together hold fewer than K_MIN, the smallest other row too."""
    order = sorted(range(len(counts)), key=lambda k: (counts[k], k))
    out = {k for k in order if counts[k] < K_MIN}
    for k in order:
        if not out or sum(counts[q] for q in out) >= K_MIN:
            break
        out.add(k)
    return out


def _tier(archetype: str | None, power_w: float) -> tuple[int, str | None]:
    """The RAMP tier of an archetype id such as HH_OM_F3_T3, or the tier a power can run."""
    if archetype and archetype.rsplit("_", 1)[-1].startswith("T"):
        try:
            return int(archetype.rsplit("_", 1)[-1][1:]), archetype
        except ValueError:
            pass
    return int(tier_for_power(power_w)[1:]), None


def _appliances(items: Sequence[Appliance], tier: int) -> list[dict[str, Any]]:
    return [
        {
            "appliance": name,
            "units": units,
            "rated_w": rated_w,
            **({"note": NOTES[(tier, name)]} if (tier, name) in NOTES else {}),
        }
        for name, units, rated_w in items
    ]


def service_details(kind: str, load_shapes: Mapping[str, Any] | None) -> dict[str, Any]:
    """The stored service level's archetype, shared by the granular building record."""
    shapes = dict(load_shapes or {})
    tier, archetype = _tier((shapes.get("levels") or {}).get(kind), watts(kind))
    basis = (
        "The appliance basket belongs to the service level's hourly-use archetype. "
        "The model rescales its hours of use to the household's energy; "
        "the basket is not observed appliance ownership."
    )
    return {
        "power_w": watts(kind),
        "ramp_tier": tier,
        "ramp_archetype": archetype,
        "appliances": _appliances(BASKETS.get(tier, ()), tier),
        "cooling_appliances": _appliances(COOLING.get(tier, ()), tier),
        "cooling_months": shapes.get("cooling_regime") not in (None, NO_COOLING),
        "source": RAMP_SOURCE,
        "basis": basis if shapes.get("source") else f"{basis} {PLACEHOLDER}",
    }


def summary(
    data: bytes,
    bundle: str,
    year: int,
    load_shapes: Mapping[str, Any] | None,
    protect: bool = True,
) -> dict[str, Any]:
    """Block 3's stored households summed by type, at the bundle's median draw, for `year`
    (1 is the first year of operation), with each type's kWh a year for every year. With
    `protect` (the release view) the few-households rule blanks the small types and a small
    site's totals; without it (the granular view, until the release) nothing is blanked."""
    meta = json.loads(pq.read_schema(pa.BufferReader(data)).metadata[b"households"])
    if bundle not in meta:
        raise ValueError("no such household bundle")
    info = meta[bundle]
    years = len(info["adoption"])
    if not 1 <= year <= years:
        raise ValueError("household year is out of range")
    stored = pq.read_table(
        pa.BufferReader(data),
        filters=[("bundle", "=", bundle), ("draw", "=", info["median_draw"])],
        columns=["type", "profile", "connected"],
    ).to_pylist()
    shapes = dict(load_shapes or {})
    levels = dict(shapes.get("levels") or {})
    regime = shapes.get("cooling_regime")
    cooling_months = regime is not None and regime != NO_COOLING
    from gisele.api.households import connected_at

    demand = info["demand_kwh_month"]

    def kwh_year(group: list[dict[str, Any]], y: int) -> float:
        return MONTHS * sum(float(demand[r["profile"]][y - 1]) for r in group)

    def connected(group: list[dict[str, Any]], y: int) -> float:
        return sum(connected_at(r, info, y) for r in group)

    rows = []
    for kind in sorted({r["type"] for r in stored}, key=watts):
        group = [r for r in stored if r["type"] == kind]
        tier, archetype = _tier(levels.get(kind), watts(kind))
        on = connected(group, year)
        total = kwh_year(group, year)
        rows.append(
            {
                "type": kind,
                "power_w": watts(kind),
                "households": len(group),
                "connected": on,
                "kwh_year": total,
                "kwh_year_per_connected": total / on if on > 0 else None,
                "kwh_year_by_year": [kwh_year(group, y) for y in range(1, years + 1)],
                "ramp_tier": tier,
                "ramp_archetype": archetype,
                "appliances": _appliances(BASKETS.get(tier, ()), tier),
                "cooling_appliances": _appliances(COOLING.get(tier, ()), tier),
            }
        )
    hidden = blanked([r["households"] for r in rows]) if protect else set()
    for k, r in enumerate(rows):
        r["few_households"] = k in hidden
        if k in hidden:
            r["connected"] = None
            r["kwh_year"] = r["kwh_year_per_connected"] = r["kwh_year_by_year"] = None
    households = sum(r["households"] for r in rows)
    # a site under K_MIN households: the guard has nothing left to take, so no total either
    few_site = protect and 0 < households < K_MIN
    # placeholder shapes write no RAMP source, and their levels name no tier
    basis = BASIS if shapes.get("source") else f"{BASIS} {PLACEHOLDER}"
    return {
        "status": "stored",
        "version": VERSION,
        "rule": RULE if protect else RULE_GRANULAR,
        "basis": basis,
        "source": RAMP_SOURCE,
        "bundle": bundle,
        "draw": info["median_draw"],
        "draws": info["draws"],
        "year": year,
        "years": years,
        "cooling_regime": regime,
        "cooling_months": cooling_months,
        "types": rows,
        "totals": {
            "households": households,
            "few_households": few_site,
            # the site's totals, as block 3's headline gives them; the guard keeps them from
            # giving one household's less the shown types
            "connected": None if few_site else connected(stored, year),
            "kwh_year": None if few_site else kwh_year(stored, year),
        },
    }


def load_shapes_of(output: bytes | None) -> Mapping[str, Any] | None:
    """Block 3's `load_shapes` from its stored output, or None when the output has none."""
    if not output:
        return None
    got = json.load(io.BytesIO(output)).get("load_shapes")
    return got if isinstance(got, Mapping) else None
