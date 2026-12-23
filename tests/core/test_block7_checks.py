"""Block 7's network checks: the power factor by class, each feeder's drop against the country's
tolerance and its losses, and a motor's start against its pole's dip and the inverter's surge.
Numbers worked by hand in the comments."""

from __future__ import annotations

import math

import numpy as np
import pytest

from gisele.core.block7 import checks
from gisele.core.block7.bom import SerialDesign
from gisele.core.block7.catalogue import ABC
from gisele.core.block7.network import PARAMS
from gisele.core.params import values

P = values(dict(PARAMS))


def _line(length_m: float) -> SerialDesign:
    """One feeder from the power house (node 0) to a pole (node 1), ABC 4x16, with the
    mill's building (0) on node 1."""
    return SerialDesign(
        fe_feeder=np.array([0]),
        fe_child=np.array([1]),
        fe_parent=np.array([0]),
        fe_len=np.array([length_m]),
        fe_cond=np.array([0]),
        fe_order=np.array([0]),
        node_feeder={1: 0},
        b_node=np.array([1]),
        b_drop=np.array([10.0]),
        b_meters=np.array([1]),
        b_meters_3ph=np.array([1]),
        edge_poles={1: 9.0},
        edge_kind={1: "road"},
        root=0,
    )


MILL = {"id": "m1", "building": 0, "type_id": "milling", "type": "Grain mill", "motor_kw": 11.0,
        "three_phase": True, "mill": True}  # fmt: skip


def test_a_productive_node_carries_more_reactive_power() -> None:
    node = np.array([0, 1, 1])
    peak = np.array([1.0, 2.0, 5.0])
    prod = np.array([0.0, 0.0, 5.0])
    tan = checks.node_tan(node, peak, None, prod, np.ones(3, bool), 2, 0.9, 0.9, 0.8)
    assert tan is not None
    t9, t8 = math.tan(math.acos(0.9)), math.tan(math.acos(0.8))
    assert tan[0] == pytest.approx(t9)
    assert tan[1] == pytest.approx((2 * t9 + 5 * t8) / 7)
    # one factor for every class: the engine's single factor, as before
    assert checks.node_tan(node, peak, None, prod, np.ones(3, bool), 2, 0.9, 0.9, 0.9) is None


def test_the_mill_dips_its_pole_on_line_and_a_soft_starter_fixes_it() -> None:
    """400 m of ABC 4x16 (R 0.764, X 0.04 ohm): 11 kW started direct on line is 6 x 11 /
    (0.85 x 0.8) = 97.1 kVA at 0.35 power factor, (0.764 x 33,970 + 0.04 x 90,920) /
    400^2 = 18.5%; a soft starter halves it, 9.2%."""
    rec = checks.motor_starting([MILL], _line(400.0), {0: ABC}, {1: 0.97}, {}, P, 10.0, 0)
    row = rec["rows"][0]
    dol, soft, vfd = row["methods"]
    assert dol["start_kva"] == pytest.approx(97.06, abs=0.01)
    assert dol["dip"] == pytest.approx(0.1849, abs=1e-3) and dol["network"] == "fails"
    assert soft["dip"] == pytest.approx(0.0925, abs=1e-3) and soft["network"] == "passes"
    assert soft["cost_usd"] == pytest.approx(385.0) and vfd["cost_usd"] == pytest.approx(990.0)
    assert row["network_pick"] == "soft starter" and row["path_m"] == 400.0
    # close to the power house it starts on line
    near = checks.motor_starting([MILL], _line(60.0), {0: ABC}, {1: 0.99}, {}, P, 10.0, 0)
    assert near["rows"][0]["network_pick"] == "direct on line"


def test_the_inverter_surge_decides_between_the_fixes() -> None:
    """A 40 kW inverter surges to 80 kVA: 97.1 kVA plus the 11.1 kVA of the site's 10 kW
    peak trips it on line; the soft starter's 48.5 + 11.1 fits. A 10 kW inverter (20 kVA)
    takes neither, nor the drive's 19.4 + 11.1."""
    rec = checks.motor_starting([MILL], _line(60.0), {0: ABC}, {1: 0.99}, {}, P, 10.0, 0)
    ok = checks.with_surge(rec, 40.0, P, "the preview's battery inverter")
    row = ok["rows"][0]
    assert row["verdict"] == "flagged, fixed" and row["fix"]["method"] == "soft starter"
    assert row["fix"]["cost_usd"] == pytest.approx(385.0)
    assert "ask the inverter for 108 kVA of surge" in row["text"]
    small = checks.with_surge(rec, 10.0, P, "the preview's battery inverter")["rows"][0]
    assert small["verdict"] == "flagged, no fix on the network"
    assert small["fix"]["inverter_kw_needed"] == pytest.approx(15.3, abs=0.1)
    big = checks.with_surge(rec, 60.0, P, "the preview's battery inverter")["rows"][0]
    assert big["verdict"] == "passes" and big["flag"] is None
    unsized = checks.with_surge(rec, None, P, "not sized")
    assert unsized["status"].startswith("network checked")
    assert unsized["rows"][0]["methods"][0]["inverter"] == "unknown"


def test_a_single_phase_motor_loads_one_phase_and_the_neutral() -> None:
    """A 3 kW thresher on one phase of the same 400 m: 6 times the three-phase formula,
    26.5 kVA at start, a 30% dip on line."""
    thresher = {**MILL, "type_id": "drying_threshing", "motor_kw": 3.0, "three_phase": False}
    row = checks.motor_starting([thresher], _line(400.0), {0: ABC}, {1: 0.97}, {}, P, 5.0, 0)[
        "rows"
    ][0]
    assert row["methods"][0]["dip"] == pytest.approx(0.303, abs=2e-3)
    assert row["phases"] == 1


def test_a_transformer_adds_its_own_dip() -> None:
    """Behind a 25 kVA unit at 4%: 4% x 97.1 / 25 x (0.55 x 0.35 + 0.83 x 0.94) = 15.1%
    on top of the line's."""
    alone = checks.motor_starting([MILL], _line(60.0), {0: ABC}, {1: 1.0}, {}, P, 0.0, 99)
    behind = checks.motor_starting(
        [MILL], _line(60.0), {0: ABC}, {1: 1.0}, {0: {"kva": 25.0}}, P, 0.0, 99
    )
    extra = behind["rows"][0]["methods"][0]["dip"] - alone["rows"][0]["methods"][0]["dip"]
    assert extra == pytest.approx(0.151, abs=2e-3)
    assert "25 kVA" in behind["rows"][0]["source"]


def test_every_feeder_against_the_country_tolerance() -> None:
    feeders = [
        {"feeder": 0, "voltage_drop_horizon": 0.05},
        {"feeder": 1, "voltage_drop_horizon": 0.12},
        {"feeder": 2, "voltage_drop_horizon": None},
    ]
    rec = checks.voltage_check(feeders, 0.06, 0.10, "the country table's", "the horizon")
    assert rec["status"] == "fails" and rec["feeders_over_country_limit"] == [1]
    assert rec["worst_feeder"] == 2 and rec["worst_drop"] == pytest.approx(0.12)
    assert rec["design_drop_limit"] == pytest.approx(0.06)
    assert checks.voltage_check(feeders[:1], 0.06, 0.10, "", "")["status"] == "passes"


def test_which_types_have_a_motor() -> None:
    assert checks.motor_kw("milling", "Grain mill", 11.0) == 11.0
    assert checks.motor_kw("retail_shop", "Retail shop", 0.35) is None
    # a v2 type outside the table, driven by a motor by its name
    assert checks.motor_kw("maize_hammer_mill", "Maize hammer mill", 7.5) == 7.5
    assert checks.is_mill("oil_pressing", "Oil pressing")


def test_the_village_design_carries_its_checks() -> None:
    """On the synthetic village with a mill on one house: each feeder's drop at the
    horizon and its losses (summing to the network's at the P50 peak), the voltage check
    against the 10% tolerance, and the mill's start. A mill at 0.8 power factor draws
    reactive power the households' 0.9 did not."""
    from dataclasses import replace

    from gisele.core.block7.network import run_network
    from tests.fixtures import network as vf

    r = vf.village_route()
    cu = vf.village_customers(r, 0.8)
    b = len(cu.ids) - 1  # the mill on the last house
    peak = cu.peak_kw.copy()
    peak[b] += 11.0 * 0.7
    prod = np.zeros(len(cu.ids))
    prod[b] = 11.0 * 0.7
    mill = {**MILL, "building": b}
    cu = replace(cu, peak_kw=peak, productive_kw=prod, motors=(mill,))
    off = {"block7.conductor_datasheets": False}
    res = run_network(vf.village_inputs(r, cu, {"block7.mode": "underground", **off}))
    assert res.status == "computed"
    rows = res.feeders
    assert all(x.voltage_drop_horizon is not None for x in rows)
    assert all(x.within_country_limit for x in rows)
    total = sum(float(x.losses_peak_kw or 0.0) for x in rows)
    assert total == pytest.approx(float(res.losses["peak_kw"].value or 0.0), abs=1e-3)
    pfs = [x.power_factor for x in rows if x.power_factor is not None]
    assert min(pfs) < 0.9  # the mill's feeder
    vc = res.electrical["voltage_check"]
    assert vc["status"] == "passes" and vc["country_tolerance"] == pytest.approx(0.10)
    assert vc["design_drop_limit"] == pytest.approx(0.06)
    ms = res.electrical["motor_starting"]
    assert ms["status"] == "network checked" and ms["rows"][0]["status"] == "checked"
    assert ms["rows"][0]["methods"][0]["method"] == "direct on line"


def test_the_surge_carries_the_site_hourly_peak_not_the_design_load() -> None:
    """The source carries the site's hourly peak when the motor starts (4 kW here), not the
    network's coincident design load (10 kW): a 12 kW source surges to 24 kVA, over the soft
    starter's 48.5 kVA plus 4.4, enough for the drive's 19.4 plus 4.4."""
    rec = checks.motor_starting([MILL], _line(60.0), {0: ABC}, {1: 0.99}, {}, P, 10.0, 0, 4.0)
    assert rec["site_peak_kw"] == 4.0
    out = checks.with_surge(rec, 12.0, P, "the preview's battery inverter and generator")
    assert out["surge_base_kva"] == pytest.approx(4.444, abs=1e-3)
    row = out["rows"][0]
    assert row["fix"]["method"] == "variable-speed drive" and row["fix"]["cost_usd"] == 990.0
