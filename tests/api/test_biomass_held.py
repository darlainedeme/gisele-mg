"""The affordability loop's passes hold the whole biomass units the run's own block 6 chose on the
full year, with the store it bought, and never search again (a pass on the representative days could
not price a store); MicroGridsPy's re-cost reads the same units. With no whole-unit search in the
run's block 6 nothing is held."""

from __future__ import annotations

from types import SimpleNamespace

from gisele.api import mgpy_run, runner

UNITS = {
    "chosen": {"residues": 30.0, "dung": 0.0},
    "store_bought": {"area_m2": 1279, "usd_m2": 20.0},
}


def _state(b6: dict | None) -> SimpleNamespace:  # type: ignore[type-arg]
    results = {} if b6 is None else {"block6": SimpleNamespace(output=b6)}
    return SimpleNamespace(results=results)


def test_the_passes_hold_the_runs_units_and_its_store() -> None:
    state = _state({"biomass": {"units": UNITS}})
    held = runner.biomass_held(state, hold=True)  # type: ignore[arg-type]
    assert held is not None
    assert dict(held.kw_by_pool) == {"residues": 30.0, "dung": 0.0}
    assert held.record["store_bought"] == {"area_m2": 1279, "usd_m2": 20.0}
    assert mgpy_run.biomass_units_held(state) == {"residues": 30.0, "dung": 0.0}


def test_nothing_is_held_without_a_search_or_outside_the_passes() -> None:
    state = _state({"biomass": {"units": UNITS}})
    assert runner.biomass_held(state, hold=False) is None  # type: ignore[arg-type]
    for b6 in (None, {}, {"biomass": {}}, {"biomass": {"units": {"chosen": None}}}):
        assert runner.biomass_held(_state(b6), hold=True) is None  # type: ignore[arg-type]
    assert mgpy_run.biomass_units_held(_state({"biomass": {"gensets": []}})) is None
