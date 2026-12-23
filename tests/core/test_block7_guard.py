"""Block 7's input guard : a connection above what one low-voltage
connection carries stops the design with a sentence naming the building, the load and the rule. A
run it does not stop keeps its bytes and prints block7/32."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from gisele.core import canonical
from gisele.core.block7 import guard
from gisele.core.block7.network import (
    CODE_VERSION,
    GUARD_OUTPUT_VERSION,
    OUTPUT_VERSION,
    Customers,
    run_network,
    search_designs,
)
from gisele.core.types import Tag
from tests.fixtures import network as vf

OFF = {"block7.guard_1ph_max_kva": 0, "block7.guard_3ph_max_kva": 0}


@pytest.fixture(scope="module")
def street() -> Any:
    return vf.village_route(hamlet=False)


def with_load(
    cu: Customers, i: int, kw: float, three: bool, what: str = "Irrigation pump"
) -> Customers:
    """`cu` with one productive user of `kw` (at the load factor) on building `i`."""
    peak = cu.peak_kw.copy()
    peak[i] += kw
    prod = np.zeros(len(cu.ids))
    prod[i] = kw
    users = np.zeros(len(cu.ids))
    users[i] = 1
    meters = cu.meters.copy()
    meters[i] += 1
    m3 = cu.meters_3ph.copy()
    m3[i] += int(three)
    tp = cu.three_phase.copy()
    tp[i] = tp[i] or three
    conn = {"id": "pu_1", "building": i, "kind": "productive", "type": what, "kw": kw,
            "three_phase": three}  # fmt: skip
    return replace(
        cu,
        peak_kw=peak,
        productive_kw=prod,
        productive_users=users,
        meters=meters,
        meters_3ph=m3,
        three_phase=tp,
        connections=(*cu.connections, conn),
    )


def test_a_single_phase_load_above_15_kva_stops_the_design_and_names_it(street: Any) -> None:
    cu = with_load(vf.village_customers(street, 0.8), 7, 20.0, three=False)
    out = run_network(vf.village_inputs(street, cu))
    assert out.status == "infeasible" and out.feeders_chosen is None and not out.feeders
    bid = str(street.building_ids[7])
    # 20 kW at the productive power factor, 0.8: 25 kVA
    assert out.message == (
        f"building {bid}: its irrigation pump (productive load pu_1) draws 25.0 kVA (20.0 kW at "
        "power factor 0.8) on a single-phase connection, above the 15 kVA a single-phase "
        "connection carries (block7.guard_1ph_max_kva, D); it needs a dedicated transformer "
        "or a medium-voltage connection"
    )
    rec = out.infeasibility
    assert rec is not None and rec["case"] == "input guard"
    assert rec["breaches_count"] == 1 and rec["binding"]["building"] == bid
    assert rec["binding"]["kva"] == 25.0 and rec["binding"]["limit"] == "block7.guard_1ph_max_kva"
    assert rec["limits"]["guard_1ph_max_kva"]["value"] == 15.0
    assert rec["limits"]["guard_1ph_max_kva"]["tag"] == Tag.DEFAULT
    # printed at the guard's version, where the guard decided the output; the population plan keys
    # 35 and leaves this output's bytes alone
    assert out.code_version == GUARD_OUTPUT_VERSION == "block7/34"
    assert CODE_VERSION == "block7/55"
    # the connected set is still reported, so the page can say who was to be connected
    assert out.connected_set["buildings_p50"] == len(street.building_ids)


def test_the_search_stops_too_and_prints_the_new_version(street: Any) -> None:
    cu = with_load(vf.village_customers(street, 0.8), 7, 20.0, three=False)
    table = search_designs(vf.village_inputs(street, cu)).table
    assert table["status"] == "infeasible" and table["lv"] == [] and table["mv"] == []
    # the guard's version, as the design it stops prints (34); the population plan keys 35
    assert table["code_version"] == GUARD_OUTPUT_VERSION


def test_the_same_load_on_three_phases_is_within_its_limit(street: Any) -> None:
    cu = with_load(vf.village_customers(street, 0.8), 7, 20.0, three=True)
    out = run_network(vf.village_inputs(street, cu))
    assert out.status == "computed" and out.code_version == OUTPUT_VERSION == "block7/32"


def test_a_three_phase_load_above_100_kva_stops_the_design() -> None:
    r = vf.hamlets_route(150.0)
    cu = with_load(vf.village_customers(r, 0.8), 3, 90.0, three=True, what="Grain mill")
    out = run_network(vf.village_inputs(r, cu))
    assert out.status == "infeasible"
    assert "its grain mill (productive load pu_1) draws 112.5 kVA (90.0 kW" in str(out.message)
    assert (
        "above the 100 kVA a three-phase connection carries (block7.guard_3ph_max_kva, D)"
        in str(out.message)
    )


def test_households_are_checked_per_household_not_per_building(street: Any) -> None:
    cu = vf.village_customers(street, 0.8)
    # ten households sharing 14 kW: 1.4 kW each, 1.56 kVA, well within the limit
    at4 = np.arange(len(cu.ids)) == 4
    many = replace(
        cu, peak_kw=np.where(at4, 14.0, cu.peak_kw), households=np.where(at4, 10.0, cu.households)
    )
    assert run_network(vf.village_inputs(street, many)).status == "computed"
    # one household at 14 kW: 15.6 kVA at its power factor, 0.9, above the limit
    one = replace(cu, peak_kw=np.where(np.arange(len(cu.ids)) == 4, 14.0, cu.peak_kw))
    out = run_network(vf.village_inputs(street, one))
    assert out.status == "infeasible"
    assert str(out.message).startswith(
        f"building {street.building_ids[4]}: a household's connection draws 15.6 kVA (14.0 kW at "
        "power factor 0.9) on a single-phase connection"
    )


def test_the_largest_breach_is_named_and_the_rest_counted(street: Any) -> None:
    cu = with_load(vf.village_customers(street, 0.8), 7, 20.0, three=False)
    cu = replace(cu, peak_kw=np.where(np.arange(len(cu.ids)) == 2, 30.0, cu.peak_kw))
    out = run_network(vf.village_inputs(street, cu))
    assert str(out.message).startswith(f"building {street.building_ids[2]}: a household's")
    assert str(out.message).endswith("(1 more connection above a limit, in the record)")
    assert [b["kva"] for b in out.infeasibility["breaches"]] == [33.333, 25.0]  # type: ignore[index]


def test_a_connection_the_route_does_not_reach_is_not_checked() -> None:
    cu0 = vf.village_customers(vf.village_route(hamlet=False), 0.8)
    r = vf.village_route(hamlet=False)
    node = r.building_node.copy()
    node[7] = -1
    r = replace(r, building_node=node)
    cu = with_load(cu0, 7, 20.0, three=False)
    limits = {k: v.value for k, v in guard.PARAMS.items()}
    found = guard.breaches(
        cu.ids, r.building_node >= 0, cu.kind, cu.peak_kw, cu.households, cu.productive_kw,
        cu.public_kw, cu.connections, limits, 0.9, 0.9, 0.8,
    )  # fmt: skip
    assert found == []


def test_the_limits_are_edited_like_any_other_and_0_switches_a_check_off(street: Any) -> None:
    cu = with_load(vf.village_customers(street, 0.8), 7, 20.0, three=False)
    assert run_network(vf.village_inputs(street, cu, {"block7.guard_1ph_max_kva": 30})).status == (
        "computed"
    )
    assert run_network(vf.village_inputs(street, cu, OFF)).status == "computed"
    out = run_network(vf.village_inputs(street, cu, {"block7.guard_1ph_max_kva": 20}))
    assert out.status == "infeasible"
    assert "above the 20 kVA a single-phase connection" in str(out.message)
    assert out.infeasibility["limits"]["guard_1ph_max_kva"]["tag"] == Tag.USER  # type: ignore[index]


def test_a_run_it_does_not_stop_keeps_its_bytes(street: Any) -> None:
    """The guard on and switched off give the same bytes where nothing breaks a limit: its
    limits stay out of block 7's stored `parameters`, and the output prints 32."""
    cu = with_load(vf.village_customers(street, 0.8), 7, 5.0, three=False)
    on = run_network(vf.village_inputs(street, cu))
    off = run_network(vf.village_inputs(street, cu, OFF))
    assert on.status == "computed" and on.code_version == OUTPUT_VERSION
    assert canonical.canonical_json(on) == canonical.canonical_json(off)
    assert not any(k.startswith("guard_") for k in on.parameters)


def test_both_limits_are_placeholders_tagged_default() -> None:
    for key, unit, value in ((guard.KEY_1PH, "kVA", 15.0), (guard.KEY_3PH, "kVA", 100.0)):
        p = guard.PARAMS[key]
        assert (p.value, p.unit, p.tag) == (value, unit, Tag.DEFAULT)
        assert "placeholder" in p.basis
