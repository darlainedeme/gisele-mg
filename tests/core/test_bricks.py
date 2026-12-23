"""The brick rule on an invented site's numbers."""

from __future__ import annotations

import math

import numpy as np
import pytest

from gisele.core.block4 import bricks
from gisele.core.block4.population import allocate
from gisele.core.params import resolve

# an invented site: Open Buildings 2.5D Temporal's yearly totals over its outline
OB = {
    2016: 8300.0,
    2017: 8700.0,
    2018: 9000.0,
    2019: 9400.0,
    2020: 9700.0,
    2021: 10100.0,
    2022: 10400.0,
    2023: 10800.0,
}
# the twin's 10,500 footprints by first year seen (2,700 never)
SEEN = {2016: 4500, 2017: 900, 2018: 400, 2019: 500, 2020: 450, 2021: 350, 2022: 400, 2023: 300}
NORTH = {"zone": "northern", "harvest_months": [5, 6, 7], "planting_months": [12, 1]}


def first_seen() -> list[int | None]:
    out: list[int | None] = [y for y, n in SEEN.items() for _ in range(n)]
    return out + [None] * 2700


def test_growth_is_the_trend_from_2018_and_the_footprints_first_seen() -> None:
    assert bricks.trend(OB) == pytest.approx(354.3, abs=0.1)
    assert bricks.trend({2018: 5.0, 2019: 4.0}) is None  # fewer than three years read
    assert bricks.trend({2018: 9.0, 2019: 8.0, 2020: 7.0}) == 0.0  # never below 0
    assert bricks.seen(first_seen()) == pytest.approx(2400 / 6)


def test_the_dry_season_runs_from_the_harvest_to_the_month_before_planting() -> None:
    assert bricks.dry_months(NORTH) == [5, 6, 7, 8, 9, 10, 11]
    central = {"harvest_months": [4, 5, 6], "planting_months": [11, 12]}
    assert bricks.dry_months(central) == [4, 5, 6, 7, 8, 9, 10]
    south = {"harvest_months": [3, 4, 5], "planting_months": [10, 11, 12]}
    assert bricks.dry_months(south) == [3, 4, 5, 6, 7, 8, 9]
    assert bricks.dry_months({"harvest_months": [5]}) == []
    assert bricks.dry_months(None) == []


def demand(share: float | None = None, found: int = 0) -> bricks.Bricks:
    edits = (
        {}
        if share is None
        else {"block4.brick_wall_share": {"low": share, "central": share, "high": share}}
    )
    p = resolve(bricks.PARAMS, edits, "block4")
    return bricks.demand(
        p,
        "central",
        ob_site=OB,
        ob_ring=OB,
        first_seen=first_seen(),
        households=5000.0,
        buildings=10500,
        house_m2=30.0,
        calendar=NORTH,
        found=found,
    )


def test_the_site_at_the_central_share_gets_no_press() -> None:
    b = demand()
    # the lower of the outline's trend (354) and its footprints first seen (400)
    assert b.new_buildings_ring == pytest.approx(354.3, abs=0.1)
    assert b.new_houses == pytest.approx(354.3 / (10500 / 5000), rel=1e-3)
    assert b.blocks_per_house == pytest.approx(1496, abs=1)
    assert b.working_days == 154 and b.capacity == pytest.approx(231000)
    assert b.wall_share == 0.10 and b.use_of_one < 0.3
    assert b.needed == 0 and b.placed == 0 and b.kwh_year == 0
    assert "so no press" in b.note


def test_a_higher_share_fills_one_press_in_its_dry_season() -> None:
    b = demand(0.5)
    assert 0.3 <= b.use_of_one < 1 and b.needed == 1 and b.placed == 1
    assert b.kwh_block == pytest.approx(7.5 / 187.5 * 0.7)
    assert b.kwh_year == pytest.approx(b.blocks_a_year * 0.028)
    assert b.hours_a_day == pytest.approx(b.blocks_a_day / 187.5) and b.hours_a_day <= 8
    assert b.factors[0] == 0 and b.factors[4] == pytest.approx(12 / 7, abs=1e-3)
    assert sum(b.factors) == pytest.approx(12, abs=1e-3)


def test_found_presses_count_against_the_need_and_the_cap() -> None:
    assert demand(0.5, found=1).placed == 0
    huge = demand(1.0)
    assert huge.needed <= 2  # the cap


def test_no_calendar_or_no_growth_places_none() -> None:
    p = resolve(bricks.PARAMS, {}, "block4")
    b = bricks.demand(
        p, "central", ob_site=None, ob_ring=None, first_seen=None, households=100.0,
        buildings=200, house_m2=30.0, calendar=None, found=0,
    )  # fmt: skip
    assert b.status == "no calendar" and b.placed == 0
    b = bricks.demand(
        p, "central", ob_site=None, ob_ring=None, first_seen=None, households=100.0,
        buildings=200, house_m2=30.0, calendar=NORTH, found=0,
    )  # fmt: skip
    assert b.status == "no growth" and b.placed == 0
    fb = bricks.demand(
        p, "central", ob_site=None, ob_ring=None, first_seen=None, households=100.0,
        buildings=200, house_m2=30.0, calendar=NORTH, found=0, fallback_growth=3.0,
    )  # fmt: skip
    assert fb.status == "computed" and fb.new_buildings_ring == pytest.approx(6.0)


def test_an_hourly_day_stays_within_its_rated_power() -> None:
    # the bar's day: 7.2 kWh peaking at 0.96 kW against its rated 0.6 kW
    shape = np.array(
        [0] * 10 + [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.96, 0.96, 0.8, 0.6, 0.4, 0.2] + [0] * 2
    )
    shape = shape * (7.2 / shape.sum())
    out, dropped = bricks.capped(shape, 0.6)
    assert float(out.max()) <= 0.6 + 1e-9 and dropped == pytest.approx(0.0, abs=1e-9)
    assert float(out.sum()) == pytest.approx(7.2)
    assert (out[shape == 0] == 0).all()  # closed hours stay closed
    # more energy than its open hours can hold: what has no room is dropped and said
    full, lost = bricks.capped(np.array([2.0, 2.0] + [0.0] * 22), 1.0)
    assert float(full.max()) == 1.0 and lost == pytest.approx(2.0)
    same, none = bricks.capped(np.full(24, 0.1), 1.0)
    assert none == 0 and np.array_equal(same, np.full(24, 0.1))


def test_found_businesses_hold_their_types_seats_in_the_split() -> None:
    weights = {"bar_restaurant": 2.0, "shop": 10.0, "tailoring": 5.0}
    locs = {a: [(f"{a}-{i}", 1.0) for i in range(40)] for a in weights}
    plain = allocate(weights, locs, 20, set())
    held = allocate(weights, locs, 20, set(), {"bar_restaurant": 6})
    assert sum(a == "bar_restaurant" for a, _ in plain) == 2
    assert sum(a == "bar_restaurant" for a, _ in held) == 0
    assert len(held) == len(plain) == 20
    assert allocate(weights, locs, 20, set(), None) == plain


def test_the_barber_is_the_hair_salons_and_found_types_map_to_v2() -> None:
    assert bricks.v2_type("barber", {}) == "hair_salon"
    assert bricks.v2_type("retail_shop", {"retail_shop": "shop"}) == "shop"
    assert {"brick_press", "barber"} == bricks.OUT_OF_SPLIT


def test_the_packages_catalogue() -> None:
    from gisele.api import productive_v2 as pv

    cat, _, _ = pv.tables(None)
    new = bricks.catalogue(cat)
    t = new.get("carpentry", "kwh_month_observed")
    assert (t.low, t.central, t.high) == (15.0, 18.0, 90.0)
    assert "misread" in t.source and t.quality == "reported industry"
    assert new.activities["hair_salon"].name == "Hair salon or barber"
    assert new.version.endswith("+bp2")
    # the catalogue it came from is untouched
    assert cat.get("carpentry", "kwh_month_observed").high == 450.0
    assert cat.activities["hair_salon"].name == "Hair salon"


def test_validation() -> None:
    bricks.validate({})
    with pytest.raises(ValueError, match="true or false"):
        bricks.validate({"block4.productive_fixes_bp2": "yes"})
    with pytest.raises(ValueError, match="ordered shares"):
        bricks.validate({"block4.brick_wall_share": {"low": 0.5, "central": 0.1, "high": 0.9}})
    with pytest.raises(ValueError, match="whole number"):
        bricks.validate({"block4.brick_press_cap": 1.5})
    assert bricks.is_on({}) and not bricks.is_on({"block4.productive_fixes_bp2": False})


def test_a_press_day_carries_its_energy_on_its_shape() -> None:
    shape = np.zeros(24)
    shape[8:16] = 1.0
    d = bricks.day(shape, 10.0)
    assert float(d.sum()) == pytest.approx(10.0) and d[0] == 0
    assert math.isclose(bricks.house_perimeter(30.0), 22.0, rel_tol=1e-6)
