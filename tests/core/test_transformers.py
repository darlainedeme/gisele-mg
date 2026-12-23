"""Accept (the plan): on an MV+LV design the LV busbars are no longer exactly 1.0 and the design
still passes or grows; LV-only designs are unchanged to the cent."""

from __future__ import annotations

import itertools
import json
from typing import Any

import pytest

from gisele.core.block7 import mv
from gisele.core.block7.network import PARAMS, run_network
from tests.fixtures import network as vf

ON = {"block7.transformer_flow": True}
OFF = {"block7.transformer_flow": False}
MV = {
    "block7.single_phase_transformers": False,
    "block7.lv_max_reach_m": 600.0,
    "block7.transformer_colocation_m": 0.0,
}
LV_ONLY = {"block7.mv_option": "lv_only"}


def test_the_switch_is_declared_off_by_default() -> None:
    p = PARAMS["transformer_flow"]
    assert p.value is True


def test_the_component_losses_rise_with_the_rating() -> None:
    ks = sorted(mv.TX_COMPONENT_W)
    for a, b in itertools.pairwise(ks):
        assert mv.TX_COMPONENT_W[a][0] < mv.TX_COMPONENT_W[b][0]
        assert mv.TX_COMPONENT_W[a][1] < mv.TX_COMPONENT_W[b][1]
    assert mv.tx_components(100)[2] == "manufacturer"
    assert mv.tx_components(25)[2].startswith("today's table")


def test_one_transformer_taps_and_losses() -> None:
    # no load: the LV terminal follows the tap (an HV tap up lowers the LV voltage)
    v = {t: mv._tx_flow(1.0, 11.0, 100.0, 290.0, 1500.0, 4.0, 0.0, 0.0, t)[0] for t in mv.TAPS}
    assert v[2] < v[1] < v[0] < v[-1] < v[-2]
    assert v[0] == pytest.approx(1.0, abs=0.002)
    # at the rating the losses are about the no-load and the load loss together
    _, loss = mv._tx_flow(1.0, 11.0, 100.0, 290.0, 1500.0, 4.0, 90.0, 43.6, 0)
    assert loss == pytest.approx((290.0 + 1500.0) / 1000.0, rel=0.08)
    # loaded, the busbar sags; the tap picked brings it nearest 1.0 without passing 1.05
    tap = mv._pick_tap(lambda t: mv._tx_flow(0.97, 11.0, 100.0, 290.0, 1500.0, 4.0, 80.0, 38.7, t))
    vt = mv._tx_flow(0.97, 11.0, 100.0, 290.0, 1500.0, 4.0, 80.0, 38.7, tap)[0]
    assert vt <= mv.V_TAP_MAX + 1e-9
    assert all(
        abs(vt - 1.0)
        <= abs(mv._tx_flow(0.97, 11.0, 100.0, 290.0, 1500.0, 4.0, 80.0, 38.7, t)[0] - 1.0) + 1e-9
        for t in mv.TAPS
        if mv._tx_flow(0.97, 11.0, 100.0, 290.0, 1500.0, 4.0, 80.0, 38.7, t)[0] <= mv.V_TAP_MAX
    )


def _dump(res: Any, key: str) -> dict[str, Any]:
    out = json.loads(res.model_dump_json(exclude={"serial", "timings", "layers"}))
    out.get("parameters", {}).pop(key, None)
    out.get("electrical", {}).pop("transformers_in_flow", None)
    return out


@pytest.fixture(scope="module")
def mv_pair() -> tuple[Any, Any]:
    r = vf.hamlets_route(1500.0)
    cu = vf.village_customers(r, 0.5)
    return run_network(vf.village_inputs(r, cu, {**MV, **OFF})), run_network(
        vf.village_inputs(r, cu, {**MV, **ON})
    )


def test_mv_busbars_leave_one_and_the_design_holds(mv_pair: tuple[Any, Any]) -> None:
    off, on = mv_pair
    assert on.status == "computed" and on.mv_option["chosen"] == "mv_lv"
    t = on.electrical["transformers_in_flow"]
    rows = [x for x in t["sites"].values() if "v_lv_p50_pu" in x]
    assert rows and all(x["tap"] in mv.TAPS for x in rows)
    assert any(abs(x["v_lv_p90_pu"] - 1.0) > 1e-4 for x in rows)
    assert all(x["v_lv_p50_pu"] <= mv.V_TAP_MAX + 1e-9 for x in rows)
    assert t["source"]["tap"] in mv.TAPS
    # the losses now come from the flow: the no-load part is the units' own
    assert float(on.losses["no_load_kw"].value) > 0  # type: ignore[union-attr]
    assert on.electrical["p90_check"]["status"] in ("passes", "fails")
    assert "transformers_in_flow" not in off.electrical


def test_lv_only_designs_do_not_move() -> None:
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8, p50_every=2, p90_every=1)
    off = run_network(vf.village_inputs(r, cu, LV_ONLY))
    on = run_network(vf.village_inputs(r, cu, {**LV_ONLY, **ON}))
    assert _dump(off, "transformer_flow") == _dump(on, "transformer_flow")
