"""The census cells of the household size lookup, from GISEle's own INE tables: every district,
every province by residence and the country, and the lookup on them."""

from __future__ import annotations

import csv
import io

import numpy as np
import pytest
import shapely

from gisele.core import household_size as hsz
from gisele.core.types import FeatureSet, Tag
from gisele.data import adapters
from gisele.data import household_size as hsd

CHIGUBO = round(22008 / 4178, 8)  # persons per household, the 2017 census


def _divisions() -> FeatureSet:
    """Two of Mozambique's regions as Overture names them, with their codes."""
    box = shapely.box(0, 0, 1, 1)
    return FeatureSet(
        geometry=np.array([box, box, box], dtype=object),
        columns={
            "subtype": np.array(["country", "region", "region"], dtype=object),
            "name": np.array(["Moçambique", "Cabo Delgado", "Inhambane"], dtype=object),
            "region": np.array([None, "MZ-P", "MZ-I"], dtype=object),
        },
    )


def test_the_cells_are_the_census_tables_by_district_province_and_country() -> None:
    art = hsd.census(None, "MOZ", _divisions)
    c = art.payload
    assert art.available and c is not None
    assert art.sources == ("ine-districts-2017@v1", "ine-provinces-2017@v1")
    by = {lv: [x for x in c.cells if x.level == lv] for lv in hsz.LEVELS}
    # 161 districts, all residences; 11 provinces by urban, rural and all; the country's 3
    assert len(by[hsz.DISTRICT]) == 161 and {x.residence for x in by[hsz.DISTRICT]} == {hsz.ALL}
    assert len(by[hsz.PROVINCE]) == 33 and len(by[hsz.COUNTRY]) == 3
    # the districts add up to their provinces' totals, households and persons
    for p in (x for x in by[hsz.PROVINCE] if x.residence == hsz.ALL):
        mine = [d for d in by[hsz.DISTRICT] if d.province == p.key]
        assert sum(d.households for d in mine) == p.households
        assert sum(d.persons for d in mine) == p.persons
    country = {x.residence: x for x in by[hsz.COUNTRY]}
    assert country[hsz.ALL].households == 6_145_684 and country[hsz.ALL].persons == 26_857_766
    assert country[hsz.ALL].mean == 4.37018337
    assert country[hsz.RURAL].mean == 4.31300274 and country[hsz.URBAN].mean == 4.4935806
    # a province is named as the site card names it, where the division areas give the name
    cabo = c.find(hsz.PROVINCE, "MZ-P", hsz.RURAL)
    assert cabo is not None and cabo.name == "Cabo Delgado"
    assert c.province_codes[hsz.plain("Cabo Delgado")] == "MZ-P"
    # Maputo City has no rural households: the cell is not a figure
    assert c.find(hsz.PROVINCE, "MZ-MPM", hsz.RURAL) is None


def test_a_district_resolves_at_its_census_for_all_residences() -> None:
    rows = list(csv.DictReader(io.StringIO(adapters.INE_DISTRICTS.package_text())))
    row = next(r for r in rows if r["district"] == "Chigubo")
    c = hsd.census(None, "MOZ", _divisions).payload
    assert c is not None
    s = hsz.from_census(c, "Chigubo", "Gaza", hsz.RURAL)
    assert s is not None
    assert (s.level, s.area, s.residence_basis) == ("district", "Chigubo", "all")
    assert s.tag == Tag.MEASURED
    assert s.value == CHIGUBO
    assert s.value == pytest.approx(
        float(row["persons_private_2017"]) / float(row["households_2017"]), rel=1e-8
    )
    assert "residence_basis all" in s.note and "Open License Agreement" in s.note
    # the synthetic site's district
    own = hsz.from_census(c, "Funhalouro", "Inhambane", hsz.RURAL)
    assert own is not None and own.level == "district"
    assert own.value == round(43967 / 9424, 8)
    # a district the census does not list: its province with the residence
    s = hsz.from_census(c, "Nowhere", "Cabo Delgado", hsz.RURAL)
    assert s is not None and s.residence_basis == "rural"
    assert (s.level, s.area) == ("province", "Cabo Delgado")
    assert s.value == pytest.approx(1_736_489 / 431_392, rel=1e-8) and s.tag == Tag.PROXY
    # without the division areas, the district by its name alone
    bare = hsd.census(None, "MOZ").payload
    assert bare is not None
    s = hsz.from_census(bare, "Chigubo", "Gaza", hsz.RURAL)
    assert s is not None and s.value == CHIGUBO


def test_a_country_without_a_census_by_district_has_no_cells() -> None:
    called: list[bool] = []

    def divisions() -> FeatureSet:
        called.append(True)
        return _divisions()

    art = hsd.census(None, "KEN", divisions)
    assert not art.available and art.payload is None
    assert art.note == "no census households by district for KEN"
    assert not called  # the division areas are read only for a country the census covers
