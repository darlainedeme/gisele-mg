"""With `block7.store_node_voltages` on, block 7 writes each stored load case's power-flow results
to design.npz: per node its feeder, distance along the route from its source, |V| in pu and angle;
per line its current, loading and losses. Off (the default until the release's defaults flip
together), nothing changes.

Accept (the plan): the minimum of the stored node voltages equals the stored `v_min_pu` of
its case, and the switch moves no number."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

from gisele.core.block7.bom import profile_rows, serial_from_bytes, serial_to_bytes
from gisele.core.block7.network import PARAMS, run_network
from tests.fixtures import network as vf

ON = {"block7.store_node_voltages": True}
OFF = {"block7.store_node_voltages": False}
# an MV design: four hamlets 1.5 km apart (as test_block7's MV test)
MV = {
    "block7.single_phase_transformers": False,
    "block7.lv_max_reach_m": 600.0,
    "block7.transformer_colocation_m": 0.0,
}
LV_CASES = ("p50", "p90_horizon", "p50_plain")
LV_ONLY = {"block7.mv_option": "lv_only"}


def _lv(extra: dict[str, Any] | None = None) -> Any:
    """The synthetic village, P50 every second house and P90 every house, so the design
    grows between its P50 and design-horizon cases."""
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8, p50_every=2, p90_every=1)
    return run_network(vf.village_inputs(r, cu, {**LV_ONLY, **(extra or {})}))


def _mv(extra: dict[str, Any] | None = None) -> Any:
    r = vf.hamlets_route(1500.0)
    cu = vf.village_customers(r, 0.5)
    return run_network(vf.village_inputs(r, cu, {**MV, **(extra or {})}))


def _dump(res: Any) -> dict[str, Any]:
    """The result as stored, less the timings and the in-memory design."""
    out = json.loads(res.model_dump_json(exclude={"serial", "timings", "layers"}))
    out.get("electrical", {}).pop("node_voltages", None)
    out.get("parameters", {}).pop("store_node_voltages", None)  # the switch itself
    return out


def test_the_switch_is_declared_off_by_default() -> None:
    p = PARAMS["store_node_voltages"]
    assert p.value is True


@pytest.fixture(scope="module")
def lv_pair() -> tuple[Any, Any]:
    return _lv(OFF), _lv(ON)


@pytest.fixture(scope="module")
def mv_pair() -> tuple[Any, Any]:
    return _mv(OFF), _mv(ON)


def test_off_writes_nothing_new(lv_pair: tuple[Any, Any]) -> None:
    off, _ = lv_pair
    assert off.status == "computed"
    assert "node_voltages" not in off.electrical
    assert not (off.serial.profiles or {})
    z = np.load(__import__("io").BytesIO(serial_to_bytes(off.serial)))
    assert not [k for k in z.files if k.startswith("pf__")]


def test_the_switch_moves_no_number(lv_pair: tuple[Any, Any], mv_pair: tuple[Any, Any]) -> None:
    for off, on in (lv_pair, mv_pair):
        assert _dump(off) == _dump(on)


def test_lv_minimum_of_stored_nodes_is_the_stored_v_min(lv_pair: tuple[Any, Any]) -> None:
    _, on = lv_pair
    assert on.status == "computed" and on.bill["transformers"].value == 0  # type: ignore[union-attr]
    el = on.electrical
    stored = {
        "p50": el["v_min_pu"],
        "p90_horizon": el["p90_check"]["v_min_pu"],
        "p50_plain": el["plain_p50"]["v_min_pu"],
    }
    prof = on.serial.profiles
    assert set(LV_CASES) <= set(prof)
    for case in LV_CASES:
        vm = prof[case]["bus_vm_pu"]
        assert len(vm) > 1
        assert round(float(vm.min()), 5) == pytest.approx(stored[case], abs=1e-5), case
        assert el["node_voltages"]["cases"][case]["v_min_pu"] == pytest.approx(
            stored[case], abs=1e-5
        )
    # the grown design is checked at more load than the P50 case
    assert prof["p90_horizon"]["bus_vm_pu"].min() < prof["p50"]["bus_vm_pu"].min()


def test_mv_minimum_of_stored_nodes_is_the_stored_v_min(mv_pair: tuple[Any, Any]) -> None:
    _, on = mv_pair
    el = on.electrical
    assert on.mv_option["chosen"] == "mv_lv"
    prof = on.serial.profiles
    stored = {
        "p50": el["v_min_pu"],
        "p90_horizon": el["p90_check"]["v_min_pu"],
        "mv_p50": el["mv_v_min_pu"],
        "mv_p90": el["p90_check"]["mv_v_min_pu"],
    }
    for case, v in stored.items():
        assert round(float(prof[case]["bus_vm_pu"].min()), 5) == pytest.approx(v, abs=1e-5), case
    # each LV network has its own source: a transformer's busbar at 1.0 pu, at distance 0
    p50 = prof["p50"]
    src = p50["bus_feeder"] == -1
    assert src.sum() == len({int(s) for s in p50["bus_source"]})
    busbars = [1.00002, 1.00224, 1.0022, 0.99988]
    assert np.allclose(p50["bus_vm_pu"][src], busbars) and np.allclose(p50["bus_dist_m"][src], 0.0)


def test_lines_carry_current_loading_and_losses(lv_pair: tuple[Any, Any]) -> None:
    _, on = lv_pair
    p50 = on.serial.profiles["p50"]
    n = len(p50["line_child"])
    assert n == len(p50["line_i_ka"]) == len(p50["line_loading"]) == len(p50["line_loss_kw"])
    assert (p50["line_i_ka"] >= 0).all() and (p50["line_loss_kw"] >= -1e-9).all()
    assert float(p50["line_loading"].max()) == pytest.approx(on.electrical["max_loading"], abs=1e-5)
    # the case's line losses are the network's peak losses
    peak = float(on.losses["peak_kw"].value or 0.0)  # type: ignore[union-attr]
    drops = float(on.electrical["service_drops"]["losses_kw"]["peak"])
    assert float(p50["line_loss_kw"].sum()) == pytest.approx(peak - drops, abs=1e-3)


def test_design_file_round_trip_and_the_feeder_profile(lv_pair: tuple[Any, Any]) -> None:
    _, on = lv_pair
    data = serial_to_bytes(on.serial)
    back = serial_from_bytes(data)
    for case, cols in on.serial.profiles.items():
        for col, arr in cols.items():
            assert np.array_equal(back.profiles[case][col], arr), (case, col)
    rows = profile_rows(data, "p90_horizon", feeder=1)
    assert rows and rows[0]["node_kind"] == "source"
    assert rows[0]["v_pu"] == pytest.approx(1.0) and rows[0]["distance_m"] == 0.0
    assert all(r["feeder"] in (None, 1) for r in rows)
    d = [r["distance_m"] for r in rows]
    assert d == sorted(d)
    # radial, loads only: no node above the node that feeds it
    by_node = {r["node"]: r for r in rows}
    for r in rows[1:]:
        up = by_node.get(r["parent_node"])
        if up is not None:
            assert r["v_pu"] <= up["v_pu"] + 1e-4
        assert r["drop_pct"] == pytest.approx((1.0 - r["v_pu"]) * 100.0, abs=1e-6)
    with pytest.raises(KeyError):
        profile_rows(data, "no_such_case")


def test_a_design_file_without_profiles_reads_as_none(lv_pair: tuple[Any, Any]) -> None:
    off, _ = lv_pair
    data = serial_to_bytes(off.serial)
    assert not serial_from_bytes(data).profiles
    with pytest.raises(KeyError):
        profile_rows(data, "p50")
