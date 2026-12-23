"""Each customer class's appliances, in one answer.

For every class the run serves (households by service level, productive users by activity,
public facilities) it gives what the run and its tables hold: each appliance with its count,
its watts, its hours a day, its months and the time of day where one is held, and the source
of each. Where a field is not held, the answer says so in plain words instead of leaving it
empty. Read on each call from what the run stored and from the tables the run read, and
written nowhere, so no step, key, stored output or lock entry moves.

What is held, and where:

- **Households:** block 3's `demand_end_uses.json` holds each service level's appliance
  basket (units, rated W, end use, hours a day, months) with its source. The hours of the day
  an appliance runs are not held: the run keeps each level's hourly day instead, from block 3's
  `daily_by_class_kw`, beside the basket.
- **Productive users:** the activities the run counts in the year, as `/productive/activities`
  lists them. A found business's type carries its appliances, power, opening hours and hourly
  shape in the v0 type table; a candidate activity carries its rated kW, hours a day, daily
  window, daily energy (low, central, high, each with its source and quality) and its RAMP
  shape in the v2 catalogue. Household businesses draw the mean day of the small types, by
  the run's split (`block4.small_type_shares`).
- **Public facilities:** each facility kind's average day (`daily_by_class_kw`, years 1 and
  5) with its hourly shapes and where each comes from: a published RAMP archetype, an assumed REopt
     schedule or block 3's placeholder day with no published source, never measured at the site.
     Then each facility's kWh a day with its basis and source: from its own record, with its own
     day, where the run keeps one; otherwise block 3's listed and pinned facilities, whose
     day is their kind's, and the answer counts the public buildings that are not listed. No
     appliance list is held for any facility: the energy is a per-kind estimate.
     `/demand/facilities` carries the same shape source per record.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

TIME_OF_DAY_NOT_HELD = (
    "not held: the run keeps each appliance's hours a day, not the hours it runs; the "
    "service level's hourly day beside it shows when the level uses its energy"
)
PUBLIC_LINE = (
    "Public loads are estimated per facility kind in kWh a day, not from an appliance list."
)
PUBLIC_APPLIANCES_NOT_HELD = "not held: no appliance list is kept for any public facility"
SHAPE_BORROWED = "a published archetype's hourly profile, borrowed, not measured at the site"
# the v2 catalogue's parameters the page shows for an activity, in the order shown
V2_PARAMS = ("rated_kw", "hours_day", "window", "duty_cycle", "daily_kwh", "days_year")


def _shape_source(load_shapes: Mapping[str, Any] | None) -> dict[str, Any]:
    ls = load_shapes or {}
    src = ls.get("source")
    return {
        "measured": False,
        "tag": "proxy",
        "words": SHAPE_BORROWED,
        "source": src if src else "not held in this run",
        "licence": ls.get("licence") or "not held in this run",
    }


def households(
    end_uses: Mapping[str, Any] | None,
    bundle: Mapping[str, Any],
    load_shapes: Mapping[str, Any] | None,
    year: str,
    held_days: list[str] | None = None,
) -> dict[str, Any]:
    """Each service level's appliance basket, its share of the connected households and the
    level's average day in `year` (all its households together, kW by hour)."""
    if not end_uses or not end_uses.get("appliances"):
        return {
            "held": False,
            "note": "not held: this run keeps no appliance basket for its households",
        }
    shares = bundle.get("level_shares") or {}
    days = (bundle.get("daily_by_class_kw") or {}).get(year) or {}
    archetypes = (load_shapes or {}).get("levels") or {}
    levels = []
    for level in end_uses.get("levels") or list(end_uses["appliances"]):
        appliances = [
            {
                **{k: a.get(k) for k in ("appliance", "units", "rated_w", "end_use")},
                "hours_day": a.get("hours_day"),
                "months": a.get("months") if a.get("months") is not None else "not held",
                "time_of_day": None,
                "time_of_day_note": TIME_OF_DAY_NOT_HELD,
            }
            for a in end_uses["appliances"].get(level) or []
        ]
        day = days.get(f"households, {level}")
        levels.append(
            {
                "level": level,
                "share_of_households": shares.get(level),
                "appliances": appliances,
                "day_kw": day,
                "day_note": None
                if day is not None
                else (
                    f"not held for {year.replace('year', 'year ')}: the run keeps the "
                    "levels' days for "
                    + " and ".join(y.replace("year", "year ") for y in held_days)
                    if held_days and year not in held_days
                    else "not held: no hourly day for this level"
                ),
                "shape": archetypes.get(level) or "not held",
            }
        )
    return {
        "held": True,
        "levels": levels,
        "day_basis": "each level's average day, all its connected households together "
        "(P50 draw), kW by hour; the levels' days add up to the households' day",
        "source": end_uses.get("basket_source") or end_uses.get("source") or "not held",
        "method": end_uses.get("method"),
        "tag": end_uses.get("tag"),
        "shape_source": _shape_source(load_shapes),
    }


def _v0_rows(v0_csv: str | None) -> dict[str, dict[str, str]]:
    if not v0_csv:
        return {}
    return {r["type_id"]: r for r in csv.DictReader(io.StringIO(v0_csv))}


def _hours(r: Mapping[str, str]) -> str | None:
    try:
        return f"{int(float(r['start_hour'])):02d}-{int(float(r['end_hour'])):02d}"
    except (KeyError, TypeError, ValueError):
        return None


def _v0_shape(r: Mapping[str, str]) -> list[float] | None:
    try:
        v = [float(x) for x in str(r.get("shape_24h") or "").split(";")]
    except ValueError:
        return None
    return [round(x, 6) for x in v] if len(v) == 24 else None


def _v0_type(
    tid: str, r: Mapping[str, str] | None, calibration: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """One business type of the v0 type table: its appliances, power, energy and hours, and
    the daily energy the run used where block 4 scaled the table's placeholder (its
    calibration to AMDA's commercial consumption per user)."""
    if r is None:
        return {"type": tid, "note": "not held: this type is not in the type table"}
    hours = _hours(r)
    shape = _v0_shape(r)
    cal = ((calibration or {}).get("types") or {}).get(tid)
    return {
        "type": tid,
        "name": r.get("name"),
        "appliances": r.get("appliances") or "not held",
        "rated_kw": _num(r.get("rated_kw")),
        "daily_kwh": _num(r.get("daily_kwh")),
        "daily_kwh_in_run": _num(cal.get("daily_kwh_calibrated"))
        if cal
        else _num(r.get("daily_kwh")),
        "daily_kwh_note": "the type table's placeholder, scaled by block 4's calibration to "
        "AMDA's commercial consumption per user"
        if cal
        else "the type table's value, not scaled by block 4's calibration",
        "time_of_day": hours,
        "time_of_day_note": None if hours else "not held in the type table",
        "day_shape": shape,
        "day_shape_note": None if shape else "not held in the type table",
        "source": r.get("source_to_check") or "not held",
        "quality": r.get("status") or "not held",
    }


def _num(x: Any) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _v2_activity(cat: Any, key: str) -> dict[str, Any] | None:
    """One activity of the v2 catalogue: its parameters (low, central, high, each with its
    source and quality), its daily window and its hourly shape."""
    act = getattr(cat, "activities", {}).get(key) if cat is not None else None
    if act is None:
        return None
    params: dict[str, Any] = {}
    for p in V2_PARAMS:
        t = cat.params.get((key, p))
        params[p] = (
            {
                "low": t.low,
                "central": t.central if t.central is not None else (t.text or None),
                "high": t.high,
                "unit": t.unit,
                "source": t.source,
                "quality": t.quality,
            }
            if t is not None
            else {"central": None, "note": "not held in the catalogue for this activity"}
        )
    window = params["window"].get("central")
    shape = getattr(cat, "shapes", {}).get(key)
    return {
        "name": act.name,
        "appliances": f"not held as a list: the catalogue sizes the {act.name.lower()} as "
        "one machine or set, by its rated power and its hours",
        "parameters": params,
        "time_of_day": window or None,
        "time_of_day_note": None if window else "not held in the catalogue for this activity",
        "day_shape": [round(float(x), 6) for x in shape] if shape is not None else None,
        "day_shape_note": (
            "a RAMP profile generated for this activity (productive use v2's shape table), "
            "not measured at a site"
            if shape is not None
            else "not held in the catalogue for this activity"
        ),
    }


def _found_types(block4: Mapping[str, Any] | None, key: str) -> list[str]:
    """The v0 types of the found loads that map to the v2 activity `key`, in stored order."""
    from gisele.core.block4.v2.engine import V0_TO_V2

    out: list[str] = []
    for ld in (block4 or {}).get("loads") or []:
        if not isinstance(ld, Mapping) or str(ld.get("status", "")).startswith("candidate"):
            continue
        tid = str(ld.get("type_id", ""))
        if V0_TO_V2.get(tid, tid) == key and tid not in out:
            out.append(tid)
    return out


def productive(
    cases: Mapping[str, Any] | None,
    block4: Mapping[str, Any] | None,
    cat: Any,
    v0_csv: str | None,
    year: str,
    small_shares: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """The activities the run counts in `year` (the rows of `/productive/activities`), each
    with what its table holds. A found business reads its type in the v0 type table; a
    candidate reads its activity in the v2 catalogue; household businesses read the small
    types they draw their day from."""
    rows = ((cases or {}).get("kwh_by_activity") or {}).get(year)
    if rows is None:
        return {
            "held": False,
            "activities": [],
            "note": "not held: this run keeps no list of its productive activities",
        }
    v0 = _v0_rows(v0_csv)
    calibration = (block4 or {}).get("calibration")
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        kind, key = str(row.get("kind")), str(row.get("key"))
        if (kind, key) in seen:
            continue
        seen.add((kind, key))
        base = {"activity": key, "kind": kind, "count": row.get("units")}
        if kind == "found":
            types = _found_types(block4, key)
            got = _v2_activity(cat, key)
            out.append(
                {
                    **base,
                    "name": row.get("name"),
                    "types": [_v0_type(t, v0.get(t), calibration) for t in types],
                    "types_note": None
                    if types
                    else "not held: the found businesses' types are not in block 4's output",
                    "catalogue": got,
                }
            )
        elif kind == "entrepreneurs":
            split = dict(small_shares or {})
            out.append(
                {
                    **base,
                    "name": "Household businesses run from home",
                    "appliances": "not held per business: each one draws the mean day of the "
                    "small business types below, weighted by their shares",
                    "small_types": [
                        {"share": w, **_v0_type(t, v0.get(t), calibration)}
                        for t, w in split.items()
                    ],
                    "small_types_note": None if split else "not held: no small-type split",
                }
            )
        else:
            got = _v2_activity(cat, key)
            out.append(
                {**base, **got}
                if got is not None
                else {
                    **base,
                    "name": row.get("name"),
                    "note": "not held: this activity is not in the catalogue",
                }
            )
    return {
        "held": True,
        "activities": out,
        "note": None if out else "this run counts no productive users in this year",
    }


PLACEHOLDER_SHAPE = (
    "assumed, not yet sourced: block 3's own placeholder day, with no published source, "
    "not measured at the site"
)
NO_PUBLISHED_SOURCE = "not yet sourced: block 3's placeholder day"


def facility_shape_source(record: Mapping[str, Any]) -> dict[str, Any]:
    """Where one public facility's hourly shape comes from: a published archetype's profile, an
    assumed operating schedule or block 3's placeholder day, never measured at the site."""
    profile = str(record.get("profile") or "")
    source = record.get("profile_source")
    # the tag (measured, proxy or default): a borrowed archetype's profile is a proxy for the
    # site's own; an assumed schedule and block 3's placeholder day are defaults
    tag: str | None = "default"
    if not profile:
        words = "not held: this run keeps no timing profile for this facility"
        tag = None
    elif profile.startswith("REopt:"):
        words = (
            "an assumed operating schedule (REopt's "
            + profile.removeprefix("REopt:")
            + "), not measured at the site"
        )
    elif profile.startswith("placeholder:"):
        words = PLACEHOLDER_SHAPE
        source = source or NO_PUBLISHED_SOURCE
    else:
        words = SHAPE_BORROWED
        tag = "proxy"
    return {
        "measured": False,
        "tag": tag,
        "words": words,
        "profile": profile or None,
        "source": source or "not held in this run",
        "url": record.get("profile_url") or None,
    }


def common_tag(sources: Iterable[Mapping[str, Any]]) -> str | None:
    """The tag every one of these shape sources shares, or None where they differ."""
    tags = {s.get("tag") for s in sources}
    return tags.pop() if len(tags) == 1 else None


def _kind(name: str) -> str:
    """A facility kind from a key of block 3's `load_shapes.facilities` ("school/medium",
    "health: Posto de Saúde", "school/small (pinned)")."""
    return name.split("/")[0].split(":")[0].strip()


def kind_shapes(load_shapes: Mapping[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """Each facility kind's hourly shapes, as block 3 named them, with their sources."""
    ls = load_shapes or {}
    out: dict[str, list[dict[str, Any]]] = {}
    for name, key in (ls.get("facilities") or {}).items():
        out.setdefault(_kind(str(name)), []).append(
            {
                "name": name,
                "shape_source": facility_shape_source(
                    {"profile": key, "profile_source": None}
                    if str(key).startswith("placeholder:")
                    else {"profile": key, "profile_source": ls.get("source")}
                ),
            }
        )
    return out


FACILITY_DAY_BASIS = (
    "computed from the stored daily energy and its archetype's hourly shape, as block 3 builds "
    "the kind's day"
)
OTHERS_NOTE = (
    "the kind's other public buildings, counted but not listed: the kind's day less the "
    "listed and pinned facilities' days"
)


def shapes_library(load_shapes: Mapping[str, Any] | None, current: str) -> str | None:
    """Which hourly shapes rebuild a run's facility days, from what block 3 stored about its own
    (`load_shapes`): "placeholder" where it drew on its placeholder shapes, "ramp" where it read the
    RAMP release this server reads (`current`, "dataset@version"), and None where it read another
    release or the run keeps no record of its shapes. A page then says each facility's day is not
    held rather than take a library the run never read."""
    if not load_shapes:
        return None
    source = load_shapes.get("source")
    if source is None:
        return "placeholder"
    return "ramp" if str(source) == current else None


def same_series(load_shapes: Mapping[str, Any], archetypes: Any) -> bool:
    """True when the RAMP series read now are the ones block 3 read for the run: the same
    release, latitude zone, cooling regime and shift to standard time."""
    return archetypes is not None and (
        str(load_shapes.get("source")) == str(archetypes.source)
        and load_shapes.get("latitude_zone") == archetypes.zone
        and load_shapes.get("cooling_regime") == archetypes.cooling
        and load_shapes.get("solar_to_standard_hours") == archetypes.shift_hours
    )


def facility_days(
    bundle: Mapping[str, Any],
    buildings: Mapping[str, Sequence[Any]] | None,
    archetypes: Any,
    by_class: bool,
) -> dict[str, tuple[list[float], str]]:
    """Each listed and pinned facility's average day (kW by hour) and its shape's key,
    rebuilt the way block 3 builds its kind's day (`demand.py`: each building's kWh a day
    times `profiles.facility_year_shape`, the archetype its listed class names, else its
    kind's and size class's, else block 3's placeholder). `buildings` are block 2's
    columns (`id`, `size_class`, `facility_class`); `archetypes` the RAMP series the run
    read. Read only: nothing is stored."""
    from gisele.core.block3 import profiles as prof

    cols = buildings or {}
    index = {str(i): k for k, i in enumerate(cols.get("id") or [])}
    size = cols.get("size_class") or []
    fclass = cols.get("facility_class")
    out: dict[str, tuple[list[float], str]] = {}

    def day(kwh: float, shape: Any) -> list[float]:
        return [round(float(v), 6) for v in prof.mean_day(kwh * 365.0 * shape)]

    for f in bundle.get("listed_facilities") or []:
        k = index.get(str(f.get("id")))
        if k is None or f.get("kwh_day") is None:
            continue
        cls = fclass[k] if fclass is not None and fclass[k] else None
        shape, key = prof.facility_year_shape(
            archetypes, str(f.get("kind")), str(size[k]), cls, by_class=by_class
        )
        out[str(f.get("id"))] = day(float(f["kwh_day"]), shape), key
    for f in bundle.get("pinned_facilities") or []:
        if f.get("kwh_day") is None:
            continue
        shape, key = prof.facility_year_shape(
            archetypes, str(f.get("kind")), str(f.get("size_class") or "small")
        )
        out[str(f.get("id"))] = day(float(f["kwh_day"]), shape), key
    return out


def public(
    records: Sequence[Mapping[str, Any]] | None,
    bundle: Mapping[str, Any],
    load_shapes: Mapping[str, Any] | None,
    year: str,
    computed: Mapping[str, tuple[list[float], str]] | None = None,
) -> dict[str, Any]:
    """Each facility kind's day in `year` with its shapes' sources, and each facility's daily
    energy with its basis and source. A facility's own day is kept only where the run keeps
    each facility's record; otherwise the facilities are block 3's listed and
    pinned ones, and the kind's day stands for them."""
    days = (bundle.get("daily_by_class_kw") or {}).get(year)
    shapes = kind_shapes(load_shapes)
    names = sorted(
        {k.removeprefix("public, ") for k in (days or {}) if k.startswith("public, ")} | set(shapes)
    )
    kinds = []
    for kind in names:
        day = (days or {}).get(f"public, {kind}")
        kinds.append(
            {
                "kind": kind,
                "kwh_day": round(float(sum(day)), 3) if day is not None else None,
                "day_kw": day,
                "day_note": None
                if day is not None
                else f"not held for {year.replace('year', 'year ')}: the run keeps the kinds' "
                "days for year 1 and year 5",
                "shapes": shapes.get(kind)
                or [{"name": kind, "shape_source": facility_shape_source({})}],
            }
        )
    if records:
        facilities = [
            {
                "id": r.get("id"),
                "kind": r.get("kind"),
                "name": r.get("label"),
                "kwh_day": r.get("kwh_day"),
                "basis": r.get("energy_basis") or "not held",
                "source": r.get("energy_source") or r.get("source") or "not held",
                "tag": r.get("tag"),
                "appliances": PUBLIC_APPLIANCES_NOT_HELD,
                "day_kw": r.get("daily_kw"),
                "day_note": None,
                "shape_source": facility_shape_source(r),
            }
            for r in records
        ]
    else:
        facilities = []
        for f in [
            *(bundle.get("listed_facilities") or []),
            *(bundle.get("pinned_facilities") or []),
        ]:
            mine = {
                str(s["shape_source"]["profile"]): s["shape_source"]
                for s in shapes.get(str(f.get("kind")), [])
            }
            # a listed facility's class opens its basis, and block 3 names the class's
            # shape by it ("health: Posto de Saúde")
            by_class = [
                s["shape_source"]
                for s in shapes.get(str(f.get("kind")), [])
                if ": " in str(s["name"])
                and str(f.get("basis") or "").startswith(str(s["name"]).split(": ", 1)[1])
            ]
            if len(by_class) == 1:
                mine = {str(by_class[0]["profile"]): by_class[0]}
            facilities.append(
                {
                    **{k: f.get(k) for k in ("id", "kind", "name", "kwh_day", "basis", "tag")},
                    "source": f.get("source") or "not held",
                    "appliances": PUBLIC_APPLIANCES_NOT_HELD,
                    **(
                        {
                            "day_kw": own[0],
                            "day_note": None,
                            "day_basis": FACILITY_DAY_BASIS,
                        }
                        if (own := (computed or {}).get(str(f.get("id")))) is not None
                        else {
                            "day_kw": None,
                            "day_note": "not held per facility: this run keeps each kind's "
                            "day, not each facility's",
                        }
                    ),
                    "shape_source": facility_shape_source(
                        {"profile": own[1], "profile_source": (load_shapes or {}).get("source")}
                        if not own[1].startswith("placeholder:")
                        else {"profile": own[1], "profile_source": None}
                    )
                    if own is not None
                    else next(iter(mine.values()))
                    if len(mine) == 1
                    else {
                        "measured": False,
                        # the kind's shapes' common tag, or none where they differ
                        "tag": common_tag(mine.values()),
                        "words": "one of its kind's shapes",
                        "note": "the kind's shapes are listed with the kind",
                    },
                }
            )
    if computed:
        # each kind's remaining buildings: its day less its listed and pinned facilities'
        for k in kinds:
            kind_day: Any = k["day_kw"]
            if kind_day is None:
                continue
            mine_days: list[Any] = [
                f["day_kw"]
                for f in facilities
                if f.get("kind") == k["kind"] and f.get("day_kw") is not None
            ]
            rest = [
                max(0.0, round(float(v) - sum(float(d[h]) for d in mine_days), 6))
                for h, v in enumerate(kind_day)
            ]
            k["others"] = {
                "day_kw": rest,
                "kwh_day": round(sum(rest), 3),
                "note": OTHERS_NOTE,
            }
    count = bundle.get("public_facilities")
    counted = int(count) if isinstance(count, int | float) else len(facilities)
    energy = bundle.get("public_kwh_day") or {}
    return {
        "held": bool(kinds or facilities),
        "line": PUBLIC_LINE,
        "count": counted,
        "kinds": kinds,
        "facilities": facilities,
        "facilities_note": None
        if len(facilities) >= counted
        else f"{len(facilities)} of the {counted} public buildings are listed with their own "
        "energy; the others are counted in their kind's day",
        "energy_note": energy.get("note"),
        "note": None if kinds or facilities else "this run counts no public facility",
    }


def document(
    end_uses: Mapping[str, Any] | None,
    block3: Mapping[str, Any] | None,
    block4: Mapping[str, Any] | None,
    cases: Mapping[str, Any] | None,
    cat: Any,
    v0_csv: str | None,
    year: int = 5,
    small_shares: Mapping[str, float] | None = None,
    facility_records: Sequence[Mapping[str, Any]] | None = None,
    computed_days: Mapping[str, tuple[list[float], str]] | None = None,
) -> dict[str, Any]:
    """The whole answer. `facility_records` are block 3's facility records as the facility
    route serves them (no building id once the release is protected)."""
    bundles = (block3 or {}).get("bundles") or {}
    bundle: Mapping[str, Any] = bundles.get("central") or next(iter(bundles.values()), {})
    load_shapes = (block3 or {}).get("load_shapes")
    held_days = sorted((bundle.get("daily_by_class_kw") or {}).keys())
    day_year = f"year{year}"
    return {
        "stored": block3 is not None,
        "year": year,
        "days_held_for": [int(y.removeprefix("year")) for y in held_days],
        "households": households(end_uses, bundle, load_shapes, day_year, held_days),
        "productive": productive(cases, block4, cat, v0_csv, str(year), small_shares),
        "public": public(facility_records, bundle, load_shapes, day_year, computed_days),
    }
