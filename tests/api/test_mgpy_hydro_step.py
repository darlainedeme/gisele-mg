"""MicroGridsPy's step reads the scheme the run's block 6 holds (its reach, block 5's available
power at the unrounded rating, the held column's NPC) and nothing where block 6 holds none; on
the MicroGridsPy engine with the hydro reading on, the loop ran on block 6's LP, so the step
says so and solves nothing."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from gisele.api import mgpy_run, runner
from gisele.core.block6 import hydro_supply as hs
from tests.api.test_hydro_inputs import SCHEME


def _state(monkeypatch: pytest.MonkeyPatch, block6: dict[str, Any]) -> Any:
    scheme = {**SCHEME, "rating_kw": 20.123456, "available_kw": [12.5] * 365}
    outputs = {"block5": {"hydro_reaches": {"schemes": [scheme]}}, "block6": block6}
    monkeypatch.setattr(runner, "hydro_option", lambda params: True)
    monkeypatch.setattr(runner, "output_json", lambda state, block: outputs[block])
    return SimpleNamespace(params=None, aoi=SimpleNamespace(iso3="MOZ"), results={})


def test_the_step_holds_the_run_s_scheme(monkeypatch: pytest.MonkeyPatch) -> None:
    b6 = {"hydro": {"run_sizing": 11316000, "run": {"column_npc_usd": 123456.78}}}
    held = mgpy_run.hydro_held(_state(monkeypatch, b6))
    assert held is not None and held.reach_id == 11316000
    # the unrounded rating, block 5's, as block 6's held column holds it
    assert held.rating_kw == 20.123456
    assert held.column_npc_usd == 123456.78
    assert len(held.available_kw) == 8760
    # kW each hour, never block 6's per-kW profile: 12.5 kW every hour of the year
    assert np.allclose(held.available_kw, 12.5)
    assert np.allclose(held.available_kw, hs.hourly_profile([12.5] * 365, 20.123456) * 20.123456)
    assert held.record is b6["hydro"]


def test_no_scheme_in_the_run_s_sizing_holds_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    assert mgpy_run.hydro_held(_state(monkeypatch, {})) is None
    beside = {"hydro": {"run_sizing": None, "run_sizing_note": hs.SUBTOTAL_STAYS}}
    assert mgpy_run.hydro_held(_state(monkeypatch, beside)) is None


@pytest.mark.parametrize(
    ("block6", "why"),
    [
        ({"hydro": {"run_sizing": 42, "run": {"column_npc_usd": 1.0}}}, "no longer among"),
        ({"hydro": {"run_sizing": 11316000}}, "carries no held scheme's cost"),
        ({"hydro": {"run_sizing": 11316000, "run": {}}}, "carries no held scheme's cost"),
    ],
)
def test_a_held_scheme_that_can_t_be_rebuilt_says_why(
    monkeypatch: pytest.MonkeyPatch, block6: dict[str, Any], why: str
) -> None:
    # Block 6 holds a scheme the step can't hand over, so the re-cost is unavailable with the
    # reason, never a run sized without the scheme
    got = mgpy_run.hydro_held(_state(monkeypatch, block6))
    assert isinstance(got, str) and "can't be rebuilt" in got and why in got


def test_a_held_scheme_whose_power_can_t_be_read_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state(monkeypatch, {"hydro": {"run_sizing": 11316000, "run": {"column_npc_usd": 1.0}}})
    outputs = {
        "block5": {"hydro_reaches": {"schemes": [{**SCHEME, "available_kw": [12.5] * 100}]}},
        "block6": {"hydro": {"run_sizing": 11316000, "run": {"column_npc_usd": 1.0}}},
    }
    monkeypatch.setattr(runner, "output_json", lambda state, block: outputs[block])
    got = mgpy_run.hydro_held(state)
    assert isinstance(got, str) and "available power can't be read" in got


@pytest.mark.parametrize(
    ("floor", "fy", "why"),
    [
        ({"status": "pass", "switch": True}, {"within_cap": True}, None),
        ({"status": "fail", "switch": False, "shortfall_kw": 2.0}, {"within_cap": True}, None),
        (
            {"status": "fail", "switch": True, "shortfall_kw": 2.0, "worst_step": 1},
            {"within_cap": True},
            "2.0 kW short of the power floor at step 1",
        ),
        ({"status": "pass", "switch": True}, {"within_cap": False}, "more unserved energy"),
    ],
)
def test_the_re_cost_is_a_diagnostic_when_a_check_fails(
    floor: dict[str, Any], fy: dict[str, Any], why: str | None
) -> None:
    # A cost inside the agreement band does not make the two sizings equally reliable, so a held
    # scheme's re-cost stands only when the checks pass
    got = mgpy_run.hydro_diagnostic(SimpleNamespace(power_floor=floor, final_year=fy))
    assert got is None if why is None else why in str(got)
    assert "{why}" in mgpy_run.HYDRO_DIAGNOSTIC and "quick sizing's" in mgpy_run.HYDRO_DIAGNOSTIC


def test_the_engine_gate_says_the_loop_ran_on_block_6s_lp() -> None:
    assert "Hydro reading on" in mgpy_run.HYDRO_ENGINE_GATE
    assert "block 6's LP" in mgpy_run.HYDRO_ENGINE_GATE
