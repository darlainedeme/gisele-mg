"""One household size for blocks 2, 3 and 4: the census lookup's order, the DHS 2022-23 as the named
sensitivity, the user's edit first, and each block's own value where neither covers the country."""

from __future__ import annotations

import pytest

from gisele.core import household_size as hsz
from gisele.core import wealth as cw
from gisele.core.types import Tag

D, P, C = hsz.DISTRICT, hsz.PROVINCE, hsz.COUNTRY
R, U, A = hsz.RURAL, hsz.URBAN, hsz.ALL


def _census(country_rural: bool = True) -> hsz.Census:
    """A small country: Alpha has a rural split, Beta has none, province P2 has no residence
    split, and the country has rural, urban and all (or no rural, to reach the last rung)."""
    cells = [
        hsz.Cell(D, "Alpha", "Alpha", "P1", A, 100.0, 450.0),
        hsz.Cell(D, "Alpha", "Alpha", "P1", R, 80.0, 380.0),
        hsz.Cell(D, "Distrito de Beta", "Beta", "P1", A, 100.0, 390.0),
        hsz.Cell(D, "Delta", "Delta", "P2", A, 50.0, 260.0),
        hsz.Cell(P, "P1", "Province One", "P1", A, 1000.0, 4300.0),
        hsz.Cell(P, "P1", "Province One", "P1", R, 700.0, 3080.0),
        hsz.Cell(P, "P1", "Province One", "P1", U, 300.0, 1220.0),
        hsz.Cell(P, "P2", "Province Two", "P2", A, 500.0, 2500.0),
        hsz.Cell(C, "XYZ", "XYZ", "", A, 1500.0, 6800.0),
        hsz.Cell(C, "XYZ", "XYZ", "", U, 400.0, 1640.0),
    ]
    if country_rural:
        cells.append(hsz.Cell(C, "XYZ", "XYZ", "", R, 1100.0, 5160.0))
    return hsz.Census(
        iso3="XYZ",
        label="Test census",
        year=2017,
        cells=tuple(cells),
        citation="Test office.",
        sources=("test-census@v1",),
        province_codes={hsz.plain("Province One"): "P1", hsz.plain("Província Two"): "P2"},
    )


def test_the_lookup_takes_the_finest_cell_first_in_the_set_order() -> None:
    """District with the residence, district for all residences (flagged), province with
    the residence, country with the residence, country for all residences."""
    c = _census()
    # 1: the district with the requested residence, measured
    s = hsz.from_census(c, "Alpha", "Province One", R)
    assert s is not None and (s.level, s.residence_basis, s.tag) == (D, R, Tag.MEASURED)
    assert s.value == pytest.approx(380.0 / 80.0) and s.area == "Alpha"
    assert "residence_basis all" not in s.note
    # 2: the district has no rural split: its figure for all households, flagged
    s = hsz.from_census(c, "Beta", "Province One", R)
    assert s is not None and (s.level, s.residence_basis, s.tag) == (D, A, Tag.MEASURED)
    assert s.value == pytest.approx(3.9) and s.requested_residence == R
    assert "residence_basis all" in s.note
    # 3: no such district: the province with the residence, a proxy
    s = hsz.from_census(c, "Gamma", "Province One", R)
    assert s is not None and (s.level, s.residence_basis, s.tag) == (P, R, Tag.PROXY)
    assert s.value == pytest.approx(3080.0 / 700.0) and s.area == "Province One"
    assert "Gamma, is not among the census's districts" in s.note
    # 4: the province has no rural split: the country with the residence
    s = hsz.from_census(c, "Gamma", "Province Two", R)
    assert s is not None and (s.level, s.residence_basis) == (C, R)
    assert s.value == pytest.approx(5160.0 / 1100.0)
    # 5: nor has the country: the country for all residences
    s = hsz.from_census(_census(country_rural=False), "Gamma", "Province Two", R)
    assert s is not None and (s.level, s.residence_basis) == (C, A)
    assert s.value == pytest.approx(6800.0 / 1500.0)
    # 6: no census for the country: nothing, and each block keeps its own value
    assert hsz.resolve(hsz.CENSUS, None, None, "Alpha", "Province One", R) is None
    own = hsz.own(4.4, "the country table", hsz.CENSUS, R)
    assert own.own and own.value == 4.4 and own.tag == Tag.DEFAULT
    assert hsz.used(own.model_dump(mode="json")) is None


def test_names_match_without_accents_or_prefixes_and_an_unknown_stratum_asks_for_all() -> None:
    c = _census()
    s = hsz.from_census(c, "beta", "Provincia Two", R)  # Beta is in P1, not P2
    assert s is not None and s.level == C  # the wrong province's district is not taken
    s = hsz.from_census(c, "Béta", "Province One", None)
    assert s is not None and (s.level, s.residence_basis) == (D, A)
    assert "residence_basis all" not in s.note  # all residences was what the site asked
    s = hsz.from_census(c, "Gamma", "Província Two", None)
    assert s is not None and (s.level, s.area, s.residence_basis) == (P, "Province Two", A)
    # the district alone, when the province's name is unknown, by its unique name
    s = hsz.from_census(c, "Delta", None, U)
    assert s is not None and (s.level, s.area) == (D, "Delta")
    assert hsz.residence_of("rural") == R
    assert hsz.residence_of("urban cluster") == hsz.residence_of("urban centre") == U
    assert hsz.residence_of("unknown") is hsz.residence_of(None) is None


def test_the_dhs_is_the_named_sensitivity_and_the_users_edit_comes_first() -> None:
    survey = cw.HouseholdSize(
        mean=5.0, shares=(1.0,), label="Cabo Delgado", source="Mozambique DHS 2022-23"
    )
    c = _census()
    s = hsz.resolve(hsz.DHS, c, survey, "Alpha", "Province One", R)
    assert s is not None and s.value == 5.0 and s.basis == "survey" and s.switch == hsz.DHS
    assert (s.level, s.area, s.residence_basis) == (P, "Cabo Delgado", A)
    rural = cw.HouseholdSize(mean=4.6, shares=(1.0,), label="Rural", source="DHS")
    s = hsz.resolve(hsz.DHS, c, rural, "Alpha", "Province One", R)
    assert s is not None and (s.level, s.residence_basis) == (C, R)
    # no survey for the country: each block's own value
    assert hsz.resolve(hsz.DHS, c, None, "Alpha", "Province One", R) is None
    # the census, the default, ignores the survey
    s = hsz.resolve(hsz.CENSUS, c, survey, "Alpha", "Province One", R)
    assert s is not None and s.basis == "census"
    # the user's edit of the country table's value, under either source
    for source in (hsz.CENSUS, hsz.DHS):
        s = hsz.resolve(source, c, survey, "Alpha", "Province One", R, edit=(6.0, Tag.USER))
        assert s is not None and (s.value, s.tag, s.basis) == (6.0, Tag.USER, "user")
    # an unknown switch value: the census, and the record says why
    s = hsz.resolve("census2017", c, survey, "Alpha", "Province One", R)
    assert s is not None and s.switch == hsz.CENSUS and s.basis == "census"
    assert s.problems and "unknown household size source" in s.problems[0]


def test_the_record_reads_back_as_itself() -> None:
    """Block 2 stores the record; blocks 3 and 4 read the same number back from it."""
    s = hsz.from_census(_census(), "Beta", "Province One", R)
    assert s is not None
    back = hsz.used(s.model_dump(mode="json"))
    assert back == s
    assert hsz.used(None) is None and hsz.used({}) is None
    # the census's mean is held at the precision every stored output keeps
    odd = hsz.Cell(D, "Odd", "Odd", "P1", A, 3.0, 10.0)
    assert odd.mean == 3.33333333
    assert hsz.PARAMS["household_size_source"].value == hsz.CENSUS
    assert [v for v, _ in hsz.PARAMS["household_size_source"].choices] == [hsz.CENSUS, hsz.DHS]
