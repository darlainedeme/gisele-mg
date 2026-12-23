"""The finance structure. Corporate is the default's bytes; project sizes the private models' debt
on the cover over the P90 cash flow, sculpted to the covenant, with a reserve, and moves the equity
view only, never the gap or the subsidy."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

from gisele.core.block9 import cashflow as cf
from gisele.core.block9.model import PROJECT_RULE, run_business
from tests.core.test_block9 import _inputs

PROJECT = {"block9.finance_structure": "project"}


def _dump(x: Any) -> str:
    return json.dumps(x, sort_keys=True, default=str)


@pytest.fixture(scope="module")
def viable() -> tuple[dict[str, Any], dict[str, Any]]:
    """A tariff at which the operation's P90 cash flow carries debt."""
    corp = run_business(_inputs(offer_tariff_usd_kwh=1.0)).model_dump()  # type: ignore[arg-type]
    proj = run_business(_inputs(offer_tariff_usd_kwh=1.0, assumptions=PROJECT)).model_dump()  # type: ignore[arg-type]
    return corp, proj


def test_corporate_is_mains_bytes() -> None:
    off = run_business(_inputs()).model_dump()  # type: ignore[arg-type]
    named = run_business(
        _inputs(assumptions={"block9.finance_structure": "corporate"})
    ).model_dump()  # type: ignore[arg-type]
    assert _dump(off) == _dump(named)
    assert "finance_structure" not in off["parameters"] and "dsra_months" not in off["parameters"]
    assert "finance_structure" not in off["toggles"]


def test_project_sculpts_the_service_to_the_covenant_on_the_p90_cash_flow(
    viable: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    _, proj = viable
    rec = proj["toggles"]["finance_structure"]
    assert rec["structure"] == "project" and rec["status"] == "computed"
    assert rec["rule"] == PROJECT_RULE
    cf90, ds = np.asarray(rec["cfads_p90_usd"]), np.asarray(rec["service_usd"])
    paying = ds > 1e-6
    assert paying.any() and not paying[0]
    assert np.flatnonzero(paying).max() <= rec["tenor_years"]
    # uncapped, each paying year's P90 cover is the covenant, the year that clears the
    # loan at or above it (the record keeps cents)
    assert not rec["capped"]
    cover = cf90[paying] / ds[paying]
    assert cover[:-1] == pytest.approx(rec["dscr_target"], rel=1e-5)
    assert cover[-1] >= rec["dscr_target"] - 1e-5
    # the debt is the most the permitted service repays, interest paid in cash each year
    permitted = np.maximum(cf90, 0) / rec["dscr_target"]
    permitted[rec["tenor_years"] + 1 :] = 0
    capacity = cf.debt_capacity(permitted, rec["debt_rate_nominal"])[0]
    assert rec["debt_usd"] == pytest.approx(capacity, rel=1e-4)
    assert abs(rec["maturity_residual_usd"]) < 1e-6
    assert "type 7" in rec["quantile"] and "cash" in rec["interest"]
    # its parameters show once the structure is not corporate
    assert proj["parameters"]["finance_structure"]["value"] == "project"
    assert proj["parameters"]["dsra_months"]["value"] == 6.0


def test_project_moves_the_equity_view_never_the_gap_or_the_subsidy(
    viable: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    corp, proj = viable
    assert _dump(corp["gap"]) == _dump(proj["gap"])
    assert _dump(corp["subsidies"]) == _dump(proj["subsidies"])
    hc, hp = corp["metrics"]["headline"], proj["metrics"]["headline"]
    assert (
        hc["npv_lens_usd"] == hp["npv_lens_usd"]
        and hc["project_irr_real"] == hp["project_irr_real"]
    )
    # sized on the P90, the P50 cover breaches in no year, where corporate's 60% does
    assert hc["covenant_breach_years"] and not hp["covenant_breach_years"]
    assert hp["dscr_min"] >= hc["dscr_min"] and hp["equity_irr_real"] != hc["equity_irr_real"]


def test_the_reserve_is_funded_at_close_and_released_at_maturity(
    viable: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    _, proj = viable
    rec = proj["toggles"]["finance_structure"]
    dsra, ds = np.asarray(rec["dsra_usd"]), np.asarray(rec["service_usd"])
    first, last = np.flatnonzero(ds > 1e-6)[[0, -1]]
    # the record keeps cents
    assert dsra[0] == pytest.approx(-ds[first] * 6 / 12, abs=0.01)
    assert dsra[last] == pytest.approx(-dsra[0], rel=1e-9)
    assert np.count_nonzero(dsra) == 2


def test_a_loss_making_cash_flow_carries_no_project_debt() -> None:
    """At the test site's offer tariff the P90 cash flow is negative: no lender sizes debt on
    it, where the corporate structure still draws its 60%."""
    proj = run_business(_inputs(assumptions=PROJECT)).model_dump()  # type: ignore[arg-type]
    rec = proj["toggles"]["finance_structure"]
    assert rec["debt_usd"] == 0.0 and not any(rec["service_usd"])


def test_the_public_model_and_the_portfolio_spv() -> None:
    public = run_business(  # type: ignore[arg-type]
        _inputs(assumptions={**PROJECT, "block9.operating_model": "public"})
    ).model_dump()
    assert public["toggles"]["finance_structure"]["status"] == "no_debt"
    port = run_business(  # type: ignore[arg-type]
        _inputs(offer_tariff_usd_kwh=1.0, assumptions={"block9.finance_structure": "portfolio"})
    ).model_dump()
    corp = run_business(_inputs(offer_tariff_usd_kwh=1.0)).model_dump()  # type: ignore[arg-type]
    # The site stores its paths for the batch and keeps the corporate case
    assert port["toggles"]["finance_structure"]["status"] == "paths"
    assert port["metrics"] == corp["metrics"]


def test_the_sculpted_schedule_caps_at_the_debt_share_and_ends_at_zero() -> None:
    tr = (cf.Tranche(share=0.6, rate_real=0.08, tenor=10, grace=2),)
    service = [0.0] + [10_000.0] * 10 + [0.0] * 10
    free = cf.sculpted_schedule(1e9, service, tr, 0.02, 20)
    capped = cf.sculpted_schedule(50_000.0, service, tr, 0.02, 20)
    assert free["balance"][0] > 30_000.0 * 1.0 and capped["balance"][0] == pytest.approx(30_000.0)
    for d in (free, capped):
        assert d["balance"][10] == pytest.approx(0.0, abs=1e-6)
        assert not d["interest"][11:].any() and not d["principal"][11:].any()
    paid = capped["interest"] + capped["principal"]
    # a capped loan scales the service down in proportion
    assert paid[1:11] == pytest.approx(paid[1] * np.ones(10), rel=1e-9)
    assert paid[1] < 10_000.0


# The synthetic known answers: toy USD, no inflation -------


def _toy(cfads: list[float], target: float, rate: float, cap: float = 1e9) -> dict[str, Any]:
    tr = (cf.Tranche(share=1.0, rate_real=rate, tenor=len(cfads), grace=0),)
    permitted = [0.0] + [c / target for c in cfads]
    return cf.sculpted_schedule(cap, permitted, tr, 0.0, len(cfads))


def test_two_periods_of_120_at_a_target_of_1_2_carry_200() -> None:
    d = _toy([120.0, 120.0], 1.2, 0.0)
    assert d["balance"][0] == pytest.approx(200.0)
    assert (d["interest"] + d["principal"])[1:] == pytest.approx([100.0, 100.0])
    assert d["balance"][-1] == pytest.approx(0.0, abs=1e-9)


def test_a_gearing_cap_of_150_binds_and_the_cover_rises() -> None:
    d = _toy([120.0, 120.0], 1.2, 0.0, cap=150.0)
    paid = (d["interest"] + d["principal"])[1:]
    assert d["balance"][0] == pytest.approx(150.0)
    assert (np.asarray([120.0, 120.0]) / paid >= 1.2 - 1e-9).all()


def test_110_and_121_at_1_1_and_ten_percent_carry_181_82() -> None:
    d = _toy([110.0, 121.0], 1.1, 0.1)
    assert d["balance"][0] == pytest.approx(100 / 1.1 + 110 / 1.1**2)
    assert (d["interest"] + d["principal"])[1:] == pytest.approx([100.0, 110.0])
    assert d["balance"][1] == pytest.approx(100.0) and d["balance"][2] == pytest.approx(0.0)


def test_no_cash_in_the_first_year_carries_no_debt_with_interest_paid_in_cash() -> None:
    d = _toy([0.0, 500.0], 1.2, 0.08)
    assert d["balance"][0] == 0.0 and not d["interest"].any()
    # nothing can be drawn at close; a balance standing after year 1 could be repaid
    assert cf.debt_capacity([0.0, 0.0, 500.0], 0.08)[0] == 0.0
