"""Block 1's Country and region rows from the country table's snapshot: the share with electricity,
the population and the regulator of the site's country, and its province's figures where the
snapshot has the province.

Every row keeps its own citation. The indicator's label names the area and the measure, then, after
a colon, the year as its series dates it; the value's unit is the series' denominator ("% of
people", "% of households"), and its sources carry the country table's version and the row's source
with its URL. The series' name is not written here: a page reads it from the lexicon
(packages/web/src/content/lexicon.csv), whose rows take the snapshot's own series ids as their
internal names. The rows sit in their own section, `SECTION`. The series differ in what they count,
so each keeps its own key and none is mixed with another (the snapshot's notes): the World Bank's
SDG 7.1.1 estimate counts people in 2024, Statistics Norway and INE's analysis counts people in
2022, INE's household survey counts households in 2022, and the ministry's figure is administrative,
grid and off-grid together, in 2024.

Keys are `<level>.<measure>[_rural].<series>`, with `level` country or province and the
series the snapshot's own id (`sdg_7_1_1`, `ine_ssb_sdg_7_1_1`, ...); the regulator is
`country.regulator` (and Tanzania's Zanzibar authority `country.regulator.zanzibar`). A figure
the source does not give (not found, or not applicable, as Maputo City's rural share) is an
unavailable row that says which, and why.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from gisele.core.types import Tag, Value

# the snapshot's series block 1 shows, by their own ids: each is a row of the lexicon, which
# names it for a reader
SERIES = (
    "sdg_7_1_1",
    "ine_ssb_sdg_7_1_1",
    "ine_any_connection",
    "ine_grid_only",
    "mireme_administrative",
    "un_wpp",
    "ine_projection",
    "ine_rural_projection",
)
MEASURE = {"electricity_access": "access_share", "population": "population"}
# what a series measures, where it is not the share of people with electricity
WHAT = {
    "ine_any_connection": "households with any connection",
    "ine_grid_only": "households on the grid",
    "mireme_administrative": "access to electricity, administrative",
}
SECTION = "3.0 Country and region"
# statuses whose cell is blank in the source, and how the row says so
BLANK = {"not_applicable": "Not applicable", "not_found": "Not found"}
APPROX = "approximate_chart_reading"

# Overture names two of Mozambique's regions apart from the snapshot's areas
ALIASES = {"cidade de maputo": "maputo city", "maputo": "maputo province"}


@dataclass(frozen=True)
class Row:
    key: str
    label: str
    value: Value


def _plain(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().strip()
    return " ".join(s.split())


def province_area(rows: Sequence[Mapping[str, str]], province: str | None) -> str | None:
    """The snapshot's area id of the site's province (its name on the site card, Overture's
    region name), or None where the snapshot does not have it."""
    if not province:
        return None
    name = _plain(province)
    name = ALIASES.get(name, name)
    for r in rows:
        if r["geo_level"] == "province" and _plain(r["area"]) == name:
            return r["area_id"]
    return None


def key_of(r: Mapping[str, str]) -> str | None:
    """The row's indicator key, or None for a row block 1 does not show."""
    if r["metric"] == "electricity_regulator":
        if r["geo_level"] != "country":
            return None
        if r["variant"] == "principal":
            return "country.regulator"
        return f"country.regulator.{r['variant']}"
    measure = MEASURE.get(r["metric"])
    if measure is None or r["variant"] not in SERIES:
        return None
    rural = "_rural" if r["residence"] == "rural" else ""
    return f"{r['geo_level']}.{measure}{rural}.{r['variant']}"


def _when(r: Mapping[str, str]) -> str:
    """The row's year as its series dates it: "2024", "2022", "mid-2025"."""
    return f"mid-{r['year']}" if r["period"].startswith("Mid-") else r["year"]


def _label(r: Mapping[str, str]) -> str:
    """The area and the measure, then after a colon the year as the series dates it ("Niassa,
    people with electricity: 2022"): the page prints it after the series' name from the
    lexicon. A regulator's names its source."""
    rural = ", rural" if r["residence"] == "rural" else ""
    if r["metric"] == "electricity_regulator":
        where = "" if r["variant"] == "principal" else f", {r['variant'].capitalize()}"
        return f"{r['area']}, electricity regulator{where}: {r['source']}, {r['year']}"
    if r["metric"] == "population":
        what = "population"
    else:
        what = WHAT.get(r["variant"], "people with electricity")
    approx = ", approx." if r["status"] == APPROX else ""
    return f"{r['area']}, {what}{rural}: {_when(r)}{approx}"


def _note(r: Mapping[str, str]) -> str:
    parts = [
        "Approx.: read from a plotted bar" if r["status"] == APPROX else "",
        f"{r['source']}, {r['source_locator']}" if r["source_locator"] else r["source"],
        r["notes"],
        f"cross-check: {r['crosscheck_url']}" if r["crosscheck_url"] else "",
    ]
    return "; ".join(p.rstrip(".") for p in parts if p)


def _value(r: Mapping[str, str], table_source: str) -> Value:
    unit = None if r["unit"] in ("", "name") else r["unit"]
    blank = BLANK.get(r["status"])
    if blank is not None:
        return Value.unavailable(f"{blank}: {r['notes']}" if r["notes"] else blank, unit=unit)
    raw = r["value"]
    val: float | int | str
    if r["metric"] == "electricity_regulator":
        val = raw
    elif r["metric"] == "population":
        val = int(float(raw))
    else:
        val = float(raw)
    cite = f"{r['source']} ({r['year']}): {r['source_url']}" if r["source_url"] else r["source"]
    return Value(value=val, unit=unit, tag=Tag.PROXY, sources=(table_source, cite), note=_note(r))


def rows(
    snapshot: Sequence[Mapping[str, str]], province: str | None, table_source: str
) -> list[Row]:
    """The site's country rows and its province's, in the snapshot's order. A province the
    snapshot does not have adds none."""
    area = province_area(snapshot, province)
    out: list[Row] = []
    for r in snapshot:
        if r["geo_level"] == "province" and r["area_id"] != area:
            continue
        key = key_of(r)
        if key is None:
            continue
        out.append(Row(key=key, label=_label(r), value=_value(r, table_source)))
    return out
