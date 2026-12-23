"""The yearly replay says which years leave more than the cap unserved. Written before the code."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from gisele.core.block6 import ageing, supply
from gisele.core.block8.costing import run_costs
from gisele.core.types import Value
from tests.core.test_block8 import _inputs as cost_inputs
from tests.core.test_mgpy import _village

A = {ageing.KEY: True}
B = {ageing.KEY: True, "ws05.asset_ageing_design": "mid_life"}
OFF = {ageing.KEY: False}


def _size(asset_ageing: dict[str, Any] | None, diesel: float = 5.0) -> supply.SupplyResult:
    inp = _village(20)
    loads = dict.fromkeys(inp.load_by_year, inp.load_by_year[1])
    return supply.run_supply(
        supply.SupplyInputs(
            site_id=inp.site_id,
            load_by_year=loads,
            pv_per_kwp=inp.pv_per_kwp,
            catalogue=inp.catalogue,
            diesel_usd_l=Value(value=diesel),
            discount_rate=inp.discount_rate,
            assumptions={"block6.design_year": 1},
            asset_ageing=asset_ageing,
            lite=True,
            resolution="representative",
        )
    )


@pytest.fixture(scope="module")
def sized() -> dict[str, supply.SupplyResult]:
    return {"off": _size(OFF), "a": _size(A), "b": _size(B)}


def test_the_design_basis_is_year_20_by_default() -> None:
    p = ageing.PARAMS["asset_ageing_design"]
    assert p.value == "year_20"
    # as coded, the run prints what it printed: the switch and its three rules
    assert len(ageing.parameters(A)) == 4
    assert "ws05.asset_ageing_design" in ageing.parameters(B)
    assert ageing.parameters({**OFF, "ws05.asset_ageing_design": "mid_life"}) == {}


def test_the_mid_life_factors() -> None:
    assert ageing.design_pv_factor("mid_life", 1) == pytest.approx(0.994**9)
    assert ageing.design_pv_factor("year_20", 20) == pytest.approx(0.994**19)
    assert ageing.design_soh("mid_life") == pytest.approx(0.90)
    assert ageing.design_soh("year_20") == pytest.approx(0.80)
    with pytest.raises(ValueError, match="asset_ageing_design"):
        ageing.design_basis({"ws05.asset_ageing_design": "year_7"})


def test_mid_life_keeps_the_runs_design_year_and_sizes_between(
    sized: dict[str, supply.SupplyResult],
) -> None:
    off, a, b = sized["off"], sized["a"], sized["b"]
    assert (off.design_year, a.design_year, b.design_year) == (1, 20, 1)

    def plant(r: supply.SupplyResult) -> tuple[float, float]:
        s = r.sizes
        return float(s["pv_kwp"].value), float(s["battery_kwh_usable"].value)

    # nothing else moves in this village, so the plant grows with the ageing it is sized for
    assert plant(off)[0] < plant(b)[0] < plant(a)[0]
    assert plant(off)[1] < plant(b)[1] < plant(a)[1]


def test_the_replay_reports_the_worst_year(sized: dict[str, supply.SupplyResult]) -> None:
    for key in ("a", "b"):
        un = sized[key].fuel["asset_ageing"]["unserved"]
        assert len(un["share_by_year"]) == 20
        worst = max(un["share_by_year"].values())
        assert un["worst_share"] == worst
        assert un["share_by_year"][str(un["worst_year"])] == worst
        assert un["cap"] == 0.02
        assert un["within_cap"] == (worst <= 0.02 + 1e-6)
    assert "asset_ageing" not in sized["off"].fuel
    # sized for the last year, the plant serves every earlier one
    a = sized["a"].fuel["asset_ageing"]["unserved"]
    assert a["within_cap"]


def test_no_battery_is_bought_at_the_end_of_the_last_year() -> None:
    """The ledger's battery reaches its end of life at the end of year 20, and block 8 bought
    another one there; every other component's replacement stops before the horizon's end."""
    ledger = ageing.battery_cohorts({1: 20.0}, [1000.0] * 20)
    assert [r["year"] for r in ledger["replacements"]] == [10, 20]
    inp = cost_inputs(asset_ageing=A, ageing_ledger=ledger)
    inp = replace(inp, quantities=replace(inp.quantities, battery_kwh=20.0))
    rows = [r.year for r in run_costs(inp).replacements if r.component == "battery"]
    assert rows == [10]
