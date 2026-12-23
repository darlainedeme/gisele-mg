"""The planned grid's sources in plain words and with their year: for the run's `/grid-planned`
route and the map's tile entry. Read only by those routes, never by a step of a run, so no step's
cache key moves with these words."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from gisele.data.catalogue import CatalogueEntry
from gisele.data.grid_planned import CREDIT

# each source in plain words; a source with none listed keeps its id
NAMES: dict[str, str] = {
    "worldbank-africa-grid-20170906": "World Bank Africa grid map",
    "uga-energy-gis-working-group-2016": "Uganda energy sector GIS working group map",
    "ken-grid-expansion-nreca-2018": "Kenya grid expansion plan (NRECA)",
}


def name_of(source: object) -> str:
    return NAMES.get(str(source), str(source))


def source_year(source_date: object) -> int | None:
    """The year a source was published, from its date (YYYY-MM-DD)."""
    m = re.match(r"(\d{4})", str(source_date or ""))
    return int(m.group(1)) if m else None


def described(sources: Sequence[Any]) -> list[dict[str, Any]]:
    """An entry's sources, each with its plain name and year beside what the index holds."""
    return [
        {**s, "name": name_of(s.get("source")), "year": source_year(s.get("source_date"))}
        for s in sources
        if isinstance(s, dict)
    ]


def _giving(entry: CatalogueEntry) -> list[dict[str, Any]]:
    """The sources that gave a country's plan at least one line, in the entry's order."""
    return [
        s
        for s in entry.extra.get("sources") or []
        if isinstance(s, dict) and int(s.get("features") or 0) > 0
    ]


def years_of(entry: CatalogueEntry) -> list[int]:
    """The publication years of the sources that gave a country's plan a line, oldest first, for the
    layer's title (the year on the layer)."""
    return sorted({y for s in _giving(entry) if (y := source_year(s.get("source_date")))})


def credit_of(entry: CatalogueEntry) -> str:
    """The map's credit for a country's planned grid: each source that gave it a line, with
    its year, else the entry's own attribution (a source with no credit listed keeps its id,
    so nothing goes uncredited)."""
    credits = []
    for s in _giving(entry):
        credit = CREDIT.get(str(s.get("source")), str(s.get("source")))
        year = source_year(s.get("source_date"))
        credits.append(f"{credit}, {year}" if year else credit)
    return "; ".join(dict.fromkeys(credits)) or entry.attribution


def title_of(entry: CatalogueEntry | None) -> str:
    """The layer's title with the plan's year or years: "Planned grid, 2017"."""
    years = years_of(entry) if entry is not None else []
    if not years:
        return "Planned grid"
    span = str(years[0]) if len(years) == 1 else f"{years[0]} to {years[-1]}"
    return f"Planned grid, {span}"
