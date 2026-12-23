"""Block 7, the distribution network.

The numbers below were produced by this code and pin it against change.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import replace
from typing import Any

import numpy as np
import pytest
import shapely

from gisele.core import canonical
from gisele.core.block3.profiles import coincidence
from gisele.core.block7 import engine
from gisele.core.block7.bom import prune
from gisele.core.block7.catalogue import ABC, NAYY, smallest_breaker, smallest_conductor
from gisele.core.block7.graph import Route, RouteInputs, RouteParams, route
from gisele.core.block7.network import (
    lifetime,
    node_loads,
    plot_search_gate,
    rank_plots,
    run_network,
    search_plots,
    weigh_plots,
)
from gisele.core.types import Tag
from tests.fixtures import network as vf

UNDERGROUND_5 = {"block7.mode": "underground", "block7.k_min": 5, "block7.k_max": 5}


@pytest.fixture(scope="module")
def village() -> tuple:
    r = vf.village_route()
    return r, vf.village_customers(r, kw_each=0.8)


def test_synthetic_regression_to_the_metre(village: tuple) -> None:
    """Drawn at the 5% drop limit; the 6% default carries the same village on thinner cable."""
    r, cu = village
    res = run_network(vf.village_inputs(r, cu, {**UNDERGROUND_5, "block7.v_min_pu": 0.95}))
    assert res.status == "computed" and res.feeders_chosen == 5
    cable = {k: round(float(v.value)) for k, v in res.cable_m.items()}  # type: ignore[arg-type]
    assert cable == {"NAYY 4x50 SE": 1740, "NAVY 4x70 SE": 1444, "NAYY 4x120 SE": 830}
    assert round(float(res.lengths["cable_total_m"].value)) == 4014  # type: ignore[arg-type]
    # the LV cable over the service drops is named for them, not for connections
    assert "per_connection_m" not in res.lengths
    assert "per service drop" in (res.lengths["per_service_drop_m"].note or "")
    assert res.electrical["v_min_pu"] == pytest.approx(0.95012, abs=5e-6)
    assert res.protection["grid_reference_sc_ratio"] == pytest.approx(8.9017, abs=5e-5)
    six = run_network(vf.village_inputs(r, cu, UNDERGROUND_5))
    cable = {k: round(float(v.value)) for k, v in six.cable_m.items()}  # type: ignore[arg-type]
    assert cable == {"NAYY 4x50 SE": 2470, "NAVY 4x70 SE": 1134, "NAYY 4x120 SE": 410}
    assert 0.94 <= six.electrical["v_min_pu"] < 0.95


def test_drops_shorten_the_backbone() -> None:
    r = vf.village_route()
    every = vf.village_route(RouteParams(max_drop_m=0.01, drop_target_m=0.0, min_drop_m=0.0))
    assert r.stats["tree_length_m"] <= 0.75 * every.stats["tree_length_m"]
    drops = r.drop_m[r.building_node >= 0]
    assert drops.max() <= 100.0 + 1e-6 and drops.min() >= 10.0


def _orphans(d, keep: np.ndarray, active: set[int]) -> int:
    """Kept edges whose child end has neither a kept edge below it on the same feeder
    nor a connected customer of that feeder."""
    kept = [(int(d.fe_feeder[i]), int(d.fe_child[i]), int(d.fe_parent[i])) for i in keep]
    parents = {(f, p) for f, _, p in kept}
    return sum(
        1
        for f, c, _ in kept
        if (f, c) not in parents and not (c in active and d.node_feeder.get(c) == f)
    )


def test_prune_never_lengthens_leaves_no_orphan_and_is_fast(village: tuple) -> None:
    """Half the buildings removed at random, 50 times."""
    r, cu = village
    res = run_network(vf.village_inputs(r, cu, UNDERGROUND_5))
    d = res.serial
    full = prune(d, np.ones(len(cu.ids), dtype=bool))
    rng = np.random.default_rng(3)
    worst = 0.0
    for _ in range(50):
        keep = rng.random(len(cu.ids)) < 0.5
        t = time.perf_counter()
        pr = prune(d, keep)
        worst = max(worst, time.perf_counter() - t)
        assert sum(pr.cable_m.values()) <= sum(full.cable_m.values()) + 1e-9
        assert pr.union_m <= full.union_m + 1e-9 and pr.poles <= full.poles + 1e-9
        active = set(d.b_node[keep & (d.b_node >= 0)].tolist())
        assert _orphans(d, pr.kept_edges, active) == 0
        # pruning twice is pruning once
        again = prune(d, keep)
        assert again.cable_m == pr.cable_m
    assert worst < 0.050


def test_infeasibility_is_structured_then_passes_at_more_feeders() -> None:
    """Twice the load at five feeders returns a record naming the
    binding constraint, never an exception; eight feeders carry it."""
    r = vf.village_route(hamlet=False)
    base = run_network(vf.village_inputs(r, vf.village_customers(r, 1.0), UNDERGROUND_5))
    assert base.status == "computed"
    heavy = vf.village_customers(r, 2.0)
    bad = run_network(vf.village_inputs(r, heavy, UNDERGROUND_5))
    assert bad.status == "infeasible" and bad.feeders_chosen is None
    rec = bad.infeasibility
    assert rec is not None and rec["binding"]["kind"] in ("voltage", "thermal")
    assert rec["binding"]["detail"] and rec["remedies_tried"] == ["5 to 5 feeders"]
    assert "MV backbone" in rec["remedies_pending"][0]
    more = {**UNDERGROUND_5, "block7.k_max": 8, "block7.k_min": 8}
    assert run_network(vf.village_inputs(r, heavy, more)).status == "computed"


def test_no_low_load_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every power flow of the sizing runs at the full load: the port's retry at 10%
    of the load without the short-circuit check does not exist."""
    import threading

    import pandapower as pp

    seen: list[float] = []
    real = pp.runpp
    # the sizing runs in this thread (block 7 starts none); a run an earlier test left going in the
    # API's pool calls the same `pp.runpp` and its losses at half and a fifth of the load would land
    # here
    me = threading.get_ident()

    def spy(net, *a, **kw):  # type: ignore[no-untyped-def]
        if threading.get_ident() == me:
            seen.extend(net.load["scaling"].unique().tolist())
        return real(net, *a, **kw)

    monkeypatch.setattr(pp, "runpp", spy)
    r = vf.village_route(hamlet=False)
    cu = vf.village_customers(r, 2.0)
    load, cust = node_loads(r, cu, cu.p50, 0.0)
    d = engine.design(r, load, cust, 5, NAYY, coincidence, reach_nodes=r.terminals)
    assert not d.feasible and d.constraint is not None
    assert seen and set(seen) == {1.0}


def test_breaker_and_conductor_past_the_catalogue_are_none() -> None:
    assert smallest_breaker(1e6) is None and smallest_conductor(ABC, 1e6) is None
    assert smallest_breaker(90.0) == 100.0 and smallest_conductor(ABC, 100.0) == 1


def test_unreachable_across_water_is_listed_and_the_run_completes() -> None:  # test 9
    ids, xy = vf.houses(hamlet=False)
    north = np.array([[300.0 + 30 * i, 900.0] for i in range(6)])
    river = shapely.box(-5000.0, 700.0, 5000.0, 760.0)
    from gisele.core.block7.graph import RouteInputs, route

    r = route(
        RouteInputs(
            root_xy=vf.ROOT,
            building_ids=np.r_[ids, [f"n{i}" for i in range(6)]].astype(object),
            building_xy=np.vstack([xy, north]),
            roads=vf.roads(),
            water=[river],
        )
    )
    gone = {u["building_id"] for u in r.unreachable}
    assert gone == {f"n{i}" for i in range(6)}
    assert all("water" in u["reason"] for u in r.unreachable)
    res = run_network(vf.village_inputs(r, vf.village_customers(r, 0.5)))
    assert res.status == "computed" and len(res.unreachable) == 6


# test 3, brownfield: 750 m of mapped LV line through the village
BROWNFIELD_LINE = shapely.LineString([(450.0, 200.0), (900.0, 200.0), (1200.0, 190.0)])
REUSE = {"block7.reuse_existing_lv": True}


def _len(res: Any, key: str) -> float:
    return float(res.lengths[key].value)


def test_existing_lines_are_followed_and_bought_by_default() -> None:  # test 3, brownfield
    """A mapped LV line is a corridor the route prefers (0.01 per metre)."""
    from gisele.core.block7.network import PARAMS

    sw = PARAMS["reuse_existing_lv"]
    assert sw.value is False and sw.tag == Tag.DEFAULT
    r = vf.village_route(existing_lines=[BROWNFIELD_LINE])
    cu = vf.village_customers(r, 0.5)
    off = run_network(vf.village_inputs(r, cu))
    assert off.status == "computed"
    assert off.parameters["reuse_existing_lv"].value is False
    assert _len(off, "route_m") == 3260.2
    assert _len(off, "cable_total_m") == 3260.2
    assert off.bill["poles_total"].value == 105
    assert _len(off, "existing_reused_m") == 0.0
    assert "block7.reuse_existing_lv is off" in str(off.lengths["existing_reused_m"].note)
    said = run_network(vf.village_inputs(r, cu, {"block7.reuse_existing_lv": False}))
    assert _len(said, "cable_total_m") == 3260.2 and said.bill["poles_total"].value == 105
    # on: the same route, the reused metres out of the cable bought and the poles
    on = run_network(vf.village_inputs(r, cu, REUSE))
    assert on.parameters["reuse_existing_lv"].tag == Tag.USER
    assert _len(on, "route_m") == 3260.2
    assert _len(on, "existing_reused_m") == 750.2
    assert _len(on, "cable_total_m") == 2510.0
    assert _len(on, "cable_total_m") == pytest.approx(
        _len(on, "route_m") - _len(on, "existing_reused_m"), abs=0.5
    )
    assert on.bill["poles_total"].value == 83
    # underground: the line's metres trenched as road verge off, not trenched again on
    under = {"block7.mode": "underground"}
    t_off = run_network(vf.village_inputs(r, cu, under))
    t_on = run_network(vf.village_inputs(r, cu, {**under, **REUSE}))
    assert t_off.bill["trench_road_verge_m"].value == 3260.2
    assert t_on.bill["trench_road_verge_m"].value == 2510.0
    # the same village without the line buys cable along the whole route either way
    g = vf.village_route()
    for a in ({}, REUSE):
        green = run_network(vf.village_inputs(g, vf.village_customers(g, 0.5), a))
        assert _len(green, "cable_total_m") == _len(green, "route_m") == 3264.1
        assert green.bill["poles_total"].value == 105
        assert _len(green, "existing_reused_m") == 0.0


def test_sized_for_the_p50_set_and_its_meters() -> None:
    """Routed to every potential customer, sized for the P50 set, the bill pruned to it; meters are
    the set's."""
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8, p50_every=2, p90_every=1)
    res = run_network(vf.village_inputs(r, cu, {"block7.mode": "underground"}))
    assert res.status == "computed"
    reached = r.building_node >= 0
    assert res.connected_set["meters_p50"] == int(cu.meters[cu.p50 & reached].sum())
    assert res.bill["meters_single_phase"].value == res.connected_set["meters_p50"]
    assert res.bill["service_drops"].value == int((cu.p50 & reached).sum())
    full = float(res.lengths["cable_total_full_design_m"].value)  # type: ignore[arg-type]
    assert full >= float(res.lengths["cable_total_m"].value)  # type: ignore[arg-type]
    everyone = prune(res.serial, np.ones(len(cu.ids), dtype=bool))
    assert sum(everyone.cable_m.values()) == pytest.approx(full, abs=0.1)
    assert res.electrical["p90_check"]["meters"] == int(cu.meters[cu.p90 & reached].sum())
    assert res.electrical["p90_check"]["status"] in ("passes", "fails")


def test_overhead_bill_counts_poles_stays_and_earthing(village: tuple) -> None:
    r, _ = village
    res = run_network(vf.village_inputs(r, vf.village_customers(r, 0.4)))
    assert res.status == "computed" and res.mode == "overhead"
    b = {k: float(v.value) for k, v in res.bill.items()}  # type: ignore[arg-type]
    classes = ("terminal", "junction", "angle", "drop", "intermediate")
    assert b["poles_total"] == sum(b[f"poles_{c}"] for c in classes)
    assert b["stays"] == b["poles_terminal"] + b["poles_angle"] + b["poles_junction"]
    assert b["earthing_sets"] == math.ceil(b["poles_total"] / 5)
    # the MV option was designed beside it and cost more
    assert res.mv_option["status"] == "computed" and res.mv_option["chosen"] == "lv_only"
    c = res.mv_option["comparison"]
    assert c["lv_only_usd"] < c["mv_lv_usd"]
    assert res.protection["status"] == "islanded protection check pending"


def test_determinism_and_timings_out_of_the_output(village: tuple) -> None:  # test 10
    r, cu = village
    a = run_network(vf.village_inputs(r, cu, UNDERGROUND_5))
    b = run_network(vf.village_inputs(r, cu, UNDERGROUND_5))
    ja, jb = canonical.canonical_json(a), canonical.canonical_json(b)
    assert ja == jb
    assert b'"timings"' not in ja and b'"serial"' not in ja and b'"layers"' not in ja
    assert a.timings and "search_s" in a.timings
    assert not any(k.endswith("_s") for k in a.routing)


COSTS = {"lv_ug_nayy_4x50": 18.0, "lv_ug_nayy_4x120": 30.0, "breaker_feeder": 400.0}


def test_unpriced_sizes_take_the_next_larger_price() -> None:
    from gisele.core.block7.network import unit_cost

    assert unit_cost(NAYY, 0, COSTS) == 18.0  # 4x50, its own row
    assert unit_cost(NAYY, 1, COSTS) == 30.0  # NAVY 4x70, no row: the 4x120's
    assert unit_cost(NAYY, 3, COSTS) == 30.0  # 4x150, none larger: the 4x120's


def test_the_design_grows_on_its_route_until_p90_passes() -> None:
    """Routed and billed on the P50 set, conductors upsized on the P50 route until the P90 set
    passes; the extra cost against the plain P50 design."""
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8, p50_every=2, p90_every=1)
    res = run_network(vf.village_inputs(r, cu, UNDERGROUND_5, unit_costs=COSTS))
    assert res.status == "computed"
    assert res.electrical["p90_check"]["status"] == "passes"
    g = res.growth
    assert g["extra_cost_usd"] > 0 and g["grown_cost_usd"] > g["plain_p50_cost_usd"]
    assert sum(g["cable_grown_m"].values()) == pytest.approx(sum(g["cable_plain_m"].values()))
    # the bill is the P50 set's: the same route as without the growth
    reached = r.building_node >= 0
    assert res.bill["service_drops"].value == int((cu.p50 & reached).sum())
    # a P90 set no conductor carries: the structured record, the P90 case named
    heavy = vf.village_customers(r, 2.4, p50_every=3, p90_every=1)
    bad = run_network(vf.village_inputs(r, heavy, UNDERGROUND_5, unit_costs=COSTS))
    assert bad.status == "infeasible" and bad.infeasibility is not None
    assert bad.infeasibility["case"] == "P90 connected set"
    assert bad.infeasibility["binding"]["kind"] in ("voltage", "thermal")


# ------------------------------------------------------------------ the MV option


THREE_PHASE_ONLY = {"block7.single_phase_transformers": False}
# the cases below were drawn for the 600 m reach, now a named sensitivity
AT_600 = {"block7.lv_max_reach_m": 600.0}
# and before a transformer next to the power house was co-located with it
APART = {"block7.transformer_colocation_m": 0.0}
# the lifetime-cost cases below value the losses of a daily shape whose peak is 1 kW, read as a
# share of that hourly peak.
HOURLY_PEAK_LOSSES = {"block7.losses_at_flow_peak": False}


def test_mv_backbone_where_lv_cannot_reach() -> None:
    """The LV network from the power house fails at every feeder count; at the 600 m reach an MV
    backbone with a transformer per hamlet passes at P50 and P90, and the LV-only failure is kept
    beside it. Three-phase units only here (the small single-phase units below)."""
    r = vf.hamlets_route(1500.0)
    cu = vf.village_customers(r, 0.5)
    res = run_network(vf.village_inputs(r, cu, {**THREE_PHASE_ONLY, **AT_600, **APART}))
    assert res.status == "computed"
    mv = res.mv_option
    assert mv["chosen"] == "mv_lv"
    assert mv["lv_only"]["status"] == "infeasible"
    assert mv["lv_only"]["binding"]["kind"] == "voltage"
    d = mv["design"]
    assert d["transformers"] == 4 and d["system"] == "three_phase"
    # the power house to the last hamlet's transformer, at the hamlet's weighted median
    assert d["mv_route_m"] == pytest.approx(4650.0)
    assert d["lv_reach_max_m"] <= 600.0  # the 600 m sensitivity
    b = {k: float(v.value) for k, v in res.bill.items()}  # type: ignore[arg-type]
    assert b["transformers"] == 4 and b["transformer_kva"] == d["transformer_kva_total"]
    assert b["step_up_kva"] == d["step_up_kva"] and b["mv_reclosers"] == 1
    assert b["mv_route_m"] == pytest.approx(4650.0)
    el = res.electrical
    assert el["v_min_pu"] >= 0.95 and el["mv_v_min_pu"] >= 0.95
    assert el["p90_check"]["status"] == "passes"
    assert {f.transformer for f in res.feeders} == {0, 1, 2, 3}
    parts = mv["comparison"]["mv_lv_parts"]
    summed = sum(v for k, v in parts.items() if k not in ("total", "lv_poles_count"))
    assert parts["total"] == pytest.approx(summed)
    assert float(res.losses["no_load_kw"].value) > 0  # type: ignore[arg-type]
    # pruning works on the clusters' LV and never lengthens it
    full = prune(res.serial, np.ones(len(cu.ids), dtype=bool))
    half = prune(res.serial, np.arange(len(cu.ids)) % 2 == 0)
    assert sum(half.cable_m.values()) <= sum(full.cable_m.values()) + 1e-9


def test_every_transformer_comes_from_is_1180() -> None:
    """The three-phase units from 25 kVA and the step-ups take IS 1180's level 1 too (Tables 3 and
    6), so every unit comes from one standard; the ratings the standard does not list sit on the
    power law between their listed neighbours."""
    from gisele.core.block7.catalogue import (
        EN_50464_1_W,
        STEP_UP_3PH_KVA,
        TX_3PH_KVA,
        TX_LOSSES_W,
        tx_losses,
    )

    table3 = {25: (190, 635), 63: (340, 1140), 100: (475, 1650), 160: (670, 1950)}
    table6 = {250: (980, 2930), 630: (1860, 5300), 1000: (2790, 7700), 2000: (5050, 15000)}
    for kva, (t50, t100) in {**table3, **table6}.items():
        p0, pk = TX_LOSSES_W[kva]
        assert p0 + 0.25 * pk == pytest.approx(t50, abs=0.1)
        assert p0 + pk == pytest.approx(t100, abs=0.1)
    # every rating a design can pick has a value, and none is the old EN 50464-1 one
    for kva in (*TX_3PH_KVA, *STEP_UP_3PH_KVA):
        assert tx_losses(kva) != (0.0, 0.0)
        assert tx_losses(kva) != EN_50464_1_W.get(kva)
    # 50 kVA between 25 and 63 on each loss's own power law
    lo, hi, mid = TX_LOSSES_W[25], TX_LOSSES_W[63], TX_LOSSES_W[50]
    for i in (0, 1):
        assert lo[i] < mid[i] < hi[i]
        t = math.log(50 / 25) / math.log(63 / 25)
        assert mid[i] == pytest.approx(lo[i] * (hi[i] / lo[i]) ** t, rel=2e-3)


def test_the_small_units_follow_their_stated_basis() -> None:
    """The single-phase 5 to 50 kVA and three-phase 16 kVA losses are IS 1180 (Part 1) Amendment 4's
    level 1 maxima at 50 and 100 percent load, split into no load and load (the 10 kVA three-phase,
    a non-preferred rating, scaled from 16 kVA); the small units of both kinds are priced on their
    own rows, the others per kVA plus the fixed cost each."""
    from gisele.core.block7.catalogue import (
        TX_1PH_LOSSES_W,
        TX_1PH_SMALL,
        TX_3PH_SMALL,
        TX_LOSSES_W,
        tx_losses,
        tx_row,
    )
    from gisele.core.block7.pricing import transformer_cost

    # (rating, total at 50 percent load, total at 100 percent), W
    table9 = {5: (35, 95), 10: (60, 170), 16: (82, 224), 25: (110, 300), 50: (210, 590)}
    for kva, (t50, t100) in table9.items():
        p0, pk = TX_1PH_LOSSES_W[kva]
        assert p0 + 0.25 * pk == pytest.approx(t50, abs=0.1)
        assert p0 + pk == pytest.approx(t100, abs=0.1)
    p0, pk = TX_LOSSES_W[16]  # table 3, three-phase
    assert p0 + 0.25 * pk == pytest.approx(135, abs=0.1) and p0 + pk == pytest.approx(440, abs=0.1)
    assert TX_LOSSES_W[10][0] == pytest.approx(33.33 * (10 / 16) ** 0.5, abs=0.1)
    assert tx_losses(10, True) != tx_losses(10, False)
    for kva in TX_1PH_SMALL:
        assert tx_row(kva, True) == f"transformer_1ph_{kva}kva"
    for kva in TX_3PH_SMALL:
        assert tx_row(kva, False) == f"transformer_3ph_{kva}kva"
    assert tx_row(5, False) is None and tx_row(25) is None and tx_row(None) is None
    assert transformer_cost(5, {"transformer_1ph_5kva": 1700.0}, True) == 1700.0
    assert transformer_cost(10, {}) == 3300.0 and transformer_cost(16, {}) == 3800.0
    assert transformer_cost(25, {}) == pytest.approx(25 * 80.0 + 2500.0)  # the fallbacks


def test_small_clusters_take_single_phase_units() -> None:
    """The same hamlets with the single-phase 5, 10 and 16 kVA units, at the 600 m reach, where each
    hamlet is a small cluster. A cluster they carry takes one, with a 230 V LV network, where that
    is cheaper and passes; the design is never dearer than the three-phase one; the bill prices the
    small units each; the year's losses split into load and no load."""
    r = vf.hamlets_route(1500.0)
    cu = vf.village_customers(r, 0.5)
    hourly = 20.0 + 20.0 * np.sin(np.linspace(0.0, 730.0 * math.pi, 8760)) ** 2
    both = run_network(vf.village_inputs(r, cu, AT_600, hourly_load_kw=hourly))
    three = run_network(vf.village_inputs(r, cu, {**THREE_PHASE_ONLY, **AT_600}))
    d = both.mv_option["design"]
    assert d["single_phase_by_kva"]  # some clusters took one
    assert both.mv_option["comparison"]["mv_lv_usd"] <= three.mv_option["comparison"]["mv_lv_usd"]
    for c in d["clusters"]:
        if c["single_phase"]:
            assert c["rating_kva"] in (5, 10, 16)
            assert c["kva_p50"] <= 0.8 * c["rating_kva"] + 1e-9
            pc = c["phase_costs_usd"]
            assert pc["single_phase"] is not None
            assert pc["three_phase"] is None or pc["single_phase"] <= pc["three_phase"]
    b = {k: float(v.value) for k, v in both.bill.items()}  # type: ignore[arg-type]
    each = sum(v for k, v in b.items() if k.startswith("transformer_1ph_"))
    assert each == sum(d["single_phase_by_kva"].values())
    assert b["transformers"] + each == b["transformers_total"] == d["transformers"]
    assert both.electrical["v_min_pu"] >= 0.95
    assert both.electrical["p90_check"]["status"] == "passes"
    lo = {k: float(v.value) for k, v in both.losses.items()}  # type: ignore[arg-type]
    assert lo["load_annual_kwh"] + lo["no_load_annual_kwh"] == pytest.approx(
        lo["annual_kwh"], abs=0.01
    )
    assert lo["line_annual_kwh"] + lo["transformer_load_annual_kwh"] == pytest.approx(
        lo["load_annual_kwh"], abs=0.01
    )
    assert lo["no_load_annual_kwh"] == pytest.approx(lo["no_load_kw"] * 8760, rel=1e-3)
    # a cluster with a three-phase meter keeps a three-phase transformer
    cu3 = vf.village_customers(r, 0.5)
    cu3.meters_3ph[:] = 1
    held = run_network(vf.village_inputs(r, cu3, AT_600)).mv_option["design"]
    assert held["single_phase_by_kva"] == {} and held["transformers_by_kva"]


def test_compact_village_keeps_lv_only() -> None:
    """The same hamlets 150 m apart: both kinds pass and the LV-only design, the
    cheaper, is kept; the MV search is reported beside it."""
    r = vf.hamlets_route(150.0)
    res = run_network(vf.village_inputs(r, vf.village_customers(r, 0.5)))
    mv = res.mv_option
    assert res.status == "computed" and mv["chosen"] == "lv_only"
    c = mv["comparison"]
    assert c["lv_only_usd"] is not None and c["mv_lv_usd"] is not None
    assert c["lv_only_usd"] < c["mv_lv_usd"]
    assert res.bill["transformers"].value == 0 and "mv_route_m" not in res.bill
    assert any(row["feasible"] for row in mv["search"])


def test_mv_option_is_deterministic_and_can_be_forced() -> None:
    r = vf.hamlets_route(1500.0)
    cu = vf.village_customers(r, 0.5)
    a = run_network(vf.village_inputs(r, cu))
    b = run_network(vf.village_inputs(r, cu))
    assert canonical.canonical_json(a) == canonical.canonical_json(b)
    # LV-only forced: the structured record, the MV remedy said to be switched off
    lv = run_network(vf.village_inputs(r, cu, {"block7.mv_option": "lv_only"}))
    assert lv.status == "infeasible" and lv.infeasibility is not None
    assert "switched off" in lv.infeasibility["remedies_pending"][0]
    # MV forced on the compact village: kept although it costs more
    rc = vf.hamlets_route(150.0)
    forced = run_network(
        vf.village_inputs(rc, vf.village_customers(rc, 0.5), {"block7.mv_option": "mv"})
    )
    assert forced.status == "computed" and forced.mv_option["chosen"] == "mv_lv"


def test_swer_only_where_the_country_allows_it() -> None:
    """SWER is designed beside the country's system only when the country table (or
    the user) allows it; its line enters the flow as its three-phase equivalent."""
    from gisele.core.block7.catalogue import EARTH_RETURN_OHM_KM, MV_ACSR, mv_family

    r = vf.hamlets_route(1500.0)
    cu = vf.village_customers(r, 0.3)
    off = run_network(vf.village_inputs(r, cu))
    assert {row["system"] for row in off.mv_option["search"]} == {"three_phase"}
    on = run_network(vf.village_inputs(r, cu, mv_country={"swer_allowed": True}))
    assert {row["system"] for row in on.mv_option["search"]} == {"three_phase", "swer"}
    assert on.mv_option["from_country_table"] == ["swer_allowed"]
    swer = mv_family("swer")[0]
    assert swer.r_ohm_km == pytest.approx(3 * (MV_ACSR[0].r_ohm_km + EARTH_RETURN_OHM_KM))
    assert swer.i_max_a == pytest.approx(MV_ACSR[0].i_max_a / 3)
    one = mv_family("single_phase")[0]
    assert one.r_ohm_km == pytest.approx(2 * MV_ACSR[0].r_ohm_km)
    assert one.i_max_a == pytest.approx(MV_ACSR[0].i_max_a / math.sqrt(3))


def test_a_single_straight_road_routes() -> None:
    """Every node on one straight line (Delaunay has no triangles): neighbours along the
    line are the off-road candidates and the run completes."""
    r = vf.hamlets_route(150.0, n=1)
    assert len(r.unreachable) == 0 and len(r.terminals) > 0


# ------------------------------------------------------------------ the LV reach limit


def _far_hamlet_route(gap: float) -> Route:
    """One village of four hamlets 150 m apart (a 600 m street) and a fifth hamlet `gap`
    metres further east on the same road."""
    pts = [
        (j * 150.0 + 25.0 * i, side * (30.0 + 25.0 * row))
        for j in range(4)
        for side in (-1.0, 1.0)
        for row in range(2)
        for i in range(6)
    ]
    x0 = 3 * 150.0 + 125.0 + gap
    pts += [(x0 + 25.0 * i, side * 30.0) for side in (-1.0, 1.0) for i in range(6)]
    xy = np.asarray(pts, dtype=np.float64)
    ids = np.array([f"f{i:03d}" for i in range(len(xy))], dtype=object)
    road = shapely.LineString([(-100.0, 0.0), (x0 + 250.0, 0.0)])
    return route(RouteInputs(root_xy=(-100.0, 0.0), building_ids=ids, building_xy=xy, roads=[road]))


def test_the_cover_puts_every_connection_node_within_reach() -> None:
    """The tree cover: the fewest sites, the power house first, that put every connection node
    within the reach along the tree; each site is needed."""
    from gisele.core.block7.mv import adjacency, cover, nearest

    r = vf.hamlets_route(1500.0)
    adj = adjacency(r)
    for reach in (600.0, 1000.0, 2000.0):
        sites = cover(r, reach)
        assert sites[0] == r.root
        _, dist = nearest(adj, sites)
        assert max(dist[int(t)] for t in r.terminals) <= reach + 1e-9
        for drop in sites[1:]:  # none can go
            _, d2 = nearest(adj, [s for s in sites if s != drop])
            assert max(d2[int(t)] for t in r.terminals) > reach
    assert len(cover(r, 600.0)) == 4  # the power house covers the first hamlet
    assert len(cover(r, 100000.0)) == 1


def test_mv_designs_respect_the_lv_reach() -> None:
    """Every MV+LV design of the search keeps each cluster's LV within the reach. At the 1.0 km
    default fewer transformers than at the 600 m sensitivity, Kenya's grid rule; with no limit the
    search starts from the load, not from a cover."""
    from gisele.core.block7.network import SENSITIVITIES

    r = vf.hamlets_route(1500.0)
    cu = vf.village_customers(r, 0.5)
    off = {"block7.connection_cost_cap_on": False}
    at1k = run_network(vf.village_inputs(r, cu, off))
    at600 = run_network(
        vf.village_inputs(r, cu, {**off, **SENSITIVITIES["lv_reach_600m"]["edits"]})
    )
    free = run_network(vf.village_inputs(r, cu, {**off, **SENSITIVITIES["lv_reach_none"]["edits"]}))
    reach = at1k.parameters["lv_max_reach_m"]
    assert reach.value == 1000.0
    assert any("Technical Paper 007" in x and "pp. 233 to 234" in x for x in reach.sources)
    assert any("Ch. VII, p. 71" in x for x in reach.sources)
    assert any(
        "IEC TS 62257-9-2" in x and "not consulted (paywalled)" in x and "group copy" in x
        for x in reach.sources
    )
    assert set(at1k.mv_option["lv_reach_sensitivities"]) == {"lv_reach_600m", "lv_reach_none"}
    for res, limit in ((at600, 600.0), (at1k, 1000.0)):
        d = res.mv_option["design"]
        assert all(c["lv_reach_m"] <= limit + 1e-6 for c in d["clusters"])
        assert res.lengths["lv_reach_m"].value <= limit + 1e-6
        assert res.mv_option["search"][0]["transformers_asked"] == res.mv_option["cover_sites"]
    assert at1k.mv_option["design"]["transformers"] < at600.mv_option["design"]["transformers"]
    assert free.mv_option["cover_sites"] is None and free.mv_option["lv_reach_m"] is None
    assert "the voltage and the losses alone" in (free.lengths["lv_reach_m"].note or "")
    # the LV-only design is held by its checks, its reach reported
    rc = vf.hamlets_route(150.0)
    lv = run_network(vf.village_inputs(rc, vf.village_customers(rc, 0.5), off))
    assert lv.mv_option["chosen"] == "lv_only" and lv.lengths["lv_reach_m"].value > 0


def test_a_cluster_without_sizing_load_is_still_reached() -> None:
    """A far hamlet whose houses are all outside the P50 and P90 sets gets its own
    transformer and an LV network without load that reaches it (routed to every
    potential customer)."""
    r = _far_hamlet_route(2000.0)
    n = len(r.building_ids)
    cu = vf.village_customers(r, 0.8)
    far = np.arange(n) >= n - 12
    cu.p50[far] = False
    cu.p90[far] = False
    cu.probability[far] = 0.2
    res = run_network(
        vf.village_inputs(r, cu, {"block7.connection_cost_cap_on": False, "block7.mv_option": "mv"})
    )
    assert res.status == "computed"
    served = {int(x) for f in res.feeders for x in [f.transformer] if x is not None}
    assert len(served) == res.mv_option["design"]["transformers"]
    full = prune(res.serial, np.ones(n, dtype=bool))
    assert full.drops == n  # every potential customer has its line and drop


# ------------------------------------------------------------------ the connection cost cap


def _street_with(extra: list[tuple[float, float]], names: list[str]) -> Route:
    """Two hamlets of 24 houses 150 m apart on one road from the power house, and the
    extra points further along it (30 m off the road)."""
    pts = [
        (j * 150.0 + 25.0 * i, side * (30.0 + 25.0 * row))
        for j in range(2)
        for side in (-1.0, 1.0)
        for row in range(2)
        for i in range(6)
    ]
    xy = np.asarray([*pts, *extra], dtype=np.float64)
    ids = np.array([f"s{i:03d}" for i in range(len(pts))] + names, dtype=object)
    end = max(x for x, _ in [*pts, *extra]) + 100.0
    road = shapely.LineString([(-100.0, 0.0), (end, 0.0)])
    return route(RouteInputs(root_xy=(-100.0, 0.0), building_ids=ids, building_xy=xy, roads=[road]))


COSTS_CAP = {
    "lv_abc_4x16": 5.0,
    "pole_wood_9m": 150.0,
    "pole_hardware": 40.0,
    "drop_cable": 1.8,
    "drop_fittings": 30.0,
}


def test_the_cap_leaves_out_a_far_homestead_and_keeps_the_village() -> None:
    """A lone homestead 1.4 km beyond a pinned school costs its LV line and poles over one expected
    connection, far above USD 1,500: left out and listed, and the network is cut back. The school,
    900 m out, is pinned and kept, and a house on the way to it costs only its drop (the line is
    there for the school)."""
    from gisele.core.block7.connect import LABEL
    from gisele.core.block7.network import connection_cap

    rr = _street_with([(700.0, 30.0), (1175.0, 30.0), (2600.0, 30.0)], ["way", "school", "lone"])
    n = len(rr.building_ids)
    cu = vf.village_customers(rr, 0.5)
    cu.exempt = np.zeros(n, dtype=bool)
    cu.exempt[n - 2] = True  # the school is pinned: always connected
    cu.kind[n - 2] = "public"
    # drawn for a 600 m cover, where the school has a transformer of its own on the way
    c600 = {"block7.connection_cost_cap_cover_m": 600.0}
    res, gone = connection_cap("t", rr, cu, COSTS_CAP, vf.coincidence, c600)
    assert res.status == "computed" and res.label == LABEL
    assert np.flatnonzero(gone).tolist() == [n - 1]
    row = res.not_connected[0]
    assert row["id"] == "lone" and row["reason"] == LABEL
    assert row["cost_per_connection_usd"] > 1500.0
    assert res.counts["buildings"] == 1 and 0.0 < res.kept_share["households"] < 1.0
    # without the pin the school goes too, and the house on the way, 425 m out, with it;
    # switched off, nobody; a high cap keeps all
    cu.exempt[:] = False
    _, g_pin = connection_cap("t", rr, cu, COSTS_CAP, vf.coincidence, c600)
    assert np.flatnonzero(g_pin).tolist() == [n - 3, n - 2, n - 1]
    cu.exempt[n - 2] = True
    off, none = connection_cap(
        "t", rr, cu, COSTS_CAP, vf.coincidence, {**c600, "block7.connection_cost_cap_on": False}
    )
    assert off.status == "off" and not none.any()
    _, kept = connection_cap(
        "t", rr, cu, COSTS_CAP, vf.coincidence, {**c600, "block7.connection_cost_cap_usd": 1e6}
    )
    assert not kept.any()
    # the design follows: the homestead's line is gone, the school's kept
    with_cap = run_network(
        vf.village_inputs(
            rr, cu, unit_costs=COSTS_CAP, excluded=gone, not_connected=res.not_connected
        )
    )
    without = run_network(vf.village_inputs(rr, cu, unit_costs=COSTS_CAP))
    assert with_cap.status == without.status == "computed"
    assert with_cap.connected_set["not_connected"]["buildings"] == 1
    assert with_cap.not_connected[0]["id"] == "lone"
    assert float(with_cap.lengths["cable_total_full_design_m"].value) < float(
        without.lengths["cable_total_full_design_m"].value
    )


def test_a_hamlet_goes_whole_when_its_line_in_costs_too_much() -> None:
    """Walked from the ends inwards: each house of a hamlet 1.1 km out is cheap once the others are
    connected, but along the LV network the hamlet's line in over its six expected connections is
    above the cap, so with the MV option off it goes whole. With the MV option on, the network
    judged is the MV+LV one: the hamlet's own transformer reaches it for less; with the MV spur that
    serves only it counted, 1.5 km of MV line over six connections, it goes whole again."""
    from gisele.core.block7.network import connection_cap

    far = [(1400.0 + 25.0 * i, 30.0) for i in range(6)]
    rr = _street_with(far, [f"h{i}" for i in range(6)])
    cu = vf.village_customers(rr, 0.5)
    lv_only = {"block7.mv_option": "lv_only"}
    res, gone = connection_cap("t", rr, cu, COSTS_CAP, vf.coincidence, lv_only)
    assert gone[-6:].all() and not gone[:-6].any()
    assert len({r["cost_per_connection_usd"] for r in res.not_connected}) == 1  # one branch
    assert res.views["basis"] == "lv" and "mv_lv" not in res.views
    no_spur = {"block7.connection_cost_cap_mv_spur": False}
    both, g_both = connection_cap("t", rr, cu, COSTS_CAP, vf.coincidence, no_spur)
    assert not g_both.any()  # its own transformer reaches it under the cap
    assert both.views["basis"] == "mv_lv"
    assert both.views["lv"]["buildings_left_out"] == 6  # reported beside, not applied
    assert both.views["mv_lv"]["buildings_left_out"] == 0
    # its transformer's share above the cap: it goes whole. The cap prices the design's
    # own kind of unit, three-phase here (the 10 kVA row), not the single-phase ones
    dear = {
        **COSTS_CAP,
        "transformer_fixed": 20000.0,
        "transformer_3ph_10kva": 20000.0,
        "transformer_3ph_16kva": 20000.0,
    }
    _, g_dear = connection_cap("t", rr, cu, dear, vf.coincidence, no_spur)
    assert g_dear[-6:].all() and not g_dear[:-6].any()
    # the default: its own MV spur counts, and at USD 15,000 a km it takes the hamlet out
    spur, g_spur = connection_cap("t", rr, cu, COSTS_CAP, vf.coincidence)
    assert g_spur[-6:].all() and not g_spur[:-6].any()
    assert spur.costs_used["mv_spur_per_m"] == 15.0
    per = {r["cost_per_connection_usd"] for r in spur.not_connected}
    assert min(per) > 1500.0
    # its spur runs to the village cluster's path (1.28 km); at a tenth of the price its
    # share is under the cap and the hamlet stays
    cheap = {**COSTS_CAP, "minigrid_mv_line_33kv": 1500.0}
    kept, g_kept = connection_cap("t", rr, cu, cheap, vf.coincidence)
    assert not g_kept.any() and kept.views["mv_lv"]["mv_spur_m"] > 1000.0
    # the village cluster's line to the power house was shared with the hamlet: it stays
    # backbone when the hamlet goes (spurs are fixed on the network as designed)
    assert spur.views["mv_lv"]["mv_spur_m"] == 0.0
    assert spur.views["mv_lv"]["mv_spur_left_out_m"] > 1000.0


def test_the_cap_prices_on_its_own_cover_whatever_the_design_reach() -> None:
    """The cost cap always prices on its own 1.0 km cover, so the design's LV reach (1.0 km by
    default, 600 m or none as sensitivities) leaves the cap as it is; the cap's cover is its own
    parameter."""
    from gisele.core.block7.network import connection_cap

    rr = _far_hamlet_route(2000.0)
    cu = vf.village_customers(rr, 0.5)
    runs = [
        connection_cap("t", rr, cu, COSTS_CAP, vf.coincidence, {"block7.lv_max_reach_m": x})
        for x in (1000.0, 600.0, 0.0)
    ]
    first = canonical.canonical_json(runs[0][0])
    assert runs[0][1].any()  # the far hamlet is left out
    for res, gone in runs[1:]:
        assert canonical.canonical_json(res) == first and (gone == runs[0][1]).all()
    cover = runs[0][0].parameters["connection_cost_cap_cover_m"]
    assert cover.value == 1000.0 and "lv_max_reach_m" not in runs[0][0].parameters


def test_a_design_beyond_the_cap_cover_is_flagged() -> None:
    """Without a reach limit the design can run its LV further than the 1.0 km cover the cap priced
    on: the output says so beside the cap's count."""
    from gisele.core.block7.network import NetworkResult, _cap_cover
    from gisele.core.types import Tag, Value

    def result(longest: float) -> NetworkResult:
        return NetworkResult(
            site_id="t",
            status="computed",
            mode="overhead",
            configuration="off_grid",
            lengths={"lv_reach_m": Value(value=longest, unit="m", tag=Tag.DEFAULT)},
            connected_set={"not_connected": {"buildings": 244}},
        )

    p = {"connection_cost_cap_cover_m": 1000.0}
    far = _cap_cover(result(3461.7), p)
    gone = far.connected_set["not_connected"]
    assert gone["design_reaches_beyond_cap_cover"] and gone["cap_cover_m"] == 1000.0
    assert gone["buildings"] == 244
    assert any("3,462 m" in n and "1,000 m" in n and "244 buildings" in n for n in far.notes)
    near = _cap_cover(result(998.2), p)
    assert not near.connected_set["not_connected"]["design_reaches_beyond_cap_cover"]
    assert not near.notes
    # the cap off or not run: nothing to compare
    bare = result(3461.7).model_copy(update={"connected_set": {}})
    assert _cap_cover(bare, p) == bare


def _street_and_plots(
    gap: float, xs: tuple[float, ...]
) -> tuple[Route, list[tuple[dict[str, Any], Route]]]:
    """`_far_hamlet_route` and the same street routed from plots at (x, -60), south of the
    road, as block 7's route step routes from block 5's other plots (ranks 2 up)."""
    r = _far_hamlet_route(gap)
    x0 = 3 * 150.0 + 125.0 + gap
    pts = [
        (j * 150.0 + 25.0 * i, side * (30.0 + 25.0 * row))
        for j in range(4)
        for side in (-1.0, 1.0)
        for row in range(2)
        for i in range(6)
    ]
    pts += [(x0 + 25.0 * i, side * 30.0) for side in (-1.0, 1.0) for i in range(6)]
    road = shapely.LineString([(-100.0, 0.0), (x0 + 250.0, 0.0)])
    plots = [
        (
            {"rank": rank, "lon": x, "lat": -60.0},
            route(
                RouteInputs(
                    root_xy=(x, -60.0),
                    building_ids=r.building_ids,
                    building_xy=np.asarray(pts, dtype=np.float64),
                    roads=[road],
                )
            ),
        )
        for rank, x in enumerate(xs, start=2)
    ]
    return r, plots


NO_CAP = {"block7.connection_cost_cap_on": False}


def test_the_reach_is_a_design_target() -> None:
    """Whether an LV run is feasible is the 6% drop and the thermal limit at the design-horizon
    load; the reach is a design target. A street whose far end is 1,076 m from the power house: its
    LV-only design passes, is kept on lifetime cost and flagged with its voltage drop, and the rule
    is in the reach's provenance."""
    from gisele.core.block7.network import PARAMS

    r, _ = _street_and_plots(300.0, ())
    res = run_network(vf.village_inputs(r, vf.village_customers(r, 0.5), NO_CAP))
    assert res.status == "computed" and res.mv_option["chosen"] == "lv_only"
    ph = res.power_house
    assert ph["within_reach"] is False and ph["farthest_m"] == pytest.approx(1075.6)
    flags = res.electrical["lv_runs_beyond_reach"]
    assert len(flags) == 1 and flags[0]["length_m"] == pytest.approx(1075.6)
    drop = flags[0]["voltage_drop_horizon"]
    assert 0.0 < drop <= 0.06 + 1e-9
    assert flags[0]["flag"] == (
        f"LV run 1,076 m, beyond the 1.0 km guideline, voltage drop {drop:.2%} at "
        "design-horizon P90 load"
    )
    assert any(flags[0]["flag"] in n for n in res.notes)
    assert res.electrical["horizon"]["voltage_drop_limit"] == pytest.approx(0.06)
    assert res.parameters["v_min_pu"].value == 0.94
    basis = PARAMS["lv_max_reach_m"].basis
    assert "design target, not a feasibility veto" in basis and "6% voltage-drop" in basis
    assert "the power house included" not in basis  # the earlier rule's wording is gone
    # a run from the power house past the reach: block 5's other plots are to be weighed
    gate = res.choice["plot_search"]
    assert gate["status"] == "needed" and gate["longest_lv_run_from_power_house_m"] == 1075.6
    assert ph["plot_search"] == gate and ph["kept"].endswith("weighed after the verdict")


def test_the_design_is_grown_for_the_design_horizon() -> None:
    """The growth rule's target is the design-horizon load: with every house connected at twice its
    peak, the conductors grow further than for the P90 set and the design holds the 6% drop and the
    thermal limit there."""
    r = vf.hamlets_route(150.0)
    lv_only = {**NO_CAP, "block7.mv_option": "lv_only"}
    base = run_network(vf.village_inputs(r, vf.village_customers(r, 0.5), lv_only))
    cu = vf.village_customers(r, 0.5)
    cu.horizon = np.ones(len(cu.ids), dtype=bool)
    cu.horizon_kw = cu.peak_kw * 2.0
    case = {"label": "the final design year (20) of the run's own growth bundle at P90"}
    res = run_network(vf.village_inputs(r, cu, lv_only, horizon_case=case))
    h = res.electrical["horizon"]
    assert h["case"] == case["label"] and h["status"] == "passes"
    assert h["voltage_drop"] <= 0.06 + 1e-9 and h["max_loading"] <= 0.8 + 1e-9
    assert res.growth["grown_cost_usd"] > base.growth["grown_cost_usd"]
    assert res.connected_set["meters_horizon_p90"] == len(cu.ids)
    assert "design-horizon load" in res.growth["rule"]
    assert base.electrical["horizon"]["case"].startswith("the P90 connected set")


def test_a_transformer_next_to_the_power_house_is_colocated() -> None:
    """A transformer within 100 m (editable, tagged default) of the power house has no MV line to it
    and its cluster's LV starts at the busbar. Hamlets 1.5 km apart with no reach target and MV
    forced: the search places a site 80 m from the power house, which the default co-locates; with
    co-location off every cluster keeps its own transformer."""
    from gisele.core.block7.mv import colocate

    r = vf.hamlets_route(1500.0)
    cu = vf.village_customers(r, 0.5)
    a = {**NO_CAP, **THREE_PHASE_ONLY, "block7.lv_max_reach_m": 0.0, "block7.mv_option": "mv"}
    apart = run_network(vf.village_inputs(r, cu, {**a, **APART}))
    near = run_network(vf.village_inputs(r, cu, a))
    assert apart.electrical["colocated_transformers"] == []
    assert not any(c["at_power_house"] for c in apart.mv_option["design"]["clusters"])
    assert near.electrical["colocated_transformers"] == [{"node": 8, "distance_m": 80.0}]
    at_ph = [c for c in near.mv_option["design"]["clusters"] if c["at_power_house"]]
    assert len(at_ph) == 1 and at_ph[0]["node"] == r.root and at_ph[0]["rating_kva"] is None
    assert 8 not in {c["node"] for c in near.mv_option["design"]["clusters"]}
    assert near.mv_option["colocation_m"] == 100.0
    # every connection is served either way
    for res in (apart, near):
        served = sum(c["customers_p50"] for c in res.mv_option["design"]["clusters"])
        assert served == pytest.approx(float(cu.p50.sum()))
    default = near.parameters["transformer_colocation_m"]
    assert default.value == 100.0 and default.tag == Tag.DEFAULT
    d = r.dist_to_root()
    close = next(int(n) for n in r.depth_order if 50.0 < d[n] < 90.0)
    far = next(int(n) for n in r.depth_order if d[n] > 1000.0)
    assert colocate(r, [close, far], 100.0) == (
        [r.root, far],
        [{"node": close, "distance_m": round(float(d[close]), 1)}],
    )
    assert colocate(r, [close, far], 0.0) == ([close, far], [])


def test_the_6pct_drop_is_the_default_and_5pct_a_named_sensitivity() -> None:
    """The 6% voltage-drop limit is the default, tagged default with the design manual's page (the
    same source as the 1.0 km reach), and the 5% limit held before is a named sensitivity the kept
    design's horizon record lists."""
    from gisele.core.block7.network import ESMAP_2000_TP007, PARAMS, SENSITIVITIES

    v = PARAMS["v_min_pu"]
    assert v.value == 0.94 and v.tag == Tag.DEFAULT and v.sources == (ESMAP_2000_TP007,)
    assert "Ch. VII, p. 71" in ESMAP_2000_TP007
    assert ESMAP_2000_TP007 in PARAMS["lv_max_reach_m"].sources
    five = SENSITIVITIES["lv_drop_5pct"]
    assert five["edits"] == {"block7.v_min_pu": 0.95}
    r = vf.village_route()
    res = run_network(vf.village_inputs(r, vf.village_customers(r, 0.8), UNDERGROUND_5))
    horizon = res.electrical["horizon"]
    assert horizon["voltage_drop_limit"] == pytest.approx(0.06)
    # and the design at the country's own tolerance
    country = SENSITIVITIES["lv_drop_country"]
    assert country["edits"] == {"block7.v_min_pu": 0.90}
    assert horizon["voltage_drop_sensitivities"] == {
        "lv_drop_5pct": five,
        "lv_drop_country": country,
    }


def test_the_plot_search_runs_only_when_a_run_from_the_power_house_passes_the_reach() -> None:
    """Block 5's other plots can matter only when an LV run of the kept design from the power house
    passes the reach at the design-horizon load (or nothing passes and its feeders run past it);
    otherwise the choice record says the plot search is not needed, and why."""
    r, _ = _street_and_plots(300.0, ())
    lv_only = {**NO_CAP, "block7.mv_option": "lv_only"}
    res = run_network(vf.village_inputs(r, vf.village_customers(r, 0.5), lv_only))
    needed = res.choice["plot_search"]
    assert needed["status"] == "needed" and needed["reach_m"] == 1000.0
    # the same design with no reach target, or with the MV option forced: not needed
    out = res.model_dump(mode="json")
    free = {**out, "power_house": {**out["power_house"], "reach_m": None}}
    assert plot_search_gate(free) == {
        "reach_m": None,
        "rule": needed["rule"],
        "status": "not needed",
        "reason": "no reach target",
    }
    forced = {**out, "power_house": {**out["power_house"], "option": "mv"}}
    assert plot_search_gate(forced)["reason"].startswith("the MV option is forced")
    # a compact village whose feeders stay within the reach
    near = vf.village_route()
    within = run_network(vf.village_inputs(near, vf.village_customers(near, 0.8), UNDERGROUND_5))
    assert within.power_house["within_reach"] is True
    assert within.choice["plot_search"]["status"] == "not needed"
    assert within.power_house["kept"].endswith("the plot search is not needed")
    # the gate on the kept design's flagged runs: a transformer's long run is no reason,
    # the power house's is; with nothing kept, feeders past the reach are
    ph = {"reach_m": 1000.0, "farthest_m": 4000.0, "within_reach": False, "option": "auto"}
    long = {"source": "the transformer at node 9", "from_power_house": False, "length_m": 1300.0}
    kept_mv = {
        "status": "computed",
        "power_house": ph,
        "electrical": {"lv_runs_beyond_reach": [long]},
    }
    assert plot_search_gate(kept_mv)["status"] == "not needed"
    ph_run = {**long, "source": "the power house", "from_power_house": True}
    kept_ph = {**kept_mv, "electrical": {"lv_runs_beyond_reach": [long, ph_run]}}
    assert plot_search_gate(kept_ph)["longest_lv_run_from_power_house_m"] == 1300.0
    assert plot_search_gate({"status": "infeasible", "power_house": ph})["status"] == "needed"
    assert plot_search_gate({"status": "no_customers", "power_house": {}})["status"] == "not needed"


def test_block_5_plots_are_ranked_and_the_cheapest_recommended() -> None:
    """When the plot search is needed, block 5's other plots are designed on the same connected set
    and ranked on the lifetime cost of an LV network from each. The cheapest is recommended when it
    saves more than the threshold against the power house's own design, which stays the one kept."""
    r, plots = _street_and_plots(300.0, (-60.0, 360.0))
    cu = vf.village_customers(r, 0.5)
    rec = {"status": "routed"}
    inp = vf.village_inputs(r, cu, NO_CAP, plot_routes=plots, plots_record=rec)
    res = run_network(inp)
    found = weigh_plots(inp, res.model_dump(mode="json"))
    assert found.status == "considered" and found.gate == res.choice["plot_search"]
    ranked = found.plots
    assert [p["rank"] for p in ranked] == [3, 2]
    # each plot passes at the most feeders, so every count is designed
    assert all(len(p["search"]) == 8 and "note" not in p for p in ranked)
    assert ranked[0]["lifetime_usd"] < ranked[1]["lifetime_usd"]
    assert ranked[0]["farthest_m"] < 1000.0 < ranked[1]["farthest_m"]
    best = found.recommended_plot
    assert best is not None and best["rank"] == 3
    assert found.kept_lifetime_usd is not None and best["lifetime_usd"] < found.kept_lifetime_usd
    assert best["saves_usd"] == pytest.approx(found.kept_lifetime_usd - best["lifetime_usd"])
    assert best["saves_share"] > best["min_saving"] == 0.02  # the default threshold
    assert found.move.startswith("the user applies the move from pages 5 and 8")
    assert res.mv_option["chosen"] == "lv_only"  # the power house's own design is kept
    kept = res.mv_option["comparison"]["lv_only_lifetime_usd"]
    assert kept == pytest.approx(found.kept_lifetime_usd)
    # a move needs a saving above the threshold: just above this one's, no plot is recommended and
    # the record says why
    high = {**NO_CAP, "block7.power_house_move_min_saving": best["saves_share"] + 0.001}
    held_inp = vf.village_inputs(r, cu, high, plot_routes=plots, plots_record=rec)
    held = run_network(held_inp)
    kept_held = weigh_plots(held_inp, held.model_dump(mode="json"))
    assert kept_held.recommended_plot is None
    assert kept_held.not_moved is not None and kept_held.not_moved.startswith("plot 3 would save")
    assert kept_held.kept is not None and kept_held.kept.endswith("no other plot saves enough")
    threshold = held.parameters["power_house_move_min_saving"]
    assert threshold.value == pytest.approx(best["saves_share"] + 0.001)
    assert res.parameters["power_house_move_min_saving"].tag == Tag.DEFAULT
    # not needed (no reach target): the plots are not designed at all
    out = res.model_dump(mode="json")
    gate = {**out["choice"]["plot_search"], "status": "not needed", "reason": "no reach target"}
    none = weigh_plots(inp, {**out, "choice": {**out["choice"], "plot_search": gate}})
    assert none.status == "not needed" and none.plots == [] and none.recommended_plot is None


def test_a_plot_that_fails_at_the_most_feeders_is_not_designed_at_fewer() -> None:
    """The plot search designs each plot at the most feeders first, what it costs where no plot can
    carry the site on LV: a plot whose LV network fails there is not designed at fewer feeders, says
    so, and is not ranked."""
    r, plots = _street_and_plots(300.0, (-60.0, 360.0))
    cu = vf.village_customers(r, 0.5)
    tight = {**NO_CAP, "block7.v_min_pu": 0.995}
    inp = vf.village_inputs(r, cu, tight, plot_routes=plots, plots_record={"status": "routed"})
    found = search_plots(inp, r, 1000.0)
    ranked = rank_plots(found, lifetime(inp), 1.0e6, 0.02)
    assert [p["status"] for p in ranked["plots"]] == ["designed", "designed"]
    for p in ranked["plots"]:
        assert [row["k"] for row in p["search"]] == [8]
        assert p["note"].startswith("no LV network from this plot passes at 8 feeders")
        assert p["lifetime_usd"] is None
    assert ranked["recommended_plot"] is None


def test_plots_are_compared_on_the_buildings_the_cost_cap_keeps() -> None:
    """A building the connection cost cap leaves out leaves every route, the power house's and each
    plot's alike, so the plots are weighed on the same buildings. The plot search once compared the
    power house's full route with each plot's route without that building, which ruled every plot
    out whenever the cap left anybody out."""
    r, plots = _street_and_plots(300.0, (-60.0, 360.0))
    cu = vf.village_customers(r, 0.5)
    rec = {"status": "routed"}
    out = np.zeros(len(r.building_ids), dtype=bool)
    out[-1] = True  # the far hamlet's last house, as the cap would leave it out
    assert r.building_node[-1] >= 0  # routed, so the power house's full route reaches it
    capped = vf.village_inputs(r, cu, NO_CAP, plot_routes=plots, plots_record=rec, excluded=out)
    found = search_plots(capped, r, 1000.0)
    assert found["status"] == "considered"
    assert [p["status"] for p in found["plots"]] == ["designed", "designed"]
    ranked = rank_plots(found, lifetime(capped), 1.0e6, 0.02)
    assert all(p["lifetime_usd"] is not None for p in ranked["plots"])
    # a plot whose route misses a building the cap keeps is still ruled out
    cut = plots[0][1].building_node.copy()
    cut[0] = -1
    short = replace(plots[0][1], building_node=cut)
    one = vf.village_inputs(
        r, cu, NO_CAP, plot_routes=[(plots[0][0], short)], plots_record=rec, excluded=out
    )
    missed = search_plots(one, r, 1000.0)["plots"][0]
    assert missed["status"] == "not considered"
    assert missed["reason"] == "its route does not reach the buildings the power house reaches"


def test_each_cluster_has_the_mv_spur_no_other_cluster_uses() -> None:
    """A trunk from the power house to a junction, two branches: each site's own spur is
    its branch; a site with another hanging below it has none; alone, a site's spur
    runs to the power house."""
    from gisele.core.block7.connect import spurs

    # 0 -100- 1 -100- 2 (junction) -200- 3 -50- 4, and 2 -300- 5
    parent = np.array([-1, 0, 1, 2, 3, 2])
    plen = np.array([0.0, 100.0, 100.0, 200.0, 50.0, 300.0])
    r = Route(
        xy=np.zeros((6, 2)),
        root=0,
        parent=parent,
        parent_len=plen,
        parent_kind=np.full(6, "road", dtype=object),
        in_tree=np.ones(6, dtype=bool),
        depth_order=np.array([0, 1, 2, 3, 5, 4]),
        terminals=np.array([4, 5]),
        building_ids=np.array([], dtype=object),
        building_node=np.array([], dtype=np.int64),
        drop_m=np.array([]),
        unreachable=[],
        stats={},
    )
    assert spurs(r, [4, 5]) == {4: 250.0, 5: 300.0}
    assert spurs(r, [3, 4, 5]) == {3: 0.0, 4: 50.0, 5: 300.0}
    assert spurs(r, [4]) == {4: 450.0}
    assert spurs(r, [0, 4]) == {0: 0.0, 4: 450.0}


# ------------------------------------------------------------------ the loop's prune


def _values(d: dict) -> dict:
    return {k: (v.get("value") if isinstance(v, dict) else v) for k, v in d.items()}


@pytest.mark.parametrize("case", ["lv_overhead", "lv_underground", "mv_lv", "lv_reuse"])
def test_the_design_pruned_to_its_own_set_is_its_bill(case: str) -> None:
    """The affordability loop re-bills block 7's design on each pass's connected set. Pruned back to
    the design's own P50 set, through design.npz, it gives block 7's bill, cable and lengths
    exactly, for the LV design overhead and underground, for the MV option's clusters and for a
    brownfield village with the reuse switch on (design.npz carries the switch)."""
    from gisele.core.block7.bom import serial_from_bytes, serial_to_bytes
    from gisele.core.block7.network import pruned_output

    if case == "mv_lv":
        r = vf.hamlets_route(1500.0)
        cu = vf.village_customers(r, 0.5, p50_every=2)
        res = run_network(vf.village_inputs(r, cu, THREE_PHASE_ONLY))
        assert res.mv_option["chosen"] == "mv_lv"
    elif case == "lv_reuse":
        r = vf.village_route(existing_lines=[BROWNFIELD_LINE])
        cu = vf.village_customers(r, 0.6, p50_every=2)
        res = run_network(vf.village_inputs(r, cu, REUSE))
        assert _len(res, "existing_reused_m") > 100.0
    else:
        r = vf.village_route()
        cu = vf.village_customers(r, 0.6, p50_every=2)
        extra = {"block7.mode": "underground"} if case == "lv_underground" else {}
        res = run_network(vf.village_inputs(r, cu, extra))
    assert res.status == "computed" and res.serial is not None
    serial = serial_from_bytes(serial_to_bytes(res.serial))
    assert serial.classes is not None and serial.design_set is not None
    assert serial.edge_kind == res.serial.edge_kind and serial.root == res.serial.root
    assert serial.reuse_existing is (case == "lv_reuse")
    out = json.loads(canonical.canonical_json(res))
    again = pruned_output(out, serial, serial.design_set)
    assert _values(again["bill"]) == _values(out["bill"])
    assert _values(again["cable_m"]) == _values(out["cable_m"])
    assert _values(again["lengths"]) == _values(out["lengths"])
    assert again["connected_set"]["meters_p50"] == out["connected_set"]["meters_p50"]
    assert again["pruned"]["feeders_emptied"] == 0
    # the customers nearest the power house only: a shorter network, fewer drops, poles
    # and meters, the MV line and the transformers as designed
    dist = np.where(r.building_node >= 0, r.dist_to_root()[r.building_node], np.inf)
    fewer = serial.design_set & (dist <= np.quantile(dist[serial.design_set], 0.25))
    cut = pruned_output(out, serial, fewer)
    b0, b1 = _values(out["bill"]), _values(cut["bill"])
    assert b1["service_drops"] < b0["service_drops"]
    assert cut["lengths"]["cable_total_m"]["value"] < out["lengths"]["cable_total_m"]["value"]
    assert b1["breakers_feeder"] <= b0["breakers_feeder"]
    for k in ("poles_total", "stays", "earthing_sets"):
        assert b1.get(k, 0) <= b0.get(k, 0)
    for k in ("transformers", "transformer_kva", "mv_route_m", "step_up_kva"):
        assert b1.get(k) == b0.get(k)
    # everyone: past the P90 set the conductors were grown for, and said so
    everyone = pruned_output(out, serial, np.ones(len(cu.ids), dtype=bool))
    beyond = everyone["pruned"]["buildings_beyond_p90_set"]
    assert beyond == int(((r.building_node >= 0) & ~cu.p90).sum())


def test_the_prune_layer_shows_what_the_loop_cuts() -> None:
    from gisele.core.block7.network import prune_layer

    r = vf.village_route()
    cu = vf.village_customers(r, 0.6)
    res = run_network(vf.village_inputs(r, cu))
    s = res.serial
    assert s is not None and s.design_set is not None
    fewer = s.design_set & (np.arange(len(cu.ids)) % 3 == 0)
    layer = prune_layer(s, r.xy, s.design_set, fewer, lambda xy: xy)
    changes = {f["properties"]["change"] for f in layer["features"]}
    assert changes == {"pruned"}
    cut = sum(f["properties"]["length_m"] for f in layer["features"])
    kept, before = prune(s, fewer), prune(s, s.design_set)
    assert cut == pytest.approx(before.union_m - kept.union_m, abs=0.1 * len(layer["features"]))
    back = prune_layer(s, r.xy, fewer, s.design_set, lambda xy: xy)
    assert {f["properties"]["change"] for f in back["features"]} == {"added"}


def test_load_losses_scale_with_the_square_of_the_load() -> None:
    """Block 6 reads block 7's load losses at each hour's load as a share of the peak its power
    flows stand for; losses that are exactly quadratic come back exactly, beyond the peak too, and
    never negative."""
    from gisele.core.block7.network import load_losses_kw

    levels = {"peak": 4.0, "half": 1.0, "fifth": 0.16}
    out = load_losses_kw(levels, np.array([0.0, 10.0, 20.0, 40.0, 60.0]), 40.0)
    assert out == pytest.approx([0.0, 0.25, 1.0, 4.0, 9.0], abs=1e-9)
    assert float(load_losses_kw({}, np.array([5.0]), 10.0)[0]) == 0.0


def _lifetime_inputs(r: Route, cu: object, value: float | None, **kw: object) -> object:
    """The hamlets with a daily load shape and, when `value` is set, the energy their losses cost
    over twenty years at 12%."""
    hours = np.arange(8760)
    shape = 0.35 + 0.65 * np.clip(np.sin((hours % 24 - 6) / 24 * 2 * np.pi), 0, None) ** 2
    extra: dict[str, object] = {}
    if value is not None:
        extra = {
            "loss_value_usd_kwh": value,
            "discount_rate": 0.12,
            "project_years": 20,
            "hourly_load_kw": shape,
            "load_by_year": dict.fromkeys(range(1, 21), shape),
        }
    return vf.village_inputs(r, cu, **extra, **kw)  # type: ignore[arg-type]


def test_the_design_is_chosen_on_lifetime_cost() -> None:
    """Each design's capital cost plus the present value of its losses. Four hamlets 450 m apart: on
    capital cost alone the LV-only design is kept; with the energy lost valued at USD 5/kWh the MV
    backbone, which loses less, is kept instead, and its transformer count changes too. Without a
    value nothing changes."""
    r = vf.hamlets_route(450.0)
    cu = vf.village_customers(r, 0.5)
    plain = run_network(_lifetime_inputs(r, cu, None))  # type: ignore[arg-type]
    c0 = plain.choice
    assert c0["chosen_on"] == "capital cost" and not any(c0["changed"].values())
    assert c0["chosen"] == c0["capex_only"] and c0["chosen"]["kind"] == "lv_only"
    dear = run_network(_lifetime_inputs(r, cu, 5.0, assumptions=HOURLY_PEAK_LOSSES))  # type: ignore[arg-type]
    c = dear.choice
    assert c["chosen_on"] == "lifetime cost"
    assert c["capex_only"]["kind"] == "lv_only" and c["chosen"]["kind"] == "mv_lv"
    assert c["changed"]["kind"] and c["changed"]["transformers"]
    cmp = dear.mv_option["comparison"]
    for kind in ("lv_only", "mv_lv"):
        assert cmp[f"{kind}_lifetime_usd"] == pytest.approx(
            cmp[f"{kind}_usd"] + cmp[f"{kind}_losses_pv_usd"], abs=0.02
        )
    assert cmp["mv_lv_lifetime_usd"] < cmp["lv_only_lifetime_usd"]
    assert cmp["mv_lv_usd"] > cmp["lv_only_usd"]  # dearer to build, cheaper to run
    # the kept MV design has the least lifetime cost of the transformer counts tried
    rows = [x for x in dear.mv_option["search"] if x["feasible"]]
    best = min(rows, key=lambda x: x["lifetime_usd"])
    assert best["transformers"] == c["chosen"]["transformers"]
    for x in rows:
        assert x["lifetime_usd"] == pytest.approx(
            x["comparison_usd"] + x["losses_pv_usd"], abs=0.02
        )


def test_the_losses_present_value_by_hand() -> None:
    """A flat load: every hour at the peak, so a kW of load loss costs what a kW of
    no-load loss does, the value times the hours times the annuity factor."""
    from gisele.core.block7.network import lifetime

    r = vf.hamlets_route(150.0)
    flat = np.ones(8760)
    inp = vf.village_inputs(
        r,
        vf.village_customers(r, 0.5),
        loss_value_usd_kwh=0.3,
        discount_rate=0.1,
        project_years=20,
        hourly_load_kw=flat,
        load_by_year={1: flat},  # later years take the last one given
    )
    life = lifetime(inp)
    annuity = sum(1.1**-t for t in range(1, 21))
    assert life.no_load_usd_per_kw == pytest.approx(0.3 * 8760 * annuity)
    assert life.peak_load_usd_per_kw == pytest.approx(life.no_load_usd_per_kw)
    assert life.pv(2.0, 1.0) == pytest.approx(3.0 * life.no_load_usd_per_kw)
    none = lifetime(vf.village_inputs(r, vf.village_customers(r, 0.5)))
    assert none.pv(5.0, 5.0) == 0.0 and "capital cost alone" in none.record["basis"]


def test_the_search_loss_is_the_chosen_designs_peak_loss() -> None:
    """The search's one power flow per design gives the same peak loss as the three load levels the
    kept design reports."""
    r = vf.hamlets_route(150.0)
    cu = vf.village_customers(r, 0.5)
    load, cust = node_loads(r, cu, cu.p50, 0.0)
    fam = ABC
    d = engine.design(r, load, cust, 2, fam, coincidence, engine.DesignParams(), False)
    one = engine.check(r, d, load, cust, fam, coincidence, peak_loss=True)
    three = engine.check(r, d, load, cust, fam, coincidence, with_losses=True)
    assert one["loss_peak_kw"] == pytest.approx(three["losses_kw"]["peak"], rel=1e-6)


# ------------------------------------------------------------------ search, choice, design


def _at(value: float, rate: float, **extra: object) -> object:
    """The hamlets 450 m apart at the 600 m reach, the energy lost valued at `value`
    USD/kWh and discounted at `rate` over twenty years (a lens: the investor's rate or
    the social one)."""
    r = vf.hamlets_route(450.0)
    inp = _lifetime_inputs(r, vf.village_customers(r, 0.5), value, assumptions={**AT_600, **extra})
    inp.discount_rate = rate  # type: ignore[attr-defined]
    return inp


def test_a_lens_switch_reuses_the_search_and_the_kept_design() -> None:
    """The search is the same whatever the lens, and the kept design's details too while the lens
    keeps the same design. What the runner does on a lens switch, the choice at the new rate on the
    search and the kept design from the old one, read back as their JSON, gives what a fresh run at
    the new rate gives."""
    from gisele.core.block7.network import (
        NetworkResult,
        choice_fields,
        choose,
        design_result,
        search_designs,
        with_plot_search_gate,
    )

    # With it on, the runner now keys the kept design on the lens's loss value too, so a lens switch
    # does not reuse it (fixed 12 Dec 2026, tests/api/test_kept_design_key.py)
    same = {**HOURLY_PEAK_LOSSES, "block7.economic_conductors": False}
    old, new = _at(0.3, 0.12, **same), _at(0.3, 0.05, **same)
    found = search_designs(old)  # type: ignore[arg-type]
    again = search_designs(new)  # type: ignore[arg-type]
    assert json.dumps(found.table) == json.dumps(again.table)  # no lens in the search
    was, now = choose(found.table, lifetime(old)), choose(found.table, lifetime(new))  # type: ignore[arg-type]
    assert was.design(found.table) == now.design(found.table)  # the same LV-only design
    assert was.mv != now.mv  # but another MV+LV design is the better of its kind
    kept = json.loads(canonical.canonical_json(design_result(old, found, was)))  # type: ignore[arg-type]
    table = json.loads(json.dumps(found.table))  # as the runner reads it back
    summary = found.summaries[now.mv] if now.mv is not None else None
    kept.update(choice_fields(kept["search"], kept["mv_option"], table, now, summary))
    kept = with_plot_search_gate(kept)  # as the runner's block 7 step adds it
    fresh = run_network(new)  # type: ignore[arg-type]
    assert canonical.canonical_json(NetworkResult.model_validate(kept)) == canonical.canonical_json(
        fresh
    )


def test_a_lens_that_keeps_another_design_asks_for_its_details() -> None:
    """At USD 3.5/kWh the social rate keeps the MV backbone and the investor's rate the
    LV design: another design, so the kept design's details are keyed apart."""
    from gisele.core.block7.network import choose, lifetime, search_designs

    # drawn before co-location: with it, both rates keep an MV backbone at USD 3.5/kWh. And before
    # block7.conductor_datasheets: its warmer conductors lose more on the LV design, and both rates
    # then keep the MV backbone too
    before = {**APART, **HOURLY_PEAK_LOSSES, "block7.conductor_datasheets": False}
    investor, public = _at(3.5, 0.12, **before), _at(3.5, 0.05, **before)
    found = search_designs(investor)  # type: ignore[arg-type]
    a = choose(found.table, lifetime(investor)).design(found.table)  # type: ignore[arg-type]
    b = choose(found.table, lifetime(public)).design(found.table)  # type: ignore[arg-type]
    assert a["kind"] == "lv_only" and b["kind"] == "mv_lv" and a != b


def test_the_design_store_holds_designs_and_nothing_else() -> None:
    import pickle

    from gisele.core.block7.network import designs_from_bytes, designs_to_bytes, search_designs

    found = search_designs(_at(0.3, 0.12))  # type: ignore[arg-type]
    pairs, mv_designs = designs_from_bytes(designs_to_bytes(found.pairs, found.mv_designs))
    assert pairs == found.pairs and mv_designs == found.mv_designs
    with pytest.raises(pickle.UnpicklingError):
        designs_from_bytes(pickle.dumps(([print], [])))


def test_the_spread_keys_each_customer_by_its_id() -> None:
    """The spread's connected sets are keyed by customer, not by the route's order: a customer
    samples the same sets wherever it sits in the route and whichever customers run beside it."""
    from gisele.core.block7.network import connected_samples

    ids = np.array([f"b{i:03d}" for i in range(50)], dtype=object)
    prob = np.linspace(0.05, 1.0, 50)
    a = connected_samples(1, ids, prob, 400)
    order = np.arange(50)[::-1]
    assert np.array_equal(a[:, order], connected_samples(1, ids[order], prob[order], 400))
    fewer = connected_samples(1, np.delete(ids, 10), np.delete(prob, 10), 400)
    assert np.array_equal(np.delete(a, 10, axis=1), fewer)
    # each connects with its probability, the always-connected in every set
    assert a[:, -1].all()
    assert np.abs(a.mean(axis=0) - prob).max() < 0.1
