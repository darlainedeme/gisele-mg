"""On for the planner; the investor's side is a switch of its own, off. Never in the cash available
for debt service. Accept: the grant falls by the value, discounted."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from gisele.core.block9 import cashflow as cf
from gisele.core.block9 import rate_scenarios, residual
from gisele.core.block9.model import PARAMS, _setup, run_business
from tests.core.test_block9 import TARIFF, H, _case, _demand, _inputs

LIVES = {"life_pv": 25.0, "life_poles": 25.0, "life_cable": 30.0, "life_meter": 10.0}
ON = {"block9.residual_value": True}


def _line(line: str, usd: float, group: str = "network", **phasing: float) -> dict[str, Any]:
    return {
        "line": line,
        "group": group,
        "amount_usd": {"value": usd},
        "phasing": {k.removeprefix("y"): v for k, v in phasing.items()} or {"0": 1.0},
    }


def _rep(line: str, year: int, life: float) -> dict[str, Any]:
    return {"line": line, "year": year, "life_years": life, "amount_usd": 1.0}


def test_each_line_by_hand() -> None:
    out = residual.residual(
        [
            _line("lv_abc_4x70", 30_000.0),  # 30 years, 10 left: 10,000
            _line("pole_wood_9m", 10_000.0),  # 25 years, 5 left: 2,000
            _line("pv_module", 5_000.0, "generation_storage"),  # 25 years: 1,000
            _line("genset", 2_000.0, "generation_storage"),  # bought in year 15, 15 years: 6 used
            _line("battery_lfp", 9_000.0, "generation_storage"),  # bought in year 10: used up
            _line("battery_bms_enclosure", 900.0, "generation_storage"),  # with the battery
            _line("drop_cable", 6_000.0, "connections", y0=0.5, y1=0.5),  # 10 of 30, and 10 of 30
            _line("powerhouse", 7_500.0, "site"),  # no life in the catalogue
            _line("vat", 4_000.0, "taxes"),
            _line("installation_labour", 4_000.0, "soft"),
        ],
        [_rep("genset", 15, 15.0), _rep("battery_lfp", 10, 10.0)],
        LIVES,
        20,
        0.06,
    )
    got = {r["line"]: r["value_usd"] for r in out["lines"]}
    assert got["lv_abc_4x70"] == 10_000.0
    assert got["pole_wood_9m"] == 2_000.0
    assert got["pv_module"] == 1_000.0
    assert got["genset"] == pytest.approx(2_000.0 * 9 / 15)
    # a cohort connected in year 1 works in years 1 to 20, as year 0's does
    assert got["drop_cable"] == pytest.approx(6_000.0 * 10 / 30)
    assert set(out["worth_nothing"]) == {"battery_lfp", "battery_bms_enclosure"}
    assert [x["line"] for x in out["no_life_in_catalogue"]] == ["powerhouse"]
    assert out["total_usd"] == pytest.approx(sum(got.values()))
    assert out["pv_usd"] == pytest.approx(out["total_usd"] / 1.06**20, abs=0.01)


def test_meters_by_cohort() -> None:
    # bought in year 0 and again in 10, used up; bought in year 3 and again in 13, 8 of 10 used
    out = residual.residual(
        [_line("meter_1ph", 1_000.0, "connections", y0=0.5, y3=0.5)],
        [_rep("meter_1ph", 10, 10.0), _rep("meter_1ph", 13, 10.0)],
        LIVES,
        20,
        0.06,
    )
    assert out["total_usd"] == pytest.approx(500.0 * 0.2)


def test_the_grant_falls_by_the_value_discounted_and_the_debt_does_not_see_it() -> None:
    case = _case()
    base = cf.gap_split(TARIFF, _demand(), case)
    with_ = cf.with_changes(case, residual_usd=30_000.0)
    split = cf.gap_split(TARIFF, _demand(), with_)
    rate = case.finance.lens_rate
    assert base.capital_gap_pv_usd is not None and split.capital_gap_pv_usd is not None
    assert base.capital_gap_pv_usd - split.capital_gap_pv_usd == pytest.approx(
        30_000.0 / (1 + rate) ** H, rel=1e-6
    )
    # the running account's subsidy is the operation's alone
    assert base.operating_subsidy_usd_kwh == pytest.approx(split.operating_subsidy_usd_kwh)
    a0, m0 = cf.evaluate(TARIFF, _demand(), case)
    a1, m1 = cf.evaluate(TARIFF, _demand(), with_)
    np.testing.assert_array_equal(a0.local["cfads"], a1.local["cfads"])
    np.testing.assert_array_equal(a0.local["debt_service"], a1.local["debt_service"])
    assert m0.dscr_min == m1.dscr_min and m0.llcr == m1.llcr
    diff = a1.real["project"] - a0.real["project"]
    assert diff[H] == pytest.approx(30_000.0) and np.all(np.abs(diff[:H]) < 1e-9)
    # the grid taking over pays its own compensation instead
    gone = cf.with_changes(with_, arrival_year=8)
    assert "residual" not in cf.evaluate(TARIFF, _demand(), gone)[0].real


def _business(lens: str, **assumptions: Any) -> Any:
    inp: Any = _inputs(500.0)
    inp.lens = lens
    inp.assumptions = {**(inp.assumptions or {}), **assumptions}
    inp.residual = {"total_usd": 50_000.0, "rule": "by hand", "lines": []}
    return inp


def test_on_for_the_planner_alone() -> None:
    assert PARAMS["residual_value"].value is True
    assert PARAMS["residual_value_investor"].value is False
    assert _setup(_business("planner", **ON)).case.costs.residual_usd == 50_000.0
    assert _setup(_business("investor", **ON)).case.costs.residual_usd == 0.0
    both = {**ON, "block9.residual_value_investor": True}
    assert _setup(_business("investor", **both)).case.costs.residual_usd == 50_000.0
    assert _setup(_business("planner")).case.costs.residual_usd == 50_000.0


def test_off_moves_nothing_and_on_is_recorded() -> None:
    base = run_business(_inputs(500.0, assumptions={"block9.residual_value": False}))  # type: ignore[arg-type]
    off = run_business(_business("investor", **{"block9.residual_value": False}))
    assert base.model_dump_json() == off.model_dump_json()
    assert "residual_value" not in base.toggles and "residual_value" not in base.parameters
    on = run_business(_business("planner", **ON))
    assert on.toggles["residual_value"]["applied_usd"] == 50_000.0
    inv = run_business(_business("investor", **ON))
    assert inv.toggles["residual_value"]["applied_usd"] == 0.0
    assert "country table" in inv.toggles["residual_value"]["note"]


def test_the_rates_table_keeps_its_bytes_without_it_and_carries_it_with_it() -> None:
    plain: Any = _inputs(500.0)
    assert b"residual_usd" not in rate_scenarios.financial_basis(plain)
    data = rate_scenarios.financial_basis(_business("planner", **ON))
    assert rate_scenarios.read_basis(data)[2].costs.residual_usd == 50_000.0
