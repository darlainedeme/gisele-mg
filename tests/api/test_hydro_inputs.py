"""The runner hands block 5's schemes to block 6 only with the hydro reading on, with the run's
country for the flag, and says why when there are none."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from gisele.api import runner
from gisele.core.block6 import hydro_supply as hs

SCHEME = {
    "reach_id": 11316000,
    "confirmed": True,
    "label": "the reach the user confirmed",
    "gross_head_m": 36.3,
    "head_source": "user",
    "natural_source": "user",
    "natural_label": "the user's flow",
    "design_flow_m3s": 2.088,
    "design_source": "user",
    "rating_kw": 594.8,
    "rating_kw_beside": {},
    "efficiency": 0.8,
    "available_kw": [125.35] * 365,
    "available_kw_looser": [206.82] * 365,
    "share": 0.2,
    "share_looser": 0.33,
    "penstock_m": 300.0,
    "distance_m": 2000.0,
    "in_cost_range": True,
    "reason": None,
}


def _state(monkeypatch: pytest.MonkeyPatch, on: bool, block5: dict[str, Any]) -> Any:
    monkeypatch.setattr(runner, "hydro_option", lambda params: on)
    monkeypatch.setattr(runner, "output_json", lambda state, block: block5)
    return SimpleNamespace(params=None, aoi=SimpleNamespace(iso3="MOZ"))


def test_off_hands_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    assert runner.hydro_inputs(_state(monkeypatch, False, {"hydro_reaches": {}})) is None


def test_on_hands_block_5s_schemes_with_the_country(monkeypatch: pytest.MonkeyPatch) -> None:
    got = runner.hydro_inputs(_state(monkeypatch, True, {"hydro_reaches": {"schemes": [SCHEME]}}))
    assert isinstance(got, hs.HydroInputs) and got.iso3 == "MOZ" and got.note is None
    (s,) = got.schemes
    assert s.reach_id == 11316000 and s.rating_kw == 594.8 and len(s.available_kw) == 365


def test_on_with_no_scheme_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    reading = {"schemes": [], "confirmed_note": "no reach 1 within 5 km of the outline"}
    got = runner.hydro_inputs(_state(monkeypatch, True, {"hydro_reaches": reading}))
    assert got.schemes == () and got.note == "no reach 1 within 5 km of the outline"
    none = runner.hydro_inputs(_state(monkeypatch, True, {}))
    assert none.schemes == () and none.note == "block 5 wrote no reaches reading"


def _held_state(monkeypatch: pytest.MonkeyPatch, block6: dict[str, Any] | None) -> Any:
    outputs = {"block5": {"hydro_reaches": {"schemes": [SCHEME]}}, "block6": block6 or {}}
    monkeypatch.setattr(runner, "hydro_option", lambda params: True)
    monkeypatch.setattr(runner, "output_json", lambda state, block: outputs[block])
    results = {"block6": object()} if block6 is not None else {}
    return SimpleNamespace(params=None, aoi=SimpleNamespace(iso3="MOZ"), results=results)


def test_the_passes_hold_the_run_s_scheme(monkeypatch: pytest.MonkeyPatch) -> None:
    # the affordability loop's passes hold the scheme the run's block 6 sized on
    state = _held_state(monkeypatch, {"hydro": {"run_sizing": 11316000}})
    assert runner.hydro_inputs(state, hold=True).held == 11316000
    # the run's own sizing, and the preview, choose for themselves
    assert runner.hydro_inputs(state).held is None
    # no scheme in the run's sizing, or no block 6 yet: nothing held
    assert runner.hydro_inputs(_held_state(monkeypatch, {"hydro": {}}), hold=True).held is None
    assert runner.hydro_inputs(_held_state(monkeypatch, None), hold=True).held is None


def test_block_8_prices_the_bill_block_6_holds() -> None:
    """End to end: block 6 holds the confirmed scheme, its stored output is read back as
    block 8's quantities, and block 8 prices each line at the bill's installed price."""
    import dataclasses
    import json

    from gisele.core.block6 import supply as s6
    from gisele.core.block8.costing import run_costs
    from tests.core.test_block8 import _typical_site
    from tests.core.test_hydro_run import HOLDABLE
    from tests.core.test_hydro_sizing import _hydro, _inputs, _scheme

    r = s6.run_supply(
        _inputs(
            assumptions=HOLDABLE,
            hydro=_hydro(schemes=(_scheme(distance_m=0.0),), iso3="MOZ"),
        )
    )
    b6 = json.loads(r.model_dump_json())
    got = runner.hydro_quantities(b6)
    bill = b6["hydro"]["run"]["bill"]["lines"]
    assert [x.item for x in got["hydro_bill"]] == [x["item"] for x in bill]
    assert got["hydro_tie"] == b6["hydro"]["run"]["tie_line"]
    base = dataclasses.replace(_typical_site(), asset_ageing={"ws05.asset_ageing_enabled": False})
    costs = run_costs(
        dataclasses.replace(base, quantities=dataclasses.replace(base.quantities, **got))
    )
    by = {x.line: float(x.amount_usd.value or 0.0) for x in costs.capex_lines}
    for x in bill:
        if x["quantity"] > 0 and x["installed_usd"] > 0:
            assert by[f"hydro_{x['item']}"] == pytest.approx(x["installed_usd"], abs=0.01)
    assert costs.code_version == "block8/29"
    # a run that holds no scheme hands block 8 nothing
    assert runner.hydro_quantities({"hydro": {"run_sizing": None}}) == {}
    assert runner.hydro_quantities({}) == {}
