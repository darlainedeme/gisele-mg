"""What the report draws for the Study options board's rows (tests 1, 3, 4 and 6). Every line here
is read from what the run already stored; no figure of the run moves."""

from __future__ import annotations

import dataclasses
import re
from typing import Any

from gisele.api import report as rp
from tests.api.test_report_engine import run

REGULATOR = re.compile(r"<p class='regulator'>.*?</p>", re.S)


def norm(page: str) -> str:
    """The page without what matplotlib changes on every render: its date and the ids its
    figures link by."""
    page = re.sub(r"<dc:date>.*?</dc:date>", "", page, flags=re.S)
    page = re.sub(r'\b(id|href|xlink:href|clip-path)="[^"]*"', r'\1=""', page)
    return re.sub(r"url\(#[^)]*\)", "url()", page)


def build(views: frozenset[str] | None = None, **reads: Any) -> str:
    d = run()
    if reads:
        base = d.read
        d = dataclasses.replace(d, read=lambda name: reads.get(name) or base(name))
    if views is not None:
        d = dataclasses.replace(d, views=views)
    return rp.build(d)[1]


def test_a_request_names_its_view_rows_and_none_gives_the_defaults() -> None:
    assert rp.views_of(None) == rp.DEFAULT_VIEWS == frozenset({"regulator"})
    assert rp.views_of("") == frozenset()
    assert rp.views_of("range, regulator,nonsense") == frozenset({"range", "regulator"})


def test_the_defaults_differ_from_no_view_rows_only_by_the_regulator_line() -> None:
    """Test 1: with every row at its default, the report is the one without the rows but
    for the regulated tariff line."""
    default, none = build(), build(frozenset())
    lines = REGULATOR.findall(default)
    assert len(lines) == 1 and not REGULATOR.findall(none)
    assert norm(REGULATOR.sub("", default)) == norm(none)


def test_the_regulator_line_names_its_rule_and_the_gap_at_it() -> None:
    """Test 4: block 9's regulated tariff with its rule, the comparator's wording of the
    design pass's 2.3, and the capital gap at it."""
    line = REGULATOR.findall(build())[0]
    assert (
        "Regulated tariff line: 1.51 USD/kWh, a regulated tariff on the grants-excluded asset base"
        in line
    )
    assert "a generic comparator, not a regulator&#x27;s approval (revenue requirement" in line
    assert "At it the capital gap is USD 32 per connection." in line
    assert "not an ARENE approval" in rp.regulator_words("MOZ")


def test_the_range_row_adds_the_capital_gaps_band_to_the_key_box() -> None:
    """Test 3: P10 and P90 of the capital gap per connection from block 9's Monte Carlo,
    the P50 beside them, named with its draws; the headline is untouched."""
    page = build(frozenset({"range", "regulator"}))
    assert (
        "<th>Capital gap per connection, P10 to P90 (200 Monte Carlo draws)</th>"
        "<td class='n'>USD 137 to USD 533, P50 USD 315</td>"
    ) in page
    assert "Capital gap per connection, P10 to P90" not in build()
    assert rp.band_row({"parameters": {"draws": {"value": 200}}}) == (
        "Capital gap per connection, P10 to P90 (200 Monte Carlo draws)",
        "no band in this run",
        "D",
    )
    # beside the band, the draws no grant closes, which the band leaves out
    out = {"draws": 50, "of": 200, "band_holds": 150}
    b9 = {
        "parameters": {"draws": {"value": 200}},
        "distributions": {
            "capital_gap_per_connection_usd": {"p10": 137.0, "p50": 315.0, "p90": 533.0}
        },
        "gap": {"band_not_reachable": out},
    }
    assert rp.band_row(b9)[1] == (
        "USD 137 to USD 533, P50 USD 315; in 50 of 200 draws no grant closes the "
        "account, and the band holds the other 150"
    )
    every = {
        "parameters": {"draws": {"value": 200}},
        "gap": {"band_not_reachable": out | {"draws": 200}},
    }
    assert rp.band_row(every)[1] == (
        "no band in this run: in 200 of 200 draws no grant closes the account"
    )


def test_instalments_name_the_upfront_and_monthly_amounts_demand_shows() -> None:
    """Test 6: with instalment months above 0, the household's payments, in the sentence
    the Demand page shows."""
    b3 = run().read("block3") or {}

    def offer(months: int) -> dict[str, Any]:
        return {
            "instalment_months": {"value": months},
            "upfront_usd": {"value": 12.5},
            "monthly_payment_usd": {"value": 4.25},
            "upfront_share": {"value": 0.25},
        }

    page = build(block3={**b3, "offer": offer(12)})
    assert (
        "<p>With 12 instalments the household pays USD 12.50 at connection, 25% of the fee and "
        "its wiring, then USD 4.25 a month for 12 months.</p>"
    ) in page
    assert "instalments the household pays" not in build(block3={**b3, "offer": offer(0)})


def test_the_wealth_link_adds_who_connects_by_fifth_beside_the_unlinked_draw() -> None:
    """Test 5's report side: the fifths with rho above 0, nothing with it at 0."""
    b3 = run().read("block3") or {}
    wc = {
        "rho": 0.3,
        "fifths": ["poorest", "second", "middle", "fourth", "richest"],
        "share_connected": [0.2, 0.3, 0.4, 0.5, 0.6],
        "share_connected_rho_0": [0.4, 0.4, 0.4, 0.4, 0.4],
        "basis": "paired on the same draws",
    }
    page = build(block3={**b3, "who_connects": wc})
    assert "Who connects by wealth fifth at the offer, paired on the same draws." in page
    assert "connecting, wealth link 0.30" in page
    off = build(block3={**b3, "who_connects": {**wc, "rho": 0.0}})
    assert "Who connects by wealth fifth" not in off
