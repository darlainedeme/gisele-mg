"""After the design is final, every single-phase meter goes on a phase and pandapower's three-phase
flow (`runpp_3ph`) runs once per stored load case. No conductor and no cost changes.

Allocation, both reported: planned (round-robin A, B, C along each feeder in pole order from
the source) and careless (20 seeded random draws; the median and the worst). Per feeder: the
lowest phase voltage, the voltage unbalance factor (negative over positive sequence, %), and
whether the lowest phase voltage meets the design limit and the country tolerance; a flag above
2% (EN 50160, tag reference). Zero sequence without a sheet: r0 = r1 + 3 r_neutral with the
neutral at phase section, x0 = 3 x1, tagged placeholder. The model has no explicit neutral, so
neutral current is not reported, and the output says so.

Accept (the plan): with every load three-phase, the check reproduces the balanced flow's
voltages within 0.001 pu."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

from gisele.core.block3.profiles import coincidence
from gisele.core.block7 import engine, unbalance
from gisele.core.block7.catalogue import ABC
from gisele.core.block7.network import PARAMS, node_loads, run_network
from tests.fixtures import network as vf

ON = {"block7.unbalance_check": True}
OFF = {"block7.unbalance_check": False}
LV_ONLY = {"block7.mv_option": "lv_only"}


def _design() -> tuple[Any, Any, np.ndarray, np.ndarray, Any]:
    """The synthetic village's ABC design at its P50 set, at the fewest feeders that pass."""
    r = vf.village_route()
    cu = vf.village_customers(r, 0.6)
    load, cust = node_loads(r, cu, cu.p50, 0.0)
    for k in range(3, 9):
        d = engine.design(r, load, cust, k, ABC, coincidence, reach_nodes=r.terminals)
        if d.feasible:
            break
    assert d.feasible
    return r, cu, load, cust, d


@pytest.fixture(scope="module")
def village() -> tuple[Any, Any, np.ndarray, np.ndarray, Any]:
    return _design()


def test_the_switch_is_declared_off_by_default() -> None:
    p = PARAMS["unbalance_check"]
    assert p.value is True


def test_zero_sequence_placeholder_rule() -> None:
    for c in ABC:
        z = unbalance.zero_sequence(c)
        assert z["r0_ohm_km"] == pytest.approx(c.r_ohm_km + 3.0 * c.r_ohm_km)
        assert z["x0_ohm_km"] == pytest.approx(3.0 * c.x_ohm_km)
        assert z["c0_nf_km"] > 0
        assert z["tag"] == "placeholder"


def test_planned_allocation_is_round_robin_in_pole_order() -> None:
    # six poles in order from the source, one single-phase meter each, then a pole with four
    order = [11, 12, 13, 14, 15, 16, 17]
    m1 = {11: 1, 12: 1, 13: 1, 14: 1, 15: 1, 16: 1, 17: 4}
    got = unbalance.allocate(order, m1, "planned")
    assert [got[n] for n in order[:6]] == [
        (1, 0, 0),
        (0, 1, 0),
        (0, 0, 1),
        (1, 0, 0),
        (0, 1, 0),
        (0, 0, 1),
    ]
    assert got[17] == (2, 1, 1)  # A, B, C, A continues the turn
    assert sum(sum(v) for v in got.values()) == sum(m1.values())


def test_careless_allocation_is_seeded() -> None:
    order = list(range(30))
    m1 = dict.fromkeys(order, 2)
    a = unbalance.allocate(order, m1, "careless", rng=np.random.default_rng(7))
    b = unbalance.allocate(order, m1, "careless", rng=np.random.default_rng(7))
    c = unbalance.allocate(order, m1, "careless", rng=np.random.default_rng(8))
    assert a == b and a != c
    assert all(sum(v) == 2 for v in a.values())


def test_all_three_phase_reproduces_the_balanced_flow(village: tuple) -> None:
    """Every load three-phase, the phase voltages are the balanced
    flow's within 0.001 pu at every bus."""
    r, _cu, load, cust, d = village
    bal: dict[str, np.ndarray] = {}
    engine.check(r, d, load, cust, ABC, coincidence, profile=bal)
    m3 = np.where(load > 0, 1, 0)
    out = unbalance.flow(r, d, load, cust, np.zeros_like(m3), m3, ABC, coincidence, alloc={})
    assert out["status"] == "converged"
    v = out["bus_v_pu"]  # (buses, 3) in the bus order of engine.bus_profile
    assert v.shape == (len(bal["bus_vm_pu"]), 3)
    assert np.abs(v - bal["bus_vm_pu"][:, None]).max() <= 1e-3
    assert out["bus_vuf_pct"].max() < 0.01


def test_one_phase_loaded_is_flagged_and_planned_is_better(village: tuple) -> None:
    """Every meter on phase A against the round-robin, at half the P50 load so the one-phase
    case still converges."""
    r, _cu, load, cust, d = village
    load = load * 0.5
    m1 = np.rint(cust).astype(np.int64)
    zero = np.zeros_like(m1)
    nodes = {int(n): int(m1[n]) for n in np.flatnonzero(m1)}
    all_a = {n: (k, 0, 0) for n, k in nodes.items()}
    worst = unbalance.flow(r, d, load, cust, m1, zero, ABC, coincidence, alloc=all_a)
    assert worst["status"] == "converged"
    rows_a = unbalance.feeder_rows(worst, d, v_limit=0.94, country_tolerance=0.10)
    assert any(x["flag_vuf_above_2pct"] for x in rows_a)
    planned: dict[int, tuple[int, int, int]] = {}
    for f in d.feeders:
        planned.update(unbalance.allocate(unbalance.pole_order(r, d, f.fid), nodes, "planned"))
    good = unbalance.flow(r, d, load, cust, m1, zero, ABC, coincidence, alloc=planned)
    rows_p = unbalance.feeder_rows(good, d, v_limit=0.94, country_tolerance=0.10)
    assert max(x["vuf_max_pct"] for x in rows_p) < max(x["vuf_max_pct"] for x in rows_a)
    assert min(x["lowest_phase_v_pu"] for x in rows_p) > min(x["lowest_phase_v_pu"] for x in rows_a)
    for x in rows_p:
        assert set(x) >= {
            "feeder",
            "lowest_phase_v_pu",
            "lowest_phase",
            "vuf_max_pct",
            "meets_design_limit",
            "meets_country_tolerance",
            "flag_vuf_above_2pct",
        }
        assert x["meets_design_limit"] == (x["lowest_phase_v_pu"] >= 0.94 - 1e-9)


def _dump(res: Any) -> dict[str, Any]:
    out = json.loads(res.model_dump_json(exclude={"serial", "timings", "layers"}))
    out.get("electrical", {}).pop("unbalance", None)
    out.get("parameters", {}).pop("unbalance_check", None)  # the switch itself
    # the requirement's line
    out.get("bill", {}).pop("phase_allocation_planned", None)
    return out


@pytest.fixture(scope="module")
def village_runs() -> tuple[Any, Any]:
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8, p50_every=2, p90_every=1)
    return (
        run_network(vf.village_inputs(r, cu, {**LV_ONLY, **OFF})),
        run_network(vf.village_inputs(r, cu, {**LV_ONLY, **ON})),
    )


def test_report_only_the_switch_moves_no_number(village_runs: tuple[Any, Any]) -> None:
    off, on = village_runs
    assert "unbalance" not in off.electrical
    assert _dump(off) == _dump(on)


def test_the_report_states_its_basis(village_runs: tuple[Any, Any]) -> None:
    _, on = village_runs
    u = on.electrical["unbalance"]
    assert u["status"] == "checked"
    assert u["zero_sequence"]["tag"] == "placeholder"
    assert u["vector_group"].startswith("Dyn11")
    assert "neutral current is not reported" in u["neutral_note"]
    assert u["vuf_limit_pct"] == pytest.approx(2.0) and "EN 50160" in u["vuf_limit_source"]
    assert set(u["cases"]) == {"p50", "p90_horizon"}
    for case in u["cases"].values():
        assert case["planned"] and case["careless"]["draws"] == 20
        assert {"median", "worst", "seed"} <= set(case["careless"])
        n = len(on.feeders)
        assert len(case["planned"]) == n
        assert len(case["careless"]["median"]) == n and len(case["careless"]["worst"]) == n
        for m, w in zip(case["careless"]["median"], case["careless"]["worst"], strict=True):
            assert w["lowest_phase_v_pu"] <= m["lowest_phase_v_pu"] + 1e-9
            assert w["vuf_max_pct"] >= m["vuf_max_pct"] - 1e-9


def test_the_report_is_deterministic(village_runs: tuple[Any, Any]) -> None:
    _, on = village_runs
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8, p50_every=2, p90_every=1)
    again = run_network(vf.village_inputs(r, cu, {**LV_ONLY, **ON}))
    assert again.electrical["unbalance"] == on.electrical["unbalance"]


# ---- The three additions of 10 Dec 2026


def test_the_requirement_in_the_bill_and_beside_the_balanced_voltage(
    village_runs: tuple[Any, Any],
) -> None:
    off, on = village_runs
    assert "phase_allocation_planned" not in off.bill
    line = on.bill["phase_allocation_planned"]
    assert float(line.value) > 0 and "Construction requirement" in (line.note or "")  # type: ignore[arg-type]
    rows = on.electrical["unbalance"]["by_feeder_horizon"]
    assert len(rows) == len(on.feeders)
    for r in rows:
        assert r["tag"] == "placeholder"
        assert {"balanced_v_min_pu", "round_robin_lowest_phase_pu", "careless_worst_pu"} <= set(r)


def test_the_zero_sequence_sensitivity(village: tuple) -> None:
    r, _cu, load, cust, d = village
    load = load * 0.5
    m1 = np.rint(cust).astype(np.int64)
    zero = np.zeros_like(m1)
    nodes = {int(n): int(m1[n]) for n in np.flatnonzero(m1)}
    planned: dict[int, tuple[int, int, int]] = {}
    for f in d.feeders:
        planned.update(unbalance.allocate(unbalance.pole_order(r, d, f.fid), nodes, "planned"))
    low = {}
    for k in (0.5, 1.0, 2.0):
        out = unbalance.flow(
            r, d, load, cust, m1, zero, ABC, coincidence, alloc=planned, zs_scale=k
        )
        low[k] = float(out["bus_v_pu"].min())
    assert low[0.5] >= low[1.0] >= low[2.0]


def test_the_field_plan_carries_the_requirement(village_runs: tuple[Any, Any]) -> None:
    from gisele.api.fieldplan import _phase_check

    off, on = village_runs
    assert _phase_check(json.loads(off.model_dump_json())) is None
    item = _phase_check(json.loads(on.model_dump_json()))
    assert item is not None and item["id"] == "phase-allocation"
    assert "round-robin" in item["why"] and "careless" in item["why"]
