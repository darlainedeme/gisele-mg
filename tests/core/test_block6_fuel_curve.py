"""It shipped flat; the affine recount is the default, flat the named legacy alternative.

Flat (the legacy rate): 0.329 l a kWh whatever the load. Affine: litres = 0.0357 x the rated kW x
the hours it runs + 0.2933 x the kWh it makes, the no-load term and the slope of the curve. This
first step recounts fuel on the dispatch block 6 already solved (commitment needs binaries"): the
linear programme still sizes on the flat rate, so sizes and dispatch do not move, and the litres,
the fuel cost and the NPC's fuel line do.
"""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block6 import supply as s6
from gisele.core.types import Tag
from tests.core.test_block6 import _inputs

AFFINE = {"block6.genset_fuel_curve": "affine"}
FLAT = {"block6.genset_fuel_curve": "flat"}
# The pair below checks the recount on one dispatch, so it names ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}


@pytest.fixture(scope="module")
def pair() -> tuple[s6.SupplyResult, s6.SupplyResult]:
    return s6.run_supply(
        _inputs(resolution="full", assumptions=FLAT, asset_ageing=NO_AGEING)
    ), s6.run_supply(_inputs(resolution="full", assumptions=AFFINE, asset_ageing=NO_AGEING))


def _f(v: object) -> float:
    return float(v.value)  # type: ignore[attr-defined]


def test_the_switch_ships_affine() -> None:
    p = s6.PARAMS["genset_fuel_curve"]
    assert p.value == "affine"
    assert {c for c, _ in p.choices} == {"flat", "affine"}
    # the issue is cited in the sources, not in the reader's text
    assert p.sources == ("docs/methods/07-supply.md",)
    assert s6.FUEL_NO_LOAD_L_PER_KW_H == 0.0357
    assert s6.FUEL_SLOPE_L_PER_KWH == 0.2933


def test_the_affine_litres() -> None:
    """0.0357 x rated kW x running hours + 0.2933 x kWh, the hours counted as block 6
    counts them (more than a thousandth of the size, each hour for the days it stands for)."""
    g = np.array([0.0, 5.0, 10.0, 0.0, 2.0])
    w = np.array([1.0, 2.0, 1.0, 3.0, 1.0])
    hours = s6.running_hours(g, 10.0, w)
    assert hours == 4.0
    kwh = float((w * g).sum())
    assert s6.affine_litres(g, 10.0, w) == pytest.approx(0.0357 * 10.0 * hours + 0.2933 * kwh)
    assert s6.affine_litres(np.zeros(5), 10.0, w) == 0.0  # never runs, burns nothing
    assert s6.affine_litres(g, 10.0) == pytest.approx(0.0357 * 10.0 * 3 + 0.2933 * 17.0)


def test_affine_is_today_and_flat_is_named() -> None:
    today = s6.run_supply(_inputs())
    named = s6.run_supply(_inputs(assumptions=AFFINE))
    for part in ("sizes", "energy_kwh", "fuel", "genset", "npc", "shares"):
        assert getattr(named, part) == getattr(today, part), part
    assert named.lcoe_usd_kwh == today.lcoe_usd_kwh
    assert today.parameters["genset_fuel_curve"].value == "affine"
    assert today.parameters["genset_fuel_curve"].tag == Tag.DEFAULT
    flat = s6.run_supply(_inputs(assumptions=FLAT))
    assert flat.parameters["genset_fuel_curve"].value == "flat"
    assert flat.parameters["genset_fuel_curve"].tag == Tag.USER
    assert flat.sizes == today.sizes  # the LP sizes on the flat rate either way


def test_affine_recounts_fuel_on_the_same_dispatch(
    pair: tuple[s6.SupplyResult, s6.SupplyResult],
) -> None:
    flat, aff = pair
    assert aff.sizes == flat.sizes  # the LP sized on the flat rate either way
    assert aff.energy_kwh["genset"] == flat.energy_kwh["genset"]
    assert aff.genset["running_hours_per_year"] == flat.genset["running_hours_per_year"]
    kw = _f(aff.sizes["genset_kw"])
    hours = _f(aff.genset["running_hours_per_year"])
    kwh = _f(aff.energy_kwh["genset"])
    want = 0.0357 * kw * hours + 0.2933 * kwh
    litres = _f(aff.fuel["litres_per_year"])
    assert litres == pytest.approx(want, rel=1e-3)
    assert _f(flat.fuel["litres_per_year"]) == pytest.approx(0.329 * kwh, rel=1e-3)
    # the cost and the NPC's fuel line follow the litres, and so does each year
    ratio = litres / _f(flat.fuel["litres_per_year"])
    assert _f(aff.fuel["cost_usd_per_year"]) == pytest.approx(
        _f(flat.fuel["cost_usd_per_year"]) * ratio, rel=1e-3
    )
    assert _f(aff.npc["fuel"]) == pytest.approx(_f(flat.npc["fuel"]) * ratio, rel=1e-3)
    for y, v in flat.fuel["litres_by_year"].items():
        assert aff.fuel["litres_by_year"][y] == pytest.approx(v * ratio, rel=1e-3, abs=1e-3), y
    # the generator's running O&M is not fuel and stays; the total moves by the fuel alone
    assert aff.npc["genset_running_om"] == flat.npc["genset_running_om"]
    assert _f(aff.npc["total"]) == pytest.approx(
        _f(flat.npc["total"]) + _f(aff.npc["fuel"]) - _f(flat.npc["fuel"]), rel=1e-6
    )
    # it says what it did
    assert aff.parameters["genset_fuel_curve"].value == "affine"
    assert any("affine" in n and "flat" in n for n in aff.notes), aff.notes


def test_affine_on_representative_days_too() -> None:
    flat = s6.run_supply(_inputs(assumptions=FLAT))
    aff = s6.run_supply(_inputs(assumptions=AFFINE))
    assert aff.sizes == flat.sizes
    kw = _f(aff.sizes["genset_kw"])
    hours = _f(aff.genset["running_hours_per_year"])
    kwh = _f(aff.energy_kwh["genset"])
    assert _f(aff.fuel["litres_per_year"]) == pytest.approx(
        0.0357 * kw * hours + 0.2933 * kwh, rel=1e-3
    )


def test_an_unknown_curve_is_refused() -> None:
    with pytest.raises(ValueError, match="genset_fuel_curve"):
        s6.run_supply(_inputs(assumptions={"block6.genset_fuel_curve": "quadratic"}))
