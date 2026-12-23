"""Cash-pay stays the default and keeps its bytes; with `capitalised`, the first N years' interest
the permitted service does not cover is added to the balance, N a named placeholder, and from year N
+ 1 on the loan is cash-pay's."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

from gisele.core.block9 import cashflow as cf
from gisele.core.block9 import spv
from gisele.core.block9.model import CASH_PAY, PARAMS, run_business
from tests.core.test_block9 import _inputs

PROJECT = {"block9.finance_structure": "project"}
RAMP = {**PROJECT, "block9.debt_interest_ramp": "capitalised"}


def _dump(x: Any) -> str:
    return json.dumps(x, sort_keys=True, default=str)


def _rec(assumptions: dict[str, Any]) -> dict[str, Any]:
    out = run_business(_inputs(offer_tariff_usd_kwh=1.0, assumptions=assumptions)).model_dump()  # type: ignore[arg-type]
    return out


@pytest.fixture(scope="module")
def runs() -> dict[str, dict[str, Any]]:
    return {
        "cash": _rec(PROJECT),
        "named_cash": _rec({**PROJECT, "block9.debt_interest_ramp": "cash_pay"}),
        "ramp2": _rec(RAMP),
        "ramp_tenor": _rec({**RAMP, "block9.capitalised_interest_years": 10}),
    }


def test_the_switch_and_its_placeholder_are_declared() -> None:
    ramp = PARAMS["debt_interest_ramp"]
    assert ramp.value == "cash_pay"
    assert [c[0] for c in ramp.choices] == ["cash_pay", "capitalised"]
    years = PARAMS["capitalised_interest_years"]
    assert years.value == 2 and years.unit == "years" and years.tag.value == "default"
    assert "placeholder (D)" in years.basis


def test_cash_pay_is_the_default_and_keeps_its_bytes(runs: dict[str, dict[str, Any]]) -> None:
    # named or left alone, cash-pay is the same output, with the ramp's keys out
    assert _dump(runs["cash"]) == _dump(runs["named_cash"])
    rec = runs["cash"]["toggles"]["finance_structure"]
    assert rec["interest"] == CASH_PAY
    for key in ("interest_mode", "capitalised_years", "capitalised_interest_usd"):
        assert key not in rec
    params = runs["cash"]["parameters"]
    assert "debt_interest_ramp" not in params and "capitalised_interest_years" not in params


def test_capacity_with_no_years_is_cash_pay_and_with_the_tenor_its_present_value() -> None:
    a = np.array([0.0, 10.0, 40.0, 80.0, 80.0, 80.0])
    r = 0.1
    assert np.array_equal(cf.debt_capacity(a, r, 0), cf.debt_capacity(a, r))
    pv = float(sum(a[t] / (1 + r) ** t for t in range(1, len(a))))
    assert cf.debt_capacity(a, r, len(a))[0] == pytest.approx(pv)
    # each year capitalised can only add to what the service carries
    caps = [float(cf.debt_capacity(a, r, n)[0]) for n in range(len(a))]
    assert caps == sorted(caps)
    assert caps[0] < caps[-1]


def test_no_cash_in_the_first_year_carries_debt_once_its_interest_is_capitalised() -> None:
    # The case: nothing in year 1 under cash-pay; capitalised for one year, 121 in year 2 at 10%
    # repays 100 with year 1's 10 of interest added to the balance
    a = np.array([0.0, 0.0, 121.0])
    assert cf.debt_capacity(a, 0.1)[0] == 0.0
    assert cf.debt_capacity(a, 0.1, 1)[0] == pytest.approx(100.0)
    tr = (cf.Tranche(share=1.0, rate_real=0.1, tenor=2, grace=0),)
    debt = cf.sculpted_schedule(1000.0, a, tr, 0.0, 2, 1)
    assert debt["balance"].tolist() == pytest.approx([100.0, 110.0, 0.0])
    assert debt["capitalised"].tolist() == pytest.approx([0.0, 10.0, 0.0])
    assert debt["interest"].tolist() == pytest.approx([0.0, 10.0, 11.0])
    assert debt["principal"].tolist() == pytest.approx([0.0, -10.0, 110.0])


def test_the_schedule_without_years_has_no_capitalised_key_and_the_same_arrays() -> None:
    a = np.array([0.0, 20.0, 30.0, 30.0])
    tr = (cf.Tranche(share=0.6, rate_real=0.08, tenor=3, grace=0),)
    plain = cf.sculpted_schedule(100.0, a, tr, 0.02, 3)
    named = cf.sculpted_schedule(100.0, a, tr, 0.02, 3, 0)
    assert set(plain) == set(named) == {"interest", "principal", "balance"}
    for k in plain:
        assert np.array_equal(plain[k], named[k])


def test_a_capitalised_loan_is_repaid_and_capitalises_only_in_its_years() -> None:
    a = np.array([0.0, 2.0, 5.0, 30.0, 30.0, 30.0, 30.0])
    tr = (cf.Tranche(share=1.0, rate_real=0.1, tenor=6, grace=0),)
    for n in range(0, 7):
        d = cf.sculpted_schedule(1e6, a, tr, 0.0, 6, n)
        assert (d["balance"] >= -1e-9).all() and abs(d["balance"][-1]) < 1e-6
        added = d.get("capitalised", np.zeros(7))
        assert (added[n + 1 :] == 0).all()
        assert (d["principal"][n + 1 :] >= -1e-9).all()
        # what is repaid is the loan and the interest capitalised on it
        repaid = d["principal"][1:].sum()
        assert repaid == pytest.approx(d["balance"][0])


def test_capitalised_carries_more_on_the_test_site_and_says_so(
    runs: dict[str, dict[str, Any]],
) -> None:
    cash = runs["cash"]["toggles"]["finance_structure"]
    ramp = runs["ramp2"]["toggles"]["finance_structure"]
    assert ramp["status"] == "computed" and ramp["interest_mode"] == "capitalised"
    assert ramp["capitalised_years"] == 2
    assert "capitalised through the first 2 years" in ramp["interest"]
    assert "D placeholder" in ramp["interest"]
    assert ramp["debt_usd"] >= cash["debt_usd"]
    added = np.asarray(ramp["capitalised_interest_usd"])
    assert (added[3:] == 0).all()
    assert abs(ramp["maturity_residual_usd"]) < 1e-6
    # the switch and its placeholder are stored once set
    params = runs["ramp2"]["parameters"]
    assert params["debt_interest_ramp"]["value"] == "capitalised"
    assert params["capitalised_interest_years"]["value"] == 2


def test_through_the_tenor_the_loan_is_the_permitted_service_s_present_value(
    runs: dict[str, dict[str, Any]],
) -> None:
    rec = runs["ramp_tenor"]["toggles"]["finance_structure"]
    assert rec["capitalised_years"] == rec["tenor_years"]
    permitted = np.maximum(np.asarray(rec["cfads_p90_usd"]), 0) / rec["dscr_target"]
    permitted[rec["tenor_years"] + 1 :] = 0
    r = rec["debt_rate_nominal"]
    pv = float(sum(permitted[t] / (1 + r) ** t for t in range(1, len(permitted))))
    assert rec["capacity_usd"] == pytest.approx(pv, rel=1e-4)
    cash = runs["cash"]["toggles"]["finance_structure"]
    assert rec["debt_usd"] >= runs["ramp2"]["toggles"]["finance_structure"]["debt_usd"]
    assert rec["debt_usd"] >= cash["debt_usd"]


def test_the_ramp_moves_the_equity_view_never_the_gap_or_the_subsidy(
    runs: dict[str, dict[str, Any]],
) -> None:
    cash, ramp = runs["cash"], runs["ramp2"]
    assert _dump(cash["gap"]) == _dump(ramp["gap"])
    assert _dump(cash["subsidies"]) == _dump(ramp["subsidies"])


def _site(name: str, years: int = 0) -> spv.SitePaths:
    paths = np.array([[0.0, 0.0, 60.0, 60.0]] * 10)
    return spv.SitePaths(
        site=name,
        paths_usd=paths,
        cap_usd=1e6,
        rate_real=0.1,
        inflation_usd=0.0,
        tenor_years=3,
        grace_years=0,
        dscr_target=1.0,
        dsra_months=0.0,
        seed=1,
        capitalised_years=years,
    )


def test_the_spv_pools_a_capitalised_loan_and_refuses_mixed_years() -> None:
    cash = spv.pool([_site("a"), _site("b")])
    ramp = spv.pool([_site("a", 1), _site("b", 1)])
    # nothing in year 1: cash-pay carries nothing, capitalised carries the present value
    assert cash["pooled"]["debt_usd"] == 0.0
    assert ramp["pooled"]["debt_usd"] == pytest.approx(120 / 1.1**2 + 120 / 1.1**3, abs=0.01)
    assert ramp["terms"]["capitalised_years"] == 1
    assert "capitalised_years" not in cash["terms"]
    mixed = spv.pool([_site("a", 1), _site("b", 0)])
    assert mixed["status"] == "not_assessed"
    assert "capitalised interest years" in mixed["reason"]


def test_the_grid_s_arrival_clears_the_capitalised_memo_after_its_year() -> None:
    # The grid arrives in year 1: the balance of 110 is repaid then, year 1's 10 stays capitalised
    # (repaid as principal), and nothing is capitalised after it, so the memo reads 10, never 21
    a = np.array([0.0, 0.0, 0.0, 133.1])
    tr = (cf.Tranche(share=1.0, rate_real=0.1, tenor=3, grace=0),)
    debt = cf.sculpted_schedule(1000.0, a, tr, 0.0, 3, 2)
    assert debt["balance"].tolist() == pytest.approx([100.0, 110.0, 121.0, 0.0])
    assert debt["capitalised"].tolist() == pytest.approx([0.0, 10.0, 11.0, 0.0])
    cf.repay_at_arrival(debt, 1)
    assert debt["capitalised"].tolist() == pytest.approx([0.0, 10.0, 0.0, 0.0])
    assert debt["balance"].tolist() == pytest.approx([100.0, 0.0, 0.0, 0.0])
    assert debt["interest"].tolist() == pytest.approx([0.0, 10.0, 0.0, 0.0])
    # the lender is paid the loan and year 1's interest in year 1, in cash
    service = debt["interest"] + debt["principal"]
    assert service.tolist() == pytest.approx([0.0, 110.0, 0.0, 0.0])
    assert float(debt["capitalised"].sum()) == pytest.approx(10.0)


def test_cash_pay_s_arrival_is_unchanged_and_has_no_memo() -> None:
    a = np.array([0.0, 20.0, 30.0, 30.0])
    tr = (cf.Tranche(share=0.6, rate_real=0.08, tenor=3, grace=0),)
    debt = cf.sculpted_schedule(100.0, a, tr, 0.02, 3)
    before = {k: v.copy() for k, v in debt.items()}
    cf.repay_at_arrival(debt, 2)
    assert "capitalised" not in debt
    assert debt["principal"][2] == pytest.approx(before["principal"][2] + before["balance"][2])
    assert (debt["balance"][2:] == 0).all() and (debt["interest"][3:] == 0).all()


def test_the_record_s_cash_ledger_adds_up_to_the_service(runs: dict[str, dict[str, Any]]) -> None:
    for name in ("ramp2", "ramp_tenor"):
        rec = runs[name]["toggles"]["finance_structure"]
        service = np.asarray(rec["service_usd"])
        cash_i = np.asarray(rec["cash_interest_usd"])
        paid_p = np.asarray(rec["principal_paid_usd"])
        accrued = np.asarray(rec["interest_accrued_usd"])
        added = np.asarray(rec["capitalised_interest_usd"])
        assert cash_i + paid_p == pytest.approx(service, abs=0.02)
        assert (cash_i >= -0.01).all() and (paid_p >= -0.01).all()
        assert cash_i + added == pytest.approx(accrued, abs=0.02)
        assert "service_usd" in rec["ledger"]
    # cash-pay keeps its keys: no ledger fields
    cash = runs["cash"]["toggles"]["finance_structure"]
    for key in ("cash_interest_usd", "principal_paid_usd", "interest_accrued_usd", "ledger"):
        assert key not in cash
