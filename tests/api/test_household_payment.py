"""The monthly payment per connected household beside the cost per kWh: the tariff's bill of the
households' monthly kWh, the upfront payment on its own line, and its share of the site's
consumption at matched quantiles, the 5% and 10% lines a reference."""

from __future__ import annotations

from typing import Any

import pytest

from gisele.api import affordability as af

KWH = {"p10": 4.0, "p20": 5.0, "p50": 8.0, "p80": 12.0, "p90": 15.0}


def _b3(consumption: bool = True) -> dict[str, Any]:
    wealth: dict[str, Any] = {"buildings": 100, "fallback_buildings": 7}
    if consumption:
        wealth["consumption"] = {
            "quantiles": [0.2, 0.5, 0.8],
            "household_month_usd": [50.0, 80.0, 120.0],
        }
    return {
        "offer": {
            "connection_fee_usd": {"value": 20.0},
            "wiring_household_usd": {"value": 145.0},
            "upfront_usd": {"value": 165.0},
            "monthly_payment_usd": {"value": 0.0},
            "instalment_months": {"value": 0},
        },
        "wealth": wealth,
    }


def _bundle() -> dict[str, Any]:
    return {"household_kwh_month": {"quantiles": KWH, "household_draws": 1234, "draws": 50}}


def test_the_payment_is_the_bill_of_the_households_kwh() -> None:
    p = af.household_payment(_bundle(), _b3(), {"offer": {"fixed_charge_usd_month": 1.5}}, 0.25)
    assert p is not None
    assert p["usd_month"] == {q: round(k * 0.25 + 1.5, 4) for q, k in KWH.items()}
    assert p["tariff_usd_kwh"] == 0.25 and p["fixed_charge_usd_month"] == 1.5
    assert p["household_draws"] == 1234


def test_the_upfront_payment_is_its_own_line() -> None:
    p = af.household_payment(_bundle(), _b3(), {"offer": {}}, 0.25)
    assert p is not None
    assert p["upfront"]["upfront_usd"] == 165.0 and p["upfront"]["connection_fee_usd"] == 20.0
    # never spread into the monthly figure
    assert p["usd_month"]["p50"] == pytest.approx(8.0 * 0.25)


def test_the_share_of_consumption_at_matched_quantiles_with_reference_lines() -> None:
    p = af.household_payment(_bundle(), _b3(), {"offer": {}}, 0.5)
    assert p is not None
    s = p["share_of_consumption"]
    assert s["available"] is True
    assert s["shares"] == {
        "p20": round(2.5 / 50, 5),
        "p50": round(4.0 / 80, 5),
        "p80": round(6.0 / 120, 5),
    }
    assert s["lines"] == [0.05, 0.10] and s["lines_tag"] == "reference"
    assert (
        s["lines_label"] == "normative thresholds, Off-Grid Solar Market Trends Report 2026, p.34"
    )
    # no household-level pairing: the share of households above a line is not shown
    assert s["share_of_households_above"] is None
    assert "PROTOCOL 1.12" in s["share_of_households_above_note"]
    assert s["coverage"] == {"buildings": 100, "fallback_buildings": 7}


def test_without_consumption_the_share_is_not_available() -> None:
    p = af.household_payment(_bundle(), _b3(consumption=False), {"offer": {}}, 0.5)
    assert p is not None
    assert p["share_of_consumption"] == {
        "available": False,
        "note": "not available: the run holds no household consumption",
    }


def test_an_older_run_without_household_kwh_has_no_payment() -> None:
    assert af.household_payment({}, _b3(), {"offer": {}}, 0.5) is None


def test_the_report_row_reads_the_loops_point() -> None:
    from gisele.api import report

    p = af.household_payment(_bundle(), _b3(), {"offer": {}}, 0.5)
    assert p is not None
    aff = {"status": "fixed_point", "fixed_point": {"household_payment": p}}
    assert report.payment_at(aff) == p
    assert report.payment_at({"least_subsidy": {"at": {"household_payment": p}}}) == p
    assert report.payment_at({"status": "fixed_point", "fixed_point": {}}) is None
    row = report.payment_row("planner", p)
    assert row[2] == "USD 4.00 (USD 2.00 to USD 7.50)"
    assert row[3] == "USD 165"
    assert row[4] == "5.0% (5.0% to 5.0%)"


def test_the_report_says_the_consumption_is_the_national_survey_at_the_sites_ranks() -> None:
    import html
    import re

    from gisele.api import report
    from tests.api.test_report_fixed_point import run_data, village

    outs = village()
    b3 = _b3()
    b3["wealth"]["consumption"]["distribution"] = "IOF 2022.08 (PIP, 2017 PPP)"
    p = af.household_payment(_bundle(), b3, {"offer": {}}, 0.5)
    for lens in ("planner", "investor"):
        aff = dict(outs[f"affordability@{lens}"])
        aff["fixed_point"] = {**aff["fixed_point"], "household_payment": p}
        outs[f"affordability@{lens}"] = aff
    outs["block3"] = b3
    _, page = report.build(run_data(outs))
    part = page.split("<section id='business'")[1].split("</section>")[0]
    business = html.unescape(re.sub(r"\s+", " ", part))
    assert (
        "That consumption is not measured at the site: its households are placed by the "
        "relative wealth index on the national consumption distribution (IOF 2022.08 (PIP, "
        "2017 PPP)), so their ranks and household size are the site's and the levels the "
        "country's." in business
    )
