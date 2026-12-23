"""A split's capital grant is evaluated before it is returned. Where even a grant of all the capex
leaves the NPV below zero, the split says "not reachable" and holds no share, where it held 100%
unevaluated. The subsidy table's operating-plus-grant row reaches only where its support, evaluated,
brings the NPV at the WACC to zero, the rule every other row of that table reads."""

from __future__ import annotations

import dataclasses
from typing import Any

import numpy as np
import pytest

from gisele.core.block9 import cashflow as cf
from tests.core.test_block9 import TARIFF, H, _case, _demand


def _lens(case: cf.Case, lens: str) -> cf.Case:
    return dataclasses.replace(case, finance=dataclasses.replace(case.finance, lens=lens))


def _ramp(n0: float) -> cf.Demand:
    """A village that fills slowly: households from n0 to 300 and productive use from 1,000
    to 12,000 kWh a year over the horizon, so its revenue comes late."""
    hh = np.linspace(n0, 300.0, H)
    return cf.Demand(
        households=hh,
        kwh_residential=hh * 7.0 * 12.0,
        kwh_productive=np.linspace(1000.0, 12000.0, H),
        kwh_public=np.full(H, 3000.0),
        connections=hh + 12.0,
    )


def _project_npv(
    tariff: cf.Tariff, d: cf.Demand, case: cf.Case, g: cf.GapSplit, rate: float
) -> float:
    """The project's NPV at a rate with the split's support in place."""
    assert g.capital_grant_share is not None
    c = cf.with_changes(case, capital_grant_phased=g.capital_grant_share)
    if g.operating_subsidy_usd_kwh:
        c = cf.with_changes(c, buy_down_usd_kwh=g.operating_subsidy_usd_kwh, buy_down_years=H)
    a = cf.annual(d, c.costs, tariff, c.collection, c.currency, c.finance, c.support)
    return float(cf.npv(a.real["project"], rate))


def test_no_sales_is_not_reachable_where_main_returned_all_the_capex() -> None:
    """With nothing sold, a grant of all the capex still leaves the running costs. An earlier
    version returned a share of 1.0 and the capex as the gap without evaluating either."""
    case = _case()
    with cf.watch_moved() as moved:
        g = cf.gap_split(TARIFF, _demand(0.0), case)
    assert g.status == "no_sales" and g.message == cf.NOT_VIABLE
    assert g.capital_grant_share is None
    assert g.capital_gap_usd is None and g.capital_gap_pv_usd is None
    assert g.reachable is False
    assert moved == ["no sales, not reachable"]
    # evaluated: all the capex granted leaves the NPV below zero at the lens rate
    full = cf.with_changes(case, capital_grant_phased=1.0)
    a = cf.annual(
        _demand(0.0),
        full.costs,
        TARIFF,
        full.collection,
        full.currency,
        full.finance,
        full.support,
    )
    assert cf.npv(a.real["project"], case.finance.lens_rate) < -1000.0


def test_no_sales_with_no_running_costs_closes_at_all_the_capex() -> None:
    """The evaluated path still returns all the capex where it does close the account."""
    case = _case()
    costs = dataclasses.replace(
        case.costs,
        opex=np.zeros_like(case.costs.opex),
        replacement=np.zeros_like(case.costs.replacement),
    )
    free = dataclasses.replace(case, costs=costs)
    with cf.watch_moved() as moved:
        g = cf.gap_split(TARIFF, _demand(0.0), free)
    assert g.status == "no_sales" and g.reachable
    assert g.capital_grant_share == 1.0
    assert g.capital_gap_usd == pytest.approx(float(np.sum(costs.capex)))
    assert moved == []


@pytest.mark.parametrize("lens", ["investor", "planner"])
@pytest.mark.parametrize("wacc", [0.06, 0.12, 0.2])
@pytest.mark.parametrize("scale", [0.3, 0.6, 0.9, 1.1])
def test_every_returned_share_closes_the_account_at_the_lens_rate(
    lens: str, wacc: float, scale: float
) -> None:
    """A share is returned only where it closes the account, with the operating subsidy,
    at the lens's rate, within the solver's tolerance; elsewhere the split holds none."""
    case = _lens(_case(wacc_real=wacc), lens)
    d = _demand()
    t_star = cf.solve_tariff(TARIFF, d, _case(wacc_real=wacc))["tariff_usd_kwh"]
    for tar in (TARIFF.scaled(scale * t_star), TARIFF.scaled(scale * 0.2)):
        g = cf.gap_split(tar, d, case, 40)
        if g.capital_grant_share is None:
            assert not g.reachable and g.message == cf.NOT_REACHABLE
            continue
        assert g.reachable
        capex_pv = cf.npv(
            cf.annual(
                d, case.costs, tar, case.collection, case.currency, case.finance, case.support
            ).real["capex"],
            case.finance.lens_rate,
        )
        assert _project_npv(tar, d, case, g, case.finance.lens_rate) >= -1e-5 * capex_pv


def test_a_split_that_closes_notes_nothing_and_keeps_main_s_figures() -> None:
    """Where the account closes, the split is the default's to the last digit: the share, the gap
    and the message, and nothing is noted for the version."""
    d = _demand()
    with cf.watch_moved() as moved:
        g = cf.gap_split(TARIFF, d, _case())
    assert moved == []
    assert g.status == "needs_operating_subsidy" and g.message == cf.NEEDS_OPERATING_SUBSIDY
    assert g.reachable and g.capital_grant_share == pytest.approx(1.0, abs=1e-6)


@pytest.mark.parametrize("n0", [10.0, 60.0, 150.0])
def test_reaches_reads_the_npv_at_the_wacc(n0: float) -> None:
    """Under the planner lens the split is sized at the social rate. On a village that fills
    slowly its support closes the account there but leaves the NPV at the WACC below zero,
    so the row does not reach, where an earlier version said it did for every operating-subsidy
    split. Under the investor lens the split is sized at the WACC and the row reaches."""
    d = _ramp(n0)
    planner = _lens(_case(), "planner")
    g = cf.gap_split(TARIFF, d, planner, 40)
    assert g.status == "needs_operating_subsidy" and g.reachable
    assert _project_npv(TARIFF, d, planner, g, planner.finance.social_rate_real) >= -1.0
    assert _project_npv(TARIFF, d, planner, g, planner.finance.wacc_real) < -1000.0
    assert cf.support_reaches(TARIFF, d, planner, g) is False

    investor = _lens(_case(), "investor")
    gi = cf.gap_split(TARIFF, d, investor, 40)
    assert gi.status == "needs_operating_subsidy"
    assert cf.support_reaches(TARIFF, d, investor, gi) is True


def test_a_split_that_is_not_reachable_never_reaches() -> None:
    g = cf.gap_split(TARIFF, _demand(0.0), _case())
    assert cf.support_reaches(TARIFF, _demand(0.0), _case(), g) is False


def _business(**kw: Any) -> Any:
    from gisele.core.block9.model import run_business
    from tests.core.test_block9 import _inputs

    return run_business(_inputs(**kw))  # type: ignore[arg-type]


def test_a_run_item_3_leaves_alone_prints_the_unselected_version() -> None:
    from gisele.core.block9.model import (
        CODE_VERSION,
        MOVED_OUTPUT_VERSION,
        UNSELECTED_OUTPUT_VERSION,
    )

    # since block9/30 moved every run's headline label the two versions are one. 31 keys the
    # currency bundles' own flag and prints only where one carries it. 32 (the per-year follow-up)
    # prints only where the load is held
    assert MOVED_OUTPUT_VERSION == UNSELECTED_OUTPUT_VERSION == "block9/30"
    assert CODE_VERSION == "block9/37"
    r = _business()
    assert r.code_version == UNSELECTED_OUTPUT_VERSION


def test_the_table_s_row_does_not_reach_and_the_run_prints_28() -> None:
    from gisele.core.block9.model import MOVED_OUTPUT_VERSION, UNSELECTED_OUTPUT_VERSION

    """The planner lens on a village that fills slowly: the operating-plus-grant row does
    not reach at the WACC, and the run prints 28. The investor lens keeps 27's row and
    version on the same village."""
    planner = _business(demand=_ramp(10.0), lens="planner")
    rows = planner.subsidies["rows"]
    assert planner.subsidies["status"] == "needs_operating_subsidy"
    assert rows[0]["instruments"] == ["operating_subsidy", "capital_grant"]
    assert rows[0]["reaches"] is False
    assert planner.code_version == MOVED_OUTPUT_VERSION

    investor = _business(demand=_ramp(10.0), lens="investor")
    assert investor.subsidies["rows"][0]["reaches"] is True
    assert investor.code_version == UNSELECTED_OUTPUT_VERSION


def _households_only() -> cf.Demand:
    """A village that sells to its households only: no productive use, no public loads."""
    hh = np.array([60.0, 120.0] + [150.0] * (H - 2))
    zero = np.zeros(H)
    return cf.Demand(
        households=hh,
        kwh_residential=hh * 7.0 * 12.0,
        kwh_productive=zero,
        kwh_public=zero,
        connections=hh + 12.0,
    )


def test_draws_no_grant_closes_are_counted_beside_the_band() -> None:
    """Here one household draw in four connects no one, so those draws sell nothing, and evaluated,
    no grant closes them (the running costs stay). The other draws all close, and the band holds
    them."""
    from gisele.core.block9.model import (
        BAND_NOT_REACHABLE_RULE,
        MOVED_OUTPUT_VERSION,
        UNSELECTED_OUTPUT_VERSION,
    )

    draws = np.array([[150.0], [140.0], [160.0], [0.0]])
    r = _business(demand=_households_only(), household_draws=draws)
    assert r.gap["band_not_reachable"] == {
        "draws": 50,
        "of": 200,
        "band_holds": 150,
        "rule": BAND_NOT_REACHABLE_RULE,
    }
    band = r.distributions["capital_gap_per_connection_usd"]
    assert 0.0 < band.p10 <= band.p50 <= band.p90
    assert r.code_version == MOVED_OUTPUT_VERSION

    # with every draw connecting its households, nothing is written beside the band
    full = _business(demand=_households_only(), household_draws=draws[:3])
    assert "band_not_reachable" not in full.gap
    assert "capital_gap_per_connection_usd" in full.distributions
    assert full.code_version == UNSELECTED_OUTPUT_VERSION


def test_a_run_whose_every_draw_closes_writes_nothing_beside_the_band() -> None:
    from gisele.core.block9.model import UNSELECTED_OUTPUT_VERSION

    r = _business()
    assert "band_not_reachable" not in r.gap
    assert r.code_version == UNSELECTED_OUTPUT_VERSION


# ------------------------------------------------------------------ 31: the currency bundles


def _high_bundle_not_reachable(monkeypatch: pytest.MonkeyPatch) -> None:
    """The currency bundles' split, with the high bundle (the only case that carries a
    one-off devaluation) evaluated as not reachable, as `gap_split` returns one where even a
    grant of all the capex leaves the NPV below zero."""
    from gisele.core.block9 import model

    real = cf.gap_split

    def split(tariff: Any, demand: Any, case: Any, iterations: int = 60) -> cf.GapSplit:
        g = real(tariff, demand, case, iterations)
        if case.currency.devaluation > 0:
            return dataclasses.replace(
                g,
                status="capital_gap",
                message=cf.NOT_REACHABLE,
                capital_grant_share=None,
                capital_gap_usd=None,
                capital_gap_per_connection_usd=None,
                capital_gap_pv_usd=None,
                reachable=False,
            )
        return g

    monkeypatch.setattr(model.cf, "gap_split", split)


def test_a_bundle_no_grant_closes_says_so_and_the_run_prints_31(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The run prints 31."""
    from gisele.core.block9.model import REACHABLE_OUTPUT_VERSION, bundle_not_reachable

    _high_bundle_not_reachable(monkeypatch)
    r = _business()
    bundles = r.currency["bundles"]
    assert bundles["high"]["reachable"] is False
    assert bundles["high"]["capital_gap_per_connection_usd"] is None
    assert "reachable" not in bundles["central"] and "reachable" not in bundles["low"]
    assert bundle_not_reachable(r.currency)
    assert r.code_version == REACHABLE_OUTPUT_VERSION == "block9/31"


def test_bundles_that_close_write_nothing_and_keep_30_s_bytes() -> None:
    """Where every bundle closes, none carries the field, and the run prints 30: its bytes
    are the default's."""
    from gisele.core.block9.model import UNSELECTED_OUTPUT_VERSION, bundle_not_reachable

    r = _business()
    assert all("reachable" not in b for b in r.currency["bundles"].values())
    assert not bundle_not_reachable(r.currency)
    assert r.code_version == UNSELECTED_OUTPUT_VERSION == "block9/30"
