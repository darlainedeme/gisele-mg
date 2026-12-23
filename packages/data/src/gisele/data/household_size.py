"""The census cells the household size lookup reads: GISEle's own INE tables of Mozambique's 2017
census, the ones the homestead calibration reads (`gisele.data.homesteads.read_census`), as
`gisele.core.household_size.Census`.

- Each district: its private-dwelling population over its households, all residences
  (Quadros 7 and 52 give the district's households for all residences only).
- Each province: urban, rural and all residences (the province's urban and rural rows and
  its total).
- The country: the provinces' rows summed, urban, rural and all.

The site card names its province by Overture's region name; the national division areas
give each region's code (MZ-P for Cabo Delgado), which is how the census tables key the
provinces. The lookup itself is `gisele.core.household_size`'s.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable
from typing import Any

from gisele.core import household_size as hsz
from gisele.core.types import Artefact, Provenance, Status
from gisele.data import adapters
from gisele.data.adapters import DataContext

CENSUS_LABEL = "INE 2017 census"
CENSUS_YEAR = 2017
CITATION = (
    "This product was adapted from the Statistical Office of Mozambique's information, which "
    "is licensed under the National Institute of statistic's Open License Agreement. INE, IV "
    "RGPH 2017, Quadros 7 and 52"
)
RESIDENCE = {"urban": hsz.URBAN, "rural": hsz.RURAL, "total": hsz.ALL}


def _rows(
    table: adapters.TableAdapter, ctx: DataContext | None
) -> tuple[list[dict[str, str]], Provenance]:
    text, prov = table.text(ctx)
    return list(csv.DictReader(io.StringIO(text))), prov


def _regions(divisions: Any) -> dict[str, str]:
    """Each region's name by its code, from the national division areas."""
    if divisions is None or not len(divisions):
        return {}
    sub = divisions.column("subtype")
    names, regions = divisions.column("name"), divisions.column("region")
    out: dict[str, str] = {}
    for i in range(len(divisions)):
        if sub[i] == "region" and regions[i] and names[i]:
            out.setdefault(str(regions[i]), str(names[i]))
    return out


def census(
    ctx: DataContext | None, iso3: str, divisions: Callable[[], Any] | None = None
) -> Artefact[hsz.Census | None]:
    """The country's census cells, or unavailable where GISEle holds no census by district
    for it (every country but Mozambique). `divisions` gives the national division areas,
    read only for a country the census covers; without them a site's district is matched by
    its name alone (Mozambique's district names are unique)."""
    iso3 = (iso3 or "").upper()
    districts, prov_d = _rows(adapters.INE_DISTRICTS, ctx)
    mine = [r for r in districts if r["iso3"] == iso3]
    if not mine:
        return Artefact(
            payload=None,
            provenance=(),
            status=Status.UNAVAILABLE,
            note=f"no census households by district for {iso3 or 'this country'}",
        )
    provinces, prov_p = _rows(adapters.INE_PROVINCES, ctx)
    cells: list[hsz.Cell] = [
        hsz.Cell(
            level=hsz.DISTRICT,
            key=r["district"],
            name=r["district"],
            province=r["province_code"],
            residence=hsz.ALL,
            households=float(r["households_2017"]),
            persons=float(r["persons_private_2017"]),
        )
        for r in mine
    ]
    regions = _regions(divisions() if divisions is not None else None)
    totals: dict[str, list[float]] = {}
    for r in provinces:
        res = RESIDENCE.get(r["residence"])
        if r["iso3"] != iso3 or res is None:
            continue
        hh, pp = float(r["households_2017"] or 0), float(r["persons_private_2017"] or 0)
        cells.append(
            hsz.Cell(
                level=hsz.PROVINCE,
                key=r["province_code"],
                name=regions.get(r["province_code"], r["province_code"]),
                province=r["province_code"],
                residence=res,
                households=hh,
                persons=pp,
            )
        )
        t = totals.setdefault(res, [0.0, 0.0])
        t[0] += hh
        t[1] += pp
    for res, (hh, pp) in sorted(totals.items()):
        cells.append(hsz.Cell(hsz.COUNTRY, iso3, iso3, "", res, hh, pp))
    prov = (prov_d, prov_p)
    return Artefact(
        payload=hsz.Census(
            iso3=iso3,
            label=CENSUS_LABEL,
            year=CENSUS_YEAR,
            cells=tuple(cells),
            citation=CITATION,
            sources=tuple(f"{p.dataset_id}@{p.version}" for p in prov),
            province_codes={hsz.plain(name): code for code, name in regions.items()},
        ),
        provenance=prov,
    )
