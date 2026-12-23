"""Block 6 keys on the run's power house pins only when block 5 hands it a scheme, so every other
run keys as before; MicroGridsPy carries the power that arrives, as block 6 sized the run on it."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from gisele.api import graph_inputs, mgpy_run, runner
from gisele.core import graph
from gisele.core.block6 import tie as tl
from tests.api.test_hydro_inputs import SCHEME

ROOT = {"lon": 35.0, "lat": -15.0, "source": "block 5's first plot", "tag": "proxy"}
PLOT2 = {"lon": 35.004, "lat": -15.0, "source": "plot 2, picked by the user", "tag": "user"}


def _state(
    monkeypatch: pytest.MonkeyPatch,
    schemes: list[dict[str, Any]],
    pick: dict[str, Any] | None = None,
    **params: Any,
) -> Any:
    outputs = {
        "block5": {"root": ROOT, "hydro_reaches": {"schemes": schemes}},
        "block5_pick": {"root": pick or ROOT},
    }
    monkeypatch.setattr(runner, "hydro_option", lambda p: True)
    monkeypatch.setattr(runner, "output_json", lambda state, block: outputs[block])
    p = SimpleNamespace(
        **{"plot_rank": None, "root_point": None, "power_house_move": None, **params}
    )
    return SimpleNamespace(params=p, aoi=SimpleNamespace(iso3="MOZ"), results=outputs)


def test_the_bus_is_block_5s_proposed_root_until_the_run_moves_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    here = runner.hydro_inputs(_state(monkeypatch, [SCHEME]))
    assert here.bus is not None and (here.bus.lon, here.bus.lat) == (35.0, -15.0)
    assert not here.bus.moved and here.bus.earlier is None
    assert here.gate_dry_kw == 5.0
    moved = runner.hydro_inputs(_state(monkeypatch, [SCHEME], pick=PLOT2, plot_rank=2))
    assert moved.bus.moved and (moved.bus.lon, moved.bus.lat) == (35.004, -15.0)
    assert moved.bus.earlier == (35.0, -15.0) and moved.bus.source == PLOT2["source"]


def test_block_6_keys_on_the_power_house_pins_only_with_a_scheme(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = ("run.hydro_bus",)
    # no scheme, a pin or not: nothing keys, so the run's key is as before
    assert runner.hydro_bus_key(_state(monkeypatch, [], plot_rank=2)) is None
    assert graph_inputs.key_inputs(_state(monkeypatch, [], plot_rank=2), ids) == {}
    # a scheme and no pin: block 5's proposed root is in block 5's own key already
    assert graph_inputs.key_inputs(_state(monkeypatch, [SCHEME]), ids) == {}
    # a scheme and a moved power house: the move keys block 6, so it sizes the scheme again
    # to the new root and never inherits the earlier root's result
    got = graph_inputs.key_inputs(_state(monkeypatch, [SCHEME], pick=PLOT2, plot_rank=2), ids)
    assert got == {"run.hydro_bus": {"plot_rank": 2}}
    # with the hydro reading off, nothing
    state = _state(monkeypatch, [SCHEME], plot_rank=2)
    monkeypatch.setattr(runner, "hydro_option", lambda p: False)
    assert runner.hydro_bus_key(state) is None


def test_block_6_reads_the_plot_once_it_is_there_and_keys_only_through_the_bus() -> None:
    node = next(n for n in graph.nodes() if n.id == "block6")
    assert "run.hydro_bus" in node.inputs and "block5_pick" in node.soft
    assert "block5_pick" not in node.keyed_upstream and "block5_pick" not in node.keyed_soft


def test_microgridspy_carries_what_arrives_at_the_power_house(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the 1.25 kW the tie loses at 12.5 kW sent: 0.9 power factor, 400 V
    r = 1.25 * 1000.0 * 400.0**2 / (12_500.0 / 0.9) ** 2
    e = {
        "send_limit_kw": 100.0,
        "binding": "ampacity",
        "r_ohm": r,
        "volts": 400.0,
        "power_factor": 0.9,
    }
    scheme = {**SCHEME, "rating_kw": 20.0, "available_kw": [12.5] * 365}
    b6 = {
        "hydro": {
            "run_sizing": 11316000,
            "run": {"column_npc_usd": 1.0, "tie_line": {"electrics": e}},
        }
    }
    outputs = {"block5": {"root": ROOT, "hydro_reaches": {"schemes": [scheme]}}, "block6": b6}
    monkeypatch.setattr(runner, "hydro_option", lambda p: True)
    monkeypatch.setattr(runner, "output_json", lambda state, block: outputs[block])
    state = SimpleNamespace(params=None, aoi=SimpleNamespace(iso3="MOZ"), results={})
    held = mgpy_run.hydro_held(state)
    assert tl.loss_kw(12.5, e) == pytest.approx(1.25)
    assert np.allclose(held.available_kw, 11.25)
