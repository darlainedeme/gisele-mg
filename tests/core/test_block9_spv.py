"""The portfolio SPV."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

from gisele.core.block9 import cashflow as cf
from gisele.core.block9 import spv
from gisele.core.block9.model import run_business
from tests.core.test_block9 import _inputs

PORTFOLIO = {"block9.finance_structure": "portfolio"}


def _site(
    name: str,
    paths: list[list[float]],
    cap: float = 1e9,
    rate: float = 0.0,
    tenor: int = 2,
    dscr: float = 1.2,
    **kw: Any,
) -> spv.SitePaths:
    return spv.SitePaths(
        site=name,
        paths_usd=np.asarray(paths, dtype=np.float64),
        cap_usd=cap,
        rate_real=rate,
        inflation_usd=kw.get("inflation", 0.0),
        tenor_years=tenor,
        grace_years=0,
        dscr_target=dscr,
        dsra_months=kw.get("dsra", 6.0),
        seed=kw.get("seed", 1),
    )


def _flat(cash: list[float], draws: int = 10) -> list[list[float]]:
    return [list(cash) for _ in range(draws)]


# ---------------------------------------------------------------- The toy cases


def test_two_periods_of_120_pooled_from_two_sites_carry_200() -> None:
    rec = spv.pool([_site("a", _flat([0, 60, 60])), _site("b", _flat([0, 60, 60]))])
    assert rec["status"] == "computed"
    assert rec["pooled"]["debt_usd"] == pytest.approx(200.0)
    assert rec["pooled"]["service_usd"] == [0.0, 100.0, 100.0]
    assert rec["pooled"]["dscr_p90_min"] == pytest.approx(1.2)
    # each site alone carries 100: with no spread across paths the pool adds nothing
    assert rec["single_sites"]["debt_usd"] == pytest.approx(200.0)
    assert rec["difference_usd"] == pytest.approx(0.0)


def test_the_cap_is_the_sum_of_the_sites_caps() -> None:
    rec = spv.pool(
        [_site("a", _flat([0, 60, 60]), cap=75.0), _site("b", _flat([0, 60, 60]), cap=75.0)]
    )
    p = rec["pooled"]
    assert p["cap_usd"] == 150.0 and p["debt_usd"] == pytest.approx(150.0) and p["capped"]
    assert p["dscr_p90_min"] > 1.2


def test_110_and_121_at_ten_percent_carry_181_82() -> None:
    a = _site("a", _flat([0, 55, 60.5]), rate=0.1, dscr=1.1)
    b = _site("b", _flat([0, 55, 60.5]), rate=0.1, dscr=1.1)
    rec = spv.pool([a, b])
    assert rec["pooled"]["debt_usd"] == pytest.approx(100 / 1.1 + 110 / 1.1**2, abs=0.01)
    assert rec["pooled"]["service_usd"] == pytest.approx([0.0, 100.0, 110.0], abs=0.01)


def test_no_pooled_cash_in_the_first_year_carries_no_debt() -> None:
    rec = spv.pool(
        [_site("a", _flat([0, 0, 100]), rate=0.1), _site("b", _flat([0, 0, 100]), rate=0.1)]
    )
    assert rec["pooled"]["debt_usd"] == 0.0 and not any(rec["pooled"]["service_usd"])
    # no debt, no reserve: it reads 0, not -0
    assert str(rec["pooled"]["dsra_usd"]) == "0.0"


# ---------------------------------------------------------------- the pool


def test_pooling_nets_one_sites_bad_year_against_anothers_good_one() -> None:
    """With interest paid in cash, a site with nothing in year 1 borrows nothing alone; in
    the pool the other site's year 1 pays the interest: the pool carries more."""
    a = _site("a", _flat([0, -60, 180]), rate=0.1)
    b = _site("b", _flat([0, 180, -60]), rate=0.1)
    rec = spv.pool([a, b])
    alone = {x["site"]: x["debt_usd"] for x in rec["single_sites"]["by_site"]}
    assert alone["a"] == 0.0
    assert alone["b"] == pytest.approx(150 / 1.1, abs=0.01)
    assert rec["pooled"]["debt_usd"] == pytest.approx((100 + 100 / 1.1) / 1.1, abs=0.01)
    assert rec["difference_usd"] > 0


def test_no_ordering_is_presumed_between_pooled_and_summed() -> None:
    """The quantile of a sum is not the sum of the quantiles. Ten paths, type 7: the P90
    sits 0.9 of the way from the lowest path to the next."""

    def two(bad_a: int, bad_b: int, low_b: float) -> dict[str, Any]:
        pa = [[0.0, 100.0] for _ in range(10)]
        pb = [[0.0, 100.0] for _ in range(10)]
        pa[bad_a][1] = 0.0
        pb[bad_b][1] = low_b
        return spv.pool([_site("a", pa, tenor=1), _site("b", pb, tenor=1)])

    # one shared bad path (common shock): the P90 of the sum is the sum of the P90s
    common = two(0, 0, 0.0)
    assert common["pooled"]["cfads_p90_usd"][1] == pytest.approx(180.0)
    assert common["difference_usd"] == pytest.approx(0.0, abs=0.01)
    # bad paths apart: the pool's tail holds both, below the sum of the sites' P90s
    apart = two(0, 1, 0.0)
    assert apart["pooled"]["cfads_p90_usd"][1] == pytest.approx(100.0)
    assert apart["difference_usd"] < 0
    # a site's high path on the other's low one: the pool lifts its tail above the sum
    offset = two(0, 0, 200.0)
    assert offset["pooled"]["cfads_p90_usd"][1] == pytest.approx(200.0)
    assert offset["difference_usd"] > 0
    assert "no ordering is presumed" in offset["order"]


def test_the_overhead_comes_off_once_for_the_pool() -> None:
    sites = [_site("a", _flat([0, 60, 60])), _site("b", _flat([0, 60, 60]))]
    rec = spv.pool(sites, overhead_usd_year=12.0)
    assert rec["pooled"]["cfads_p90_usd"] == [0.0, 108.0, 108.0]
    assert rec["pooled"]["debt_usd"] == pytest.approx(180.0)
    assert spv.OVERHEAD_UNSET not in rec["placeholders"]
    unset = spv.pool(sites)
    assert unset["overhead_usd_year"] is None and spv.OVERHEAD_UNSET in unset["placeholders"]


def test_two_paths_failing_in_different_years_both_count() -> None:
    pa = _flat([0, 50, 50])
    pa[3][1] = 0.0
    pa[7][2] = 0.0
    rec = spv.pool([_site("a", pa, dscr=1.0), _site("b", _flat([0, 50, 50]), dscr=1.0)])
    # the P90 of each year is 95: path 3 falls short in year 1, path 7 in year 2
    assert rec["pooled"]["cfads_p90_usd"] == pytest.approx([0.0, 95.0, 95.0])
    assert rec["pooled"]["short_paths"] == 2


def test_one_loan_needs_one_set_of_terms_and_two_sites() -> None:
    one = spv.pool([_site("a", _flat([0, 60, 60]))])
    assert one["status"] == "not_assessed" and "two sites" in one["reason"]
    mixed = spv.pool([_site("a", _flat([0, 60, 60])), _site("b", _flat([0, 60, 60]), tenor=1)])
    assert mixed["status"] == "not_assessed" and "tenor" in mixed["reason"]
    seeds = spv.pool([_site("a", _flat([0, 60, 60])), _site("b", _flat([0, 60, 60]), seed=2)])
    assert seeds["status"] == "not_assessed" and "seed" in seeds["reason"]


def test_the_reserve_is_months_of_the_first_years_service() -> None:
    rec = spv.pool([_site("a", _flat([0, 60, 60])), _site("b", _flat([0, 60, 60]))])
    assert rec["pooled"]["dsra_usd"] == pytest.approx(50.0)  # 6 months of 100
    assert rec["single_sites"]["dsra_usd"] == pytest.approx(50.0)  # 25 and 25


# ---------------------------------------------------------------- a site's record


@pytest.fixture(scope="module")
def portfolio_run() -> dict[str, Any]:
    return run_business(  # type: ignore[arg-type]
        _inputs(offer_tariff_usd_kwh=1.0, assumptions=PORTFOLIO)
    ).model_dump()


def test_a_site_stores_its_paths_and_keeps_the_corporate_case(
    portfolio_run: dict[str, Any],
) -> None:
    corp = run_business(_inputs(offer_tariff_usd_kwh=1.0)).model_dump()  # type: ignore[arg-type]
    rec = portfolio_run["toggles"]["finance_structure"]
    assert rec["structure"] == "portfolio" and rec["status"] == "paths"
    assert rec["rule"] == spv.RULE and "Portfolio" in rec["note"]
    for key in ("metrics", "gap", "subsidies"):
        assert json.dumps(portfolio_run[key], sort_keys=True, default=str) == json.dumps(
            corp[key], sort_keys=True, default=str
        )
    paths = np.asarray(rec["paths_usd"])
    assert paths.shape == (rec["draws"], 21)
    assert rec["tenor_years"] == 10 and rec["dscr_target"] == 1.3 and rec["seed"] == 20260924
    assert portfolio_run["parameters"]["finance_structure"]["value"] == "portfolio"


def test_the_stored_paths_give_the_p90_the_debt_sizes_on(portfolio_run: dict[str, Any]) -> None:
    """The pool's P90 of one site's stored paths is the P90 the project structure sizes on
    (to the cent the record keeps), and its cap is the debt share of the capex net of the
    grant."""
    proj = run_business(  # type: ignore[arg-type]
        _inputs(offer_tariff_usd_kwh=1.0, assumptions={"block9.finance_structure": "project"})
    ).model_dump()["toggles"]["finance_structure"]
    rec = portfolio_run["toggles"]["finance_structure"]
    assert spv.p90(np.asarray(rec["paths_usd"])) == pytest.approx(proj["cfads_p90_usd"], abs=0.01)
    site = spv.SitePaths.of("s", rec)
    alone = spv.size(
        spv.p90(site.paths_usd),
        site.cap_usd,
        cf.Tranche(share=1.0, rate_real=site.rate_real, tenor=site.tenor_years, grace=0),
        site.inflation_usd,
        site.dscr_target,
    )
    assert float(alone["debt"]["balance"][0]) == pytest.approx(proj["debt_usd"], abs=0.05)
    assert rec["debt_share_cap"] == proj["debt_share_cap"] and rec["cap_usd"] > 0


def test_two_runs_of_the_same_site_pool_to_twice_its_debt(portfolio_run: dict[str, Any]) -> None:
    """The same site twice on one seed: every shock common, so the pool is twice the site."""
    rec = portfolio_run["toggles"]["finance_structure"]
    out = spv.pool([spv.SitePaths.of("a", rec), spv.SitePaths.of("b", rec)])
    assert out["status"] == "computed"
    assert out["pooled"]["debt_usd"] == pytest.approx(out["single_sites"]["debt_usd"], abs=0.05)
    assert out["single_sites"]["debt_usd"] == pytest.approx(
        2 * out["single_sites"]["by_site"][0]["debt_usd"], abs=0.01
    )


def test_the_public_model_stores_no_paths() -> None:
    public = run_business(  # type: ignore[arg-type]
        _inputs(assumptions={**PORTFOLIO, "block9.operating_model": "public"})
    ).model_dump()
    rec = public["toggles"]["finance_structure"]
    assert rec["structure"] == "portfolio" and rec["status"] == "no_debt"
    assert "paths_usd" not in rec
