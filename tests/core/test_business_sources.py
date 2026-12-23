"""E4I's operating days for the egg incubator, the chest freezer and the ice maker, read on their
pages, and every weight per 1,000 households tagged assumed."""

from __future__ import annotations

import pytest

from gisele.core.block4 import business_sources
from gisele.core.block4.v2 import business


@pytest.fixture(scope="module")
def cats():  # type: ignore[no-untyped-def]
    from gisele.api import productive_v2 as pv

    cat, _, _ = pv.tables(None)
    return cat, business_sources.catalogue(cat)


def test_the_days_are_e4is_and_a_daily_case_carries_its_years_average_day(cats) -> None:  # type: ignore[no-untyped-def]
    cat, new = cats
    assert new.get("egg_incubator", "days_year").central == 252.0
    assert new.get("chest_freezer", "days_year").central == 288.0
    assert new.get("ice_maker", "days_year").central == 288.0
    assert cat.get("ice_maker", "days_year").central == 300.0  # 25 a month, not on the page
    assert new.get("egg_incubator", "days_year").quality == "reference"
    assert "Table 12 p.31" in new.get("egg_incubator", "days_year").source
    egg = new.get("egg_incubator", "daily_kwh")
    assert egg.central == pytest.approx(2.4 * 252 / 365, abs=1e-4)
    fr = new.get("chest_freezer", "daily_kwh")
    assert (fr.low, fr.central) == (
        pytest.approx(0.74 * 288 / 365, abs=1e-4),
        pytest.approx(1.25 * 288 / 365, abs=1e-4),
    )
    assert new.get("egg_incubator", "duty_cycle").central == 1.0
    assert new.version.endswith("+bp3")


def test_the_egg_incubators_year_is_its_21_days_a_month(cats) -> None:  # type: ignore[no-untyped-def]
    cat, new = cats
    before = business.build(cat, "egg_incubator", {}, 0.3)
    after = business.build(new, "egg_incubator", {}, 0.3)
    assert before.kwh_year == pytest.approx(2.4 * 365, abs=0.1)
    assert after.kwh_year == pytest.approx(2.4 * 252, abs=0.1)
    assert after.peak_kw == before.peak_kw == 0.1


def test_every_weight_is_assumed_and_keeps_its_value(cats) -> None:  # type: ignore[no-untyped-def]
    cat, new = cats
    keys = [k for k in cat.params if k[1] == "units_per_1000_households"]
    assert len(keys) == 17
    for k in keys:
        assert new.params[k].quality == "ASSUMPTION"
        assert new.params[k].central == cat.params[k].central
        assert new.params[k].source.startswith(business_sources.WEIGHTS_NOTE)
        assert cat.params[k].source in new.params[k].source


def test_the_catalogue_it_came_from_is_untouched_and_the_switch(cats) -> None:  # type: ignore[no-untyped-def]
    cat, _ = cats
    assert cat.get("egg_incubator", "daily_kwh").central == 2.4
    assert "days_year" not in {n for a, n in cat.params if a == "egg_incubator"}
    assert business_sources.is_on({})
    assert not business_sources.is_on({business_sources.SWITCH: False})
    business_sources.validate({})
    with pytest.raises(ValueError, match="true or false"):
        business_sources.validate({business_sources.SWITCH: "yes"})


def test_the_wall_share_is_iofs_for_the_province_or_the_national_rural() -> None:
    # IOF 2019/20 Quadro 7.1 p.64, Bloco de Cimento, read on the page (14 Dec 2026)
    assert business_sources.wall_share("Nampula")[0] == 0.117
    assert business_sources.wall_share("Zambézia")[0] == 0.038
    assert business_sources.wall_share("Cidade de Maputo")[0] == 0.914
    assert business_sources.wall_share("Gaza")[0] == 0.382
    share, why = business_sources.wall_share("Nampula")
    assert "all areas" in why and "Quadro 7.1 p.64" in why
    share, why = business_sources.wall_share(None)
    assert share == 0.069 and "national rural" in why
    assert business_sources.wall_share("Somewhere")[0] == 0.069
    p = business_sources.PARAMS["brick_wall_share_by_province"]
    assert p.tag.value == "proxy" and "stock" in p.basis and "Bloco de Tijolo" in p.basis
