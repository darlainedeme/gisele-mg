"""P5: block9.price_arrival_rules prices each grid-arrival compensation rule beside the country's
own. Off, the default, block 9's output carries none of it: no rules, no stored switch, the
unselected output version and no batch columns, so an off run's bytes are the default's."""

from __future__ import annotations

import json

import pytest

from gisele.core.block9 import cashflow as cf
from gisele.core.block9.model import (
    ARRIVAL_RULES,
    MOVED_OUTPUT_VERSION,
    UNSELECTED_OUTPUT_VERSION,
    run_business,
)
from tests.core.test_block9 import TARIFF, _case, _demand, _inputs

ON = {"block9.price_arrival_rules": True}


def _country(rule: str) -> dict[str, str]:
    row = dict(_inputs().country)  # type: ignore[attr-defined]
    row["grid_arrival_compensation"] = rule
    return row


def test_off_leaves_no_trace_in_the_output() -> None:
    r = run_business(_inputs())  # type: ignore[arg-type]
    arrival = r.grid_arrival
    assert "rules" not in arrival and "rules_note" not in arrival
    assert "price_arrival_rules" not in r.parameters
    assert r.code_version == UNSELECTED_OUTPUT_VERSION
    assert "arrival_rules" not in r.portfolio_row
    assert "price_arrival_rules" not in json.dumps(r.model_dump(mode="json"))


def test_on_prices_every_rule_the_model_knows_beside_the_countrys() -> None:
    off = run_business(_inputs()).grid_arrival  # type: ignore[arg-type]
    r = run_business(_inputs(assumptions=ON))  # type: ignore[arg-type]
    a = r.grid_arrival
    assert [x["rule"] for x in a["rules"]] == list(ARRIVAL_RULES)
    assert [x["rule"] for x in a["rules"] if x["country"]] == ["book_value"]  # Mozambique's
    by = {x["rule"]: x for x in a["rules"]}
    # the country's rule priced here is the headline's own, which the switch leaves alone
    for k in ("npv_without_usd", "npv_with_usd", "npv_with_no_compensation_usd"):
        assert a[k] == off[k]
    assert by["book_value"]["npv_with_usd"] == a["npv_with_usd"]
    assert by["book_value"]["value_against_none_usd"] == a["value_of_the_rule_usd"]
    assert by["none"]["compensation_real_usd"] == 0.0
    assert by["none"]["value_against_none_usd"] == 0.0
    assert by["none"]["npv_with_usd"] == a["npv_with_no_compensation_usd"]
    for x in a["rules"]:
        assert x["source"] and x["label"] and x["tag"] == "default"
        assert x["compensation_real_usd"] >= 0.0
        assert x["npv_weighted_usd"] == pytest.approx(
            (1 - a["probability"]) * a["npv_without_usd"] + a["probability"] * x["npv_with_usd"],
            abs=0.02,
        )
    assert "placeholder" in by["npv_difference"]["source"].lower()
    # stored, so the run says which switch made its rows
    assert r.parameters["price_arrival_rules"].value is True
    # a switch on prints 30, the moved runs' version (31 prints only where a currency bundle no
    # grant closes says so)
    assert r.code_version == MOVED_OUTPUT_VERSION
    assert r.portfolio_row["arrival_rules"] == {
        x["rule"]: x["value_against_none_usd"] for x in a["rules"]
    }


def test_each_priced_rule_is_the_cash_flow_models_own() -> None:
    """book value and Nigeria's formula are the cash-flow model's (cashflow._compensation),
    at the block's arrival year, on the lens's NPV."""
    r = run_business(_inputs(assumptions=ON))  # type: ignore[arg-type]
    a = r.grid_arrival
    by = {x["rule"]: x for x in a["rules"]}
    assert by["nigeria"]["value_against_none_usd"] > by["book_value"]["value_against_none_usd"]
    assert by["nigeria"]["compensation_real_usd"] > by["book_value"]["compensation_real_usd"]


def test_the_npv_rule_makes_the_operator_whole_where_the_operation_pays() -> None:
    """The placeholder reading of Uganda's rule: the project's net cash flows after the
    arrival year, valued in it at the lens's rate. Where they are worth having, the NPV
    with the grid's arrival comes back to the NPV without it, give or take the working
    capital released the year after arrival."""
    from gisele.core.block9.model import _lost_flows

    case = _case()
    t = cf.solve_tariff(TARIFF, _demand(), case)["tariff_usd_kwh"]
    tar = TARIFF.scaled(t * 1.5)  # an operation well worth continuing
    rate = case.finance.lens_rate
    base, m = cf.evaluate(tar, _demand(), case)
    none = cf.evaluate(tar, _demand(), _case(arrival_year=8, compensation="none"))[1]
    paid = _lost_flows(base, 8, rate)
    assert paid > 0
    whole = none.npv_lens_usd + paid / (1 + rate) ** 8
    assert whole == pytest.approx(m.npv_lens_usd, rel=0.01)
    # the flows after arrival, never below zero: at a tariff that loses money, nothing
    poor, _ = cf.evaluate(TARIFF.scaled(0.2), _demand(), case)
    assert _lost_flows(poor, 8, rate) == 0.0


def test_a_country_on_the_npv_rule_reads_it_priced_only_with_the_switch_on() -> None:
    """Uganda's row names the NPV rule, which the cash-flow model leaves at nothing: off
    keeps the default's reading (no value), on prices it with the placeholder. At an offer where
    the years after arrival pay, the rule gives back the NPV without the grid."""
    uga = {"country": _country("npv_difference"), "offer_tariff_usd_kwh": 0.6}
    off = run_business(_inputs(**uga)).grid_arrival  # type: ignore[arg-type]
    assert off["rule"] == "npv_difference" and off["value_of_the_rule_usd"] == 0.0
    on = run_business(_inputs(assumptions=ON, **uga)).grid_arrival  # type: ignore[arg-type]
    mine = next(x for x in on["rules"] if x["country"])
    assert mine["rule"] == "npv_difference" and mine["compensation_real_usd"] > 0
    assert on["npv_with_usd"] == mine["npv_with_usd"]
    assert on["value_of_the_rule_usd"] == pytest.approx(mine["value_against_none_usd"], abs=0.02)
    assert on["value_of_the_rule_usd"] > 0
    assert on["npv_with_usd"] == pytest.approx(on["npv_without_usd"], abs=0.02)
    assert on["npv_without_usd"] == off["npv_without_usd"]
    assert on["npv_with_no_compensation_usd"] == off["npv_with_no_compensation_usd"]
    # the hand-built site loses money after arrival at its own offer: the rule pays nothing
    low = run_business(_inputs(country=_country("npv_difference"), assumptions=ON))  # type: ignore[arg-type]
    assert next(x for x in low.grid_arrival["rules"] if x["country"])["compensation_real_usd"] == 0


def test_a_country_with_no_rule_on_record_reads_none() -> None:
    on = run_business(_inputs(country=_country(""), assumptions=ON)).grid_arrival  # type: ignore[arg-type]
    assert on["rule"] == "none"
    assert [x["rule"] for x in on["rules"] if x["country"]] == ["none"]
    assert on["value_of_the_rule_usd"] == 0.0


def test_the_reports_assumptions_annex_keeps_its_bytes_while_the_switch_is_off() -> None:
    """The report's Annex A lists the switch only once it is on, as it does the kit check."""
    from gisele.api import report as rp
    from tests.api.test_report import outputs, run_data

    def annex(value: bool | None) -> str:
        data = run_data(outputs())
        if value is not None:
            data.assumptions = [
                *data.assumptions,
                {
                    "key": "block9.price_arrival_rules",
                    "value": value,
                    "page_title": "Business model",
                    "name": "price_arrival_rules",
                    "tag": "default",
                    "source": "P5",
                    "unit": "switch",
                },
            ]
        return rp.annex_assumptions(rp.Doc(), data)

    assert annex(False) == annex(None)
    assert "P5" in annex(True) and "P5" not in annex(False)
