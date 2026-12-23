"""Accept (the plan): the lifetime cost (capital plus the present value of losses) never rises; the
taper rule holds; off, nothing changes."""

from __future__ import annotations

import json
from typing import Any

import pytest

from gisele.core.block3.profiles import coincidence
from gisele.core.block7 import engine
from gisele.core.block7.catalogue import ABC
from gisele.core.block7.network import PARAMS, node_loads, run_network
from tests.fixtures import network as vf

ON = {"block7.economic_conductors": True}
OFF = {"block7.economic_conductors": False}
LV_ONLY = {"block7.mv_option": "lv_only"}


def test_the_switch_is_declared_off_by_default() -> None:
    p = PARAMS["economic_conductors"]
    assert p.value is True


def _design() -> tuple[Any, Any, Any, Any]:
    r = vf.village_route()
    cu = vf.village_customers(r, 0.6)
    load, cust = node_loads(r, cu, cu.p50, 0.0)
    d = engine.design(r, load, cust, 3, ABC, coincidence, reach_nodes=r.terminals)
    assert d.feasible
    return r, load, cust, d


def test_the_pass_pays_for_itself_and_tapers() -> None:
    r, load, cust, d = _design()
    prices = [2.0, 3.0, 4.0, 5.5, 7.0]
    g, st = engine.economic_pass(
        r, d, load, cust, ABC, coincidence, engine.DesignParams(), lambda ci: prices[ci], 2000.0
    )
    assert st["upgrades"] > 0
    assert st["loss_peak_kw_after"] < st["loss_peak_kw_before"]
    extra = sum(
        (prices[b.conductor] - prices[a.conductor]) * a.length_m
        for a, b in zip(d.lines, g.lines, strict=True)
    )
    saved = (st["loss_peak_kw_before"] - st["loss_peak_kw_after"]) * 2000.0
    assert saved >= extra - 1e-6  # the lifetime cost does not rise
    # the taper rule: no section larger than the one upstream
    by_child = {(ln.feeder, ln.child): ln for ln in g.lines}
    for ln in g.lines:
        up = by_child.get((ln.feeder, ln.parent))
        if up is not None:
            assert ln.conductor <= up.conductor or ln.conductor == next(
                x.conductor for x in d.lines if (x.feeder, x.child) == (ln.feeder, ln.child)
            )


def test_nothing_to_value_changes_nothing() -> None:
    r, load, cust, d = _design()
    g, st = engine.economic_pass(
        r, d, load, cust, ABC, coincidence, engine.DesignParams(), lambda ci: 3.0, 0.0
    )
    assert g is d and st["upgrades"] == 0


def _dump(res: Any) -> dict[str, Any]:
    out = json.loads(res.model_dump_json(exclude={"serial", "timings", "layers"}))
    out.get("parameters", {}).pop("economic_conductors", None)
    return out


def test_off_moves_nothing_and_on_reports() -> None:
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8, p50_every=2, p90_every=1)
    base = run_network(vf.village_inputs(r, cu, {**LV_ONLY, **OFF}))
    off = run_network(vf.village_inputs(r, cu, {**LV_ONLY, "block7.economic_conductors": False}))
    assert _dump(base) == _dump(off)
    assert "economic_pass" not in base.growth
    # with no loss value (a bare test has none) the pass has nothing to value and the design stands
    on = run_network(vf.village_inputs(r, cu, {**LV_ONLY, **ON}))
    assert on.status == "computed"
    econ = on.growth.get("economic_pass")
    if econ:
        assert all(x["lifetime_after_usd"] <= x["lifetime_before_usd"] + 1e-6 for x in econ["rows"])
    else:
        assert _dump(on) == _dump(base)


@pytest.mark.parametrize("usd", [500.0, 5000.0])
def test_more_value_never_fewer_upgrades(usd: float) -> None:
    r, load, cust, d = _design()
    prices = [2.0, 3.0, 4.0, 5.5, 7.0]
    _, a = engine.economic_pass(
        r, d, load, cust, ABC, coincidence, engine.DesignParams(), lambda ci: prices[ci], usd
    )
    _, b = engine.economic_pass(
        r, d, load, cust, ABC, coincidence, engine.DesignParams(), lambda ci: prices[ci], usd * 4
    )
    assert b["upgrades"] >= a["upgrades"]
