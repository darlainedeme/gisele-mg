"""The runner hands blocks 8 and 9 only the years recorded (`recorded_count`, `recorded_years`);
block 8 holds them at the last (`run_costs`), block 9's runner pads at the last (`pad`). Neither
bites by default (both are 20 years); a run whose project outlasts the recorded years moves and
prints block8/27 (B1's 28 with a held hydro scheme) and block9/32, every other run keeps its bytes
and its version before."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from gisele.api.runner import recorded_count
from gisele.core.block8 import costing as c8
from gisele.core.block8.costing import recorded_years, run_costs
from gisele.core.block9 import model as m9
from tests.core.test_block8 import _inputs as cost_inputs
from tests.core.test_block9 import _inputs as business_inputs

# This test is about the years block 8 holds, not ageing, so block 8 runs with ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}

LCOS = "levelised_cost_of_service"


def test_the_recorded_years_stop_at_the_first_gap() -> None:
    assert recorded_count(np.array([1, 1, 2, 3, 3]), 20) == 3
    assert recorded_count(np.array(list(range(1, 21)) * 2), 20) == 20
    assert recorded_count(np.array(list(range(1, 26))), 20) == 20
    assert recorded_count(np.array([2, 3]), 20) == 0
    assert recorded_count(np.array([1, 2, 4]), 20) == 2
    assert recorded_count(np.array([], dtype=int), 20) == 0
    assert recorded_years({"1": 10.0, "2": 12.0}, 20) == (10.0, 12.0)
    assert recorded_years({}, 20) == ()


def test_block_8_holds_the_last_kwh_and_litres_and_says_so() -> None:
    full = run_costs(cost_inputs(asset_ageing=NO_AGEING))
    assert full.code_version != c8.HELD_OUTPUT_VERSION == "block8/27"
    # 15 years of load and litres in a 20-year project: the last held, never zero
    short = run_costs(
        cost_inputs(
            kwh_sold_by_year=[20000.0] * 15,
            fuel_litres_by_year=[1000.0] * 15,
            asset_ageing=NO_AGEING,
        )
    )
    assert short.code_version == "block8/29"
    # held at the same value, so the figures are the full series' to the cent
    assert short.headlines[LCOS].value == pytest.approx(full.headlines[LCOS].value)
    assert short.opex_by_year == full.opex_by_year
    # zero after year 15, as an earlier version filled it, would read a different, wrong, cost per
    # kWh
    zeros = run_costs(
        cost_inputs(
            kwh_sold_by_year=[20000.0] * 15 + [0.0] * 5,
            fuel_litres_by_year=[1000.0] * 15 + [0.0] * 5,
            asset_ageing=NO_AGEING,
        )
    )
    assert zeros.headlines[LCOS].value != pytest.approx(full.headlines[LCOS].value)
    assert zeros.code_version == full.code_version


def test_block_8_keeps_the_biomass_held_version_where_only_that_is_held() -> None:
    assert c8.BIOMASS_HELD_OUTPUT_VERSION == "block8/26"


def test_block_9_prints_32_only_where_the_load_is_held() -> None:
    base = business_inputs()
    full = m9.run_business(base)  # type: ignore[arg-type]
    assert full.code_version != m9.SERVED_OUTPUT_VERSION == "block9/32"
    assert m9.REACHABLE_OUTPUT_VERSION == "block9/31"
    every = m9.run_business(dataclasses.replace(base, served_years=len(base.demand.households)))  # type: ignore[type-var]
    assert every.code_version == full.code_version
    held = m9.run_business(dataclasses.replace(base, served_years=15))  # type: ignore[type-var]
    assert held.code_version == "block9/32"
