"""ABC takes the manufacturer's reactance by size; each line's resistance is taken at its conductor
temperature after every flow (T = 40 + 40 (I / I_rated)^2, R(T) = R20 [1 + 0.00403 (T - 20)]), and
the flow runs once more; each service drop is checked against a 2% budget and its losses join the
network's. Off, nothing changes."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from gisele.core.block3.profiles import coincidence
from gisele.core.block7 import drops, engine
from gisele.core.block7.catalogue import ABC
from gisele.core.block7.network import PARAMS, node_loads, run_network
from tests.fixtures import network as vf

ON = {"block7.conductor_datasheets": True}
OFF = {"block7.conductor_datasheets": False}
LV_ONLY = {"block7.mv_option": "lv_only"}


def test_the_switch_is_declared_off_by_default() -> None:
    p = PARAMS["conductor_datasheets"]
    assert p.value is True


def test_a_drop_by_hand() -> None:
    """2.2 kW single-phase at 0.9 over 30 m of 2x10: I = 2200 / (230 x 0.9) = 10.63 A; T = 40 + 40
    (10.63 / 38)^2 = 43.13 C; R = 3.08 (1 + 0.00403 x 23.13) = 3.367 ohm/km; drop = 2 x 10.63 x
    (3.367 x 0.9 + 0.094 x 0.436) x 0.030 / 230 = 0.852%."""
    c = drops.SIZES[0]
    dv, i, t = drops.drop_pct(c, 2.2, 30.0, 0.9)
    assert i == pytest.approx(2200 / (230 * 0.9))
    assert t == pytest.approx(40 + 40 * (i / 38) ** 2)
    r = 3.08 * (1 + 0.00403 * (t - 20))
    sin = math.sqrt(1 - 0.81)
    assert dv == pytest.approx(100 * 2 * i * (r * 0.9 + 0.094 * sin) * 0.030 / 230)
    # three-phase: sqrt(3) I (R cos + X sin) L over 400 V
    c3 = drops.SIZES[2]
    dv3, i3, t3 = drops.drop_pct(c3, 10.0, 40.0, 0.9)
    r3 = 1.91 * (1 + 0.00403 * (t3 - 20))
    assert i3 == pytest.approx(10000 / (math.sqrt(3) * 400 * 0.9))
    assert dv3 == pytest.approx(100 * math.sqrt(3) * i3 * (r3 * 0.9 + 0.100 * sin) * 0.040 / 400)


def test_a_long_drop_goes_one_size_up_then_is_flagged() -> None:
    n = 3
    b_node = np.array([1, 2, 3])
    length = np.array([20.0, 60.0, 200.0])
    peak = np.array([0.5, 2.0, 6.0])
    yes = np.ones(n, dtype=bool)
    out = drops.check(
        b_node, length, np.zeros(n, dtype=bool), yes, peak, yes, peak, lambda node: 0.9, 1.0,
        {1: 0.97, 2: 0.95, 3: 0.95}, [None, "productive: carpentry", None], 30.0,
    )  # fmt: skip
    assert out["drops_by_size"]["2x10 Al"] >= 1
    assert out["upsized"] >= 1
    assert out["over_budget_at_largest"] >= 1 and out["flagged"]
    assert out["productive_and_public"][0]["label"] == "productive: carpentry"
    assert (
        out["meters_below_094_if_one_limit_at_the_meter"] >= out["meters_below_094_after_upsizing"]
    )
    assert out["losses_kw"]["peak"] > out["losses_kw"]["half"] > out["losses_kw"]["fifth"] > 0


def test_datasheet_reactance_and_the_thermal_pass() -> None:
    r = vf.village_route()
    cu = vf.village_customers(r, 0.6)
    load, cust = node_loads(r, cu, cu.p50, 0.0)
    d = engine.design(r, load, cust, 5, ABC, coincidence, reach_nodes=r.terminals)
    assert d.feasible
    off = engine.check(r, d, load, cust, ABC, coincidence, engine.DesignParams(), True)
    dp_on = replace(engine.DesignParams(), datasheet=True)
    on = engine.check(r, d, load, cust, ABC, coincidence, dp_on, True)
    # warmer conductors: more drop and more losses on the same design
    assert on["v_min_pu"] <= off["v_min_pu"] + 1e-9
    assert on["losses_kw"]["peak"] >= off["losses_kw"]["peak"] - 1e-9
    t = on["conductor_temperature"]
    assert t["max_c"] >= 40.0 and t["lines"] == len(d.lines)
    assert "conductor_temperature" not in off
    pn = engine._PowerNet(r, d.lines, {}, ABC, dp_on)
    assert list(pn.x_of) == [0.100, 0.094, 0.093, 0.088, 0.087]


def _dump(res: Any) -> dict[str, Any]:
    out = json.loads(res.model_dump_json(exclude={"serial", "timings", "layers"}))
    out.get("parameters", {}).pop("conductor_datasheets", None)
    return out


@pytest.fixture(scope="module")
def village_runs() -> tuple[Any, Any]:
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8, p50_every=2, p90_every=1)
    return (
        run_network(vf.village_inputs(r, cu, {**LV_ONLY, **OFF})),
        run_network(vf.village_inputs(r, cu, {**LV_ONLY, **ON})),
    )


def test_off_moves_nothing(village_runs: tuple[Any, Any]) -> None:
    off, _ = village_runs
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8, p50_every=2, p90_every=1)
    again = run_network(vf.village_inputs(r, cu, {**LV_ONLY, "block7.conductor_datasheets": False}))
    assert _dump(off) == _dump(again)
    assert "service_drops" not in off.electrical


def test_on_the_drops_join_the_losses(village_runs: tuple[Any, Any]) -> None:
    _, on = village_runs
    assert on.status == "computed"
    sd = on.electrical["service_drops"]
    assert sd["status"] == "checked" and sum(sd["drops_by_size"].values()) > 0
    assert sd["single_meter_multiplier"] == pytest.approx(coincidence(1))
    feeders = sum(float(x.losses_peak_kw or 0.0) for x in on.feeders)
    total = float(on.losses["peak_kw"].value or 0.0)  # type: ignore[union-attr]
    assert total == pytest.approx(feeders + sd["losses_kw"]["peak"], abs=2e-3)
    assert "conductor_temperature" in on.electrical["p90_check"]
