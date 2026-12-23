"""The planner view's capital without import duty and VAT by default, the
investor's with both; and the power floor carried on every run."""

from __future__ import annotations

from types import SimpleNamespace

from gisele.api import runner
from gisele.api.mgpy_run import FLOOR_DIAGNOSTIC, floor_diagnostic
from gisele.core.block6.mgpy_bridge import floor_enforced, floor_held


def _state(lens: str, **edits: object) -> SimpleNamespace:
    return SimpleNamespace(params=runner.RunParams(assumptions=dict(edits)), lens=lens)


def test_the_planner_view_is_tax_exempt_by_default_and_the_investor_is_not() -> None:
    planner = runner.lead_defaults(_state("planner"), "block8")
    assert planner["tax_exempt"][0] is True and "economic" in planner["tax_exempt"][1]
    assert "tax_exempt" not in runner.lead_defaults(_state("investor"), "block8")
    off = runner.lead_defaults(_state("planner", **{"block8.planner_tax_exempt": False}), "block8")
    assert "tax_exempt" not in off
    assert "tax_exempt" not in runner.lead_defaults(_state("planner"), "block9")


def _inp(**kw: object) -> SimpleNamespace:
    base = {"hydro": None, "block6": {"power_floor": True}, "power_floor_by_year": {5: 10.0},
            "assumptions": {}}  # fmt: skip
    return SimpleNamespace(**{**base, **kw})


def test_every_run_carries_the_floor_unless_switched_off() -> None:
    assert floor_enforced(_inp()) and floor_held(_inp())  # type: ignore[arg-type]
    off = _inp(assumptions={"mgpy.power_floor_enforced": False})
    assert not floor_held(off)  # type: ignore[arg-type]
    assert floor_held(_inp(assumptions={"mgpy.power_floor_enforced": False}, hydro=object()))  # type: ignore[arg-type]
    assert not floor_held(_inp(block6={"power_floor": False}))  # type: ignore[arg-type]
    assert not floor_held(_inp(power_floor_by_year={}))  # type: ignore[arg-type]


def test_a_plant_still_short_of_the_floor_says_so() -> None:
    short = SimpleNamespace(power_floor={"status": "fail", "shortfall_kw": 14.14, "worst_step": 4})
    why = floor_diagnostic(short)
    assert why is not None and "14.1 kW short" in why and "step 4" in why
    assert "quick sizing" in FLOOR_DIAGNOSTIC.format(why=why)
    assert floor_diagnostic(SimpleNamespace(power_floor={"status": "pass"})) is None
