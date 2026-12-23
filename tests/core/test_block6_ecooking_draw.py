"""Tests of block6 ecooking draw."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any

import pytest

from gisele.core.block6 import ecooking as ed
from gisele.core.block6 import supply as s6
from gisele.core.canonical import canonical_json
from gisele.core.types import Tag
from tests.core.test_block6 import _inputs

# The own case: 13.25 participants on block 3's test village at 25%, each with a 1 kW EPC
COOK = {
    "status": "computed",
    "participants": 13.25,
    "participants_tag": "default",
    "participants_note": "the test village at 25%",
    "device_kw": 1.0,
    "device_tag": "proxy",
    "device_note": "an EPC's input power",
}
ON = {"block6.ecooking_draw_check": True}


def _check(cook: Mapping[str, Any], **kw: Any) -> dict[str, Any]:
    """The record as stored: its values as JSON."""
    out: dict[str, Any] = json.loads(canonical_json(ed.check(cook, **kw)))
    return out


def test_the_switch_ships_off_with_the_bound_as_its_coincidence() -> None:
    assert s6.PARAMS["ecooking_draw_check"].value is False
    assert "coincident draw" in s6.PARAMS["ecooking_draw_check"].basis
    assert "sizes nothing" in s6.PARAMS["ecooking_draw_check"].basis
    c = s6.PARAMS["ecooking_coincidence"]
    assert c.value == 1.0 and "placeholder (D)" in c.basis and "bound" in c.basis
    assert set(ed.PARAM_KEYS) == {k for k in s6.PARAMS if k.startswith("ecooking")}


def test_the_draw_is_participants_times_the_device_times_the_coincidence() -> None:
    r = _check(COOK, coincidence=1.0, inverter_kw=20.0, firm_kw=20.0)
    assert r["status"] == "within" and r["flag"] is None
    # all at once, 13.25 cookers at 1 kW draw 13.25 kW, where the busiest hour's mean is ~1 kW
    assert r["draw_kw"]["value"] == 13.25 and r["draw_kw"]["unit"] == "kW"
    assert "not an hourly mean" in r["draw_kw"]["note"]
    # the product of a D take-up, a P device and a D coincidence reads D
    assert r["draw_kw"]["tag"] == "default"
    assert r["participants"]["tag"] == "default" and r["device_kw"]["tag"] == "proxy"
    assert r["coincidence"]["tag"] == "default" and "bound" in r["coincidence"]["note"]
    assert _check(COOK, coincidence=0.5, inverter_kw=20.0, firm_kw=20.0)["draw_kw"]["value"] == (
        6.625
    )
    assert "sizes" in r and r["sizes"].startswith("nothing")


def test_above_the_inverter_is_flagged_and_says_whether_the_generators_carry_it() -> None:
    r = _check(COOK, coincidence=1.0, inverter_kw=5.0, firm_kw=17.0)
    assert r["status"] == "above_inverter"
    assert "draw alone" in r["flag"] and "inverter-charger's 5.0 kW nameplate" in r["flag"]
    assert "within the firm 17.0 kW nameplate" in r["flag"]
    assert "the other load at the same time not counted" in r["flag"]
    r = _check(COOK, coincidence=1.0, inverter_kw=5.0, firm_kw=10.0)
    assert r["status"] == "above_firm"
    assert "5.0 kW nameplate and the firm 10.0 kW nameplate" in r["flag"]
    # never "carries": the cookers alone against the nameplate say nothing of delivery
    for firm in (10.0, 17.0, 20.0):
        assert "carr" not in str(_check(COOK, coincidence=1.0, inverter_kw=5.0, firm_kw=firm))


def test_it_is_a_component_screen_and_says_what_it_does_not_assess() -> None:
    for inv, firm in ((20.0, 20.0), (5.0, 17.0), (5.0, 10.0)):
        r = _check(COOK, coincidence=1.0, inverter_kw=inv, firm_kw=firm)
        assert r["screen"] == "the cooking component against the plant's nameplate"
        assert r["rule"].startswith("a cooking-component screen against nameplate")
        for part in ("other load", "state of charge", "fuel and availability", "feeder"):
            assert part in r["not_assessed"], part
        assert "not a service the plant is shown to deliver" in r["not_assessed"]
    # at the inverter exactly, within
    assert _check(COOK, coincidence=1.0, inverter_kw=13.25, firm_kw=13.25)["status"] == "within"


@pytest.mark.parametrize("c", [0.0, -0.1, 1.5, math.nan, math.inf])
def test_a_coincidence_outside_zero_to_one_runs_no_check(c: float) -> None:
    r = _check(COOK, coincidence=c, inverter_kw=5.0, firm_kw=5.0)
    assert r["status"] == "not_evaluated" and "coincidence" in r["reason"]
    assert "draw_kw" not in r and "flag" not in r


def test_an_unevaluated_case_runs_no_check_and_says_why() -> None:
    r = _check(
        {"status": "not_evaluated", "reason": "menu events are not evaluated"},
        coincidence=1.0,
        inverter_kw=5.0,
        firm_kw=5.0,
    )
    assert r["status"] == "not_evaluated" and r["reason"] == "menu events are not evaluated"
    assert "draw_kw" not in r


def test_an_edited_coincidence_keeps_its_tag_and_basis() -> None:
    r = _check(
        COOK,
        coincidence=0.3,
        coincidence_tag=Tag.USER,
        coincidence_basis="the operator's own logger",
        inverter_kw=5.0,
        firm_kw=5.0,
    )
    assert r["coincidence"]["tag"] == "user"
    assert "the operator's own logger" in r["coincidence"]["note"]
    assert r["draw_kw"]["tag"] == "user"


@pytest.fixture(scope="module")
def village() -> tuple[s6.SupplyResult, s6.SupplyResult]:
    return s6.run_supply(_inputs(ecooking=COOK)), s6.run_supply(
        _inputs(ecooking=COOK, assumptions=ON)
    )


def test_off_is_mains_bytes(village: tuple[s6.SupplyResult, s6.SupplyResult]) -> None:
    off, _ = village
    assert canonical_json(off) == canonical_json(s6.run_supply(_inputs()))
    dumped = off.model_dump(mode="json")
    assert "ecooking_draw" not in dumped
    assert not set(ed.PARAM_KEYS) & set(dumped["parameters"])
    # on, without block 3's cooking: no record
    alone = s6.run_supply(_inputs(assumptions=ON)).model_dump(mode="json")
    assert "ecooking_draw" not in alone


def test_the_check_moves_no_size_or_cost(village: tuple[s6.SupplyResult, s6.SupplyResult]) -> None:
    off, on = village
    a, b = off.model_dump(mode="json"), on.model_dump(mode="json")
    for k in ("sizes", "energy_kwh", "npc", "lcoe_usd_kwh", "fuel", "shares", "power_floor"):
        assert a[k] == b[k], k
    rec = b["ecooking_draw"]
    assert rec["inverter_kw"]["value"] == round(b["sizes"]["battery_inverter_kw"]["value"], 3)
    firm = b["sizes"]["battery_inverter_kw"]["value"] + b["sizes"]["genset_kw"]["value"]
    assert rec["firm_kw"]["value"] == pytest.approx(firm, abs=1e-3)
    assert rec["draw_kw"]["value"] == 13.25
    assert rec["status"] in ("within", "above_inverter", "above_firm")
    assert (rec["flag"] is None) == (rec["status"] == "within")
    assert b["parameters"]["ecooking_draw_check"]["value"] is True
    assert b["parameters"]["ecooking_coincidence"]["value"] == 1.0
