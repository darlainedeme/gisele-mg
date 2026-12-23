"""Find sites through the API: the regions of a country's settlement table, the screened and ranked
settlements of a region with each row's reasons, the same rows as a CSV, and a study's time and
compute estimate.

Reads the table `scripts/find_sites_table.py` built (`gisele.data.find_sites`); the screens
and the ranking are `gisele.core.screen`'s. Nothing here starts a study or a run: "Run a
study here" opens the existing new-study flow, which starts nothing until the user's Run.
"""

from __future__ import annotations

import csv
import io
import statistics
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from gisele.api import rwi_credit
from gisele.core import screen as cs
from gisele.data import find_sites as fs
from gisele.data import find_sites_communities as fc
from gisele.data import risks
from gisele.data.storage import ObjectStore, StoreError

MAX_ROWS = 500  # rows a page asks for at once; the CSV carries every passing row
# the case-study countries by name, for "settlements in Mozambique" with no province picked
COUNTRY_NAMES = {
    "MOZ": "Mozambique",
    "UGA": "Uganda",
    "KEN": "Kenya",
    "RWA": "Rwanda",
    "NGA": "Nigeria",
}

# the columns a row shows, in the order of the table on the page and the CSV
VALUE_COLUMNS: tuple[tuple[str, str, str | None], ...] = (
    ("num_buildings", "Buildings", "buildings"),
    ("population", "Population", "people"),
    ("density", "Buildings per km²", "per km²"),
    ("mv_km", "Nearest medium-voltage line", "km"),
    ("hv_km", "Nearest high-voltage line", "km"),
    ("substation_km", "Nearest substation", "km"),
    ("planned_km", "Nearest planned line", "km"),
    ("radiance", "Night light", "nW/cm²/sr"),
    ("lit_share", "Buildings lit in 2020", "share"),
    ("served_share", "Buildings served by a mapped line", "share"),
    ("protected_share", "Share in a protected area", "share"),
    ("flood_share", "Share in the 100-year flood", "share"),
    ("cropland_near_water", "Cropland near a river that flows all year", "share"),
    ("tt_town_h", "Travel time to a town of 10,000", "hours"),
    ("road_km", "Nearest road", "km"),
    ("health_n", "Health posts within 5 km", "count"),
    ("school_n", "Schools within 5 km", "count"),
    ("growth_pp", "Built-up growth 2010 to 2020", "points"),
)
SOURCE_COLUMNS = ("mv_source", "hv_source", "substation_source")


# a country code: three letters, checked before any read of the store, so a caller's string never
# becomes a store key or a memo entry
ISO3_PATTERN = "^[A-Za-z]{3}$"


# what a row can be (`gisele.data.find_sites_communities.UNITS`)
Unit = Literal["communities-500m", "communities-1000m", "outlines"]


class BadRequest(ValueError):
    """A request the route answers 422 to; the message says why."""


class Query(BaseModel):
    """A Find sites request: the region, a preset or none, the user's edits over it (the
    shape of `gisele.core.screen.as_dict`), and the page of rows wanted."""

    iso3: str = Field(default="MOZ", pattern=ISO3_PATTERN)
    # what a row is: a community merged within 500 m (the default, where built) or 1,000 m,
    # or the atlas's outline as it is (`gisele.data.find_sites_communities`)
    unit: Unit | None = None
    admin1: str | None = None
    admin2: str | None = None
    preset: str | None = None
    settings: dict[str, Any] | None = None
    limit: int = 100
    offset: int = 0


def units_built(private: Any, iso3: str) -> list[str]:
    """The units a country's rows can be read as, the default first: each community table
    built, then the atlas's outlines (the settlement table, which every country with a
    table has)."""
    return [
        u
        for u in fc.UNITS
        if u == fc.OUTLINES or fs.load(private, iso3, fc.table_unit(u)) is not None
    ]


def unit_words(unit: str) -> str:
    """What a row is, in plain words."""
    d = fc.distance_of(unit)
    if d is None:
        return "settlement outlines as the atlas draws them, unmerged"
    return (
        f"communities: the atlas's outlines within {d:,} m of a larger outline's edge, "
        "merged into one"
    )


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def _str(v: Any) -> str | None:
    return None if v is None or str(v) in ("", "None", "nan") else str(v)


def _plain(name: str) -> str:
    """A name compared without case or accents ("Zambézia" and "Zambezia" are one)."""
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold().strip()


def own_provinces(public: ObjectStore | None, iso3: str) -> tuple[frozenset[str], str] | None:
    """The country's own province names, geoBoundaries' gbOpen admin 1 as mirrored for the
    ranks (`gisele.data.boundaries`), with the mirror's version; None where none is
    mirrored or the mirror can't be read, so the picker lists the table's names as before.

    Why: the settlement atlas files a few settlements near a border under this country but names the
    neighbour's regions for them (Mozambique's table holds 22 named for Malawi's "Central Region"
    and "Southern Region")."""
    from gisele.data import boundaries

    try:
        adm = boundaries.load(public, iso3)
    except (StoreError, OSError, ValueError):
        return None
    if adm is None:
        return None
    table, entry = adm
    names = frozenset(
        str(n)
        for lv, n in zip(
            table.column("level").to_pylist(), table.column("name").to_pylist(), strict=True
        )
        if lv == "admin1" and n
    )
    return (names, entry.version) if names else None


def province_lists(
    loaded: fs.Loaded, own: Collection[str] | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The provinces and their districts, as the settlement table names them, with how many
    settlements each holds, in alphabetical order; and those left out of the picker. With
    `own`, the country's own province names, a province the table names that is not one of
    them is left out: its settlements stay in the country-wide view only."""
    a1 = loaded.columns["admin_cgaz_1"]
    a2 = loaded.columns["admin_cgaz_2"]
    out: dict[str, dict[str, int]] = {}
    for p, d in zip(a1, a2, strict=True):
        p_, d_ = _str(p), _str(d)
        if p_ is None:
            continue
        districts = out.setdefault(p_, {})
        if d_ is not None:
            districts[d_] = districts.get(d_, 0) + 1
    rows: list[dict[str, Any]] = [
        {
            "name": p,
            "count": int(sum(d.values())),
            "districts": [{"name": k, "count": v} for k, v in sorted(d.items())],
        }
        for p, d in sorted(out.items())
    ]
    if own is None:
        return rows, []
    known = {_plain(n) for n in own}
    return (
        [r for r in rows if _plain(r["name"]) in known],
        [r for r in rows if _plain(r["name"]) not in known],
    )


def regions(loaded: fs.Loaded, own: Collection[str] | None = None) -> list[dict[str, Any]]:
    """The provinces the picker lists (`province_lists`)."""
    return province_lists(loaded, own)[0]


def region_mask(loaded: fs.Loaded, admin1: str | None, admin2: str | None) -> np.ndarray:
    a1 = np.asarray([_str(x) for x in loaded.columns["admin_cgaz_1"]], dtype=object)
    a2 = np.asarray([_str(x) for x in loaded.columns["admin_cgaz_2"]], dtype=object)
    m = np.ones(len(a1), dtype=bool)
    if admin1:
        m &= a1 == admin1
        if not m.any():
            raise BadRequest(f"no province named {admin1!r} in the table")
    if admin2:
        m &= a2 == admin2
        if not m.any():
            raise BadRequest(f"no district named {admin2!r} in {admin1 or 'the table'}")
    return m


def settings_of(body: Mapping[str, Any]) -> cs.Settings:
    preset = body.get("preset")
    base = None
    if preset:
        if preset not in cs.PRESET_BY_KEY:
            raise BadRequest(f"no preset {preset!r}")
        base = cs.preset(str(preset))
    return cs.settings_from(body.get("settings"), base)


def _row(loaded: fs.Loaded, i: int, res: cs.Result, s: cs.Settings, rank: int) -> dict[str, Any]:
    c = loaded.columns
    raw = {k: v[i] for k, v in c.items()}
    members = (
        [m for m in str(c["member_ids"][i]).split(";") if m]
        if "member_ids" in c
        else [str(c["geohash"][i])]
    )
    return {
        "rank": rank,
        "dre_id": str(c["geohash"][i]),
        "members": len(members),
        "member_ids": members,
        # each member's name, in the ids' order ("" where the atlas names none)
        "member_names": (
            str(c["member_names"][i]).split("|")
            if "member_names" in c and c["member_names"][i] is not None
            else [_str(c["village_name"][i]) or ""]
        ),
        "name": _str(c["village_name"][i]),
        "admin1": _str(c["admin_cgaz_1"][i]),
        "admin2": _str(c["admin_cgaz_2"][i]),
        "admin3": _str(c["admin3"][i]) if "admin3" in c else None,
        "lon": _num(c["lon"][i]),
        "lat": _num(c["lat"][i]),
        "score": _num(res.score[i]),
        "terms": {k: _num(v[i]) for k, v in res.terms.items()},
        "wealth_pct": _num(res.wealth_pct[i]),
        "rwi": _num(c["rwi"][i]) if "rwi" in c else None,
        "values": {k: _num(c[k][i]) for k, _l, _u in VALUE_COLUMNS if k in c},
        "sources": {k: _str(c[k][i]) for k in SOURCE_COLUMNS if k in c},
        "radiance_year": _num(c["radiance_year"][i]) if "radiance_year" in c else None,
        "reasons": cs.reasons(raw, s),
    }


# the JRC flood layer's credit, the change the app makes to it named (CC BY 4.0: credit given and
# changes indicated)
JRC_CREDIT = (
    "Flood hazard map of the World, 100-year return period: European Commission, Joint "
    "Research Centre (2016), Dottori et al. CC BY 4.0. Clipped and summarised by GISEle-L."
)
JRC = "jrc-flood-rp100"
RWI = "meta-relative-wealth-index"


def _any_value(column: Any) -> bool:
    return column is not None and bool(np.isfinite(np.asarray(column, dtype=float)).any())


def served_sources(
    loaded: fs.Loaded, public: ObjectStore | None, iso3: str
) -> list[dict[str, Any]]:
    """The table's sources with the two it uses but never listed: the JRC flood layer, whose mirror
    sits in the risks catalogue, and Meta's wealth index, which reaches the table through the
    atlas's mean. Added when served, so no table is rebuilt; a dataset the table lists is never
    doubled."""
    rows = list(loaded.sources)
    have = {str(r.get("dataset")) for r in rows}
    if JRC not in have and _any_value(loaded.columns.get("flood_share")):
        entry = risks.risks_catalogue(public).current(JRC, iso3)
        rows.append(
            {
                "dataset": JRC,
                "version": entry.version if entry is not None else "as mirrored",
                "licence": "CC-BY-4.0",
                "attribution": JRC_CREDIT,
            }
        )
    if RWI not in have and _any_value(loaded.columns.get("rwi")):
        rows.append(
            {
                "dataset": RWI,
                "version": "through the settlement atlas's mean index",
                "licence": "CC BY-NC 4.0",
                "attribution": rwi_credit.CREDIT,
            }
        )
    return rows


def find(
    loaded: fs.Loaded,
    iso3: str,
    body: Mapping[str, Any],
    sources: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[dict[str, Any], cs.Result, cs.Settings, np.ndarray]:
    """The screened, ranked settlements of a region, best first, with the counts each screen
    removed, and the settings as applied (a preset's, with the user's edits over it). `sources`
    is the list served (`served_sources`); the table's own without one."""
    admin1, admin2 = _str(body.get("admin1")), _str(body.get("admin2"))
    region = region_mask(loaded, admin1, admin2)
    s = settings_of(body)
    res = cs.screen(loaded.columns, region, s)
    try:
        limit = int(body.get("limit") or 100)
        offset = int(body.get("offset") or 0)
    except (TypeError, ValueError):
        raise BadRequest("limit and offset are whole numbers") from None
    limit = max(1, min(limit, MAX_ROWS))
    offset = max(0, offset)
    page = res.order[offset : offset + limit]
    where = admin2 or admin1 or COUNTRY_NAMES.get(iso3, iso3)
    unit = str(body.get("unit") or fc.OUTLINES)
    out = {
        "iso3": iso3,
        "unit": unit,
        "unit_words": unit_words(unit),
        "version": loaded.version,
        "region": {"admin1": admin1, "admin2": admin2, "name": where, "count": res.region_n},
        "passed": len(res.order),
        "removed": res.failed,
        "near_line": res.near_line,
        "settings": cs.as_dict(s),
        "rows": [_row(loaded, int(i), res, s, offset + k + 1) for k, i in enumerate(page)],
        "notes": _notes(body, res, unit),
        "sources": list(sources) if sources is not None else loaded.sources,
    }
    return out, res, s, region


def _notes(body: Mapping[str, Any], res: cs.Result, unit: str = fc.OUTLINES) -> list[str]:
    notes: list[str] = []
    preset = body.get("preset")
    if preset and preset in cs.PRESET_BY_KEY:
        notes.extend(cs.PRESET_BY_KEY[str(preset)].notes)
    d = fc.distance_of(unit)
    if d is not None:
        notes.append(
            f"Each row is a community: the outline with the most buildings and every outline "
            f"within {d:,} m of its edge. Buildings and people are summed, distances are the "
            "nearest member's, shares are weighted by buildings, and density is over the "
            "community's whole footprint."
        )
    things = "settlements" if d is None else "communities"
    if res.near_line:
        notes.append(
            f"{res.near_line:,} {things} in this region are dark at night but within the "
            "medium-voltage distance of a line: dark, but near a line, so not counted as "
            "likely unserved."
        )
    return notes


CSV_COLUMNS: tuple[tuple[str, str], ...] = (
    ("rank", "rank"),
    ("dre_id", "settlement id (DRE Atlas geohash)"),
    ("name", "name"),
    ("admin1", "province"),
    ("admin2", "district"),
    ("admin3", "posto"),
    ("lon", "longitude"),
    ("lat", "latitude"),
    ("score", "score (0 to 100)"),
)


def to_csv(
    loaded: fs.Loaded,
    iso3: str,
    body: Mapping[str, Any],
    sources: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """Every passing row of the region, best first, as CSV. The first lines, each starting with "#",
    state the table's version, its sources and the wealth index's credit (the file carries the index
    with its non-commercial licence stated in it; with its two links)."""
    head, res, s, _region = find(loaded, iso3, {**body, "limit": MAX_ROWS}, sources)
    rows = [_row(loaded, int(i), res, s, k + 1) for k, i in enumerate(res.order)]
    buf = io.StringIO()
    buf.write(f"# Find sites, {iso3}, {head['region']['name']}: screening only, no study run\n")
    buf.write(f"# rows: {unit_words(head['unit'])}\n")
    buf.write(f"# table version: {loaded.version}\n")
    for src in head["sources"]:
        buf.write(
            f"# source: {src.get('dataset')} {src.get('version')}"
            f" ({src.get('licence') or 'licence as published'})\n"
        )
        if src.get("dataset") == JRC:
            # CC BY asks for the credit, and for the changes to be named
            buf.write(f"# flood layer: {src.get('attribution') or JRC_CREDIT}\n")
    buf.write(f"# wealth, a column only that ranks and filters nothing: {rwi_credit.FILE_LINE}\n")
    w = csv.writer(buf, lineterminator="\n")
    term_keys = [t.key for t in cs.TERMS]
    w.writerow(
        [label for _k, label in CSV_COLUMNS]
        + [f"{cs.TERM_BY_KEY[t].label} (0 to 100)" for t in term_keys]
        + [f"{label} ({unit})" if unit else label for _k, label, unit in VALUE_COLUMNS]
        + [f"{k.removesuffix('_source')} distance source" for k in SOURCE_COLUMNS]
        + ["relative wealth index", "wealth percentile in the region", "why it passed"]
        + ["outlines in the row", "member settlement ids (DRE Atlas geohash)"]
    )
    for r in rows:
        w.writerow(
            [r[k] for k, _l in CSV_COLUMNS]
            + [r["terms"].get(t) for t in term_keys]
            + [r["values"].get(k) for k, _l, _u in VALUE_COLUMNS]
            + [
                cs.SOURCE_WORDS.get(str(r["sources"].get(k)), r["sources"].get(k))
                for k in SOURCE_COLUMNS
            ]
            + [r["rwi"], r["wealth_pct"], " | ".join(r["reasons"])]
            + [r["members"], ";".join(r["member_ids"])]
        )
    return buf.getvalue()


def area_of(loaded: fs.Loaded, row: int) -> float | None:
    """A settlement's outline area, km2, or a community's members' outlines together; None
    where the table has none."""
    return _num(loaded.columns["area_km2"][row]) if "area_km2" in loaded.columns else None


def row_of(loaded: fs.Loaded, dre_id: str) -> int | None:
    hit = np.flatnonzero(loaded.columns["geohash"] == dre_id)
    return int(hit[0]) if len(hit) else None


def estimate(area_km2: float | None, samples: Sequence[int], any_size: bool) -> dict[str, Any]:
    """A study's time from past studies' wall time (their first step's
    start to their last step's finish, in ms): an estimate, never a
    promise."""
    if not samples:
        return {
            "status": "unavailable",
            "note": "no finished study to estimate from yet",
            "area_km2": area_km2,
        }
    secs = statistics.median(samples) / 1000.0
    return {
        "status": "estimate",
        "minutes": round(secs / 60.0, 1),
        "samples": len(samples),
        "area_km2": area_km2,
        "basis": (
            f"the median wall time of {len(samples)} recent studies"
            + (" of any size" if any_size else " on sites of half to twice this area")
            + "; an estimate"
        ),
    }
