"""Tests of wind check api."""

from __future__ import annotations

import math
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

from gisele.api import runner
from gisele.core.block6 import supply as s6
from gisele.core.block6 import wind_supply as ws


def _search(units: int, cls: str | None, cost: float) -> dict[str, Any]:
    return {
        "chosen": {"turbine_class": cls, "units": units, "kw": 20.0 * units, "cost_usd": cost},
        "zero_usd": 1000.0,
        "classes": [
            {
                "turbine_class": "20 kW",
                "candidates": [
                    {"units": 0, "cost_usd": 1000.0, "ground": "solved"},
                    {"units": 1, "cost_usd": 990.0, "ground": "solved"},
                    {"units": 2, "cost_usd": 980.0, "ground": "solved"},
                ],
            }
        ],
    }


def _block6(
    units: int = 1, every: bool = False, genset_units: bool = True, search: bool = True
) -> dict[str, Any]:
    default: dict[str, Any] = {
        "status": "built" if units else "none_built",
        "turbine_class": "20 kW" if units else None,
        "units": units,
    }
    if search:
        default["search"] = _search(units, "20 kW" if units else None, 990.0 if units else 1000.0)
    return {
        "wind": {"default": default},
        "parameters": {
            "genset_units": {"value": genset_units},
            "wind_search_every_count": {"value": every},
        },
    }


@pytest.fixture
def stored(monkeypatch: pytest.MonkeyPatch) -> Any:
    box: dict[str, Any] = {}
    monkeypatch.setattr(runner, "output_json", lambda state, block: box[block])
    return box


STATE: Any = SimpleNamespace(results={"block6": object()})


@dataclass(frozen=True)
class _Inputs:
    marker: str
    wind_check_only: bool = False
    wind_sides_only: bool = False


def test_the_loop_holds_block_6s_machines_unpriced(stored: dict[str, Any]) -> None:
    stored["block6"] = _block6(units=2)
    assert runner.wind_held(STATE, hold=False) is None
    held = runner.wind_held(STATE, hold=True)
    assert held is not None
    assert (held.turbine_class, held.units) == ("20 kW", 2)
    assert math.isnan(held.price_usd_kw) and math.isnan(held.npc_per_kw)
    assert held.record == stored["block6"]["wind"]["default"]["search"]


def test_a_run_that_built_none_holds_none_and_one_without_a_search_holds_nothing(
    stored: dict[str, Any],
) -> None:
    stored["block6"] = _block6(units=0)
    held = runner.wind_held(STATE, hold=True)
    assert held is not None and held.units == 0 and held.turbine_class is None
    stored["block6"] = _block6(units=1, search=False)
    assert runner.wind_held(STATE, hold=True) is None
    empty: Any = SimpleNamespace(results={})
    assert runner.wind_held(empty, hold=True) is None


@pytest.mark.parametrize(
    ("kw", "note"),
    [
        ({"search": False}, ws.CHECK_NOT_NEEDED_NONE),
        ({"every": True}, ws.CHECK_NOT_NEEDED_EVERY),
        ({"genset_units": False}, ws.CHECK_NOT_NEEDED_OFF),
    ],
)
def test_the_check_is_not_needed_and_solves_nothing(
    stored: dict[str, Any], monkeypatch: pytest.MonkeyPatch, kw: dict[str, Any], note: str
) -> None:
    stored["block6"] = _block6(**kw)

    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("the check solved where it was not needed")

    monkeypatch.setattr(runner, "supply_inputs", boom)
    out = runner.block6_wind_check(STATE).output.model_dump()
    assert out == {"status": "not_needed", "note": note}


def test_the_check_runs_block_6s_inputs_with_the_check_only_and_compares(
    stored: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stored["block6"] = _block6(units=1)
    seen: dict[str, Any] = {}

    monkeypatch.setattr(runner, "supply_inputs", lambda state: _Inputs("block 6's inputs"))

    def run_supply(inp: Any) -> Any:
        seen["inp"] = inp
        return SimpleNamespace(wind={"default": {"search": _search(2, "20 kW", 980.0)}})

    monkeypatch.setattr(s6, "run_supply", run_supply)
    out = runner.block6_wind_check(STATE).output.model_dump()
    assert seen["inp"].wind_check_only is True and seen["inp"].marker == "block 6's inputs"
    assert out["status"] == "computed" and out["agrees"] is False
    assert out["gap_usd"] == 10.0
    assert "Re-run with every machine count searched" in out["note"]


AFTER = {"label": "optimistic case", "status": ws.AFTER_PAGES, "note": ws.OPTIMISTIC_AFTER_PAGES}
LOW_AFTER = {
    "label": "low-price sensitivity",
    "status": ws.AFTER_PAGES,
    "note": ws.LOW_PRICE_AFTER_PAGES,
}
OPT = {"label": "optimistic case", "status": "computed", "chosen": "no wind", "npc_usd": 1.0}
LOW = {"label": "low-price sensitivity", "status": "computed", "npc_usd": 2.0}


def test_the_check_sizes_the_side_cases_block_6_left_it(
    stored: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """block6/32: block 6 leaves wind's optimistic case and low-price sensitivity to the check,
    which sizes them on block 6's inputs after the pages, beside its machine check, and writes their
    clock beside its output."""
    b6 = _block6(units=1)
    b6["wind"].update({"optimistic": AFTER, "low_price": LOW_AFTER})
    stored["block6"] = b6
    seen: list[Any] = []
    monkeypatch.setattr(runner, "supply_inputs", lambda state: _Inputs("block 6's inputs"))

    def run_supply(inp: Any) -> Any:
        seen.append(inp)
        if inp.wind_sides_only:
            wind = {"optimistic": OPT, "low_price": LOW}
            return SimpleNamespace(wind=wind, timings={"wind_sides_s": 9.5})
        return SimpleNamespace(wind={"default": {"search": _search(1, "20 kW", 990.0)}})

    monkeypatch.setattr(s6, "run_supply", run_supply)
    got = runner.block6_wind_check(STATE)
    out = got.output.model_dump()
    assert [(i.wind_check_only, i.wind_sides_only) for i in seen] == [(True, False), (False, True)]
    assert all(i.marker == "block 6's inputs" for i in seen)
    assert out["status"] == "computed" and out["agrees"] is True
    assert out["sides"] == {"optimistic": OPT, "low_price": LOW}
    assert '"wind_sides_s": 9.5' in got.files["timings.json"].decode()


def test_the_sides_alone_when_the_machines_need_no_check(
    stored: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every count searched on the pages: the machine check is not needed, the side cases
    are, and only the case block 6 left is kept (an optimistic case with no low-price one)."""
    b6 = _block6(units=1, every=True)
    b6["wind"]["optimistic"] = AFTER
    stored["block6"] = b6
    seen: list[Any] = []
    monkeypatch.setattr(runner, "supply_inputs", lambda state: _Inputs("x"))

    def run_supply(inp: Any) -> Any:
        seen.append(inp)
        return SimpleNamespace(wind={"optimistic": OPT, "low_price": LOW}, timings={})

    monkeypatch.setattr(s6, "run_supply", run_supply)
    out = runner.block6_wind_check(STATE).output.model_dump()
    assert [i.wind_sides_only for i in seen] == [True]
    assert out["status"] == "not_needed" and out["note"] == ws.CHECK_NOT_NEEDED_EVERY
    assert out["sides"] == {"optimistic": OPT}


def test_a_failing_side_run_is_recorded_never_raised(
    stored: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    b6 = _block6(units=1, every=True)
    b6["wind"].update({"optimistic": AFTER, "low_price": LOW_AFTER})
    stored["block6"] = b6
    monkeypatch.setattr(runner, "supply_inputs", lambda state: _Inputs("x"))

    def run_supply(inp: Any) -> Any:
        raise KeyError("minigrid_mv_line_11kv")

    monkeypatch.setattr(s6, "run_supply", run_supply)
    out = runner.block6_wind_check(STATE).output.model_dump()
    for key in ("optimistic", "low_price"):
        assert out["sides"][key]["status"] == "not_evaluated"
        assert "KeyError" in out["sides"][key]["note"]


def test_an_older_block_6_with_its_own_cases_asks_the_check_for_none(
    stored: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    b6 = _block6(units=1, every=True)
    b6["wind"].update({"optimistic": OPT, "low_price": LOW})
    stored["block6"] = b6

    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("the check solved where it was not needed")

    monkeypatch.setattr(runner, "supply_inputs", boom)
    out = runner.block6_wind_check(STATE).output.model_dump()
    assert out == {"status": "not_needed", "note": ws.CHECK_NOT_NEEDED_EVERY}
