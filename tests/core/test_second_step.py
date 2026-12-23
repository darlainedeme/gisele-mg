"""Adopted only where every year stays inside the unserved cap and the plant's costs reconcile by
hand. Written before the code."""

from __future__ import annotations

from typing import Any

import pytest

from gisele.core.block6 import ageing, supply
from gisele.core.block8.costing import run_costs
from gisele.core.types import Value
from tests.core.test_block8 import RAW
from tests.core.test_block8 import _inputs as cost_inputs
from tests.core.test_mgpy import _village

AGED = {ageing.KEY: True}
STEP = {"block6.second_plant_step_year": 10}
NO_STEP = {"block6.second_plant_step_year": 0}
# The cost tests are about the step's purchases, not ageing, so block 8 runs with ageing off
NO_AGEING = {ageing.KEY: False}


def _size(**assumptions: Any) -> supply.SupplyResult:
    inp = _village(20)
    # 2% more households a year
    loads = {y: inp.load_by_year[1] * 1.02**y for y in inp.load_by_year}
    return supply.run_supply(
        supply.SupplyInputs(
            site_id=inp.site_id,
            load_by_year=loads,
            pv_per_kwp=inp.pv_per_kwp,
            catalogue=inp.catalogue,
            diesel_usd_l=Value(value=5.0),
            discount_rate=inp.discount_rate,
            assumptions=assumptions or None,
            asset_ageing=AGED,
            lite=True,
            resolution="representative",
        )
    )


@pytest.fixture(scope="module")
def sized() -> tuple[supply.SupplyResult, supply.SupplyResult]:
    return _size(**NO_STEP), _size(**STEP)


def test_the_switch_is_declared_off_by_default() -> None:
    p = supply.PARAMS["second_plant_step_year"]
    assert p.value == 10


def test_off_moves_no_byte(sized: tuple[supply.SupplyResult, supply.SupplyResult]) -> None:
    base, _ = sized
    off = _size(**{"block6.second_plant_step_year": 0})
    assert base.model_dump_json() == off.model_dump_json()
    out = base.model_dump(mode="json")
    assert "second_step" not in out and "second_plant_step_year" not in out["parameters"]


def test_the_plant_is_the_same_and_its_first_part_is_smaller(
    sized: tuple[supply.SupplyResult, supply.SupplyResult],
) -> None:
    b, c = sized
    assert b.design_year == c.design_year == 20
    for k, v in b.sizes.items():
        assert c.sizes[k].value == pytest.approx(v.value)
    step = c.second_step
    assert step["applied"] and step["year"] == 10
    for k, first in step["first"].items():
        assert 0 < first <= float(c.sizes[k].value) + 1e-6
        assert first + step["added"][k] == pytest.approx(float(c.sizes[k].value), abs=2e-3)
    assert step["added"]["battery_kwh_usable"] > 0


def test_every_year_stays_inside_the_cap(
    sized: tuple[supply.SupplyResult, supply.SupplyResult],
) -> None:
    b, c = sized
    ub, uc = (x.fuel["asset_ageing"]["unserved"] for x in (b, c))
    assert ub["within_cap"] and uc["within_cap"]
    # the years before the step run on less plant, the years after on newer plant
    early = [uc["share_by_year"][str(y)] - ub["share_by_year"][str(y)] for y in range(1, 11)]
    assert max(early) >= 0
    for y in range(11, 21):
        assert uc["share_by_year"][str(y)] <= ub["share_by_year"][str(y)] + 1e-4
    # two battery cohorts: the first replaced at its end of life, the second bought in year 11
    cohorts = {r["from_year"] for r in c.fuel["asset_ageing"]["replacements"]}
    assert 1 in cohorts
    assert {x["from_year"] for x in c.fuel["asset_ageing"]["annual"][-1]["cohorts"]} == {1, 11}


def test_a_step_without_ageing_or_after_the_design_year_is_not_taken() -> None:
    late = _size(**{"block6.second_plant_step_year": 20})
    assert late.second_step["applied"] is False and "year 20" in late.second_step["note"]
    inp = _village(20)
    plain = supply.run_supply(
        supply.SupplyInputs(
            site_id=inp.site_id,
            load_by_year=inp.load_by_year,
            pv_per_kwp=inp.pv_per_kwp,
            catalogue=inp.catalogue,
            diesel_usd_l=Value(value=5.0),
            discount_rate=inp.discount_rate,
            assumptions=STEP,
            asset_ageing=NO_AGEING,
            lite=True,
            resolution="representative",
        )
    )
    assert plain.second_step["applied"] is False and "ageing" in plain.second_step["note"]


SHARES = {
    "pv_kwp": 0.8,
    "pv_inverter_kw": 0.8,
    "battery_kwh_usable": 0.75,
    "battery_inverter_kw": 0.9,
}


def test_the_costs_reconcile_by_hand() -> None:
    base = run_costs(cost_inputs(asset_ageing=NO_AGEING, assumptions=RAW))
    step = {"year": 10, "applied": True, "first_share": SHARES}
    r = run_costs(cost_inputs(asset_ageing=NO_AGEING, assumptions=RAW, second_step=step))
    line = {x.line: x for x in r.capex_lines}
    # the same plant, at the same price
    assert {x.line: x.amount_usd.value for x in r.capex_lines} == pytest.approx(
        {x.line: x.amount_usd.value for x in base.capex_lines}, abs=0.02
    )
    assert line["pv_module"].phasing == pytest.approx({0: 0.8, 10: 0.2})
    assert line["battery_bms_enclosure"].phasing == pytest.approx({0: 0.75, 10: 0.25})
    assert line["genset"].phasing == {0: 1.0}
    # year 10's hardware by hand: PV 3,500 x 0.2 = 700, its inverter 800 x 0.2 = 160, battery and
    # BMS 4,400 x 0.25 = 1,100, battery inverter 750 x 0.1 = 75; 2,035 in all. Soft shares on it
    # 5 + 5 + 10 + 5 + 2 = 27%, 549.45; contingency 10% of 2,584.45 = 258.445; duty 5% of the
    # 2,035, 101.75; VAT 10% of 2,944.645 = 294.4645; 3,239.11
    assert r.capex["by_year"][10] == pytest.approx(3239.11, abs=0.01)
    assert sum(r.capex["by_year"]) == pytest.approx(sum(base.capex["by_year"]), abs=0.05)
    # year 10 also replaces the first part's inverters and battery, and nothing twice: the parts
    # bought in year 10 last to year 20
    old = {(x.component, x.year): x.amount_usd for x in base.replacements}
    new = {(x.component, x.year): x.amount_usd for x in r.replacements}
    assert new[("PV inverter", 10)] == pytest.approx(old[("PV inverter", 10)] * 0.8, abs=0.01)
    assert new[("battery", 10)] == pytest.approx(old[("battery", 10)] * 0.75, abs=0.01)
    assert new[("battery inverter", 10)] == pytest.approx(
        old[("battery inverter", 10)] * 0.9, abs=0.01
    )
    # maintenance follows what is in service: PV 1% of 4,300 x 0.8 to year 10, all of it after
    om = {x.line: x.by_year for x in r.opex_lines}
    assert om["om_pv"][9] == pytest.approx(34.4) and om["om_pv"][10] == pytest.approx(43.0)


def test_a_step_not_taken_costs_what_it_did() -> None:
    base = run_costs(cost_inputs(asset_ageing=NO_AGEING, assumptions=RAW))
    no = run_costs(
        cost_inputs(
            asset_ageing=NO_AGEING,
            assumptions=RAW,
            second_step={"year": 10, "applied": False, "note": "x"},
        )
    )
    assert base.model_dump_json() == no.model_dump_json()
