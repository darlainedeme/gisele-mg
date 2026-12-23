"""The headline is the grant per connection, block 9's capital gap (`gap_split`) in present value
plus the operating subsidy's present value where the operating account is not covered, over the
connections in year 5. It is the whole public money that brings the lens's NPV to zero, so it is
checked here against what `annual` books as public money under the split's support, on both lenses.
Not reachable reads as the capital gap does: no figure."""

from __future__ import annotations

import dataclasses
import math

import pytest

from gisele.core.block9 import cashflow as cf
from gisele.core.block9.model import grant_point, offer_grant, run_business
from tests.core.test_block9 import TARIFF, H, _case, _demand, _inputs

LENSES = ("planner", "investor")


def _lens(lens: str) -> cf.Case:
    case = _case()
    return dataclasses.replace(case, finance=dataclasses.replace(case.finance, lens=lens))


def _supported(tariff: cf.Tariff, d: cf.Demand, case: cf.Case, g: cf.GapSplit) -> cf.Annual:
    """The year-by-year accounts with the split's support in place."""
    c = case
    if g.operating_subsidy_usd_kwh:
        c = cf.with_changes(c, buy_down_usd_kwh=g.operating_subsidy_usd_kwh, buy_down_years=H)
    if g.capital_grant_share:
        c = cf.with_changes(c, capital_grant_phased=g.capital_grant_share)
    return cf.annual(d, c.costs, tariff, c.collection, c.currency, c.finance, c.support)


@pytest.mark.parametrize("lens", LENSES)
def test_capital_only_the_grant_is_the_capital_gap(lens: str) -> None:
    """At a tariff whose running costs are covered the grant is the capital gap alone: its
    present value over the connections in year 5, and the money that closes the account."""
    case, d, tariff = _lens(lens), _demand(), TARIFF.scaled(1.2)
    g = cf.gap_split(tariff, d, case)
    assert g.status == "capital_gap" and g.operating_subsidy_usd_kwh == 0.0
    assert g.capital_grant_share is not None and 0.0 < g.capital_grant_share < 1.0
    assert g.capital_gap_pv_usd is not None
    assert g.operating_subsidy_pv_usd == 0.0
    assert g.grant_pv_usd == g.capital_gap_pv_usd
    conn5 = float(d.connections[4])
    assert g.connections_year5 == conn5
    assert g.grant_per_connection_usd == pytest.approx(g.capital_gap_pv_usd / conn5, rel=1e-15)
    a = _supported(tariff, d, case, g)
    rate = case.finance.lens_rate
    assert cf.npv(a.public_money_usd_real, rate) == pytest.approx(g.grant_pv_usd, abs=1e-6)
    assert abs(cf.npv(a.real["project"], rate)) < 1e-5 * float(cf.npv(a.real["capex"], rate))


@pytest.mark.parametrize("lens", LENSES)
def test_capital_and_operating_the_grant_adds_the_operating_subsidy_on_every_kwh_sold(
    lens: str,
) -> None:
    """Where the running costs are not covered the grant adds the operating subsidy per kWh
    on every kWh sold, in present value at the lens's rate (`npv(a.kwh, rate)`, as the split
    computes it): the public money `annual` books, the buy-down and the capital grant."""
    case, d, tariff = _lens(lens), _demand(), TARIFF.scaled(0.6)
    g = cf.gap_split(tariff, d, case)
    assert g.status == "needs_operating_subsidy" and g.operating_subsidy_usd_kwh > 0.0
    assert g.capital_grant_share == 1.0 and g.capital_gap_pv_usd is not None
    rate = case.finance.lens_rate
    a0 = cf.annual(d, case.costs, tariff, case.collection, case.currency, case.finance)
    assert g.kwh_pv == cf.npv(a0.kwh, rate)
    expected = g.capital_gap_pv_usd + g.operating_subsidy_usd_kwh * cf.npv(a0.kwh, rate)
    assert g.grant_pv_usd == pytest.approx(expected, rel=1e-15)
    assert g.grant_pv_usd is not None and g.grant_pv_usd > g.capital_gap_pv_usd
    assert g.grant_per_connection_usd == pytest.approx(expected / float(d.connections[4]))
    a = _supported(tariff, d, case, g)
    assert cf.npv(a.public_money_usd_real, rate) == pytest.approx(g.grant_pv_usd, abs=1e-6)
    assert cf.npv(a.real["project"], rate) == pytest.approx(0.0, abs=1.0)


def test_not_reachable_has_no_grant() -> None:
    """Where even a grant of all the capex leaves the NPV below zero there is no figure, as
    the capital gap has none; a split marked not reachable after the fact follows it."""
    g = cf.gap_split(TARIFF, _demand(0.0), _case())
    assert g.reachable is False and g.capital_gap_pv_usd is None
    assert g.grant_pv_usd is None and g.grant_per_connection_usd is None
    ok = cf.gap_split(TARIFF.scaled(1.2), _demand(), _case())
    gone = dataclasses.replace(ok, capital_grant_share=None, capital_gap_pv_usd=None)
    assert gone.grant_pv_usd is None and gone.grant_per_connection_usd is None
    assert grant_point(g, 0.12)["per_connection_usd"] is None


def test_no_connections_has_no_figure_per_connection() -> None:
    g = cf.gap_split(TARIFF.scaled(1.2), _demand(), _case())
    g = dataclasses.replace(g, connections_year5=0.0)
    assert g.grant_pv_usd is not None and g.grant_per_connection_usd is None


def test_the_lite_pass_carries_the_grant_and_block_9_keeps_its_bytes() -> None:
    """The affordability loop's lite passes write the grant beside the gap at their tariff;
    block 9's own output does not carry it (its bytes, and so its version, are kept), and
    `offer_grant` gives the run's own pass the same figure from the same split."""
    full = run_business(_inputs())  # type: ignore[arg-type]
    assert "grant" not in full.gap
    lite_in = dataclasses.replace(_inputs(), lite=True)  # type: ignore[type-var]
    lite = run_business(lite_in)  # type: ignore[arg-type]
    grant = lite.gap["grant"]
    assert grant == offer_grant(lite_in)  # type: ignore[arg-type]
    assert grant["capital_pv_usd"] == full.gap["capital"]["pv_usd"]
    assert grant["rule"] == cf.GRANT_RULE
    per = grant["pv_usd"] / grant["connections_year5"]
    assert math.isclose(grant["per_connection_usd"], per, abs_tol=0.01)
    # the operating part is the operating subsidy per kWh on every kWh sold
    op = grant["operating_subsidy_usd_kwh"] * grant["kwh_pv"]
    assert math.isclose(grant["operating_pv_usd"], op, rel_tol=1e-5)
    assert grant["pv_usd"] == pytest.approx(grant["capital_pv_usd"] + grant["operating_pv_usd"])
