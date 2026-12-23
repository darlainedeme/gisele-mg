"""Population growth through block 3, block 8, block 7's customers and block 9. Written before the
code. Densification: each year's households are today's times the year's index; no new building,
route or draw."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from gisele.core.block3 import model as m
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.block7.growth import meters_of
from gisele.core.block8.costing import run_costs
from gisele.core.block9 import cashflow as cf
from gisele.core.block9.model import offer_grant
from tests.core.test_block3 import _village
from tests.core.test_block8 import _inputs as cost_inputs
from tests.core.test_block9 import _inputs as business_inputs

INDEX = [1.0 + 0.03 * y for y in range(1, 21)]
# The cost test is about the meters and drops bought as the site grows, not ageing, so block 8 runs
# with ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}
OFFER = m.Offer(tariff_usd_per_kwh=0.10)


def _demand(index: list[float] | None = None, **assumptions: Any) -> Any:
    return run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=_village(),
            offer=OFFER,
            draws=60,
            assumptions=assumptions or None,
            household_index=index,
            household_index_record={"note": "by hand"} if index else None,
        )
    )


def test_the_switch_is_declared_off_by_default() -> None:
    p = m.PARAMS["population_growth"]
    assert p.value == "ine"


def test_off_moves_no_byte() -> None:
    base = _demand()
    off = _demand(None, **{"block3.population_growth": 0})
    assert base.model_dump_json() == off.model_dump_json()
    assert "population_growth" not in base.parameters
    assert "household_growth" not in base.model_dump(mode="json")


def test_each_years_households_connections_and_energy_grow_by_the_index() -> None:
    a = _demand().bundles["central"]
    b = _demand(INDEX).bundles["central"]
    for y0, y1, h in zip(a.by_year, b.by_year, INDEX, strict=True):
        assert y1.households == pytest.approx(y0.households * h)
        for q in ("p10", "p50", "p90"):
            c0, c1 = getattr(y0.connected, q), getattr(y1.connected, q)
            assert c1 == pytest.approx(c0 * h)
            e0, e1 = getattr(y0.residential_kwh, q), getattr(y1.residential_kwh, q)
            assert e1 == pytest.approx(e0 * h, rel=1e-6)
            # the share who connect, and the public load, do not change
            s0, s1 = getattr(y0.connection_share, q), getattr(y1.connection_share, q)
            assert s1 == pytest.approx(s0)
        assert y1.public_kwh == y0.public_kwh
    # nobody's own level or the decision itself moves
    assert a.level_shares == b.level_shares


def test_the_hourly_years_factor_carries_the_index() -> None:
    a, b = _demand(), _demand(INDEX)
    fa = np.asarray(a.series["central"]["factor"])
    fb = np.asarray(b.series["central"]["factor"])
    np.testing.assert_allclose(fb, fa * np.asarray(INDEX))
    v = b.model_dump(mode="json")["household_growth"]
    assert v["by_year"] == pytest.approx(INDEX) and v["note"] == "by hand"


def test_meters_by_cumulative_rounding() -> None:
    hh = np.array([1.0, 1.0, 2.0, 1.0, 0.0, 1.0])
    order = [3, 0, 1, 2, 5]  # the order the connected set is drawn in
    grown = meters_of(hh, order, 1.6)
    assert grown.sum() == round(6 * 1.6) and grown[4] == 0
    # every prefix of the set holds the right number of meters, to the nearest one
    run = np.cumsum([grown[i] for i in order])
    want = np.cumsum([hh[i] * 1.6 for i in order])
    assert np.all(np.abs(run - want) <= 0.5 + 1e-9)
    np.testing.assert_array_equal(meters_of(hh, order, 1.0), hh.astype(int))


def test_meters_are_bought_as_households_come_and_drops_as_houses_connect() -> None:
    grown = [50.0 * min(0.6 + 0.2 * y, 1.0) * (1.0 + 0.03 * y) for y in range(20)]
    houses = [50.0 * min(0.6 + 0.2 * y, 1.0) for y in range(20)]
    r = run_costs(
        cost_inputs(
            connections_by_year=grown,
            buildings_by_year=houses,
            design_year=20,
            asset_ageing=NO_AGEING,
        )
    )
    line = {x.line: x for x in r.capex_lines}
    assert line["drop_cable"].phasing == {0: 0.6, 1: 0.2, 2: 0.2}
    assert line["drop_fittings"].phasing == line["drop_cable"].phasing
    meters = line["meter_1ph"].phasing
    assert max(meters) == 19 and sum(meters.values()) == pytest.approx(1.0)
    assert meters[0] == pytest.approx(grown[0] / grown[-1])
    # without the houses' own years, both follow the connections, as before
    old = run_costs(cost_inputs(connections_by_year=grown, design_year=20, asset_ageing=NO_AGEING))
    assert {x.line: x.phasing for x in old.capex_lines}["drop_cable"] == meters


def test_the_support_per_final_year_connection_beside_the_headline() -> None:
    inp: Any = business_inputs(500.0)
    flat = offer_grant(inp)
    assert flat is not None and "per_connection_final_usd" not in flat
    d = inp.demand
    grow = np.r_[np.ones(5), np.linspace(1.0, 1.5, d.years - 5)]
    inp.demand = replace(d, households=d.households * grow, connections=d.connections * grow)
    inp.growing = True
    g = offer_grant(inp)
    assert g is not None
    assert g["connections_final"] == pytest.approx(d.connections[-1] * 1.5, abs=0.1)
    assert g["per_connection_final_usd"] == pytest.approx(
        g["pv_usd"] / g["connections_final"], rel=1e-4
    )
    # the headline stays year 5's
    assert g["per_connection_usd"] == pytest.approx(g["pv_usd"] / g["connections_year5"], rel=1e-4)
    assert cf.GRANT_RULE.count("year 5") >= 1
