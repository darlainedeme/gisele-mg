"""Numerical exhaustion is not an economic verdict or a solved tariff."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest

from gisele.core.block9 import cashflow as cf
from tests.core.test_block9 import TARIFF, _case, _demand


@pytest.mark.parametrize("name", ["wacc", "lens", "fixed_point"])
def test_default_tariffs_paths_and_subsidies_are_unchanged(name: str) -> None:
    """Recorded before this fix, on the hand-built block 9 case.
    Every pre-existing result field and subsidy is exactly equal, without rounding.
    """
    baseline = json.loads(
        (Path(__file__).parents[1] / "fixtures/tariff_solver_defaults.json").read_text()
    )[name]
    case = _case(lens="public") if name == "lens" else _case()
    d = _demand()
    out = cf.solve_tariff(
        TARIFF,
        (lambda t: d) if name == "fixed_point" else d,
        case,
        rate="lens" if name == "lens" else "wacc",
    )
    legacy = {k: v for k, v in out.items() if k not in ("converged", "residual_usd_kwh")}
    assert legacy == baseline["solve"]
    assert cf.subsidy(TARIFF, d, case, out["tariff_usd_kwh"]) == baseline["subsidy"]
    assert out["converged"] is True
    tolerance = 1e-4 if name == "fixed_point" else cf.TARIFF_PRECISION_USD_KWH
    assert 0 <= out["residual_usd_kwh"] <= tolerance


@pytest.mark.parametrize("callable_demand", [False, True])
@pytest.mark.parametrize("passes", [0, 1])
def test_bisection_limit_reports_its_bracket_residual(callable_demand: bool, passes: int) -> None:
    d = _demand()
    out = cf.solve_tariff(
        TARIFF,
        (lambda t: d) if callable_demand else d,
        _case(),
        bisection_iterations=passes,
    )
    assert out["status"] == "not_converged"
    assert out["converged"] is False
    # the run carries on with the solve's last candidate, the bracket's upper end, and the flag
    # beside it
    assert out["tariff_usd_kwh"] == 8.0
    assert "last candidate" in out["message"]
    # The root is between 4 and 8 USD/kWh. One pass halves the [0, 8] bracket.
    assert out["residual_usd_kwh"] == 8.0 / (2**passes)
    assert out["path"] == [8.0]
    assert out["iterations"] == 1
    assert "not converged" in out["message"]
    assert f"residual {out['residual_usd_kwh']:g} USD/kWh" in out["message"]


def test_floating_point_limit_is_not_reported_as_solved() -> None:
    out = cf.solve_tariff(TARIFF, _demand(), _case(), precision_usd_kwh=1e-20)
    assert out["status"] == "not_converged"
    assert out["converged"] is False
    assert out["tariff_usd_kwh"] == out["path"][-1]
    assert 4.0 < out["tariff_usd_kwh"] < 8.0
    assert out["residual_usd_kwh"] > 1e-20
    assert "floating-point limit" in out["message"]


@pytest.mark.parametrize("passes", [1, 2, 16])
def test_fixed_point_limit_reports_the_last_undamped_residual(passes: int) -> None:
    out = cf.solve_tariff(TARIFF, lambda t: _demand(), _case(), loop_iterations=passes)
    assert out["status"] == "not_converged"
    assert out["converged"] is False
    assert out["tariff_usd_kwh"] == out["path"][-1]
    x = TARIFF.household
    for t in out["path"][:-1]:
        x = 0.5 * x + 0.5 * t
    residual = abs(out["path"][-1] - x)
    assert out["residual_usd_kwh"] == residual > 1e-4
    assert out["iterations"] == len(out["path"]) == passes
    assert f"no fixed point in {passes} passes" in out["message"]
    assert f"residual {residual:g} USD/kWh" in out["message"]
    assert cf.NEVER_MEET not in out["message"]


def test_zero_fixed_point_passes_have_no_residual() -> None:
    out = cf.solve_tariff(TARIFF, lambda t: _demand(), _case(), loop_iterations=0)
    assert out["status"] == "not_converged"
    assert out["converged"] is False
    assert out["tariff_usd_kwh"] is None  # no pass, no candidate
    assert out["residual_usd_kwh"] is None
    assert out["path"] == []
    assert out["iterations"] == 0
    assert "no iterate" in out["message"]


def test_a_fixed_point_on_the_last_allowed_pass_is_converged() -> None:
    out = cf.solve_tariff(TARIFF, lambda t: _demand(), _case(), loop_iterations=17)
    assert out["status"] == "fixed_point"
    assert out["converged"] is True
    assert out["iterations"] == 17
    assert out["residual_usd_kwh"] <= 1e-4


def test_a_bisection_closed_on_the_last_allowed_pass_is_converged() -> None:
    out = cf.solve_tariff(TARIFF, _demand(), _case(), precision_usd_kwh=4.0, bisection_iterations=1)
    assert out["status"] == "solved"
    assert out["converged"] is True
    assert out["residual_usd_kwh"] == 4.0


def test_a_zero_cost_tariff_converges_without_bisection() -> None:
    zeros = np.zeros(_demand().years + 1)
    case = dataclasses.replace(_case(), costs=cf.Costs(capex=zeros, opex=zeros, replacement=zeros))
    out = cf.solve_tariff(TARIFF, _demand(), case, bisection_iterations=0)
    assert out["status"] == "solved"
    assert out["converged"] is True
    assert out["tariff_usd_kwh"] == out["residual_usd_kwh"] == 0.0


@pytest.mark.parametrize("callable_demand", [False, True])
@pytest.mark.parametrize("zero_demand", [False, True])
def test_economic_failures_keep_their_status_and_have_no_residual(
    callable_demand: bool, zero_demand: bool
) -> None:
    d = _demand(0.0 if zero_demand else 1.0)
    out = cf.solve_tariff(TARIFF, (lambda t: d) if callable_demand else d, _case(), max_tariff=0.5)
    assert out["status"] == ("never_meet" if callable_demand else "not_viable")
    assert out["converged"] is False
    assert out["residual_usd_kwh"] is None
    assert out["tariff_usd_kwh"] is None
