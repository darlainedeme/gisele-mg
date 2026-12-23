"""The least-subsidy search minimises the grant per connection, not the tariff gap, so the tariff
shown is the smallest grant's and the headline and its point measure the same thing; the tariff
gap's present value per connection is kept beside it, never minimised. Blocks 3 to 9 are replaced by
a pass whose cost always needs more than the curve's top (price and uptake never meet), whose grant
is least at 0.4 USD/kWh and whose tariff shortfall is least at 1.0 USD/kWh, so only the loop's own
code runs."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from gisele.api import affordability as aff
from gisele.api import runner
from gisele.core.block9 import loop as lp
from gisele.core.block9 import model as b9model
from gisele.core.block9 import rate_scenarios
from tests.api.test_affordable_beside_loop import _outputs, _state

T_OFFER, T_AFFORDABLE = 0.14, 1.2


def grant(t: float) -> float:
    return round(100.0 + 1000.0 * (t - 0.4) ** 2, 2)


def shortfall(t: float) -> float:
    return round(100.0 + 1000.0 * (t - 1.0) ** 2, 2)


def _patch(monkeypatch: pytest.MonkeyPatch) -> None:
    outputs = _outputs(T_AFFORDABLE)

    def run_pass(state: Any, design: Any, t: float, final: bool = False) -> Any:
        return state, {}, None, 0.0

    def point(state: Any, b9: dict[str, Any], t: float) -> dict[str, Any]:
        return {
            "tariff_usd_kwh": round(t, 5),
            "cost_reflective_usd_kwh": 2.0,  # above the curve's top: they never meet
            "connection_share_p50": 0.5,
            "grant_per_connection_usd": grant(t),
            "subsidy_pv_per_connection_usd": shortfall(t),
        }

    monkeypatch.setattr(aff, "run_pass", run_pass)
    monkeypatch.setattr(aff, "point", point)
    monkeypatch.setattr(aff, "_Design", lambda state: SimpleNamespace(serial=None, route=None))
    monkeypatch.setattr(runner, "output_json", lambda state, block: outputs[block])
    monkeypatch.setattr(runner, "run_tariff", lambda state: T_OFFER)
    monkeypatch.setattr(runner, "block9_inputs", lambda state, lite=False: None)
    monkeypatch.setattr(rate_scenarios, "financial_basis", lambda inputs: b"{}")
    monkeypatch.setattr(b9model, "offer_grant", lambda inputs: None)


def test_the_search_minimises_the_grant_and_keeps_the_shortfall_beside(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch(monkeypatch)
    result = aff.affordability(_state())
    out = result.output
    assert out.status == "never_meet" and out.code_version == "affordability/23"
    ls = out.least_subsidy
    assert ls is not None and ls["bound_usd_kwh"] == T_AFFORDABLE
    t = ls["tariff_usd_kwh"]
    # the smallest grant, inside the range, not the smallest tariff shortfall (near 1.0)
    assert abs(t - 0.4) <= 0.02
    counted = [r for r in ls["curve"] if r["counted"]]
    assert min(counted, key=lambda r: r["grant_per_connection_usd"])["tariff_usd_kwh"] == t
    by_shortfall = min(counted, key=lambda r: r["subsidy_pv_per_connection_usd"])
    assert by_shortfall["tariff_usd_kwh"] > 0.7  # where the old objective would have gone
    # every row carries both figures, each by its own name (its tariff printed to 5 places)
    for r in [*ls["curve"], *ls["scan"]]:
        x = float(r["tariff_usd_kwh"])
        assert r["grant_per_connection_usd"] == pytest.approx(grant(x), abs=0.02)
        assert r["subsidy_pv_per_connection_usd"] == pytest.approx(shortfall(x), abs=0.02)
    # the point and the headline measure the same thing: its tariff and its grant
    at = ls["at"]
    assert at["tariff_usd_kwh"] == t == out.statement["tariff_usd_kwh"]
    assert ls["grant_per_connection_usd"] == at["grant_per_connection_usd"]
    assert ls["grant_per_connection_usd"] == pytest.approx(grant(t), abs=0.02)
    assert ls["subsidy_pv_per_connection_usd"] == at["subsidy_pv_per_connection_usd"]
    assert ls["subsidy_pv_per_connection_usd"] == pytest.approx(shortfall(t), abs=0.02)
    assert ls["grant_loop_usd"] == ls["grant_per_connection_usd"]
    assert ls["subsidy_loop_usd"] == ls["subsidy_pv_per_connection_usd"]
    assert out.verdict_supply is not None and out.verdict_supply["tariff_usd_kwh"] == t
    assert "the grant per connection, block 9's capital gap" in ls["rule"]
    assert out.labels == {
        "grant_per_connection_usd": "the grant per connection",
        "subsidy_pv_per_connection_usd": (
            "the present value of the tariff shortfall on billed sales"
        ),
    }
    # the whole range's step reads the passes with both figures, exactly
    rs = json.loads(result.files[aff.RANGE_SEARCH])
    for p in rs["passes"]:
        if p["subsidy"] is not None:
            assert p["subsidy"] == grant(p["tariff"])
            assert p["shortfall"] == shortfall(p["tariff"])


def test_the_offer_is_kept_where_its_grant_is_smaller_on_the_full_year(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The full year settles the headline against the run's own pass at the offer on the
    grant, as the search reads it: an offer whose full-year grant is smaller is kept."""
    _patch(monkeypatch)
    inner = aff.point

    def run_pass(state: Any, design: Any, t: float, final: bool = False) -> Any:
        return SimpleNamespace(**vars(state), a_pass=True), {}, None, 0.0

    def point(state: Any, b9: dict[str, Any], t: float) -> dict[str, Any]:
        pt = inner(state, b9, t)
        if not getattr(state, "a_pass", False):
            # the run's own full-year pass at the offer needs the least grant of all
            pt = {**pt, "grant_per_connection_usd": 50.0}
        return pt

    monkeypatch.setattr(aff, "run_pass", run_pass)
    monkeypatch.setattr(aff, "point", point)
    out = aff.affordability(_state()).output
    ls = out.least_subsidy
    assert ls is not None
    assert ls["tariff_usd_kwh"] == T_OFFER
    assert ls["grant_per_connection_usd"] == 50.0
    assert out.verdict_supply is not None and out.verdict_supply["on"] == "run"


def test_the_search_on_passes_alone_minimises_the_subsidy_it_is_given() -> None:
    """`least_subsidy` reads `Pass.subsidy`; the shortfall rides along."""
    passes = [
        lp.Pass(tariff=t, cost_reflective=2.0, share=0.5, subsidy=grant(t), shortfall=shortfall(t))
        for t in (0.1, 0.2, 0.4, 0.7, 1.0, 1.2)
    ]
    ls = lp.least_subsidy(lambda t: passes[0], passes, 0.1, 1.2, grid=0, refine=0)
    assert ls is not None
    assert ls.best.tariff == 0.4 and ls.best.shortfall == shortfall(0.4)
