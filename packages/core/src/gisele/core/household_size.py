"""One household size for blocks 2, 3 and 4.

Before this, block 2 counted people at the country table's persons per household (4.4 for
Mozambique), block 3 read household consumption at the DHS 2022-23 province mean (5.0 in
Cabo Delgado) and productive use v2 read its catalogue's 4.4. Now block 2 resolves one size
for the site and records it in its output, and blocks 3 and 4 read that record, so the three
use the same number.

The resolver, under the Study options switch `block2.household_size_source`:

- "census", the default: the census lookup, finest cell first. The site's district with the
  requested residence; the district, all residences (flagged `residence_basis` "all"); the
  province with the residence; the country with the residence; the country, all residences.
  Mozambique's census by district has no residence split, so a Mozambican site resolves at
  its district, all residences.
- "dhs_2022_23", a named sensitivity: the DHS 2022-23 mean of the site's province, else of
  its residence, else the country's (the read block 3 made before this change).

A user's edit of the country table's persons per household (`country.persons_per_household`)
comes first under either value. Where neither the census nor the survey has the country, the
record says so (`own`) and each block keeps its own value: block 2 the country table's,
block 3 the DHS read, block 4 its catalogue's.

The requested residence is the site card's stratum: rural for a rural site, urban for an
urban centre or cluster, none (all residences) when the stratum is unknown.

Pure: the data layer hands over the census as cells (`gisele.data.household_size`), the
survey as `gisele.core.wealth.HouseholdSize`.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict

from gisele.core.canonical import SIGNIFICANT_DIGITS
from gisele.core.params import param
from gisele.core.types import Tag

CENSUS = "census"
DHS = "dhs_2022_23"
LABEL = "Household size"
SOURCES: dict[str, str] = {
    CENSUS: "Census by district (INE 2017): the district, then the province, then the country",
    DHS: "DHS 2022-23 by province, a sensitivity",
}

PARAMS = {
    "household_size_source": param(
        CENSUS,
        None,
        "one persons per household for blocks 2, 3 and 4. The census lookup, the default: the "
        "2017 census's private-dwelling population over its households in the site's district "
        "with the site's residence, else the district for all residences (residence_basis all), "
        "else the province with the residence, else the country with the residence, else the "
        "country. dhs_2022_23, a named sensitivity: the DHS 2022-23 mean of the site's "
        "province. Where neither covers the country, each block keeps its own value",
        choices=tuple(SOURCES.items()),
    ),
}

DISTRICT, PROVINCE, COUNTRY = "district", "province", "country"
RURAL, URBAN, ALL = "rural", "urban", "all"
LEVELS = (DISTRICT, PROVINCE, COUNTRY)


def switch(value: Any) -> tuple[str, str | None]:
    """The source to use and, for a value that is neither, why the default stands."""
    v = str(value).strip().lower()
    if v in SOURCES:
        return v, None
    return CENSUS, f"unknown household size source {value!r}: the census lookup used"


def residence_of(stratum: str | None) -> str | None:
    """The residence a site asks for: its stratum on the site card (rural, or an urban centre
    or cluster), None when the stratum is unknown."""
    if not stratum or stratum in ("unknown", "water"):
        return None
    return RURAL if stratum == RURAL else URBAN


def plain(name: str | None) -> str:
    """A place name for matching: no accents, lower case, no "distrito de" or "cidade de" or
    "provincia de", letters and digits only."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    for pre in ("distrito municipal de ", "distrito de ", "distrito da ", "provincia de "):
        s = s.replace(pre, "")
    s = re.sub(r"^cidade d[ae] ", "", s)
    s = s.replace(" province", "")
    return re.sub(r"[^a-z0-9]", "", s)


@dataclass(frozen=True)
class Cell:
    """One census cell: a district, a province or the country, for one residence (rural,
    urban or all), with its households and the persons in them."""

    level: str
    key: str  # a district's name, a province's code, the country's iso3
    name: str  # what the record calls it
    province: str  # the province's code ("" for the country)
    residence: str
    households: float
    persons: float

    @property
    def mean(self) -> float:
        """Persons per household, at the precision every stored output keeps (9 significant
        digits), so block 2's figure and the one blocks 3 and 4 read back from its output are
        the same number."""
        return float(f"{self.persons / self.households:.{SIGNIFICANT_DIGITS}g}")


@dataclass(frozen=True)
class Census:
    """A country's census cells, by district, province and country, and the names its
    provinces go by on the site card (Overture's regions), by plain name."""

    iso3: str
    label: str  # "INE 2017 census"
    year: int
    cells: tuple[Cell, ...]
    citation: str
    sources: tuple[str, ...] = ()
    province_codes: Mapping[str, str] = field(default_factory=dict)

    def find(self, level: str, key: str, residence: str) -> Cell | None:
        for c in self.cells:
            hit = c.level == level and c.key == key and c.residence == residence
            if hit and c.households > 0 and c.persons > 0:
                return c
        return None

    def district(self, name: str | None, province: str | None) -> Cell | None:
        """The site's district by plain name, in its province when that is known."""
        want = plain(name)
        if not want:
            return None
        for c in self.cells:
            in_province = province is None or c.province == province
            if c.level == DISTRICT and plain(c.key) == want and in_province:
                return c
        return None


class PersonsPerHousehold(BaseModel):
    """The one household size a run uses, with where it comes from: block 2 records it, and
    blocks 3 and 4 read the record."""

    model_config = ConfigDict(frozen=True)

    value: float
    tag: Tag
    switch: str  # the source asked for: census or dhs_2022_23
    basis: str  # census, survey, user, or own (the block's own value)
    level: str  # district, province, country, user, or the block's own source
    area: str  # the cell's name: "Funhalouro", "Inhambane", "Mozambique"
    residence_basis: str | None  # the residence the value is for: rural, urban or all
    requested_residence: str | None  # the site's, from its stratum
    source: str
    sources: tuple[str, ...] = ()
    note: str = ""
    problems: tuple[str, ...] = ()

    @property
    def own(self) -> bool:
        """No census, survey or edit gives a size here: each block keeps its own."""
        return self.basis == "own"

    def describe(self) -> str:
        return f"{self.area} ({self.level}), {self.source}"


def from_census(
    census: Census, district: str | None, province: str | None, residence: str | None
) -> PersonsPerHousehold | None:
    """The census lookup: the district with the requested residence, the district for all
    residences (flagged), the province with the residence, the country with the residence,
    the country for all residences. None where no cell has households. `province` is the
    site card's name for it, `district` the card's district."""
    want = residence if residence in (RURAL, URBAN) else ALL
    code = census.province_codes.get(plain(province)) if province else None
    d = census.district(district, code)
    if code is None and d is not None:
        code = d.province
    rungs: list[tuple[str, str | None, str]] = []
    if d is not None:
        if want != ALL:
            rungs.append((DISTRICT, d.key, want))
        rungs.append((DISTRICT, d.key, ALL))
    rungs.append((PROVINCE, code, want))
    if want != ALL:
        rungs.append((COUNTRY, census.iso3, want))
    rungs.append((COUNTRY, census.iso3, ALL))
    for level, key, res in rungs:
        if key is None:
            continue
        c = census.find(level, key, res)
        if c is None:
            continue
        flag = (
            f"; residence_basis all: the {level}'s census has no {want} split, so the "
            "figure is for all its households"
            if res == ALL and want != ALL
            else ""
        )
        missed = "" if level == DISTRICT else _missed(district, d, level)
        return PersonsPerHousehold(
            value=c.mean,
            tag=Tag.MEASURED if level == DISTRICT else Tag.PROXY,
            switch=CENSUS,
            basis="census",
            level=level,
            area=c.name,
            residence_basis=res,
            requested_residence=residence,
            source=f"{census.label}: {c.persons:,.0f} persons in private dwellings over "
            f"{c.households:,.0f} households",
            sources=census.sources,
            note=f"{census.label}, {c.name} ({level}, {_res_words(res)}){flag}{missed}. "
            f"{census.citation}",
        )
    return None


def _res_words(res: str) -> str:
    return "all residences" if res == ALL else f"{res} households"


def _missed(name: str | None, d: Cell | None, level: str) -> str:
    if d is not None:
        return ""
    if name:
        return f"; the site's district, {name}, is not among the census's districts"
    return "; the site card names no district"


def from_survey(
    survey: Any, residence: str | None, sources: tuple[str, ...] = ()
) -> PersonsPerHousehold:
    """The DHS 2022-23 mean the data layer picked for the site (its province, else its
    residence, else the country's): `gisele.core.wealth.HouseholdSize`."""
    label = str(survey.label)
    if label.lower() in (RURAL, URBAN):
        level, res = COUNTRY, label.lower()
    elif label.lower() in ("total", "national"):
        level, res = COUNTRY, ALL
    else:
        level, res = PROVINCE, ALL
    return PersonsPerHousehold(
        value=float(survey.mean),
        tag=Tag.PROXY,
        switch=DHS,
        basis="survey",
        level=level,
        area=label,
        residence_basis=res,
        requested_residence=residence,
        source=str(survey.source),
        sources=sources,
        note=f"{survey.source}, {label}: the named sensitivity dhs_2022_23",
    )


def resolve(
    source: Any,
    census: Census | None,
    survey: Any,
    district: str | None,
    province: str | None,
    residence: str | None,
    edit: tuple[float, Tag] | None = None,
    survey_sources: tuple[str, ...] = (),
) -> PersonsPerHousehold | None:
    """The one size: the user's edit of the country table's value, else the switch's source.
    None where that source does not cover the site's country (each block keeps its own)."""
    chosen, problem = switch(source)
    problems = (problem,) if problem else ()
    if edit is not None:
        value, tag = edit
        return PersonsPerHousehold(
            value=float(value),
            tag=tag,
            switch=chosen,
            basis="user",
            level="user",
            area="the country table's row, edited",
            residence_basis=None,
            requested_residence=residence,
            source="entered by the user (country.persons_per_household)",
            note="the user's edit of the country table's row, used by blocks 2, 3 and 4 in place "
            "of the " + ("census lookup" if chosen == CENSUS else "DHS 2022-23"),
            problems=problems,
        )
    got: PersonsPerHousehold | None = None
    if chosen == CENSUS and census is not None:
        got = from_census(census, district, province, residence)
    elif chosen == DHS and survey is not None:
        got = from_survey(survey, residence, survey_sources)
    if got is not None and problems:
        got = got.model_copy(update={"problems": problems})
    return got


def own(value: float, source: str, chosen: Any, residence: str | None) -> PersonsPerHousehold:
    """Block 2's own value where the switch's source has no figure for the country: the
    country table's (blocks 3 and 4 then keep theirs)."""
    sw, problem = switch(chosen)
    return PersonsPerHousehold(
        value=float(value),
        tag=Tag.DEFAULT,
        switch=sw,
        basis="own",
        level="country table",
        area="the country table",
        residence_basis=None,
        requested_residence=residence,
        source=source,
        note=f"no {'census' if sw == CENSUS else 'DHS 2022-23'} household size for this "
        f"country: block 2 counts {float(value):g} persons per household ({source}), block 3 "
        "keeps the DHS read where the survey has the country and block 4 its catalogue's",
        problems=(problem,) if problem else (),
    )


def used(record: Mapping[str, Any] | None) -> PersonsPerHousehold | None:
    """The size block 2 recorded, for blocks 3 and 4: None where there is no record or the record is
    block 2's own value."""
    if not record:
        return None
    size = PersonsPerHousehold.model_validate(dict(record))
    return None if size.own else size


def usable_size(raw: Any) -> float | None:
    """A persons per household the consumption read may use: a finite number above zero, else None.
    NaN, infinity, zero, a negative, a blank or text never pass: a default's tag never makes a
    non-finite figure valid."""
    if raw is None or isinstance(raw, bool) or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def own_of(record: Mapping[str, Any] | None, basis: str | None) -> PersonsPerHousehold | None:
    """Block 2's own value, the country table's, where no census or survey covers the country: block
    3's consumption read only, and only where the survey has no row either. `basis` is the country
    table's note on its figure, named in the record's source. None otherwise, and never another
    country's size: the record is the site's own country's row."""
    if not record:
        return None
    size = PersonsPerHousehold.model_validate(dict(record))
    if not size.own or usable_size(size.value) is None:
        return None
    words = f"the country table's persons per household for the site's country: {basis}"
    return size.model_copy(update={"source": words if basis else size.source})
