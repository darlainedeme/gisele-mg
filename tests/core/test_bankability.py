"""Bankability's formulas (`gisele.core.bankability`) against
hand-computed cases.

The small case: three operating years, no tax, no inflation, an exchange rate of 1, every bill
paid, no collection cost, no fees. Capex 1,000 at year 0, sales 500 and running costs 100 a
year, so the project's flows are -1,000, 400, 400, 400 and every figure can be worked on paper.
"""

from __future__ import annotations

import functools
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from gisele.core import bankability as bk
from gisele.core.block9 import cashflow as cf
from gisele.core.params import Param
from gisele.core.types import Tag
from tests.core.test_block9 import TARIFF, _case, _demand

# 1.3x in the words
OWN_1_3 = (
    "1.3x, the minimum in AfDB's appraisal of Nigeria's programme (a forecast; no public "
    "mini-grid loan discloses its covenant)"
)

H = 3
CONN = 50.0


def small(
    tax: float = 0.0, inflation_usd: float = 0.0, life: int = 4, wacc: float = 0.10
) -> tuple[cf.Tariff, cf.Demand, cf.Case]:
    capex = np.array([1000.0, 0.0, 0.0, 0.0])
    costs = cf.Costs(
        capex=capex,
        opex=np.array([0.0, 100.0, 100.0, 100.0]),
        replacement=np.zeros(H + 1),
        capex_imported=0.0,
        opex_imported=0.0,
        replacement_imported=0.0,
    )
    demand = cf.Demand(
        households=np.full(H, CONN),
        kwh_residential=np.full(H, 1000.0),
        kwh_productive=np.zeros(H),
        kwh_public=np.zeros(H),
        connections=np.full(H, CONN),
    )
    case = cf.Case(
        costs=costs,
        collection=cf.Collection(household=1.0, productive=1.0, public=1.0, cost_share=0.0),
        currency=cf.Currency(fx0=1.0, inflation_usd=inflation_usd, indexation="local_fixed"),
        finance=cf.Finance(
            wacc_real=wacc,
            social_rate_real=0.05,
            tax_rate=tax,
            tranches=(cf.Tranche(share=0.6, rate_real=0.05, tenor=3, grace=0),),
        ),
        support=cf.Support(compensation_asset_life=life),
    )
    return cf.Tariff(household=0.5, productive=0.5, public=0.5), demand, case


def params(**edits: object) -> dict[str, Param]:
    over = {f"bankability.{k}": v for k, v in edits.items()}
    return bk.params({"bankability.tenor_years": 3, "bankability.debt_rate_real": 0.05, **over})


def annuity(r: float, n: int) -> float:
    return (1.0 - (1.0 + r) ** -n) / r


# ------------------------------------------------------------------ rates and IRR


def test_real_and_nominal_rates_invert() -> None:
    assert bk.real_rate(0.15, 0.02) == pytest.approx(1.15 / 1.02 - 1.0)
    assert bk.nominal_rate(bk.real_rate(0.2, 0.0235), 0.0235) == pytest.approx(0.2)


def test_irr_with_more_than_one_sign_change_is_not_unique_and_lists_its_roots() -> None:
    """-100 y^2 + 230 y - 132 = 0 at y = 1.1 and 1.2: two roots, 10% and 20%. The IRR is not unique:
    no single figure, the count and both roots."""
    x = np.array([-100.0, 230.0, -132.0])
    assert bk.sign_changes(x) == 2
    assert bk.irr(x) is None
    assert bk.roots(x) == pytest.approx([0.10, 0.20], abs=1e-9)
    pair = bk._irr_pair(x, x)
    assert pair["status"] == "not_unique" and pair["real"] is None
    assert pair["label"] == "IRR not unique (2 sign changes): 2 rates found between -95% and 300%"
    assert pair["roots_real"] == pytest.approx([0.10, 0.20], abs=1e-6)


def test_one_sign_change_keeps_the_single_irr() -> None:
    x = np.array([-1000.0, 400.0, 400.0, 400.0])
    pair = bk._irr_pair(x, x)
    assert pair["status"] == "unique" and pair["real"] == pytest.approx(cf.irr(x), abs=1e-6)


def test_more_than_one_sign_change_with_one_root_found_gives_it_with_the_warning() -> None:
    """-1000, then 400 a year for three years, then -10: two sign changes, and one root in range
    (the small last outflow only matters at rates far below -95%)."""
    x = np.array([-1000.0, 400.0, 400.0, 400.0, -10.0])
    assert bk.sign_changes(x) == 2 and len(bk.roots(x)) == 1
    pair = bk._irr_pair(x, x)
    assert pair["status"] == "one_found"
    assert pair["label"] == "one IRR found (flows change sign more than once, so another may exist)"
    assert pair["real"] == pytest.approx(bk.roots(x)[0], abs=1e-6)
    assert cf.npv(x, pair["real"]) == pytest.approx(0.0, abs=1e-3)


def test_irr_is_none_where_no_rate_brings_the_value_to_zero() -> None:
    x = np.array([-1000.0, 10.0, 10.0, -5.0])
    assert bk.irr(x) is None and bk.roots(x) == []
    flat = np.array([-1000.0, -10.0, -10.0])
    assert bk._irr_pair(flat, flat)["label"] == "no IRR: no rate brings the value to zero"
    assert bk._irr_pair(x, x)["status"] == "none" and bk._irr_pair(x, x)["roots_real"] == []


# ------------------------------------------------------------------ A


def test_a_returns_before_support_by_hand() -> None:
    t, d, c = small()
    a = bk.unlevered(t, d, bk.before_support(c))
    assert list(a.real["project"]) == pytest.approx([-1000.0, 400.0, 400.0, 400.0])
    out = bk.returns(a, c, (0.15,))
    # 400 x annuity(r, 3) = 1,000
    r = out["irr"]["real"]
    assert 400.0 * annuity(r, 3) == pytest.approx(1000.0, abs=1e-3)
    assert out["npv_wacc_usd"] == pytest.approx(400.0 * annuity(0.10, 3) - 1000.0, abs=0.01)
    assert out["npv_at_hurdles"][0]["npv_usd"] == pytest.approx(
        400.0 * annuity(0.15, 3) - 1000.0, abs=0.01
    )
    assert out["payback_year"] == 3 and out["discounted_payback_year"] is None


def test_a_nominal_irr_is_the_real_one_with_us_inflation() -> None:
    t, d, c = small(inflation_usd=0.02)
    a = bk.unlevered(t, d, bk.before_support(c))
    irr = bk.returns(a, c, ())["irr"]
    assert irr["nominal_usd"] == pytest.approx((1 + irr["real"]) * 1.02 - 1, abs=2e-6)


def test_a_takes_every_public_payment_out() -> None:
    t, d, c = small()
    paid = cf.with_changes(
        c,
        capital_grant_share=0.5,
        rbf_usd=100.0,
        buy_down_usd_kwh=0.1,
        buy_down_years=3,
        fee_subsidy_usd=10.0,
    )
    plain = bk.unlevered(t, d, bk.before_support(c)).real["project"]
    stripped = bk.unlevered(t, d, bk.before_support(paid)).real["project"]
    assert list(stripped) == list(plain)
    assert bk.before_support(paid).support.compensation_asset_life == 4


# ------------------------------------------------------------------ B


def test_b_the_grant_to_a_hurdle_is_the_value_short_of_zero_at_it() -> None:
    t, d, c = small()
    split = bk.support_split(t, d, bk.before_support(c), 0.15)
    want = 1000.0 - 400.0 * annuity(0.15, 3)  # 86.71
    assert split.operating_subsidy_usd_kwh == 0.0
    assert split.grant_pv_usd == pytest.approx(want, abs=0.01)
    assert split.capital_grant_share == pytest.approx(want / 1000.0, abs=1e-5)
    assert split.grant_per_connection_usd == pytest.approx(want / CONN, abs=1e-3)


def test_b_at_the_wacc_it_is_the_headline() -> None:
    """On block 9's own test case, at the WACC the support is the investor grant exactly, and a
    nominal hurdle whose real equivalent is the WACC gives the same row."""
    case, d = _case(), _demand()
    t = TARIFF.scaled(1.5)
    out = bk.column(t, d, case, bk.params({"bankability.hurdles_nominal": (1.12 * 1.02 - 1,)}), {})
    d87 = cf.gap_split(t, d, case)
    assert out["b_support"]["at_wacc"]["grant_pv_usd"] == pytest.approx(d87.grant_pv_usd, abs=0.01)
    assert out["b_support"]["at_wacc"]["grant_per_connection_usd"] == pytest.approx(
        d87.grant_per_connection_usd, abs=0.01
    )
    row = out["b_support"]["rows"][0]
    assert row["rate_real"] == pytest.approx(0.12)
    assert row["grant_pv_usd"] == pytest.approx(d87.grant_pv_usd, abs=0.01)
    # after that grant the project returns the WACC, by construction: the year-10
    # replacement makes the flows change sign more than once, so the WACC is among the roots
    irr = out["e_equity"]["project_irr"]
    assert irr["status"] in ("one_found", "not_unique")
    assert min(abs(r - 0.12) for r in irr["roots_real"]) < 1e-4


# ------------------------------------------------------------------ C


def test_c_recovery_margin_and_arpu_by_hand() -> None:
    t, d, c = small()
    a = bk.unlevered(t, d, bk.before_support(c))
    out = bk.operating(a, d, c)
    assert out["recovery_by_year"] == [5.0, 5.0, 5.0]  # 500 / 100
    assert out["margin_by_year"] == [0.8, 0.8, 0.8]  # 400 / 500
    assert out["arpu_by_year"] == [pytest.approx(500.0 / CONN / 12.0, abs=1e-3)] * 3
    months = 12.0 * CONN * annuity(0.10, 3)
    assert out["break_even_arpu_usd_month"] == pytest.approx(
        (1000.0 + 100.0 * annuity(0.10, 3)) / months, abs=1e-3
    )
    assert out["running_only_arpu_usd_month"] == pytest.approx(
        100.0 * annuity(0.10, 3) / months, abs=1e-3
    )
    assert out["years_covered"] == 3
    assert out["unit_economics"]["capex_per_connection_usd"] == 20.0
    assert out["unit_economics"]["running_cost_per_connection_year5_usd"] == 2.0


def test_per_connection_figures_leave_out_irrigation_points() -> None:
    """The same design with 60 meters, 10 of them pumps, has the same cash flows as with 60 counted,
    but every figure per connection divides by 50, and the 10 show on their own line."""
    t, d, c = small()
    meters = replace(d, connections=np.full(H, 60.0))
    pumps = replace(meters, uncounted=np.full(H, 10.0))
    a = bk.unlevered(t, pumps, bk.before_support(c))
    assert np.array_equal(
        a.real["sales"], bk.unlevered(t, meters, bk.before_support(c)).real["sales"]
    )
    out = bk.operating(a, pumps, c)
    assert out["arpu_by_year"] == [pytest.approx(500.0 / CONN / 12.0, abs=1e-3)] * 3
    assert out["unit_economics"]["capex_per_connection_usd"] == 20.0  # 1,000 over 50, not 60
    col = bk.column(t, pumps, c, params(), {})
    every = bk.column(t, meters, c, params(), {})
    assert col["connections_year5"] == 50.0 and col["irrigation_points_year5"] == 10.0
    assert every["connections_year5"] == 60.0 and every["irrigation_points_year5"] == 0.0
    # the grant's total does not move with the count, so per connection it is 60 / 50 of it
    g, g_every = (x["b_support"]["at_wacc"]["grant_per_connection_usd"] for x in (col, every))
    assert g == pytest.approx(g_every * 60.0 / 50.0, abs=0.02)
    assert "irrigation" in " ".join(bk.NOTES)


# ------------------------------------------------------------------ D


def test_d_sculpted_debt_by_hand_dscr_and_llcr_equal_the_sizing_ratio() -> None:
    """CFADS 400 a year over 2.0 is a service of 200 for three years; at 5% the loan is 200 x
    annuity(5%, 3) = 544.65, under the 70% cap. With no tax the minimum DSCR and the LLCR at
    drawdown both equal the sizing ratio."""
    t, d, c = small()
    p = params()
    terms, _ = bk.terms_of(p, c, {})
    sizing = bk.unlevered(t, d, bk.before_support(c))
    out = bk.debt(sizing, bk.before_support(c), terms, "")
    loan = 200.0 * annuity(0.05, 3)
    assert out["debt_usd"] == pytest.approx(loan, abs=0.01)
    assert out["limited_by"] == "cash flow"
    assert out["cover"]["dscr_by_year"][1:] == [2.0, 2.0, 2.0]
    assert out["cover"]["dscr_min"] == out["cover"]["llcr"] == 2.0
    b1 = loan * 1.05 - 200.0
    assert out["cover"]["debt_to_ebitda_by_year"][1] == pytest.approx(b1 / 400.0, abs=1e-4)
    assert out["cover"]["repaid_year"] == 3


def test_d_capped_by_gearing_the_cover_rises() -> None:
    t, d, c = small()
    terms, _ = bk.terms_of(params(gearing_cap=0.5), c, {})
    sizing = bk.unlevered(t, d, bk.before_support(c))
    out = bk.debt(sizing, bk.before_support(c), terms, "")
    loan = 200.0 * annuity(0.05, 3)
    assert out["debt_usd"] == pytest.approx(500.0, abs=0.01)
    assert out["limited_by"] == "gearing cap"
    # the permitted service scales down in proportion, so both ratios rise to 2 x 544.65 / 500
    assert out["cover"]["dscr_min"] == pytest.approx(2.0 * loan / 500.0, abs=1e-4)
    assert out["cover"]["llcr"] == pytest.approx(2.0 * loan / 500.0, abs=1e-4)


def test_d_a_tax_shield_lifts_the_cover_above_the_sizing_ratio() -> None:
    t, d, c = small(tax=0.3)
    terms, _ = bk.terms_of(params(), c, {})
    plain = bk.before_support(c)
    sizing = bk.unlevered(t, d, plain)
    cover = bk.debt(sizing, plain, terms, "")["cover"]
    assert cover["dscr_min"] >= 2.0 and cover["llcr"] >= 2.0


def test_d_a_local_loan_with_no_inflation_and_a_rate_of_one_is_the_hard_loan() -> None:
    t, d, c = small()
    plain = bk.before_support(c)
    sizing = bk.unlevered(t, d, plain)
    hard, _ = bk.terms_of(params(), c, {})
    local, note = bk.terms_of(
        params(debt_currency="local", debt_rate_real=None), c, {"local_lending_rate_real": "0.05"}
    )
    assert "local lending" in note
    assert bk.debt(sizing, plain, local, "")["debt_usd"] == pytest.approx(
        bk.debt(sizing, plain, hard, "")["debt_usd"], abs=1e-6
    )
    with pytest.raises(ValueError, match="no local lending rate"):
        bk.terms_of(params(debt_currency="local", debt_rate_real=None), c, {})


def test_d_the_rate_defaults_to_the_runs_first_tranche() -> None:
    _, _, c = small()
    terms, note = bk.terms_of(bk.params(), c, {})
    assert terms.rate_real == 0.05 and "first tranche" in note
    assert terms.dscr == 2.0 and terms.tenor == 10 and terms.gearing_cap == 0.7


# ------------------------------------------------------------------ E


def test_e_equity_with_the_grant_and_the_loan_by_hand() -> None:
    t, d, c = small()
    p = params()
    terms, _ = bk.terms_of(p, c, {})
    plain = bk.before_support(c)
    sizing = bk.unlevered(t, d, plain)
    split = bk.support_split(t, d, plain, 0.10)
    e = bk.financed(t, d, c, split, terms, sizing)
    grant = 1000.0 - 400.0 * annuity(0.10, 3)
    loan = 200.0 * annuity(0.05, 3)
    assert e["grant_year0_usd"] == pytest.approx(grant, abs=0.01)
    assert e["debt_usd"] == pytest.approx(loan, abs=0.01)
    equity0 = 1000.0 - grant - loan
    assert e["equity_year0_usd"] == pytest.approx(equity0, abs=0.01)
    flows = e["_flows"]["equity_real"]
    assert list(flows) == pytest.approx([-equity0, 200.0, 200.0, 200.0], abs=0.01)
    assert e["equity_irr"]["real"] == pytest.approx(
        cf.irr(np.array([-equity0, 200, 200, 200])), abs=1e-5
    )
    assert e["debt_limited_by"] == "cash flow"


def test_e_the_loan_never_funds_capex_the_grant_already_paid() -> None:
    t, d, c = small()
    terms, _ = bk.terms_of(params(), c, {})
    plain = bk.before_support(c)
    split = bk.support_split(t, d, plain, 0.60)  # a grant of 496, leaving 504 < the 545 loan
    e = bk.financed(t, d, c, split, terms, bk.unlevered(t, d, plain))
    assert e["grant_year0_usd"] + e["debt_usd"] <= 1000.0 + 1e-6
    assert e["equity_year0_usd"] >= -1e-6
    assert e["debt_limited_by"] == "the capex the grant leaves"


# ------------------------------------------------------------------ F


def test_f_the_cash_gap_by_hand() -> None:
    """Capex 1,200 over 12 months, equity 300 spent first, the loan of 300 at month 12, a
    grant of 600 paid 40% at month 18 (Mozambique's 6-month approval lag) and 60% at 21.
    The bridge balances at months' ends: 0 to month 3, then 100 to 800 to month 11, 600 to
    month 17, 360 to month 20, 0 at 21."""
    p = bk.params()
    out = bk.cash_gap(1200.0, 600.0, 300.0, p, "MOZ")
    m = 1.175 ** (1 / 12) - 1
    assert out["peak_funding_need_usd"] == 1200.0
    assert out["grant_paid_month"] == 21 and out["approval_lag_months"] == 6
    assert [r["bridge_usd"] for r in out["months"]][:12] == [
        0,
        0,
        0,
        100,
        200,
        300,
        400,
        500,
        600,
        700,
        800,
        600,
    ]
    assert out["bridge_cost_usd"] == pytest.approx((3600 + 600 + 5 * 600 + 3 * 360) * m, abs=0.01)
    assert out["grant_delay_cost_usd"] == pytest.approx((6 * 600 + 3 * 360) * m, abs=0.01)
    elsewhere = bk.cash_gap(1200.0, 600.0, 300.0, p, "KEN")
    assert elsewhere["grant_paid_month"] == 15 and elsewhere["approval_lag_months"] == 0


def test_f_sources_add_up_to_the_uses() -> None:
    t, d, c = small()
    out = bk.column(t, d, c, params(), {"iso3": "MOZ"}, {"Generation": 3.0, "Network": 1.0})
    f = out["f_sources_uses"]
    assert sum(s["usd"] for s in f["sources"]) == pytest.approx(1000.0, abs=0.02)
    assert [u["usd"] for u in f["uses"]] == [750.0, 250.0]


# ------------------------------------------------------------------ G


def test_g_stresses_rescale_revenue_and_costs_by_hand() -> None:
    t, d, c = small()
    out = bk.column(t, d, c, params(), {})
    rows = {(r["stress"], r["change"]): r for r in out["g_stresses"]}

    def irr_of(margin: float) -> float:
        got = cf.irr(np.array([-1000.0, margin, margin, margin]))
        assert got is not None
        return got

    assert rows[("tariff", -0.25)]["project_irr"]["real"] == pytest.approx(irr_of(275.0), abs=1e-5)
    # with no fees and no fixed tariff a kWh miss reads as the tariff cut: nothing re-dispatches
    assert rows[("demand", -0.25)]["project_irr"] == rows[("tariff", -0.25)]["project_irr"]
    assert rows[("om", 0.25)]["project_irr"]["real"] == pytest.approx(irr_of(375.0), abs=1e-5)
    assert rows[("collection", -0.1)]["project_irr"]["real"] == pytest.approx(
        irr_of(350.0), abs=1e-5
    )
    # a 20% step in year 1: local revenue and costs are worth 1/1.2 in USD from then on
    assert rows[("devaluation", 0.2)]["project_irr"]["real"] == pytest.approx(
        irr_of(400.0 / 1.2), abs=1e-5
    )
    # the loan is held: a 25% lower tariff leaves 275 against a service of 200
    assert rows[("tariff", -0.25)]["dscr_min"] == pytest.approx(275.0 / 200.0, abs=1e-4)
    base = out["a_returns"]["irr"]["nominal_usd"]
    got = rows[("om", 0.25)]["project_irr"]["nominal_usd"]
    assert rows[("om", 0.25)]["project_irr_points"] == pytest.approx(100 * (got - base), abs=0.01)
    assert rows[("tariff", -0.25)]["published_points"] == -4.6
    # the NPV at the WACC, defined where no IRR is: 275 a year in place of 400
    assert rows[("tariff", -0.25)]["npv_wacc_usd"] == pytest.approx(
        275.0 * annuity(0.10, 3) - 1000.0, abs=0.01
    )
    assert rows[("tariff", -0.25)]["npv_change_usd"] == pytest.approx(
        -125.0 * annuity(0.10, 3), abs=0.02
    )


# ------------------------------------------------------------------ H


def test_h_arrival_cover_by_hand_both_readings() -> None:
    """Book value over a 4-year life: 750 at the end of year 1, 500 at year 2. Net revenue
    read as 12 months of sales, 500 (our reading of Art. 8, the default), and as EBITDA, 400
    (the profit reading, the lower bound). The loan's balance is 371.88 and 190.48."""
    t, d, c = small(life=4)
    out = bk.column(t, d, c, params(), {})["h_arrival_cover"]
    years = out["years"]
    loan = 200.0 * annuity(0.05, 3)
    b1 = loan * 1.05 - 200.0
    b2 = b1 * 1.05 - 200.0
    assert [y["year"] for y in years] == [1, 2]
    assert years[0]["book_value_usd"] == pytest.approx(750.0)
    assert (years[0]["sales_usd"], years[0]["ebitda_usd"]) == (500.0, 400.0)
    assert years[0]["cover_sales"] == pytest.approx((750.0 + 500.0) / b1, abs=1e-4)
    assert years[0]["cover_ebitda"] == pytest.approx((750.0 + 400.0) / b1, abs=1e-4)
    assert years[1]["cover_sales"] == pytest.approx((500.0 + 500.0) / b2, abs=1e-4)
    assert years[1]["cover_ebitda"] == pytest.approx((500.0 + 400.0) / b2, abs=1e-4)
    assert out["min_cover_sales"] == years[0]["cover_sales"]
    assert out["min_cover_ebitda"] == years[0]["cover_ebitda"]
    # the loan is 54% of the build: not small
    assert out["small_loan"] is False and out["small_loan_note"] is None
    art = out["article"]
    assert "p. 918" in art["citation"] and "receitas líquidas auditadas" in art["lost_profits"]
    assert "to check" in art["quoted_by"] and "30 km" in art["screen_30km"]


def test_h_a_small_loan_says_the_cover_says_little() -> None:
    t, d, c = small(life=4)
    out = bk.column(t, d, c, params(small_loan_share=0.6), {})["h_arrival_cover"]
    assert out["small_loan"] is True and "says little" in out["small_loan_note"]


def test_carbon_is_one_small_line() -> None:
    _, d, _ = small()
    out = bk.carbon(d, bk.params())
    assert out["t_co2_year5"] == 15.0  # 50 households x 0.30 t
    assert out["usd_per_connection_year"] == pytest.approx(0.30 * 11.0)


# ------------------------------------------------------------------ the assumptions


def test_every_assumption_names_a_source_or_says_illustrative() -> None:
    for name, p in bk.PARAMS.items():
        sourced = p.tag == Tag.PROXY and p.sources
        illustrative = "illustrative" in p.basis or "the run's" in p.basis or p.choices
        assert sourced or illustrative, name


def test_every_benchmark_carries_its_source() -> None:
    for name, b in bk.BENCHMARKS.items():
        assert b["source"] and b["tag"] == "reference", name


def test_column_runs_on_block9s_case_with_its_tax_and_inflation() -> None:
    out = bk.column(TARIFF.scaled(1.5), _demand(), _case(), bk.params(), {"iso3": "MOZ"})
    assert out["d_debt"]["cover"]["dscr_min"] >= 2.0 - 1e-9
    assert out["h_arrival_cover"]["status"] == "computed"
    assert len(out["g_stresses"]) == 10


def test_e_no_equity_at_risk_when_the_grant_pays_the_build() -> None:
    """At a tariff that only covers the running costs the grant is all the capex: nothing is
    invested at the build, so no equity IRR is shown, base or stressed (its IRR would rise
    as the flows worsen)."""
    t, d, c = small()
    out = bk.column(t.scaled(0.1), d, c, params(), {})
    e = out["e_equity"]
    assert e["capital_grant_share"] == 1.0 and e["equity_at_risk"] is False
    assert e["equity_irr"] == bk.NO_EQUITY
    assert all(r["equity_irr"] == bk.NO_EQUITY for r in out["g_stresses"])
    # no cash flow to carry a loan: grid arrival has no debt to cover
    assert out["d_debt"]["debt_usd"] == 0.0
    assert out["h_arrival_cover"]["status"] == "no_debt"
    assert out["h_arrival_cover"]["min_cover_sales"] is None
    assert out["h_arrival_cover"]["min_cover_ebitda"] is None


def test_b_where_the_grant_is_all_the_capex_its_share_is_the_same_at_every_hurdle() -> None:
    t, d, c = small()
    rows = bk.column(t.scaled(0.1), d, c, params(), {})["b_support"]["rows"]
    assert {r["capital_grant_share"] for r in rows} == {1.0}
    assert {r["capital_gap_per_connection_usd"] for r in rows} == {1000.0 / CONN}


def test_b_where_the_running_costs_are_not_covered_no_capital_grant_reaches_the_hurdle() -> None:
    """Sales 90 against running costs 100: block 9's operating account is short by 10 a year, 0.01 a
    kWh. Every hurdle's row says no capital grant reaches it and gives the yearly operating support,
    never a grant figure."""
    t, d, c = small()
    rows = bk.column(t.scaled(0.09), d, c, params(), {})["b_support"]["rows"]
    for row in rows:
        assert row["status"] == "operating_not_covered" and row["reaches"] is False
        assert "No capital grant reaches this hurdle" in row["message"]
        assert row["operating_support_usd_kwh"] == pytest.approx(0.01, abs=1e-6)
        assert row["operating_support_per_connection_year_usd"] == pytest.approx(0.2, abs=1e-4)
        assert "grant_per_connection_usd" not in row and "grant_pv_usd" not in row
    out = bk.column(t.scaled(0.09), d, c, params(), {})
    assert out["b_support"]["summary"] == (
        "A capital grant alone does not make this site investable; it also needs about "
        "USD 0.01 per kWh of operating support every year."
    )
    # the losses are local: a devaluation shrinks them in dollars, and the page says why
    assert "raises this site's value in dollars" in out["g_note"]
    covered = bk.column(t, d, c, params(), {})
    assert covered["b_support"]["summary"] is None and covered["g_note"] is None


def test_g_the_tariff_catches_up_at_the_next_review() -> None:
    """A 20% step in year 1; with one-year tariff periods the next review is year 2, from
    which the local tariff rises by the step, so USD revenue is back to 500 while local
    running costs stay 100 / 1.2."""
    t, d, c = small()
    out = bk.column(t, d, c, params(tariff_periods={"other": (1, 1)}), {})
    rows = {(r["stress"], r["change"]): r for r in out["g_stresses"]}
    frozen = rows[("devaluation", 0.2)]
    caught = rows[("catch_up", 0.2)]
    assert "never follows" in frozen["rule"] and "from year 2" in caught["rule"]
    m1, m2 = 400.0 / 1.2, 500.0 - 100.0 / 1.2
    want = cf.irr(np.array([-1000.0, m1, m2, m2]))
    assert caught["project_irr"]["real"] == pytest.approx(want, abs=1e-5)
    assert caught["project_irr"]["real"] > frozen["project_irr"]["real"]


def test_the_review_follows_arenes_tariff_periods() -> None:
    """Mozambique (ARENE Resolução Normativa 1/2022): the first tariff period is two years,
    each one after it four, so a step in year 1 is passed through from year 3, one in year 3
    from year 7, one in year 7 from year 11."""
    p = bk.params()
    assert bk.periods_of(p, "MOZ") == (2, 4)
    assert [bk.catch_up_year(y, 2, 4) for y in (1, 2, 3, 6, 7)] == [3, 3, 7, 7, 11]
    assert bk.periods_of(p, "NGA") == (5, 5) and bk.periods_of(p, "KEN") == (5, 5)
    t, d, c = small()
    rows = bk.column(t, d, c, params(), {"iso3": "MOZ"})["g_stresses"]
    rule = next(r["rule"] for r in rows if r["stress"] == "catch_up")
    assert "from year 3" in rule and "Resolução Normativa 1/2022" in rule


def test_f_meets_e_the_equity_irr_with_the_grants_timing_by_hand() -> None:
    """E's equity: -450.09 at the build, then 200 a year. In F the grant arrives in month 15
    (no approval lag outside Mozambique), year 1, and the equity pays the bridge cost then."""
    t, d, c = small()
    out = bk.column(t, d, c, params(), {"iso3": "KEN"})
    f = out["f_sources_uses"]
    timed = f["equity_with_timing"]
    cost = f["cash_gap"]["bridge_cost_usd"]
    assert timed["year"] == 1 and timed["bridge_cost_usd"] == cost and cost > 0
    equity0 = out["e_equity"]["equity_year0_usd"]
    want = cf.irr(np.array([-equity0, 200.0 - cost, 200.0, 200.0]))
    assert timed["equity_irr"]["real"] == pytest.approx(want, abs=1e-5)
    assert timed["equity_irr"]["real"] < out["e_equity"]["equity_irr"]["real"]
    assert "paid as the capex is spent" in out["e_equity"]["grant_timing"]


def test_every_rate_names_its_currency_basis_and_real_equivalent() -> None:
    """Block 9's case carries 2% US inflation and a 3% differential: local inflation is
    1.02 x 1.03 - 1 = 5.06%, so 22.6% nominal metical is 1.226 / 1.0506 - 1 real."""
    case, d = _case(), _demand()
    out = bk.column(TARIFF.scaled(1.5), d, case, bk.params(), {"iso3": "MOZ", "currency": "MZN"})
    rates = {r["rate"]: r for r in out["rates"]}
    loan = rates["The loan (D)"]
    assert (loan["value"], loan["currency"], loan["basis"]) == (0.08, "USD", "real")
    assert loan["nominal"] == pytest.approx(1.08 * 1.02 - 1, abs=1e-6)
    moz = rates["Mozambique, average bank lending rate"]
    assert (moz["currency"], moz["basis"]) == ("MZN", "nominal")
    assert moz["real_equivalent"] == pytest.approx(1.226 / (1.02 * 1.03) - 1, abs=1e-6)
    assert "to check" in rates["Cost of debt in a Mozambican mini-grid study"]["basis"]
    assert "32%" in out["tax_note"] and "not taxed" in out["tax_note"]
    assert "70%" in out["d_debt"]["terms_note"] and "1.3x" in out["d_debt"]["terms_note"]
    assert set(out["structure"]) == {"d", "e_f", "g_h"}


def test_both_debt_ratios_carry_citation_and_no_figure_moves() -> None:
    """2.0 and block 9's 1.3 stay as they are."""
    p = bk.params()
    sizing = p["dscr_sizing"]
    assert sizing.value == 2.0 and sizing.tag == Tag.PROXY
    assert bk.CBEA_SCULPT in sizing.sources and bk.AFDB_NEP in sizing.sources
    assert "no mini-grid covenant level is published" not in sizing.basis
    cov = bk.BENCHMARKS["dscr_covenant"]
    assert (cov["minimum"], cov["average"], cov["tag"]) == (1.30, 2.01, Tag.REFERENCE.value)
    assert cov["source"] == bk.AFDB_NEP and "NGN 200/kWh" in cov["source"]
    assert bk.CBEA_SCULPT in bk.BENCHMARKS["dscr_sizing"]["source"]
    t, d, c = small()
    note = bk.column(t, d, c, p, {})["d_debt"]["terms_note"]
    assert "CrossBoundary Energy Access" in note and OWN_1_3 in note
    assert "1.3x covenant" not in note


def test_the_1_3x_minimum_reads_in_the_words_everywhere_and_no_figure_moves() -> None:
    """The page (`viewLines.ts`) holds the same sentence; another value claims no source."""
    own = OWN_1_3
    assert bk.minimum_cover_words(1.3) == own
    assert bk.minimum_cover_words(1.5) == "1.5x, the minimum cover this run checks the loan against"
    assert bk.minimum_cover_words(None) == "the minimum cover"
    p = bk.params()
    assert own in p["dscr_sizing"].basis and p["dscr_sizing"].value == 2.0
    cov = bk.BENCHMARKS["dscr_covenant"]
    # the row now prints its figure (the page reads `value`), the same 1.30 as before
    assert (cov["value"], cov["minimum"], cov["average"]) == (1.30, 1.30, 2.01)
    assert cov["label"] == "T" + own.removeprefix("1.3x, t")
    t, d, c = small()
    assert c.finance.dscr_covenant == 1.3
    note = bk.column(t, d, c, p, {})["d_debt"]["terms_note"]
    assert f"minimum cover of {own}" in note
    # the web app's copy of the words is the same sentence
    from pathlib import Path

    web = Path(__file__).resolve().parents[2] / "packages/web/src/viewLines.ts"
    assert own.removeprefix("1.3x, ") in web.read_text()


# ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("dscr_sizing", 0.5),
        ("dscr_sizing", 0.0),
        ("dscr_sizing", float("nan")),
        ("dscr_sizing", 11.0),
        ("tenor_years", -2),
        ("tenor_years", 0),
        ("tenor_years", 41),
        ("tenor_years", 7.5),
        ("debt_rate_real", -1.0),
        ("debt_rate_real", float("inf")),
        ("gearing_cap", 5.0),
        ("gearing_cap", -0.1),
        ("gearing_cap", float("nan")),
    ],
)
def test_a_term_out_of_its_bounds_is_refused(name: str, value: float) -> None:
    """Every loan term is bounded and finite, the DSCR at
    1.0 or above (a service above the cash available is no lender's sizing)."""
    with pytest.raises(ValueError, match=name):
        bk.check_term(name, value)
    _, _, c = small()
    with pytest.raises(ValueError, match=name):
        bk.terms_of(params(**{name: value}), c, {})


def test_the_bounds_themselves_pass() -> None:
    for name, (lo, hi) in bk.TERM_BOUNDS.items():
        assert bk.check_term(name, lo) == lo and bk.check_term(name, hi) == hi
    assert bk.check_term("debt_rate_real", None) is None


def test_the_loan_never_exceeds_the_build_even_past_the_bounds() -> None:
    """The backstop: a gearing cap above 1 handed straight to `debt` is read as 1."""
    t, d, c = small()
    terms = bk.Terms(dscr=1.0, tenor=3, rate_real=0.05, currency="hard", gearing_cap=5.0)
    plain = bk.before_support(c)
    out = bk.debt(bk.unlevered(t, d, plain), plain, terms, "")
    assert out["debt_usd"] <= 1000.0 + 1e-6


def test_b_headline_sits_on_the_runs_own_support_and_the_whole_support_beside_it() -> None:
    """Point 2: on a run whose case carries support (here a 50% capital grant, as the community
    model's), B's headline is the grant on the case as stored, what the self-check rebuilds; the
    whole support from none is beside it, and the run's own support is named."""
    case, d = _case(capital_grant_share=0.5), _demand()
    t = TARIFF.scaled(0.9 * 1.5)
    out = bk.column(t, d, case, bk.params(), {})
    b = out["b_support"]
    stored = cf.gap_split(t, d, case)
    whole = cf.gap_split(t, d, bk.before_support(case))
    assert b["at_wacc"]["grant_per_connection_usd"] == pytest.approx(
        stored.grant_per_connection_usd, abs=0.01
    )
    assert b["before_support_at_wacc"]["grant_per_connection_usd"] == pytest.approx(
        whole.grant_per_connection_usd, abs=0.01
    )
    assert (
        b["before_support_at_wacc"]["grant_per_connection_usd"]
        > b["at_wacc"]["grant_per_connection_usd"]
    )
    assert "on top of the run's own support" in b["at_wacc"]["label"]
    assert b["run_support"]["carried"] is True
    assert b["run_support"]["items"][0]["value"] == 0.5
    assert "takes the place of the run's own support" in out["e_equity"]["grant_basis"]
    # with no support of its own the two figures are one
    plain = bk.column(t, d, _case(), bk.params(), {})["b_support"]
    assert plain["at_wacc"]["grant_pv_usd"] == plain["before_support_at_wacc"]["grant_pv_usd"]
    assert plain["run_support"] == {"carried": False, "items": []}


def test_irr_close_roots_are_both_found() -> None:
    """-1, 2.204, -1.214403 has roots at 10.1% and 10.3%, both
    inside one half-point cell of the old grid, which found neither."""
    x = np.array([-1.0, 2.204, -1.214403])
    assert bk.roots(x) == pytest.approx([0.101, 0.103], abs=1e-9)
    assert bk._irr_pair(x, x)["status"] == "not_unique"


def test_a_double_root_is_one_root() -> None:
    """The polynomial gives that root twice, and Newton's method on a double root leaves the pair
    about 1e-8 apart, so it read "not unique, 2 rates found". Within `ROOT_SAME` it is one root,
    given with the warning; the close pair above stays two."""
    x = np.array([-1.0, 2.2, -1.21])
    assert bk.roots(x) == pytest.approx([0.1], abs=1e-6)
    pair = bk._irr_pair(x, x)
    assert pair["status"] == "one_found" and pair["real"] == pytest.approx(0.1, abs=1e-6)
    assert pair["label"] == bk.ONE_FOUND
    assert bk.ROOT_SAME < 0.103 - 0.101


def test_irr_real_and_nominal_statuses_agree() -> None:
    """-1, 3.98, -0.1185 at 2% US inflation: one root in range in real terms (295%); its
    nominal is carried from it, (1 + r)(1.02) - 1, so the two never disagree."""
    real = np.array([-1.0, 3.98, -0.1185])
    usd = real * 1.02 ** np.arange(3)
    pair = bk._irr_pair(real, usd)
    assert pair["status"] == "one_found"
    assert pair["nominal_usd"] == pytest.approx((1 + pair["real"]) * 1.02 - 1, abs=2e-6)
    assert len(pair["roots_real"]) == len(pair["roots_nominal_usd"]) == 1


def test_g_a_tariff_indexed_to_the_dollar_follows_the_step_and_has_no_catch_up() -> None:
    """Under usd indexation `annual` already moves the tariff with
    the rate, so the rows say so, no catch-up row counts the step twice, and the note that
    names local losses as the cause is not given."""
    t, d, c = small()
    usd = replace(c, currency=replace(c.currency, indexation="usd"))
    out = bk.column(t.scaled(0.09), d, usd, params(), {})
    rows = out["g_stresses"]
    assert not any(r["stress"] == "catch_up" for r in rows)
    assert all(
        "indexed to the US dollar" in r["rule"] for r in rows if r["stress"] == "devaluation"
    )
    assert out["g_note"] is None


def test_h_outside_mozambique_says_it_is_mozambiques_rule() -> None:
    t, d, c = small(life=4)
    ken = bk.column(t, d, c, params(), {"iso3": "KEN"})["h_arrival_cover"]
    moz = bk.column(t, d, c, params(), {"iso3": "MOZ"})["h_arrival_cover"]
    assert ken["applies"] is False and "illustration" in ken["scope_note"]
    assert moz["applies"] is True and moz["scope_note"] is None


# ------------------------------------------------------- the gap between the two lenses


@functools.cache
def _lens_pair() -> tuple[Any, Any, dict[str, dict[str, Any]]]:
    """Both lenses' designs as block 9 builds them on its own test inputs, the planner's on the
    public operating model with block 8's private staffing swapped out, as a run does; and each
    lens's own figures from block 9."""
    from gisele.core.block9.model import offer_grant, run_business
    from gisele.core.block9.rate_scenarios import financial_basis, read_basis
    from tests.core.test_block9 import _inputs

    bases, ends = {}, {}
    for lens, kw in (
        ("investor", {}),
        (
            "planner",
            {"assumptions": {"block9.operating_model": "public"}, "block8_model": "private_local"},
        ),
    ):
        inp = _inputs(lens=lens, **kw)
        out = run_business(inp)  # type: ignore[arg-type]
        b9 = out if isinstance(out, dict) else out.model_dump()
        grant = offer_grant(inp)  # type: ignore[arg-type]
        assert grant is not None
        ends[lens] = {
            "grant_per_connection_usd": grant["per_connection_usd"],
            "cost_covering_usd_kwh": b9["tariffs"]["cost_reflective"]["tariff_usd_kwh"],
        }
        bases[lens] = read_basis(financial_basis(inp))  # type: ignore[arg-type]
    return bases["investor"], bases["planner"], ends


def test_shapley_shares_an_interaction_equally_and_sums_to_the_difference() -> None:
    # switching a takes 2 off, b 3, and both together 4 more: a's part is 2 + 4/2 = 4,
    # b's 3 + 4/2 = 5, c's nothing; the parts sum to 10 - 1 = 9
    def value(s: frozenset[str]) -> float:
        return 10.0 - 2.0 * ("a" in s) - 3.0 * ("b" in s) - 4.0 * ("a" in s and "b" in s)

    parts = bk.shapley(value, ("a", "b", "c"))
    assert parts == pytest.approx({"a": 4.0, "b": 5.0, "c": 0.0})
    assert sum(parts.values()) == pytest.approx(value(frozenset()) - value(frozenset("abc")))


def test_each_lens_factor_swaps_its_own_fields_only() -> None:
    (_, _, ci), (_, _, cp), _ = _lens_pair()
    assert bk.lens_case(ci, cp, ()) == ci
    tax = bk.lens_case(ci, cp, {"tax"})
    assert tax.finance.tax_rate == cp.finance.tax_rate == 0.0
    assert tax.finance.wacc_real == ci.finance.wacc_real and tax.costs == ci.costs
    rate = bk.lens_case(ci, cp, {"rate"})
    assert rate.finance.lens_rate == cp.finance.lens_rate == 0.06
    assert rate.finance.tax_rate == ci.finance.tax_rate
    vat = bk.lens_case(ci, cp, {"vat_duty"})
    assert np.allclose(vat.costs.capex, ci.costs.capex * 0.85)  # the test's 15% of capex
    assert np.array_equal(vat.costs.opex, ci.costs.opex)
    staff = bk.lens_case(ci, cp, {"operating"})
    # 5,000 a year for the public operator's staff in place of 6,000 for the private one's
    assert np.allclose(ci.costs.opex[1:] - staff.costs.opex[1:], 1000.0)
    col = bk.lens_case(ci, cp, {"collection"})
    assert col.collection == cp.collection and col.costs == ci.costs
    # all five together leave nothing that moves either figure: the tranches differ only
    every = bk.lens_case(ci, cp, bk.LENS_FACTORS)
    assert every.finance.tranches != cp.finance.tranches
    assert bk._same_case(
        replace(every, finance=replace(every.finance, tranches=())),
        replace(cp, finance=replace(cp.finance, tranches=())),
    )
    with pytest.raises(ValueError, match="unknown factors"):
        bk.lens_case(ci, cp, {"wealth"})


def test_the_lens_gap_reaches_each_lens_own_figures_and_its_parts_sum_to_the_gap() -> None:
    inv, pla, ends = _lens_pair()
    out = bk.lens_gap(inv, pla, ends)
    assert out["status"] == "computed"
    assert [f["id"] for f in out["factors"]] == list(bk.LENS_FACTORS)
    assert all(f["differs"] for f in out["factors"])
    for name, tol in bk.LENS_MATCH.items():
        m = out[name]
        assert m["status"] == "computed" and m["ends_match"] is True, name
        assert m["investor"] == pytest.approx(ends["investor"][name], abs=tol)
        assert m["planner"] == pytest.approx(ends["planner"][name], abs=tol)
        assert m["explained"] is True and m["other"] == 0.0
        parts = {r["id"]: r for r in m["parts"]}
        assert sum(r["shapley"] for r in m["parts"]) == pytest.approx(m["gap"], abs=2 * tol * 5)
        assert sum(r["share"] for r in m["parts"]) == pytest.approx(1.0, abs=1e-3)
        # largest first, by size
        sizes = [abs(r["shapley"]) for r in m["parts"]]
        assert sizes == sorted(sizes, reverse=True)
        for r in parts.values():
            assert r["against"] == (r["share"] < 0)
            assert r["minor"] == (abs(r["share"]) < bk.LENS_MINOR)
    # the grant: VAT and duty and the private operator's staff make the investor's higher;
    # the lower rate and the public operator's collection work the other way
    g = out["grant_per_connection_usd"]
    assert g["largest"] == ["vat_duty", "operating"] and g["against"] == ["rate", "collection"]
    # one at a time is each factor alone, by hand for the rate on the tariff
    (ti, di, ci), (_, _, cp), _ = inv, pla, ends
    alone = cf.solve_tariff(
        ti,
        di,
        replace(
            ci,
            finance=replace(
                ci.finance,
                wacc_real=cp.finance.wacc_real,
                social_rate_real=cp.finance.social_rate_real,
                lens="planner",
            ),
        ),
    )["tariff_usd_kwh"]
    t = out["cost_covering_usd_kwh"]
    rate = next(r for r in t["parts"] if r["id"] == "rate")
    assert rate["one_at_a_time"] == pytest.approx(t["investor"] - alone, abs=2e-5)


def test_a_factor_that_does_not_differ_is_left_out_at_nothing() -> None:
    (ti, di, ci), (tp, dp, cp), _ = _lens_pair()
    same_collection = replace(cp, collection=ci.collection)
    out = bk.lens_gap((ti, di, ci), (tp, dp, same_collection))
    assert [f["id"] for f in out["factors"] if not f["differs"]] == ["collection"]
    for name in bk.LENS_MATCH:
        assert "collection" not in {r["id"] for r in out[name]["parts"]}
        assert out[name]["explained"] is True
        assert out[name]["ends_match"] is False  # no stored figures were given


def test_a_difference_outside_the_factors_shows_as_other() -> None:
    (ti, di, ci), (tp, dp, cp), _ = _lens_pair()
    support = replace(cp, support=replace(cp.support, capital_grant_share=0.3))
    out = bk.lens_gap((ti, di, ci), (tp, dp, support))
    g = out["grant_per_connection_usd"]
    assert g["explained"] is False and g["other"] != 0.0
    assert sum(r["share"] for r in g["parts"]) + g["other_share"] == pytest.approx(1.0, abs=1e-3)


def test_designs_with_another_demand_are_not_compared() -> None:
    (ti, di, ci), (tp, dp, cp), _ = _lens_pair()
    other = replace(dp, households=dp.households * 1.1)
    out = bk.lens_gap((ti, di, ci), (tp, other, cp))
    assert out["status"] == "not_comparable" and "tariff or demand" in out["message"]
