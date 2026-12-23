"""Dated receipts, no placeholders, and a separate loan book."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest

from gisele.core.block9 import cashflow as cf
from gisele.core.block9.instruments import PARAMS, SCENARIOS, InstrumentSupport, select
from gisele.core.block9.model import BusinessInputs, _setup, run_business
from gisele.core.block9.rate_scenarios import financial_basis, read_basis
from gisele.core.types import Tag
from tests.core.test_block9 import _inputs
from tests.fixtures.same import assert_same

BASE = Path(__file__).resolve().parents[1] / "fixtures" / "grant_ledgers"
RELEASE_OFF = {"block9.grid_comparison_same_basis": False, "block9.residual_value": False}


def inputs(**changes: Any) -> BusinessInputs:
    return cast(BusinessInputs, _inputs(**changes))


def terms(**changes: Any) -> dict[str, Any]:
    p = {
        "instrument_scenario": "rbf",
        "grant_rate": 400.0,
        "grant_ceiling": 100_000.0,
        "available_award": 50_000.0,
        "verified_connections": 150,
        "signing_month": 0,
        "commissioning_month": 12,
        "performance_month": 24,
        "verified_sales_kwh": 4500.0,
        "loan_amount": 0.0,
        "grant_assignment_share": 1.0,
        "loan_principal_by_year": [0, 2000, 2000, 2000, 2000, 2000] + [0] * 15,
    }
    p.update(changes)
    return {f"ws07.{k}": v for k, v in p.items()}


@pytest.mark.parametrize("assumptions", [None, terms(instrument_scenario="none", grant_rate="bad")])
def test_no_instrument_changes_nothing(assumptions: dict[str, Any] | None) -> None:
    """The full output and the annual table, against the stored ones."""
    out = run_business(inputs(assumptions={**RELEASE_OFF, **(assumptions or {})}))
    stored = json.loads((BASE / "no-instrument-block9.json").read_text())
    assert_same(json.loads(out.model_dump_json()), stored)
    assert_same(out.annual, json.loads((BASE / "no-instrument-annual.json").read_text()))


@pytest.mark.parametrize(
    ("changes", "award"),
    [({}, 50_000), ({"grant_ceiling": 30_000}, 30_000), ({"grant_rate": 100}, 15_000)],
)
def test_dares_tranches_once_and_no_capex_netting(changes: dict[str, Any], award: float) -> None:
    base = _setup(inputs()).case
    case, out = select(base, 20, terms(**changes))
    assert out is not None and out["status"] == "computed"
    assert out["grant_awarded"] == award
    assert isinstance(case.support, InstrumentSupport)
    assert case.support.capital_grant_share == 0
    assert case.support.capital_grant_phased == 0
    assert case.support.rbf_usd == 0
    a = cf.evaluate(_setup(inputs()).tariff, inputs().demand, case)[0]
    assert a.real["grants"][1] == pytest.approx(0.8 * award)
    assert a.real["grants"][2] == pytest.approx(0.2 * award)
    assert np.count_nonzero(a.real["grants"]) == 2
    assert sum(a.real["grants"]) == pytest.approx(award)
    assert sum(a.public_money_usd_real) == pytest.approx(award)
    baseline = cf.evaluate(_setup(inputs()).tariff, inputs().demand, base)[0]
    assert np.array_equal(a.real["capex"], baseline.real["capex"])
    assert a.debt["balance"][0] == baseline.debt["balance"][0]
    assert np.allclose(a.real["project"] - baseline.real["project"], a.real["grants"])
    community = replace(base, support=cf.Support(capital_grant_share=0.5))
    selected, _ = select(community, 20, terms(**changes))
    assert selected.support.capital_grant_share == 0


def test_annual_table_stores_grants_and_loan_beside_existing_debt() -> None:
    out = run_business(
        inputs(
            assumptions=terms(
                loan_amount=10_000, bridge_rate=0.10, loan_draw_year=0, loan_tenor_years=5
            )
        )
    )
    assert out.status == "computed"
    table = out.annual
    assert table["grants_real_usd"][1:3] == [40_000, 10_000]
    assert table["instrument_loan_draw_real_usd"][0] == 10_000
    assert table["instrument_loan_interest_real_usd"][1] == 1000
    assert table["instrument_loan_principal_real_usd"][1] == 10_000
    assert table["instrument_loan_balance_real_usd"][1] == 0
    assert table["debt_draw_usd"][0] == 180_000
    assert table["debt_balance_usd"][0] == 180_000
    assert table["equity_real_usd"][0] - table["project_real_usd"][0] == 190_000
    _, _, reread = read_basis(financial_basis(inputs(assumptions=terms())))
    assert isinstance(reread.support, InstrumentSupport)
    assert sum(reread.support.grant_receipt_by_year) == 50_000


@pytest.mark.parametrize(
    "key",
    [
        "grant_rate",
        "grant_ceiling",
        "available_award",
        "bridge_rate",
        "guarantee_coverage",
        "guarantee_fee",
        "spread_saving",
        "approved_tariff",
        "approval_id",
    ],
)
@pytest.mark.parametrize("blank", [None, ""])
def test_blank_user_term_names_input_and_computes_no_scenario(key: str, blank: Any) -> None:
    p = terms(
        instrument_scenario="combined",
        loan_amount=10_000,
        bridge_rate=0.1,
        loan_draw_year=0,
        loan_tenor_years=5,
        guarantee_coverage=0.5,
        guarantee_fee=0.01,
        spread_saving=0.015,
        approved_tariff=0.2,
        approval_id="synthetic-approval",
        grant_receipt_by_year=[0, 40000, 10000] + [0] * 18,
        hedge_cash_by_year=[0] * 21,
    )
    p[f"ws07.{key}"] = blank
    out = run_business(inputs(assumptions=p))
    assert out.status == "not_computed"
    assert f"ws07.{key}" in (out.message or "")
    assert out.annual is None and not out.metrics
    scenario = out.toggles["instrument_scenario"]
    assert scenario["status"] == "not_computed"
    assert "grant_receipt_by_year" not in scenario
    assert PARAMS[key].tag == Tag.USER and PARAMS[key].value is None


@pytest.mark.parametrize(
    "changes",
    [
        {"commissioning_month": 13},
        {"performance_month": 25},
        {"performance_month": 11},
        {"verified_sales_kwh": 4499},
        {"grant_rate": -1},
        {"grant_rate": float("inf")},
        {"grant_rate": True},
        {"verified_connections": 150.5},
        {"grant_receipt_by_year": [50000] + [0] * 20},
    ],
)
def test_invalid_dares_terms_never_become_receipts(changes: dict[str, Any]) -> None:
    _, out = select(_setup(inputs()).case, 20, terms(**changes))
    assert out is not None and out["status"] == "not_computed"
    assert out["missing_inputs"]


def test_same_year_tranches_are_aggregated_and_never_repeat_with_new_connections() -> None:
    case, out = select(
        _setup(inputs()).case, 20, terms(commissioning_month=1, performance_month=12)
    )
    assert out is not None and out["grant_receipt_by_year"] == [0, 50000] + [0] * 19
    a, _ = cf.evaluate(_setup(inputs()).tariff, inputs().demand, case)
    assert sum(a.real["grants"]) == pytest.approx(50_000)


def test_unrelated_grant_uses_actual_dates_and_not_dares_tranches() -> None:
    receipts = [0, 0, 50000] + [0] * 18
    case, out = select(
        _setup(inputs()).case, 20, terms(instrument_scenario="vgf", grant_receipt_by_year=receipts)
    )
    assert out is not None and out["status"] == "computed"
    assert out["receipt_rule"] == "actual_dated_receipts"
    a, _ = cf.evaluate(_setup(inputs()).tariff, inputs().demand, case)
    assert a.real["grants"][1] == 0
    assert a.real["grants"][2] == pytest.approx(50000)


@pytest.mark.parametrize("name", ["concessional", "guarantee", "hedge", "combined"])
def test_named_instrument_has_explicit_dated_terms(name: str) -> None:
    p = terms(
        approved_tariff=0.2,
        approval_id="synthetic-approval",
        instrument_scenario=name,
        loan_amount=10000,
        bridge_rate=0.10,
        loan_draw_year=2,
        loan_principal_by_year=[0, 0, 0, 2000, 2000, 2000, 2000, 2000] + [0] * 13,
        loan_tenor_years=5,
        guarantee_coverage=0.5,
        guarantee_fee=0.01,
        spread_saving=0.015,
        grant_receipt_by_year=[0, 40000, 10000] + [0] * 18,
        hedge_cash_by_year=[-100, 200] + [0] * 19,
    )
    case, out = select(_setup(inputs()).case, 20, p)
    assert out is not None and out["status"] == "computed"
    book = out["loan_book"]
    for year in range(21):
        before = book["balance"][year - 1] if year else 0
        assert book["balance"][year] == pytest.approx(
            before + book["draw"][year] - book["principal"][year]
        )
    assert book["draw"][2] == 10000
    assert book["interest"][2] == pytest.approx(850 if name in ("guarantee", "combined") else 1000)
    assert book["fee"][2] == (50 if name in ("guarantee", "combined") else 0)
    assert book["balance"][-1] == pytest.approx(0)
    assert case.finance == _setup(inputs()).case.finance  # no duplicate WACC spread saving


def test_legacy_placeholder_toggles_cannot_double_count_selected_contract() -> None:
    p = {**terms(), "block9.toggles": ["rbf"]}
    out = run_business(inputs(assumptions=p))
    assert out.status == "not_computed"
    assert "block9.toggles" in (out.message or "")


def test_assumptions_and_graph_register_the_same_scenario_inputs() -> None:
    from gisele.api.assumptions import param_tables
    from gisele.core import graph

    defaults, used = param_tables(terms(), "private_local")["ws07"]
    assert defaults["instrument_scenario"].choices == SCENARIOS
    assert used["grant_rate"].tag == Tag.USER
    for name in PARAMS:
        assert "block9" in graph.reruns(f"ws07.{name}")
        assert "block8" not in graph.reruns(f"ws07.{name}")


@pytest.mark.parametrize(
    "key",
    ["loan_principal_by_year", "grant_assignment_share", "loan_draw_year", "loan_tenor_years"],
)
def test_blank_loan_terms_do_not_invent_repayments(key: str) -> None:
    p = terms(loan_amount=10000, bridge_rate=0.1, loan_draw_year=0, loan_tenor_years=5)
    p[f"ws07.{key}"] = None
    _, out = select(_setup(inputs()).case, 20, p)
    assert out is not None and out["status"] == "not_computed"
    assert f"ws07.{key}" in out["message"]


def test_unassigned_grant_keeps_the_explicit_contract_principal_schedule() -> None:
    case, out = select(
        _setup(inputs()).case,
        20,
        terms(
            loan_amount=10000,
            bridge_rate=0.1,
            loan_draw_year=0,
            loan_tenor_years=5,
            grant_assignment_share=0,
        ),
    )
    assert out is not None and out["status"] == "computed"
    assert out["loan_book"]["principal"][1:6] == [2000] * 5
    assert out["loan_book"]["interest"][1:6] == [1000, 800, 600, 400, 200]
    assert sum(out["grant_receipt_by_year"]) == 50000
    assert case.support.capital_grant_share == 0


def test_explicit_cent_amounts_match_the_reference_despite_float_rounding() -> None:
    _, out = select(
        _setup(inputs()).case,
        20,
        terms(
            available_award=123.45,
            grant_receipt_by_year=[0, 98.76, 24.69] + [0] * 18,
        ),
    )
    assert out is not None and out["status"] == "computed"


def test_incomplete_scenario_cannot_write_a_baseline_finance_sidecar() -> None:
    with pytest.raises(ValueError, match=r"ws07.grant_rate"):
        financial_basis(inputs(assumptions=terms(grant_rate=None)))
