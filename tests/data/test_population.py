"""A site's households in each project year over today's, from INE's projected rural population of
its province, a flat rate, or nothing (0). Written before the code; the numbers are worked by hand
from INE's table (file lines 334, 364, 394 for Zambezia's rural rows)."""

from __future__ import annotations

import pytest

from gisele.data import population_growth as pg

ZAMBEZIA = {2025: 5_153_347, 2035: 6_626_964, 2045: 8_289_219, 2050: 9_124_896}


def test_zambezias_rural_index_by_hand() -> None:
    g = pg.index(None, "MOZ", "ine", district="Pebane", province="Zambézia", run_year=2026)
    assert g is not None and len(g.values) == 20
    # year y of a run is calendar year run_year + y - 1; the base is 2025, the year the
    # homestead calibration grows the census to
    assert g.values[9] == pytest.approx(ZAMBEZIA[2035] / ZAMBEZIA[2025])
    assert g.values[19] == pytest.approx(ZAMBEZIA[2045] / ZAMBEZIA[2025])
    assert g.values[19] == pytest.approx(1.6085, abs=1e-4)
    assert g.values == sorted(g.values)
    assert g.record["province_code"] == "MZ-Q" and g.record["residence"] == "rural"
    assert "INE" in g.record["source"] and g.record["tag"] == "proxy"
    # the caveat the data ledger asks for
    assert "transcription" in g.record["note"]


def test_the_district_gives_the_province_where_the_name_does_not() -> None:
    a = pg.index(None, "MOZ", "ine", district="Angoche", province=None, run_year=2026)
    b = pg.index(None, "MOZ", "ine", district=None, province="Nampula", run_year=2026)
    assert a is not None and b is not None and a.values == b.values
    with pytest.raises(ValueError, match="province"):
        pg.index(None, "MOZ", "ine", district=None, province="Atlantis", run_year=2026)


def test_past_2050_the_last_five_years_rate_holds() -> None:
    g = pg.index(None, "MOZ", "ine", district="Pebane", province="Zambézia", run_year=2040)
    assert g is not None
    held = (ZAMBEZIA[2050] / ZAMBEZIA[2045]) ** (1 / 5)
    assert g.values[19] == pytest.approx(ZAMBEZIA[2050] / ZAMBEZIA[2025] * held**9)  # 2059


def test_urban_is_a_choice_and_a_province_without_rural_takes_its_urban() -> None:
    urban = pg.index(
        None, "MOZ", "ine", district="Pebane", province="Zambézia", run_year=2026, residence="urban"
    )
    assert urban is not None and urban.values[19] == pytest.approx(1.623, abs=1e-3)
    city = pg.index(None, "MOZ", "ine", district=None, province="Cidade de Maputo", run_year=2026)
    assert city is not None and city.record["residence"] == "urban"
    assert city.values[19] == pytest.approx(1_222_019 / 1_139_476)


def test_nothing_and_a_flat_rate() -> None:
    for none in (0, 0.0, "0", None, "none", ""):
        assert pg.index(None, "MOZ", none, district="Pebane", province=None, run_year=2026) is None
    g = pg.index(None, "MOZ", 0.02, district=None, province=None, run_year=2026)
    assert g is not None and g.values[0] == pytest.approx(1.02)
    assert g.values[19] == pytest.approx(1.02**20) and g.record["tag"] == "user"
    with pytest.raises(ValueError, match="population_growth"):
        pg.index(None, "MOZ", "fast", district="Pebane", province=None, run_year=2026)
    with pytest.raises(ValueError, match="population_growth"):
        pg.index(None, "MOZ", 2.4, district="Pebane", province=None, run_year=2026)


def test_a_country_without_the_table_takes_the_proxy() -> None:
    g = pg.index(None, "KEN", "ine", district=None, province=None, run_year=2026)
    assert g is not None and g.record["tag"] == "proxy"
    assert "World Bank" in g.record["source"]
    assert 1.0 < g.values[0] < 1.05
