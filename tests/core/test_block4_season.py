"""Productive seasonality: block 4's switch, off by default, and the hourly year it scales by month
with productive use v2's factors, each year's energy kept."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block4.productive import PARAMS, run_productive
from gisele.core.block4.season import HOUR_MONTH, MONTH_DAYS, day_weighted, year_8760
from gisele.core.block4.v2.business import seasonality
from gisele.core.block4.v2.engine import V0_TO_V2
from gisele.core.block4.v2.tables import Catalogue, load_catalogue
from gisele.core.types import Tag
from gisele.data import adapters
from tests.core.test_block4 import TYPES, _inputs

SWITCH = "block4.productive_seasonality"
# FEWS NET's southern zone, as productive use v2's calendar table gives it for Inhambane
SOUTH = {"zone": "southern", "harvest_months": [3, 4, 5], "source": "FEWS NET"}
MARCH_TO_MAY = (HOUR_MONTH >= 2) & (HOUR_MONTH <= 4)


def _text(name: str) -> str:
    return next(a for a in adapters.PRODUCTIVE_V2_TABLES if a.filename == name).package_text()


@pytest.fixture(scope="module")
def cat() -> Catalogue:
    return load_catalogue(
        _text("productive_activities_v2.csv"),
        _text("productive_catalogue_v2.csv"),
        _text("productive_shapes_v2.csv"),
    )


def test_the_switch_is_on_by_default_tagged_d_and_names_fews_net() -> None:
    p = PARAMS["productive_seasonality"]
    assert p.value is True and p.tag == Tag.DEFAULT
    assert "FEWS NET" in p.basis and "energy is unchanged" in p.basis
    assert any("FEWS NET" in s and "credit FEWS NET" in s for s in p.sources)


def test_the_year_has_8760_hours_by_month() -> None:
    assert len(HOUR_MONTH) == 8760 and MONTH_DAYS.sum() == 365
    assert (np.bincount(HOUR_MONTH) == MONTH_DAYS * 24).all()


def test_factors_are_scaled_to_the_days_so_a_year_keeps_its_energy(cat: Catalogue) -> None:
    for act in ("hammer_mill", "rice_huller", "thresher_sheller", "grain_dryer"):
        f, _ = seasonality(cat, act, SOUTH)
        assert len(f) == 12
        assert float(np.dot(MONTH_DAYS, day_weighted(f))) == pytest.approx(365.0, rel=1e-12)
    with pytest.raises(ValueError, match="zero all year"):
        day_weighted([0.0] * 12)
    with pytest.raises(ValueError, match="twelve non-negative"):
        day_weighted([1.0] * 11)


def test_a_mill_puts_more_energy_in_march_to_may_and_keeps_its_year(cat: Catalogue) -> None:
    mill = TYPES["milling"].daily_kwh * TYPES["milling"].shape
    shop = TYPES["retail_shop"].daily_kwh * TYPES["retail_shop"].shape
    day = mill + shop
    factors, note = seasonality(cat, V0_TO_V2["milling"], SOUTH)
    assert "main harvest months [3, 4, 5]" in note
    off = np.tile(day, 365)
    on = year_8760(day, [(mill, factors)])
    assert on[MARCH_TO_MAY].sum() > off[MARCH_TO_MAY].sum()
    assert on[~MARCH_TO_MAY].sum() < off[~MARCH_TO_MAY].sum()
    # the year's energy, within 1e-9 relative
    assert abs(on.sum() - off.sum()) <= 1e-9 * off.sum()
    # the mill runs about 15% higher in the harvest (the off-season factor 0.825)
    mill_on = year_8760(mill, [(mill, factors)])
    lift = mill_on[MARCH_TO_MAY].sum() / np.tile(mill, 365)[MARCH_TO_MAY].sum()
    assert lift == pytest.approx(1.15, abs=0.01)
    # the shop, with no harvest link, keeps its day every day of the year
    assert np.allclose(on - mill_on, np.tile(shop, 365), rtol=0.0, atol=1e-12)


def test_only_the_harvest_activities_take_factors(cat: Catalogue) -> None:
    """Of block 4's sixteen types, by v2's activity for each, only the mill and the
    sheller follow the harvest; v2's own oil press and irrigation pump follow other
    seasons, which v2's catalogue does not scale yet."""
    seasonal = sorted(t for t, a in V0_TO_V2.items() if seasonality(cat, a, SOUTH)[0])
    assert seasonal == ["drying_threshing", "milling"]
    assert seasonality(cat, "hammer_mill", {})[0] == []  # no calendar: flat
    no_parts = np.tile(np.arange(24.0), 365)
    assert np.array_equal(year_8760(np.arange(24.0), []), no_parts)


def test_a_part_cannot_exceed_its_day() -> None:
    with pytest.raises(ValueError, match="exceeds the productive day"):
        year_8760(np.ones(24), [(2.0 * np.ones(24), [1.0] * 12)])


def test_block_4_off_stores_what_it_stored_before_the_switch() -> None:
    """Off, an explicit False: no switch's row and no by-type parts, as before the switch."""
    false = run_productive(_inputs(assumptions={SWITCH: False}))
    assert "productive_seasonality" not in false.parameters
    assert false.hourly_found_by_type == {} and false.seasonal == []
    absent = run_productive(_inputs())
    on = run_productive(_inputs(assumptions={SWITCH: True}))
    assert absent.parameters["productive_seasonality"].value is True
    assert absent.parameters["productive_seasonality"].tag == Tag.DEFAULT
    assert on.parameters["productive_seasonality"].value is True
    assert on.parameters["productive_seasonality"].tag == Tag.USER
    a, b, c = false.model_dump(), on.model_dump(), absent.model_dump()
    b["parameters"].pop("productive_seasonality")
    c["parameters"].pop("productive_seasonality")
    assert a == b == c
    for y, day in false.hourly.items():
        assert np.array_equal(day, on.hourly[y])
    parts = on.hourly_found_by_type
    assert "milling" in parts and "retail_shop" in parts
    for y, found in on.hourly_found.items():
        total = sum(parts[t][y] for t in parts)
        assert (total <= np.asarray(found) + 1e-9).all()
