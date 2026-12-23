"""The final year's growth past five additions: a plant whose batteries' ageing takes back what each
addition brings goes on until it is inside the unserved cap, where it failed at the fifth. The
solves are stand-ins, so each case settles after a number of additions chosen here; real plants are
in the method note."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from gisele.core.block6 import mgpy_bridge as mb

CAP = 0.02


class Plant:
    """Each check asks for 60 Wh more until the battery holds `enough`, as the replayed sites do."""

    def __init__(self, enough: float) -> None:
        self.enough, self.expansions = enough, 0

    def raw(self, battery: float, share: float = 0.0) -> dict[str, Any]:
        demand = np.full(10, 100.0)
        return {
            "steps": [1, 2],
            "pv_units": {1: 20.0, 2: 30.0},
            "battery_wh": {1: 900.0, 2: battery},
            "genset_w": {1: 0.0, 2: 0.0},
            "series": {"demand": [demand], "unserved": [demand * share]},
        }

    def one(self, part: Any, pl: Any, fix: Any, left: float, **kw: Any) -> dict[str, Any]:
        if fix is None:  # the expansion, solved again with at least these sizes
            self.expansions += 1
            return self.raw(kw["least"]["battery_wh"])
        short = fix["battery_wh"] < self.enough
        if "least" in kw:  # the least that meets the cap on the year as aged
            return self.raw(fix["battery_wh"] + (60.0 if short else 0.0))
        return self.raw(fix["battery_wh"], CAP)


def grow(
    monkeypatch: pytest.MonkeyPatch, additions: float, on: bool
) -> tuple[dict[str, Any], dict[str, Any], Plant]:
    """A 1,000 Wh plant that settles once it holds `additions` plain additions more."""
    plant = Plant(1000.0 + 60.0 * additions)
    monkeypatch.setattr(mb, "_one", plant.one)
    pl: dict[str, Any] = {"final_cap": CAP, "check": {"params": {}}}
    if on:
        pl["final_cap_until_met"] = True
    out = {"main": plant.raw(1000.0), "check": plant.raw(1000.0, 0.021)}
    left: Callable[[], float] = lambda: 60.0  # noqa: E731
    _, fix = mb._hold_cap(pl, left, out, mb._sizes(out["main"]))
    return out, fix, plant


@pytest.mark.parametrize("additions", [1, 2, 3, 4])
def test_a_plant_that_settled_before_keeps_every_byte(
    monkeypatch: pytest.MonkeyPatch, additions: int
) -> None:
    off, fix_off, _ = grow(monkeypatch, additions, on=False)
    on, fix_on, _ = grow(monkeypatch, additions, on=True)
    assert repr(on) == repr(off) and fix_on == fix_off
    assert "additions" not in on["final_cap"]


def test_the_fifth_addition_was_never_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Site 765269's case: five additions were enough, and the loop ended before it read so."""
    with pytest.raises(mb.SolveFailed, match="after 5 additions"):
        grow(monkeypatch, 5, on=False)
    out, fix, plant = grow(monkeypatch, 5, on=True)
    assert out["final_cap"]["additions"] == 5 == plant.expansions
    assert fix["battery_wh"] == pytest.approx(1300.0)
    assert out["final_cap"]["share_after"] <= CAP


def test_a_plant_short_by_less_than_the_tolerance_goes_round_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Site 864482's case: 0.73 Wh short counts as settled, and the cap in force refuses it."""

    class Nearly(Plant):
        def one(self, part: Any, pl: Any, fix: Any, left: float, **kw: Any) -> dict[str, Any]:
            short = self.enough - (0.0 if fix is None else fix["battery_wh"])
            if fix is not None and "least" in kw and short > 0:
                return self.raw(fix["battery_wh"] + min(60.0, short))
            if fix is not None and "least" not in kw and short > 0:
                raise mb.SolveFailed("HiGHS: TerminationCondition.infeasible; GLPK: other")
            return super().one(part, pl, fix, left, **kw)

    monkeypatch.setattr(__name__ + ".Plant", Nearly)
    with pytest.raises(mb.SolveFailed, match="infeasible"):
        grow(monkeypatch, 1.0 + 0.73 / 60.0, on=False)
    out, fix, plant = grow(monkeypatch, 1.0 + 0.73 / 60.0, on=True)
    assert fix["battery_wh"] == pytest.approx(1060.73) and plant.expansions == 2
    assert out["final_cap"]["additions"] == 2


def test_the_time_limit_is_never_taken_for_a_short_plant(monkeypatch: pytest.MonkeyPatch) -> None:
    class Late(Plant):
        def one(self, part: Any, pl: Any, fix: Any, left: float, **kw: Any) -> dict[str, Any]:
            if fix is not None and "least" not in kw:
                raise mb.SafetyLimit("MicroGridsPy had not finished")
            return super().one(part, pl, fix, left, **kw)

    monkeypatch.setattr(__name__ + ".Plant", Late)
    with pytest.raises(mb.SafetyLimit):
        grow(monkeypatch, 1, on=True)


def test_later_additions_double(monkeypatch: pytest.MonkeyPatch) -> None:
    # 30 plain additions are 1,800 Wh: five of 60, then 120, 240, 480 and 960
    out, fix, plant = grow(monkeypatch, 30, on=True)
    assert out["final_cap"]["additions"] == 9 == plant.expansions
    assert fix["battery_wh"] == pytest.approx(1000.0 + 300.0 + 120.0 + 240.0 + 480.0 + 960.0)
    assert out["final_cap"]["grown"]["battery_kwh"] == pytest.approx(2.1)


def test_a_plant_that_cannot_meet_it_fails_and_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(mb.SolveFailed) as e:
        grow(monkeypatch, float("inf"), on=True)
    said = str(e.value)
    assert "still needs 60 Wh of battery" in said and "2.0% unserved cap" in said
    assert f"after {mb.MAX_GROWTHS_UNTIL_MET} additions" in said and "1.0 to" in said


def test_the_switch_is_on_by_default_and_printed_by_the_result_only_where_used() -> None:
    assert mb.PARAMS[mb.UNTIL_MET].value is True
    assert mb.UNTIL_MET not in mb.shown(mb.PARAMS)
