"""Its own catalogue line, so a pole cabinet can stand in for it later.

The screen: the battery inverter's fault current, 1.2 times its rated current at 400 V three-phase
(a placeholder), against the current that trips each feeder's breaker for sure, 10 times its rating
(a placeholder: the top of the C curve's instant band). The loop impedance is not counted, which can
only raise the fault current, so the screen can miss a failure but never invents one.

Off, both switches leave block 8 as it is, bit for bit.
"""

from __future__ import annotations

import dataclasses
import math
from pathlib import Path

import pytest

from gisele.core.block8 import costing as c8
from gisele.core.block8.costing import CostResult, run_costs
from gisele.core.types import Tag
from tests.core.test_block8 import NO_AGEING, _line, _typical_site

ROOT = Path(__file__).resolve().parents[2]
TABLES = ROOT / "packages/data/src/gisele/data/tables"
OFF = {"block8.outside_meter_box": False, "block8.failed_screen_rcd": False}
# each switch alone, the other off (both are on by default)
BOX = {**OFF, "block8.outside_meter_box": True}
RCD = {**OFF, "block8.failed_screen_rcd": True}
INVERTER_KW = 46.83
BREAKERS = {"0": 60.0, "1": 60.0, "2": 100.0, "3": 60.0, "4": 60.0}


def _site(breakers: dict[str, float] | None = None, **kw: object):  # type: ignore[no-untyped-def]
    """The typical site of tests/core/test_block8.py (11.5 kW of battery inverter, 197
    single-phase meters, one feeder), with its feeder breakers."""
    base = _typical_site(asset_ageing=NO_AGEING, **kw)
    q = dataclasses.replace(base.quantities, feeder_breakers_a=breakers or {"0": 60.0})
    return dataclasses.replace(base, quantities=q)


def _numbers(r: CostResult) -> dict[str, object]:
    """Everything block 8 computes but the parameter rows (which name the switches) and the
    screen's record."""
    return r.model_dump(exclude={"parameters", "protection_screen"})


def test_the_switches_ship_on_and_the_screen_is_placeholder() -> None:
    for name in ("outside_meter_box", "failed_screen_rcd"):
        p = c8.PARAMS[name]
        assert p.value is True and p.unit == "on/off", name
    assert "Art 17(5)" in c8.PARAMS["outside_meter_box"].basis
    assert "never blocks" in c8.PARAMS["failed_screen_rcd"].basis
    assert c8.PARAMS["inverter_fault_multiple"].value == 1.2
    assert c8.PARAMS["breaker_trip_multiple"].value == 10.0
    for name in ("inverter_fault_multiple", "breaker_trip_multiple"):
        assert "placeholder" in c8.PARAMS[name].basis, name
    assert c8.SCREEN_LINE_V == 400.0


def test_the_screen() -> None:
    s = c8.protection_screen(INVERTER_KW, BREAKERS)
    fault = INVERTER_KW * 1000.0 / (math.sqrt(3) * 400.0) * 1.2
    assert s.status == "fail"
    assert s.fault_a == pytest.approx(fault) and s.fault_a == pytest.approx(81.1, abs=0.05)
    assert s.trips_up_to_a == pytest.approx(fault / 10.0)  # the largest breaker it trips
    assert s.feeders == 5 and s.failed == ["0", "1", "2", "3", "4"]
    assert s.inverter_kw == INVERTER_KW and s.breakers_a == BREAKERS  # what it saw
    # a breaker trips once the fault current reaches the multiple of its rating
    edge = c8.protection_screen(INVERTER_KW, {"0": fault / 10.0 - 0.01, "1": fault / 10.0 + 0.01})
    assert edge.failed == ["1"] and edge.status == "fail"
    big = c8.protection_screen(700.0, {"0": 60.0, "1": 100.0})  # 1,212 A of fault current
    assert big.status == "pass" and big.failed == [] and big.feeders == 2
    # the multiples are the caller's
    s2 = c8.protection_screen(INVERTER_KW, {"0": 16.0}, fault_multiple=1.2, trip_multiple=5.0)
    assert s2.status == "pass"  # a B16 trips at 80 A
    # nothing to screen: not assessed, never a failure
    for kw, br in ((0.0, BREAKERS), (INVERTER_KW, {})):
        n = c8.protection_screen(kw, br)
        assert n.status == "not_assessed" and n.failed == [] and n.fault_a is None
        assert n.message


def test_off_is_block_8_as_it_was_bit_for_bit() -> None:
    off = run_costs(_site(assumptions=OFF))
    lines = {x.line for x in off.capex_lines}
    assert not lines & {"meter_box_outside", "rcd_feeder"}
    assert not any("protection screen" in w for w in off.warnings)
    for name in ("outside_meter_box", "failed_screen_rcd"):
        assert off.parameters[name].value is False
        assert off.parameters[name].tag == Tag.USER


def test_today_carries_both_lines() -> None:
    today = run_costs(_site())
    lines = {x.line for x in today.capex_lines}
    assert {"meter_box_outside", "rcd_feeder"} <= lines  # the synthetic site fails the screen
    for name in ("outside_meter_box", "failed_screen_rcd"):
        assert today.parameters[name].value is True
        assert today.parameters[name].tag == Tag.DEFAULT


def test_the_screen_is_recorded_while_its_cost_is_off() -> None:
    """06: "informational screening remains distinct" from the remedy's cost. Off, block 8
    records the screen and adds no line, warning or note."""
    r = run_costs(_site(assumptions=OFF))
    assert r.protection_screen is not None and r.protection_screen.status == "fail"
    assert r.protection_screen.failed == ["0"]


def test_the_outside_box_on_every_meter() -> None:
    off = run_costs(_site(assumptions=OFF))
    on = run_costs(_site(assumptions=BOX))
    box = next(x for x in on.capex_lines if x.line == "meter_box_outside")
    meters = sum(
        x.quantity for x in off.capex_lines if x.line in ("meter_1ph", "meter_3ph", "meter_anchor")
    )
    assert box.quantity == meters == 197 and box.group == "connections"
    assert box.amount_usd.value == pytest.approx(197 * 30.0)
    # phased with the meters it houses
    assert box.phasing == next(x for x in on.capex_lines if x.line == "meter_1ph").phasing
    # every other hardware line is as it was; the soft shares and taxes go on the box too
    for x in (x for x in off.capex_lines if x.group in c8.HARDWARE):
        assert _line(on, x.line) == pytest.approx(float(x.amount_usd.value)), x.line  # type: ignore[arg-type]
    grew = on.headlines["capex_total"].value - off.headlines["capex_total"].value  # type: ignore[operator]
    assert grew > 197 * 30.0
    # the box outlives the meter: the meters' replacements are the meters' alone
    assert [x.model_dump() for x in on.replacements] == [x.model_dump() for x in off.replacements]
    assert on.status == "computed"


def test_the_box_counts_three_phase_and_anchor_meters_too() -> None:
    base = _site(assumptions=BOX)
    q = dataclasses.replace(base.quantities, meters_1ph=10, meters_3ph=3, meters_anchor=2)
    r = run_costs(dataclasses.replace(base, quantities=q))
    assert next(x for x in r.capex_lines if x.line == "meter_box_outside").quantity == 15


def test_one_rcd_a_failed_feeder_and_a_warning() -> None:
    q = {"0": 60.0, "1": 60.0, "2": 100.0}
    off = run_costs(_site(q, assumptions=OFF))
    on = run_costs(_site(q, assumptions=RCD))
    rcd = next(x for x in on.capex_lines if x.line == "rcd_feeder")
    assert rcd.quantity == 3 and rcd.group == "network"
    assert rcd.amount_usd.value == pytest.approx(3 * 150.0)
    for x in (x for x in off.capex_lines if x.group in c8.HARDWARE):
        assert _line(on, x.line) == pytest.approx(float(x.amount_usd.value)), x.line  # type: ignore[arg-type]
    warned = [w for w in on.warnings if "protection screen" in w]
    assert len(warned) == 1
    assert "3 of 3 feeders" in warned[0]
    # a warning, never a block: the design is costed as before
    assert on.status == "computed" and on.headlines["capex_total"].value
    assert on.protection_screen is not None and on.protection_screen.failed == ["0", "1", "2"]


def test_a_feeder_that_passes_gets_no_rcd() -> None:
    base = _site({"0": 60.0}, assumptions=RCD)
    q = dataclasses.replace(base.quantities, battery_inverter_kw=500.0)
    r = run_costs(dataclasses.replace(base, quantities=q))
    assert "rcd_feeder" not in {x.line for x in r.capex_lines}
    assert not any("protection screen" in w for w in r.warnings)
    assert r.protection_screen is not None and r.protection_screen.status == "pass"


def test_not_assessed_says_so_and_adds_nothing() -> None:
    base = _typical_site(asset_ageing=NO_AGEING, assumptions=RCD)  # no feeder breakers handed over
    r = run_costs(base)
    assert "rcd_feeder" not in {x.line for x in r.capex_lines}
    assert r.protection_screen is not None and r.protection_screen.status == "not_assessed"
    assert any("protection screen" in n and "not assessed" in n for n in r.notes), r.notes
    assert r.status == "computed"


def test_both_on_add_up() -> None:
    both = run_costs(_site(BREAKERS))  # both on: the defaults
    lines = {x.line: x for x in both.capex_lines}
    assert lines["meter_box_outside"].quantity == 197
    assert lines["rcd_feeder"].quantity == 5  # 11.5 kW trips nothing of 60 A or more
