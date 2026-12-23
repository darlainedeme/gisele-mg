"""The critical load served first, a fixed-plant replay of the design year. One bus, one
controllable group; the replay's linear programme meets strict priority at its optimum, and each
hour is checked."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from gisele.core.block6 import priority as pr
from gisele.core.block6 import supply as s6
from tests.core.test_block6 import _inputs

NO_BANK = pr.Plant(1.0, 0.0, 0.0, 0.0, 1.0, 1.0)


def _replay(
    load: list[float], cf: list[float], crit: list[float], plant: pr.Plant = NO_BANK, **kw: Any
) -> pr.Replay:
    kw.setdefault("genset_cost", 0.3)
    kw.setdefault("unserved_cost", 1.0)
    kw.setdefault("max_unserved_share", None)
    kw.setdefault("soc_start", 0.0)
    return pr.replay(np.array(load, float), np.array(cf, float), np.array(crit, float), plant, **kw)


def test_strict_priority() -> None:
    """P = 3, C = 1, supply 1.5, no storage: the critical 1 served, the rest 0.5;
    critical unmet 0, noncritical unmet 1.5."""
    r = _replay([3.0], [1.5], [1.0])
    assert r.status == "Optimal" and r.violations == 0
    assert r.critical_unserved.tolist() == pytest.approx([0.0])
    assert r.noncritical_unserved.tolist() == pytest.approx([1.5])


def test_short_of_the_critical_load_the_rest_gets_nothing() -> None:
    r = _replay([3.0], [0.5], [1.0])
    assert r.critical_unserved.tolist() == pytest.approx([0.5])
    assert r.noncritical_unserved.tolist() == pytest.approx([2.0])
    assert r.violations == 0


def test_stored_energy_and_the_inverter_limit() -> None:
    """2 kWh stored at 0.8 discharge efficiency serve 1.6 kWh; unlimited energy behind a
    0.6 kW inverter against 1 kW for 2 hours leaves 0.8 kWh unmet."""
    bank = pr.Plant(0.0, 2.0, 10.0, 0.0, 1.0, 0.8)
    r = _replay([1.0, 1.0], [0.0, 0.0], [0.0, 0.0], bank, soc_start=2.0, hold_terminal=False)
    served = 2.0 - float((r.critical_unserved + r.noncritical_unserved).sum())
    assert served == pytest.approx(1.6)
    big = pr.Plant(0.0, 1e6, 0.6, 0.0, 1.0, 1.0)
    r = _replay([1.0, 1.0], [0.0, 0.0], [1.0, 1.0], big, soc_start=1e6, hold_terminal=False)
    assert float(r.critical_unserved.sum()) == pytest.approx(0.8)


def test_the_reserve_is_held_for_the_critical_load() -> None:
    """E = 2 with a reserve of 2: no discharge for the noncritical load; released for the
    critical load, 2 kWh."""
    bank = pr.Plant(0.0, 2.0, 10.0, 0.0, 1.0, 1.0)
    held = _replay([1.0], [0.0], [0.0], bank, soc_start=2.0, reserve_kwh=2.0, hold_terminal=False)
    assert float(held.discharge_reserve.sum()) == 0.0
    assert held.noncritical_unserved.tolist() == pytest.approx([1.0])
    used = _replay([2.0], [0.0], [2.0], bank, soc_start=2.0, reserve_kwh=2.0, hold_terminal=False)
    assert float(used.discharge_reserve.sum()) == pytest.approx(2.0)
    assert float(used.critical_unserved.sum()) == pytest.approx(0.0)


def test_the_reserve_is_charged_back_from_the_plant() -> None:
    """Released in hour 0, charged back by the sun in hour 1, and the year ends where it
    started."""
    bank = pr.Plant(1.0, 2.0, 10.0, 0.0, 1.0, 1.0)
    r = _replay([2.0, 0.0], [0.0, 2.0], [2.0, 0.0], bank, soc_start=2.0, reserve_kwh=2.0)
    assert float(r.critical_unserved.sum()) == pytest.approx(0.0)
    assert r.soc_reserve.tolist() == pytest.approx([0.0, 2.0])


def test_chronological_no_wrap() -> None:
    """Demand [1, 0], sun [0, 1], an empty bank: the first hour's 1 kWh is lost (the sun of
    hour 1 cannot reach back to hour 0)."""
    bank = pr.Plant(1.0, 10.0, 10.0, 0.0, 1.0, 1.0)
    r = _replay([1.0, 0.0], [0.0, 1.0], [1.0, 0.0], bank, soc_start=0.0, hold_terminal=False)
    assert float(r.critical_unserved[0]) == pytest.approx(1.0)


def test_the_promise_and_the_weight() -> None:
    """With a generator dearer than lost load, the replay leaves the rest unserved; the
    sizing's promise caps the year's unserved and the generator covers the remainder."""
    plant = pr.Plant(0.0, 0.0, 0.0, 5.0, 1.0, 1.0)
    free = _replay([2.0, 2.0], [0.0, 0.0], [1.0, 1.0], plant, genset_cost=2.0)
    assert float(free.noncritical_unserved.sum()) == pytest.approx(2.0)
    assert float(free.critical_unserved.sum()) == pytest.approx(0.0)
    capped = _replay(
        [2.0, 2.0], [0.0, 0.0], [1.0, 1.0], plant, genset_cost=2.0, max_unserved_share=0.25
    )
    assert float((capped.critical_unserved + capped.noncritical_unserved).sum()) == pytest.approx(
        1.0
    )
    with pytest.raises(ValueError, match="above 1"):
        _replay([1.0], [0.0], [0.0], critical_weight=1.0)


def test_the_nesting_is_checked() -> None:
    with pytest.raises(ValueError, match="within the load"):
        _replay([1.0], [0.0], [1.5])


def test_an_episode_across_midnight_is_one() -> None:
    short = np.zeros(48, dtype=bool)
    short[22:26] = True  # 22:00 to 02:00 across midnight on a continuous clock
    short[40] = True
    assert pr.episodes(short) == [4, 1]
    assert pr.episodes(np.zeros(3, bool)) == []


def test_the_record_names_its_mode_and_its_counts() -> None:
    bank = pr.Plant(1.0, 2.0, 1.0, 0.0, 1.0, 1.0)
    load, cf, crit = [2.0, 2.0, 0.0], [0.0, 0.0, 3.0], [1.0, 1.0, 0.0]
    r = _replay(load, cf, crit, bank, soc_start=1.0)
    rec = pr.record(
        r,
        np.array(crit),
        np.array(load),
        np.array([1.5, 1.5, 0.0]),
        reserve_kwh=0.0,
        critical_weight=1000.0,
        period="test",
    )
    assert rec["status"] == "computed" and rec["priority_violations"].value == 0
    assert "perfect-forecast replay" in rec["mode"] and "assumed separable" in rec["grouping"]
    assert "not a causal controller" in rec["mode"] and rec["forecast"].startswith("perfect")
    assert rec["critical_requested_kwh"].value == 2.0
    assert rec["critical_unserved_kwh"].value + rec["noncritical_unserved_kwh"].value == (
        pytest.approx(rec["total_unserved_kwh"].value)
    )
    none = pr.record(
        r,
        np.zeros(3),
        np.array(load),
        np.zeros(3),
        reserve_kwh=0.0,
        critical_weight=1000.0,
        period="test",
    )
    assert none["critical_unserved_share"].value is None


ON = {"block6.critical_priority": True}


def _run_village(
    assumptions: dict[str, Any] | None = None, resolution: str = "full"
) -> s6.SupplyResult:
    base = _inputs(resolution=resolution)
    crit = {y: 0.2 * np.asarray(v, float) for y, v in base.load_by_year.items()}
    return s6.run_supply(
        _inputs(resolution=resolution, critical_by_year=crit, assumptions=assumptions)
    )


@pytest.fixture(scope="module")
def village() -> tuple[s6.SupplyResult, s6.SupplyResult]:
    return _run_village(), _run_village(ON)


def test_off_keeps_the_assessment_and_mains_parameters(
    village: tuple[s6.SupplyResult, s6.SupplyResult],
) -> None:
    off, _ = village
    dumped = off.model_dump(mode="json")
    assert "priority" not in dumped["critical"]
    assert not set(pr.PARAM_KEYS) & set(dumped["parameters"])
    assert dumped["critical"]["mode"].startswith("assessment only")


def test_the_replay_moves_no_size_or_cost(village: tuple[s6.SupplyResult, s6.SupplyResult]) -> None:
    off, on = village
    a, b = off.model_dump(mode="json"), on.model_dump(mode="json")
    for k in ("sizes", "energy_kwh", "npc_usd", "lcoe_usd_kwh", "fuel", "shares"):
        if k in a:
            assert a[k] == b[k], k
    assert {k: v for k, v in b["critical"].items() if k != "priority"} == a["critical"]
    assert b["parameters"]["critical_priority"]["value"] is True


def test_the_replay_serves_the_critical_first(
    village: tuple[s6.SupplyResult, s6.SupplyResult],
) -> None:
    _, on = village
    rec = on.model_dump(mode="json")["critical"]["priority"]
    assert rec["status"] == "computed", rec
    assert rec["priority_violations"]["value"] == 0
    total = rec["total_unserved_kwh"]["value"]
    assert rec["critical_unserved_kwh"]["value"] + rec["noncritical_unserved_kwh"]["value"] == (
        pytest.approx(total, abs=1e-2)
    )
    # within the sizing's promise
    assert total <= 0.02 * rec["load_kwh"]["value"] + 1e-6
    # the critical part of the shortage is never more than the assessment's high bound
    # would allow on a dispatch with the same total, and the replay serves it first
    assert rec["critical_unserved_kwh"]["value"] <= rec["noncritical_unserved_kwh"]["value"] + 1e-6
    assert "assumed separable" in rec["grouping"]


def test_a_reserve_is_held_or_said_infeasible() -> None:
    rec = _run_village({**ON, "block6.critical_reserve_kwh": 5.0}).model_dump(mode="json")
    p = rec["critical"]["priority"]
    assert p["status"] in ("computed", "infeasible")
    assert p["reserve_kwh"]["value"] == 5.0
    assert p["reserve_status"] == "held"
    assert p["reserve_effective_kwh"]["value"] == 5.0
    assert p["reserve_shortfall_kwh"]["value"] == 0.0
    assert p["reserve_kwh"]["tag"] == "user"
    assert "entered by the user" in p["reserve_kwh"]["note"]
    assert p["critical_weight"]["tag"] == "default"


def test_no_replay_without_a_full_year() -> None:
    rec = _run_village(ON, resolution="representative").model_dump(mode="json")["critical"]
    assert rec["status"] == "not_evaluated" and "priority" not in rec


def test_the_lexicographic_order_is_two_stages_not_a_finite_weight() -> None:
    """A finite weight alone left 0.02 critical unserved and generated 0.98; the first stage finds
    that none need be unserved."""
    plant = pr.Plant(0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
    r = _replay([1.0], [0.0], [1.0], plant, genset_cost=2000.0, max_unserved_share=0.02)
    assert r.status == "Optimal"
    assert r.critical_minimum == pytest.approx(0.0, abs=1e-6)
    assert float(r.critical_unserved.sum()) == pytest.approx(0.0, abs=1e-6)
    assert float(r.genset.sum()) == pytest.approx(1.0)
    # with the critical minimum held, the second stage still prices the rest: the dear
    # generator serves no noncritical load beyond the promise
    r = _replay([2.0], [0.0], [1.0], plant, genset_cost=2000.0, max_unserved_share=None)
    assert float(r.critical_unserved.sum()) == pytest.approx(0.0, abs=1e-6)
    assert float(r.noncritical_unserved.sum()) == pytest.approx(1.0)


def test_the_replay_is_a_perfect_forecast_benchmark() -> None:
    """With no sun the bank is kept for hour 2's critical load, so hour 1's noncritical 1 is lost;
    with sun in hour 2 the bank serves hour 1. The future changes the first hour's action, which is
    why the record calls it a perfect-forecast benchmark."""
    bank = pr.Plant(1.0, 1.0, 10.0, 0.0, 1.0, 1.0)
    dark = _replay([1.0, 1.0], [0.0, 0.0], [0.0, 1.0], bank, soc_start=1.0, hold_terminal=False)
    sun = _replay([1.0, 1.0], [0.0, 1.0], [0.0, 1.0], bank, soc_start=1.0, hold_terminal=False)
    assert float(dark.noncritical_unserved[0]) == pytest.approx(1.0)
    assert float(sun.noncritical_unserved[0]) == pytest.approx(0.0)


def test_a_reserve_above_the_bank_is_reported_partial_never_as_held() -> None:
    """The replay solves with 2 and says so: requested 5, effective 2, shortfall 3, partial."""
    bank = pr.Plant(1.0, 2.0, 10.0, 0.0, 1.0, 1.0)
    r = _replay([2.0, 0.0], [0.0, 2.0], [2.0, 0.0], bank, soc_start=2.0, reserve_kwh=5.0)
    assert r.status == "Optimal"
    assert r.reserve_requested == 5.0 and r.reserve_effective == 2.0 and r.reserve_initial == 2.0
    assert float(r.soc_reserve.max()) <= 2.0 + 1e-9
    rec = pr.record(
        r,
        np.array([2.0, 0.0]),
        np.array([2.0, 0.0]),
        np.zeros(2),
        reserve_kwh=5.0,
        critical_weight=1000.0,
        period="test",
    )
    assert rec["reserve_kwh"].value == 5.0
    assert rec["reserve_effective_kwh"].value == 2.0
    assert rec["reserve_shortfall_kwh"].value == 3.0
    assert (
        rec["reserve_status"] == "partial" and "above what the bank holds" in rec["reserve_reason"]
    )
    small = pr.Plant(1.0, 1.0, 10.0, 0.0, 1.0, 1.0)
    r = _replay([1.0, 0.0], [0.0, 1.0], [1.0, 0.0], small, soc_start=1.0, reserve_kwh=2.0)
    assert r.reserve_effective == 1.0
    rec = pr.record(
        r,
        np.array([1.0, 0.0]),
        np.array([1.0, 0.0]),
        np.zeros(2),
        reserve_kwh=2.0,
        critical_weight=1000.0,
        period="test",
    )
    assert rec["reserve_status"] == "partial" and rec["reserve_shortfall_kwh"].value == 1.0
    # none requested reads none; a held request reads held
    none = pr.record(
        _replay([1.0], [1.0], [0.5]),
        np.array([0.5]),
        np.array([1.0]),
        np.zeros(1),
        reserve_kwh=0.0,
        critical_weight=1000.0,
        period="test",
    )
    assert none["reserve_status"] == "none" and none["reserve_shortfall_kwh"].value == 0.0


def test_the_reserve_s_end_of_year_level_is_reported_not_required() -> None:
    """The bank's total ends the year no lower than it started; the reserve's own level is
    reported as solved. Here the reserve is released in the last hour and not refilled."""
    bank = pr.Plant(0.0, 2.0, 10.0, 0.0, 1.0, 1.0)
    r = _replay(
        [0.0, 1.0],
        [0.0, 0.0],
        [0.0, 1.0],
        bank,
        soc_start=2.0,
        reserve_kwh=1.0,
        hold_terminal=False,
    )
    rec = pr.record(
        r,
        np.array([0.0, 1.0]),
        np.array([0.0, 1.0]),
        np.zeros(2),
        reserve_kwh=1.0,
        critical_weight=1000.0,
        period="test",
    )
    assert rec["reserve_end_kwh"].value == pytest.approx(float(r.soc_reserve[-1]), abs=1e-3)
    assert "not required" in rec["reserve_end_kwh"].note
    assert "reported, not required" in rec["initial_state"]
